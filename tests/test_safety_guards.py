import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORBIDDEN_CALLS = {"order_send", "order_check"}


class SafetyGuardTests(unittest.TestCase):
    def test_source_never_calls_order_apis(self):
        offenders: list[str] = []
        for path in (ROOT / "src").rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func = node.func
                    name = None
                    if isinstance(func, ast.Attribute):
                        name = func.attr
                    elif isinstance(func, ast.Name):
                        name = func.id
                    if name in FORBIDDEN_CALLS:
                        offenders.append(f"{path.name}:{node.lineno}:{name}")
        self.assertEqual(offenders, [])

    def test_config_is_signal_only(self):
        import json

        config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertTrue(config["signal_only"])
        self.assertFalse(config["allow_orders"])
        self.assertEqual(config["mode"], "BRAIN_CONTROLLED")
        self.assertEqual(config["instrument"], "BTCUSD")

    def test_brain_controlled_mode_keeps_webhook_non_executing(self):
        from src.bridge import assert_safe_config

        safe = {"mode": "BRAIN_CONTROLLED", "signal_only": True, "allow_orders": False}
        assert_safe_config(safe)

        unsafe_configs = [
            {"mode": "BRAIN_CONTROLLED", "signal_only": True, "allow_orders": True},
            {"mode": "BRAIN_CONTROLLED", "signal_only": False, "allow_orders": False},
            {"mode": "READ_ONLY", "signal_only": True, "allow_orders": False},
        ]
        for unsafe in unsafe_configs:
            with self.subTest(config=unsafe):
                with self.assertRaises(SystemExit):
                    assert_safe_config(unsafe)


if __name__ == "__main__":
    unittest.main()
