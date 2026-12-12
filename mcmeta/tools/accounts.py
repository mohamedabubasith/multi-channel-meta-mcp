"""Which Pages and Instagram accounts this server can act as."""

from __future__ import annotations

from ..auth.store import load_accounts, load_token
from ..models.accounts import AccountInfo, AccountsList
from ._registry import tool


@tool(title="List accounts", open_world=False)
async def meta_accounts_list() -> AccountsList:
    """List the Facebook Pages (and their linked Instagram accounts) added to this server. Every other tool takes
    `account`: the alias shown here. To add one, the person runs `mcmeta auth add <alias>` in a terminal."""
    return AccountsList(
        accounts=[
            AccountInfo(
                alias=a.alias,
                page_id=a.page_id,
                page_name=a.page_name,
                instagram_id=a.ig_user_id,
                instagram_username=a.ig_username,
                login_saved=bool(load_token(a.alias)),
            )
            for a in load_accounts().values()
        ]
    )
