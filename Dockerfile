# Runs the server over Streamable HTTP. Logins are stored as 0600 files in the mounted config volume
# (containers have no OS keychain): docker run -v ~/.config/multi-channel-meta-mcp:/config ...
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_INSTALL_DIR=/python
COPY uv.lock pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-install-project --no-dev --no-editable
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends tini ffmpeg curl && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home app && mkdir -p /config /data && chown app:app /config /data
COPY --from=build --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" MCMETA_TOKEN_STORE=file MCMETA_CONFIG_DIR=/config MCMETA_DATA_DIR=/data
USER app
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s CMD curl -sf http://127.0.0.1:8765/healthz || exit 1
ENTRYPOINT ["tini", "--", "multi-channel-meta-mcp", "--transport", "http", "--host", "0.0.0.0"]
