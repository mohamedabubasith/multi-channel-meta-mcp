import json

import pytest

from mcmeta.auth.store import Account, add_account, export_bundle, import_bundle, resolve
from mcmeta.errors import AccountError, RateLimitError, from_graph_error


def test_resolve_by_alias_page_ig_and_username(account):
    for key in ("main", "MAIN", "1001", "17841400000000001", "@testig", "TestIG"):
        assert resolve(key).alias == "main"
    with pytest.raises(AccountError, match="Unknown account"):
        resolve("nope")


def test_same_page_twice_is_refused(account):
    with pytest.raises(AccountError, match="already added"):
        add_account(Account(alias="other", page_id="1001"), json.dumps({"page_token": "y"}))


def test_error_mapping():
    assert isinstance(from_graph_error({"error": {"code": 4, "message": "limit"}}, 400), RateLimitError)
    e = from_graph_error({"error": {"code": 190, "message": "expired"}}, 400, "main")
    assert isinstance(e, AccountError) and "mcmeta auth add main" in str(e)


def test_export_import_round_trip(account, tmp_path, monkeypatch):
    line = export_bundle()
    assert line.startswith("mcmeta1:")
    monkeypatch.setenv("MCMETA_CONFIG_DIR", str(tmp_path / "other"))
    assert import_bundle(line) == ["main"]
    assert resolve("main").page_id == "1001"
