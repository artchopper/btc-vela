"""Load the local execution-gateway credential without embedding it in source."""
from __future__ import annotations

import os
from pathlib import Path

TOKEN_FILE = Path(__file__).resolve().parents[1] / ".gateway_token"
MIN_TOKEN_LENGTH = 48


def load_gateway_token(*, required: bool = True, token_file: Path | None = None) -> str:
    token = os.environ.get("VELA_EXECUTION_GATEWAY_TOKEN", "").strip()
    if not token:
        path = token_file or TOKEN_FILE
        try:
            token = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            token = ""
    if token and len(token) < MIN_TOKEN_LENGTH:
        raise RuntimeError("Execution gateway credential is too short; use a newly generated token.")
    if required and not token:
        raise RuntimeError(
            "Execution gateway credential missing. Create the local .gateway_token file "
            "or set VELA_EXECUTION_GATEWAY_TOKEN."
        )
    return token
