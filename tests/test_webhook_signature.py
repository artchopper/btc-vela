import hashlib
import hmac
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.webhook_server import verify_signature


class WebhookSignatureTests(unittest.TestCase):
    def test_accept_when_secret_not_configured(self):
        ok, reason = verify_signature(b"{}", {}, None)
        self.assertTrue(ok)
        self.assertEqual(reason, "signature_not_configured")

    def test_accept_valid_hmac(self):
        secret = b"unit-test-secret"
        body = b'{"event_id":"1"}'
        digest = hmac.new(secret, body, hashlib.sha256).hexdigest()
        headers = {
            "X-Vela-Signature": "sha256=" + digest,
            "X-Vela-Timestamp": str(time.time()),
        }
        ok, reason = verify_signature(body, headers, secret)
        self.assertTrue(ok)
        self.assertEqual(reason, "signature_ok")

    def test_reject_bad_hmac(self):
        ok, reason = verify_signature(b"{}", {"X-Vela-Signature": "sha256=deadbeef"}, b"secret")
        self.assertFalse(ok)
        self.assertEqual(reason, "bad_signature")

    def test_reject_skewed_timestamp(self):
        secret = b"unit-test-secret"
        body = b"{}"
        digest = hmac.new(secret, body, hashlib.sha256).hexdigest()
        headers = {
            "X-Vela-Signature": "sha256=" + digest,
            "X-Vela-Timestamp": str(time.time() - 3600),
        }
        ok, reason = verify_signature(body, headers, secret)
        self.assertFalse(ok)
        self.assertEqual(reason, "timestamp_skew")


if __name__ == "__main__":
    unittest.main()
