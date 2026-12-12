"""The REST API as a FastAPI app. Endpoints are generated from the loaded tools, so inputs, outputs and the OpenAPI
document come straight from the tools' own models. Success: `{data, meta}`. Errors: RFC 9457 problem details."""

from __future__ import annotations

import hmac
import inspect
import logging
import re
import secrets
import typing
from pathlib import Path as FilePath
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, Form, Path, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import Field, create_model
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from ... import __version__
from ...models.common import Meta
from . import uploads
from .errors import ApiError, problem
from .routes import ROUTES
from .runner import Runner

log = logging.getLogger(__name__)
PARAM = re.compile(r"{(\w+)}")
DESCRIPTION = (
    "Plain HTTP access to the same tools the MCP server offers. Send `Authorization: Bearer <token>`. "
    "Success: `{data, meta}`. Errors: RFC 9457 problem details (`application/problem+json`) with `code`, "
    "`next_step` and `request_id`."
)


def rid_of(request: Request) -> str:
    rid = getattr(request.state, "rid", "")
    if not rid:
        rid = request.state.rid = "r_" + secrets.token_hex(6)
    return rid


def _is_list(annotation: Any) -> bool:
    return typing.get_origin(annotation) is list


def _model(name: str, fields: dict) -> type:
    return create_model(name, **{k: (f.annotation, f) for k, f in fields.items()})


