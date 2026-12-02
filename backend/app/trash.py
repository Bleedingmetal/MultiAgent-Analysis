"""Soft delete for runs.

Deleting a run never touches its files. The deletion is recorded in the person's own
shared-runs/<name>/deleted.json ({run id: {"deleted_at", "deleted_by"}}), which syncs
through git like the runs themselves, so a run you delete disappears for the whole team
and can be restored any time. People can only delete their own runs, so each person
writes only their own deleted.json.

A deleted run is left out of every list and analysis (Runs, Overview, Lab, metrics) but
can still be opened by id, and the Runs page lists deleted runs so they can be restored.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import run_dirs

FILE_NAME = "deleted.json"
_lock = threading.Lock()
_cache: tuple[tuple, dict[str, dict[str, Any]]] | None = None


def _files() -> list[Path]:
    return [d / FILE_NAME for d in run_dirs.person_dirs()]


def _read(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def deleted() -> dict[str, dict[str, Any]]:
    """Every deleted run id across everyone's folders (re-read when a file changes,
    e.g. after a git pull)."""
    global _cache
    files = _files()
    stamp = tuple((str(p), p.stat().st_mtime_ns if p.exists() else 0) for p in files)
    with _lock:
        if _cache and _cache[0] == stamp:
            return _cache[1]
        merged: dict[str, dict[str, Any]] = {}
        for path in files:
            for run_id, info in _read(path).items():
                merged.setdefault(run_id, info if isinstance(info, dict) else {})
        _cache = (stamp, merged)
        return merged


def is_deleted(run_id: str | None) -> bool:
    return bool(run_id) and run_id in deleted()


def deleted_at(run_id: str) -> str | None:
    return (deleted().get(run_id) or {}).get("deleted_at")


def _own_file() -> Path:
    return run_dirs.own_dir() / FILE_NAME


def _write_own(data: dict[str, dict[str, Any]]) -> None:
    global _cache
    path = _own_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    _cache = None


def delete(run_id: str) -> str:
    """Mark one of this person's runs deleted. Returns the time it was deleted."""
    with _lock:
        data = _read(_own_file())
        when = (data.get(run_id) or {}).get("deleted_at") or datetime.now(timezone.utc).isoformat()
        data[run_id] = {"deleted_at": when, "deleted_by": run_dirs.owner()}
        _write_own(data)
    return when


def restore(run_id: str) -> None:
    with _lock:
        data = _read(_own_file())
        if data.pop(run_id, None) is not None:
            _write_own(data)
