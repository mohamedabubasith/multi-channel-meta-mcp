"""Account registry (alias -> Facebook Page + its linked Instagram account) and token storage.

- ``accounts.json`` in the config dir holds only non-secret data: alias, Page id/name, Instagram id/username, scopes.
- The Page access token goes to the OS keychain (macOS Keychain, Windows Credential Locker, Secret Service on Linux)
  through ``keyring``. Where no keychain exists (CI, headless Linux, Docker), set ``MCMETA_TOKEN_STORE=file`` and
  tokens are written to ``<config dir>/tokens/<alias>.json`` with 0600 permissions.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import keyring

from ..config import APP, config_dir
from ..errors import AccountError

ALIAS_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


@dataclass
class Account:
    alias: str
    page_id: str = ""  # empty for accounts added with Instagram login
    page_name: str = ""
    ig_user_id: str = ""  # empty when the Page has no linked Instagram professional account
    ig_username: str = ""
    scopes: list[str] = field(default_factory=list)
    added_at: str = ""
    login: str = "facebook"  # facebook | instagram: which login (and Graph host) this account uses


def _registry_path() -> Path:
    return config_dir() / "accounts.json"


def load_accounts() -> dict[str, Account]:
    p = _registry_path()
    if not p.exists():
        return {}
    raw = json.loads(p.read_text())
    return {a: Account(**v) for a, v in raw.get("accounts", {}).items()}


def _save_accounts(accounts: dict[str, Account]) -> None:
    p = _registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"accounts": {a: asdict(v) for a, v in sorted(accounts.items())}}, indent=2))
    tmp.replace(p)


def validate_alias(alias: str) -> str:
    alias = alias.strip().lower()
    if not ALIAS_RE.match(alias):
        raise AccountError(
            "Alias must be 1-32 characters: lowercase letters, digits, '-' or '_' (e.g. 'main', 'news')."
        )
    return alias


def resolve(account: str) -> Account:
    """Find an account by alias, Page id, Instagram id or @username. Never guesses."""
    accounts = load_accounts()
    if not accounts:
        raise AccountError("No accounts added yet. Run `mcmeta auth add <alias>` in a terminal to sign in a Page.")
    key = account.strip()
    if key.lower() in accounts:
        return accounts[key.lower()]
    for acc in accounts.values():
        if key in (acc.page_id, acc.ig_user_id) or (
            acc.ig_username and key.lstrip("@").lower() == acc.ig_username.lower()
        ):
            return acc
    raise AccountError(f"Unknown account '{account}'. Known aliases: {', '.join(sorted(accounts))}.")


def need_page(acc: Account) -> str:
    if not acc.page_id:
        raise AccountError(
            f"'{acc.alias}' is an Instagram-only account (Instagram login), so it has no Facebook Page. Facebook tools "
            "need an account added with MCMETA_LOGIN=facebook."
        )
    return acc.page_id


def need_instagram(acc: Account) -> str:
    if not acc.ig_user_id:
        raise AccountError(
            f"The Page '{acc.page_name or acc.alias}' has no linked Instagram professional account. Link one in the "
            "Instagram app (Settings > Account type and tools > Connect a Facebook Page), then run "
            f"`mcmeta auth add {acc.alias}` again."
        )
    return acc.ig_user_id


def add_account(acc: Account, token_json: str) -> None:
    accounts = load_accounts()
    key = acc.page_id or acc.ig_user_id
    for other in accounts.values():
        if key and key in (other.page_id, other.ig_user_id) and other.alias != acc.alias:
            raise AccountError(f"This account ({key}) is already added as '{other.alias}'.")
    acc.added_at = acc.added_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    save_token(acc.alias, token_json)
    accounts[acc.alias] = acc
    _save_accounts(accounts)


def remove_account(alias: str) -> bool:
    accounts = load_accounts()
    if alias not in accounts:
        return False
    del accounts[alias]
    _save_accounts(accounts)
    delete_token(alias)
    return True


# --- tokens -----------------------------------------------------------------------------------------------------


def _file_mode() -> bool:
    return os.environ.get("MCMETA_TOKEN_STORE", "").lower() == "file"


def _token_file(alias: str) -> Path:
    return config_dir() / "tokens" / f"{alias}.json"


def save_token(alias: str, token_json: str) -> None:
    if _file_mode():
        f = _token_file(alias)
        f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(token_json)
        return
    keyring.set_password(APP, alias, token_json)


def load_token(alias: str) -> str | None:
    if _file_mode():
        f = _token_file(alias)
        return f.read_text() if f.exists() else None
    return keyring.get_password(APP, alias)


def delete_token(alias: str) -> None:
    if _file_mode():
        _token_file(alias).unlink(missing_ok=True)
        return
    try:
        keyring.delete_password(APP, alias)
    except keyring.errors.PasswordDeleteError:
        pass


# --- moving logins to a server -----------------------------------------------------------------------------------


def export_bundle() -> str:
    """Text holding the Meta app and every account's login, to paste into `mcmeta auth import` on a server.
    It is a secret: whoever has it can post as your Pages and Instagram accounts."""
    import base64

    from ..config import app_path

    accounts = load_accounts()
    if not accounts:
        raise AccountError("No accounts to export. Run `mcmeta auth add <alias>` first.")
    tokens = {a: load_token(a) for a in accounts}
    missing = [a for a, t in tokens.items() if not t]
    if missing:
        raise AccountError(f"No saved login for: {', '.join(missing)}. Run `mcmeta auth add` for them first.")
    app = app_path()
    body = {
        "v": 1,
        "app": app.read_text() if app.exists() else "",
        "accounts": [asdict(a) for a in accounts.values()],
        "tokens": tokens,
    }
    import textwrap
    import zlib

    data = "mcmeta1:" + base64.b64encode(zlib.compress(json.dumps(body).encode(), 9)).decode()
    return "\n".join(textwrap.wrap(data, 76))  # short lines: terminals cut single lines at 4096 characters


def import_bundle(line: str) -> list[str]:
    """Save the logins from an export (line breaks and spaces in the pasted text are ignored)."""
    import base64
    import zlib

    from ..config import app_path

    line = "".join(line.split())  # pasted text may carry line breaks and spaces
    if not line.startswith("mcmeta1:"):
        raise AccountError("That is not an export from `mcmeta auth export` (it should start with 'mcmeta1:').")
    body = json.loads(zlib.decompress(base64.b64decode(line[8:])))
    if body.get("app"):
        app = app_path()
        app.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(app, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(body["app"])
    accounts = load_accounts()
    for raw in body["accounts"]:
        acc = Account(**raw)
        save_token(acc.alias, body["tokens"][acc.alias])
        accounts[acc.alias] = acc
    _save_accounts(accounts)
    return sorted(a["alias"] for a in body["accounts"])
