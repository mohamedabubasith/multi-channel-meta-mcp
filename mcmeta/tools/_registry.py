"""Tool registry: every tool declares its toolset and whether it writes, so the server can load only what is asked.

Schema rules (checked by tests/contract): names ``<ig|fb|meta>_<area>[_<verb>]``, at most 40 characters, flat input objects,
no optional-None parameters (they become ``anyOf`` which some clients reject); use defaults instead.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import Field

from ..config import Settings


@dataclass(frozen=True)
class Spec:
    fn: Callable[..., Any]
    name: str
    title: str
    toolset: str
    write: bool
    destructive: bool
    idempotent: bool
    open_world: bool


SPECS: list[Spec] = []


class Runtime:
    """Settings the running server was started with (tools read limits from here)."""

    settings: Settings = Settings()


def tool(
    *,
    title: str,
    toolset: str = "core",
    write: bool = False,
    destructive: bool = False,
    idempotent: bool = True,
    open_world: bool = True,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
        SPECS.append(Spec(fn, fn.__name__, title, toolset, write, destructive, idempotent, open_world))
        return fn

    return deco


# Shared parameter types -----------------------------------------------------------------------------------------

Account = Annotated[
    str,
    Field(
        description="Which account: its alias from meta_accounts_list (e.g. 'main'), Page id, Instagram id or @username."
    ),
]
Detail = Annotated[
    Literal["brief", "full"],
    Field(description="'brief' returns the fields most tasks need; 'full' adds everything Meta returns."),
]
PageToken = Annotated[str, Field(description="Leave empty for the first page; pass next_page_token to continue.")]
