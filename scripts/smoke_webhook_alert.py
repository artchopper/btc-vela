"""POST a signed/unsigned test alert to the local webhook and print the response."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request


def main() -> int:
    url = os.environ.get("VELA_WEBHOOK_URL", "http://127.0.0.1:8787/alert")
    secret = os.environ.get("VELA_WEBHOOK_SECRET", "").encode("utf-8")
    now = time.time()
    payload = {
        "event_id": f"smoke-{int(now)}",
        "source": "test",
        "symbol": "BTCUSD",
        "side": "BUY",
        "event_time": now,
        "price": float(os.environ.get("SMOKE_PRICE", "0") or "0"),
    }
    # If price not provided, try /quote first.
    if payload["price"] <= 0:
        try:
            with urllib.request.urlopen(url.replace("/alert", "/quote"), timeout=5) as resp:
                quote = json.loads(resp.read().decode("utf-8"))
                payload["price"] = float(quote["quote"]["bid"])
        except Exception as exc:
            print(f"Could not fetch /quote for smoke price: {exc}")
            payload["price"] = 1.0
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "X-Vela-Timestamp": str(now)}
    if secret:
        digest = hmac.new(secret, body, hashlib.sha256).hexdigest()
        headers["X-Vela-Signature"] = "sha256=" + digest
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(resp.status, resp.read().decode("utf-8"))
            return 0
    except urllib.error.HTTPError as exc:
        print(exc.code, exc.read().decode("utf-8"))
        return 1
    except Exception as exc:
        print(f"request_failed: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
