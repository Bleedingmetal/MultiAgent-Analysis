"""Saved configurations, shared through git like runs.

Each person's configurations are saved next to their runs:

    shared-runs/<name>/configurations/<id>.json

<name> is the same RUN_OWNER the runs use (app.run_dirs). The app writes only to this
person's folder and reads every folder, so sharing configurations is ordinary git: commit
and push yours, pull to get everyone else's. The folder a configuration sits in says who
made it, and no two people write the same file, so pulls never conflict.

A configuration can be changed or deleted only by the person who made it; anyone can open
and run anyone's. Runs keep their own snapshot of the configuration they ran, so deleting
one never changes a result.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import run_dirs

FOLDER = "configurations"
_lock = threading.Lock()
# Configuration ids are browser-made UUIDs; anything else must not become a file path
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class ConfigError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _own_folder() -> Path:
    return run_dirs.own_dir() / FOLDER


def _check_id(config_id: str) -> str:
    if not _ID.match(config_id or ""):
        raise ConfigError("Not a valid configuration id.")
    return config_id


def _read(path: Path) -> dict[str, Any] | None:
    try:
        # utf-8-sig: a file saved by hand in some Windows editors starts with a BOM
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("id") else None


def _with_owner(data: dict[str, Any], path: Path) -> dict[str, Any]:
    by = run_dirs.owner_of(path)
    return {**data, "createdBy": by, "mine": by == run_dirs.folder_name(run_dirs.owner())}


def _find(config_id: str) -> Path | None:
    """The file holding this id: this person's first, then everyone else's."""
    for person in run_dirs.person_dirs():
        path = person / FOLDER / f"{config_id}.json"
        if path.exists():
            return path
    return None


def list_all() -> list[dict[str, Any]]:
    """Everyone's configurations, newest change first, each with who made it."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for person in run_dirs.person_dirs():
        for path in sorted((person / FOLDER).glob("*.json")):
            data = _read(path)
            if data and data["id"] not in seen:  # own copy wins if an id repeats
                seen.add(data["id"])
                out.append(_with_owner(data, path))
    return sorted(out, key=lambda c: str(c.get("updatedAt") or ""), reverse=True)


def get(config_id: str) -> dict[str, Any] | None:
    path = _find(_check_id(config_id))
    data = _read(path) if path else None
    return _with_owner(data, path) if data and path else None


def save(config_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """Create or update one of this person's configurations."""
    _check_id(config_id)
    if config.get("id") != config_id:
        raise ConfigError("The configuration's id does not match the address.")
    if not isinstance(config.get("nodes"), list) or not str(config.get("name") or "").strip():
        raise ConfigError("A configuration needs a name and a list of nodes.")
    with _lock:
        existing = _find(config_id)
        mine = _own_folder() / f"{config_id}.json"
        if existing and existing != mine:
            raise ConfigError(
                f"This configuration belongs to {run_dirs.owner_of(existing)}. Save a copy to change it.", 403
            )
        now = datetime.now(timezone.utc).isoformat()
        data = {k: v for k, v in config.items() if k not in {"createdBy", "mine"}}
        data["updatedAt"] = now
        # An update keeps the date the configuration was first made
        data["createdAt"] = ((_read(mine) or {}).get("createdAt") if existing else None) \
            or data.get("createdAt") or now
        mine.parent.mkdir(parents=True, exist_ok=True)
        tmp = mine.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(mine)
    return _with_owner(data, mine)


def delete(config_id: str) -> None:
    """Delete one of this person's configurations (runs keep their own snapshots)."""
    path = _find(_check_id(config_id))
    if not path:
        raise ConfigError("No configuration with that id.", 404)
    if path.parent != _own_folder():
        raise ConfigError(f"Only {run_dirs.owner_of(path)} can delete this configuration.", 403)
    with _lock:
        path.unlink(missing_ok=True)
