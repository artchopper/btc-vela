from pathlib import Path
from unittest.mock import patch

import pytest

from src.gateway_auth import load_gateway_token


def test_loads_token_from_local_file(tmp_path: Path):
    token_file = tmp_path / ".gateway_token"
    token_file.write_text("a" * 64, encoding="utf-8")
    assert load_gateway_token(token_file=token_file) == "a" * 64


def test_environment_token_takes_precedence(tmp_path: Path):
    token_file = tmp_path / ".gateway_token"
    token_file.write_text("b" * 64, encoding="utf-8")
    with patch.dict("os.environ", {"VELA_EXECUTION_GATEWAY_TOKEN": "c" * 64}):
        assert load_gateway_token(token_file=token_file) == "c" * 64


def test_missing_token_can_be_optional(tmp_path: Path):
    assert load_gateway_token(required=False, token_file=tmp_path / "missing") == ""


def test_missing_required_token_fails_closed(tmp_path: Path):
    with pytest.raises(RuntimeError, match="credential missing"):
        load_gateway_token(required=True, token_file=tmp_path / "missing")


def test_short_token_is_rejected(tmp_path: Path):
    token_file = tmp_path / ".gateway_token"
    token_file.write_text("short", encoding="utf-8")
    with pytest.raises(RuntimeError, match="too short"):
        load_gateway_token(token_file=token_file)


def test_gateway_authorization_fails_closed_when_token_not_loaded(monkeypatch):
    from src import execution_gateway

    class Headers:
        def get(self, name, default=""):
            return default

    class Handler:
        headers = Headers()

    monkeypatch.setattr(execution_gateway, "TOKEN", "")
    assert execution_gateway.authorized(Handler()) is False
    monkeypatch.setattr(execution_gateway, "TOKEN", "d" * 64)
    assert execution_gateway.authorized(Handler()) is False