def create_api(server, *, token: str, provider=None, public_url: str = "") -> FastAPI:
    runner = Runner(server)
    loaded = set(runner.names())
    app = FastAPI(
        title="Multi-channel Meta REST API",
        version=__version__,
        description=DESCRIPTION,
        servers=[{"url": public_url.rstrip("/")}] if public_url else None,
    )

    async def require_token(request: Request) -> None:
        rid_of(request)
        if not token and not provider:
            return  # loopback-only server without a token (serve() refuses an open bind without one)
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and value:
            if token and hmac.compare_digest(value.encode(), token.encode()):
                return
            if provider and await provider.load_access_token(value):
                return
        raise ApiError("unauthorized", "Missing or wrong bearer token.", "Send 'Authorization: Bearer <token>'.")

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Request-Id"] = rid_of(request)
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError) -> JSONResponse:
        return problem(exc, path=request.url.path, request_id=rid_of(request))

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        errs = [
            {"field": ".".join(str(p) for p in e["loc"] if p not in ("body", "query", "path")), "message": e["msg"]}
            for e in exc.errors()
        ]
        if any(e.get("type") == "json_invalid" for e in exc.errors()):
            err = ApiError("invalid_input", "The body is not valid JSON.")
        else:
            err = ApiError("validation_failed", f"{len(errs)} input problem(s).", errors=errs)
        return problem(err, path=request.url.path, request_id=rid_of(request))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code in (404, 405) else "invalid_input"
        return problem(ApiError(code, str(exc.detail)), path=request.url.path, request_id=rid_of(request))

    async def run(request: Request, tool: str, args: dict, saved: list[FilePath]) -> JSONResponse:
        try:
            envelope = await runner.run(tool, args, rid_of(request))
            return JSONResponse(envelope.model_dump(mode="json"))
        except Exception as e:  # noqa: BLE001 - every failure becomes a problem response
            return problem(e, path=request.url.path, request_id=rid_of(request))
        finally:
            for p in saved:
                p.unlink(missing_ok=True)

    def add(
        route_path: str,
        method: str,
        tool_name: str,
        *,
        summary: str,
        tag: str,
        op_id: str,
        files: dict[str, str] | None = None,
        required_files: tuple[str, ...] = (),
    ) -> None:
        tool = runner.get(tool_name)
        fields = dict(tool.fn_metadata.arg_model.model_fields)
        in_path = PARAM.findall(route_path)
        files = files or {}
        rest = {k: f for k, f in fields.items() if k not in in_path and k not in files.values()}
        out = typing.get_type_hints(tool.fn).get("return", Any)
        response_model = create_model(f"{op_id}_response", data=(out, ...), meta=(Meta, ...))

        params = [inspect.Parameter("request", inspect.Parameter.KEYWORD_ONLY, annotation=Request)]
        for n in in_path:
            desc = fields[n].description if n in fields else None
            params.append(
                inspect.Parameter(n, inspect.Parameter.KEYWORD_ONLY, annotation=Annotated[str, Path(description=desc)])
            )
        if files:  # one form model: the file fields plus the other inputs, so OpenAPI shows them together
            file_fields = {
                f: (
                    (UploadFile, Field(description=f"File for {files[f]}"))
                    if f in required_files
                    else (UploadFile | None, Field(None, description=f"File for {files[f]}"))
                )
                for f in files
            }
            model = create_model(f"{op_id}_form", **file_fields, **{k: (f.annotation, f) for k, f in rest.items()})
            params.append(
                inspect.Parameter(
                    "inputs",
                    inspect.Parameter.KEYWORD_ONLY,
                    annotation=Annotated[model, Form(media_type="multipart/form-data")],
                )
            )
        elif rest:
            model = _model(f"{op_id}_{'query' if method == 'GET' else 'body'}", rest)
            marker = Query() if method == "GET" else Body()
            params.append(
                inspect.Parameter("inputs", inspect.Parameter.KEYWORD_ONLY, annotation=Annotated[model, marker])
            )

        async def endpoint(**kw):
            request: Request = kw.pop("request")
            inputs = kw.pop("inputs", None)
            ups = {f: getattr(inputs, f, None) for f in files}
            args = inputs.model_dump(exclude_unset=True, exclude=set(files)) if inputs is not None else {}
            saved: list[FilePath] = []
            try:
                for f, target in files.items():
                    up = ups[f]
                    if up is not None:
                        path = await uploads.save(up, target)
                        saved.append(path)
                        args[target] = str(path)
            except Exception as e:  # noqa: BLE001
                for p in saved:
                    p.unlink(missing_ok=True)
                return problem(e, path=request.url.path, request_id=rid_of(request))
            for n in in_path:  # path values; list inputs take a comma-separated value
                v = kw[n]
                args[n] = [x for x in v.split(",") if x] if n in fields and _is_list(fields[n].annotation) else v
            return await run(request, tool_name, args, saved)

        endpoint.__signature__ = inspect.Signature(params)
        endpoint.__name__ = op_id
        app.add_api_route(
            route_path,
            endpoint,
            methods=[method],
            summary=summary,
            tags=[tag],
            description=tool.description,
            operation_id=op_id,
            response_model=response_model,
            dependencies=[Depends(require_token)],
            responses={
                "default": {
                    "description": "Error (RFC 9457 problem details)",
                    "content": {"application/problem+json": {}},
                }
            },
        )

    for r in ROUTES:
        if r.tool in loaded:
            suffix = "_file" if r.files else ""
            add(
                r.path,
                r.method,
                r.tool,
                summary=r.summary,
                tag=r.tag,
                files=r.files,
                required_files=r.required_files,
                op_id=f"{r.tool}_{r.method.lower()}{suffix}",
            )

    for name in runner.names():
        add(f"/api/tools/{name}", "POST", name, summary=runner.get(name).title or name, tag="tools", op_id=name)

    @app.get("/api/tools", tags=["tools"], dependencies=[Depends(require_token)], summary="List the loaded tools")
    async def tool_list(request: Request) -> dict:
        data = [
            {
                "name": n,
                "title": runner.get(n).title,
                "description": runner.get(n).description,
                "endpoint": f"/api/tools/{n}",
            }
            for n in runner.names()
        ]
        return {"data": data, "meta": Meta(tool="", request_id=rid_of(request), duration_ms=0).model_dump()}

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def unknown(rest: str) -> None:
        raise ApiError("not_found", f"No endpoint /api/{rest} for this method.", "See /docs for the endpoints.")

    return app
