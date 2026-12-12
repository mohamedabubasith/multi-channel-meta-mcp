"""Results of the account tools."""

from __future__ import annotations

from pydantic import BaseModel


class AccountInfo(BaseModel):
    alias: str
    page_id: str
    page_name: str
    instagram_id: str = ""
    instagram_username: str = ""
    login_saved: bool


class AccountsList(BaseModel):
    accounts: list[AccountInfo]
