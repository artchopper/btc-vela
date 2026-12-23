"""Fail if any project Python file calls order_send / order_check."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {"order_send", "order_check"}


def main() -> int:
    bad: list[str] = []
    for path in ROOT.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
                if name in FORBIDDEN:
                    bad.append(f"{path}:{node.lineno}:{name}")
    if bad:
        print("FORBIDDEN CALLS FOUND:")
        print("\n".join(bad))
        return 1
    print("OK: no order_send/order_check calls in project Python sources")
    return 0


if __name__ == "__main__":
    sys.exit(main())
