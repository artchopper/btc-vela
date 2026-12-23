"""Startup identity and runtime/disk parity. Does not reload modules or bind ports."""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ENGINE_PATH = ROOT / "src" / "brain" / "engine.py"
APPLICATION_VERSION = "btc-vela-bridge-repair-20261218"
PROCESS_START_UNIX = time.time()
PROCESS_PID = os.getpid()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


LOADED_ENGINE_SHA256 = file_sha256(ENGINE_PATH) if ENGINE_PATH.exists() else ""


def disk_engine_sha256() -> str:
    if not ENGINE_PATH.exists():
        return ""
    return file_sha256(ENGINE_PATH)


def parity_report(running_hash: str, disk_hash: str) -> dict[str, Any]:
    running = str(running_hash or "")
    disk = str(disk_hash or "")
    match = bool(running) and bool(disk) and running == disk
    return {
        "running_engine_sha256": running,
        "disk_engine_sha256": disk,
        "runtime_matches_disk": match,
        "latest_version_active": match,
        "mismatch_reason": None if match else "running_engine_hash_differs_from_disk",
    }


def duplicate_listeners(port_owners: dict[int, list[int]]) -> dict[str, Any]:
    owners = {
        int(port): sorted({int(pid) for pid in pids})
        for port, pids in (port_owners or {}).items()
    }
    duplicates = {str(port): pids for port, pids in owners.items() if len(pids) > 1}
    return {
        "port_owners": {str(port): pids for port, pids in owners.items()},
        "duplicate_listeners": duplicates,
        "single_listener_per_port": not duplicates,
    }


def parse_netstat_owners(text: str, ports: tuple[int, ...] = (8787, 8788, 8789)) -> dict[int, list[int]]:
    """Parse Windows netstat -ano output. Read-only; does not touch processes."""
    wanted = {int(port) for port in ports}
    owners: dict[int, list[int]] = {port: [] for port in wanted}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if "LISTENING" not in line.upper() and "LISTEN" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        local = parts[1] if parts[0].upper().startswith("TCP") else parts[0]
        pid_text = parts[-1]
        try:
            pid = int(pid_text)
        except ValueError:
            continue
        if ":" not in local:
            continue
        port_text = local.rsplit(":", 1)[-1]
        try:
            port = int(port_text)
        except ValueError:
            continue
        if port in wanted and pid not in owners[port]:
            owners[port].append(pid)
    return owners


def snapshot(*, listener_owners: dict[int, list[int]] | None = None) -> dict[str, Any]:
    disk = disk_engine_sha256()
    parity = parity_report(LOADED_ENGINE_SHA256, disk)
    report = {
        "pid": PROCESS_PID,
        "process_start_unix": PROCESS_START_UNIX,
        "project_root": str(ROOT),
        "engine_path": str(ENGINE_PATH),
        "application_version": APPLICATION_VERSION,
        "loaded_engine_sha256": LOADED_ENGINE_SHA256,
        "disk_engine_sha256": disk,
        "runtime_matches_disk": parity["runtime_matches_disk"],
        "latest_version_active": parity["latest_version_active"],
        "mismatch_reason": parity["mismatch_reason"],
        "reload_used": False,
    }
    if listener_owners is not None:
        report["listeners"] = duplicate_listeners(listener_owners)
    return report
