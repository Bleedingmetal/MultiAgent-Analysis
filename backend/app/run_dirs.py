"""Where runs live, and who made them.

Every person's runs are saved in the repository, under shared-runs/<name>/:

    shared-runs/<name>/batches/<id>.json, <id>.runs.jsonl   end-to-end runs
    shared-runs/<name>/history.jsonl                        single runs

<name> is RUN_OWNER from backend/.env (start.py asks for it once). The app writes only
to its own person's folder and reads every folder, so sharing runs is ordinary git:
commit and push to share yours, pull to get everyone else's. No two people write the
same file, so pulls never conflict. The folder a run sits in says who ran it.

Runs made before this existed (backend/data/batches, backend/data/runs/history.jsonl)
are copied into this person's folder the first time the app starts.
"""

from __future__ import annotations

import getpass
import os
import re
import shutil
import socket
import threading
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SHARED_DIR = (
    Path(os.environ["SHARED_RUNS_DIR"]).expanduser()
    if os.environ.get("SHARED_RUNS_DIR")
    else BACKEND.parent / "shared-runs"
)
LEGACY_BATCHES = BACKEND / "data" / "batches"
LEGACY_HISTORY = BACKEND / "data" / "runs" / "history.jsonl"
MIGRATED_MARK = BACKEND / "data" / ".moved-to-shared-runs"

_migrate_lock = threading.Lock()


def folder_name(name: str) -> str:
    """A person's name as a folder name: drops characters no OS allows in a path."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip().strip(".")
    return cleaned or "unknown"


def owner() -> str:
    """Who runs made on this laptop belong to: RUN_OWNER, else the computer's user name."""
    from app.config import settings

    return (settings().get("run_owner") or "").strip() or getpass.getuser() or "unknown"


def machine() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return ""


def own_dir() -> Path:
    return SHARED_DIR / folder_name(owner())


def own_batches_dir() -> Path:
    return own_dir() / "batches"


def own_history_file() -> Path:
    return own_dir() / "history.jsonl"


def person_dirs() -> list[Path]:
    """Every person's folder, this person's first."""
    mine = own_dir()
    others = sorted((p for p in SHARED_DIR.glob("*") if p.is_dir() and p != mine), key=lambda p: p.name.lower())
    return [mine, *others]


def owner_of(path: Path) -> str:
    """The person a run file belongs to, from its folder under shared-runs."""
    try:
        return path.resolve().relative_to(SHARED_DIR.resolve()).parts[0]
    except (ValueError, IndexError):
        return ""


def migrate_legacy() -> None:
    """Copy runs saved before shared-runs existed into this person's folder, once.
    Copies (the old files stay as they were) and skips anything already there."""
    with _migrate_lock:
        if MIGRATED_MARK.exists():
            return
        moved = 0
        if LEGACY_BATCHES.exists():
            dest = own_batches_dir()
            dest.mkdir(parents=True, exist_ok=True)
            for src in LEGACY_BATCHES.glob("E2E-*"):
                if src.suffix in {".json", ".jsonl"} and not (dest / src.name).exists():
                    shutil.copy2(src, dest / src.name)
                    moved += 1
        if LEGACY_HISTORY.exists():
            dest = own_history_file()
            dest.parent.mkdir(parents=True, exist_ok=True)
            seen = set()
            if dest.exists():
                seen = {_run_id(line) for line in dest.read_text(encoding="utf-8").splitlines()}
            new = [line for line in LEGACY_HISTORY.read_text(encoding="utf-8").splitlines()
                   if line.strip() and _run_id(line) not in seen]
            if new:
                with dest.open("a", encoding="utf-8") as f:
                    f.write("".join(line + "\n" for line in new))
                moved += len(new)
        MIGRATED_MARK.parent.mkdir(parents=True, exist_ok=True)
        MIGRATED_MARK.write_text(f"Runs copied to {own_dir()} ({moved} files or lines).\n", encoding="utf-8")


def _run_id(line: str) -> str:
    m = re.search(r'"id":"([^"]+)"', line)
    return m.group(1) if m else line
