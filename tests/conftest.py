"""Ensure canonical tests import the live project source, never backup copies."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
root_str = str(ROOT)
if root_str not in sys.path:
    sys.path.insert(0, root_str)

# Backup trees must never become import roots during test collection.
sys.path[:] = [p for p in sys.path if "backups" not in Path(p).parts]
