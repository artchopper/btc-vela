from __future__ import annotations

import json
from pathlib import Path


def test_config_uses_fixed_entry_lot_and_has_no_martingale():
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    brain = config["brain_controller"]
    assert brain["entry_lot"] == 0.03
    assert "martingale" not in brain
    assert "max_open_positions" not in brain


def test_controller_has_no_martingale_execution_path():
    root = Path(__file__).resolve().parents[1]
    source = (root / "src" / "brain" / "controller.py").read_text(encoding="utf-8").lower()
    assert "martingale" not in source
    assert "max_open_positions" not in source
