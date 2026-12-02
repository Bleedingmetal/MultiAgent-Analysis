from __future__ import annotations

import os
import threading
from pathlib import Path

from app import run_dirs, trash
from app.schemas import RunResult

# Per-laptop files that are not runs (spend.json). RUNS_DIR lets tests and throwaway
# servers keep their runs out of real history: then single runs live there too.
DATA_DIR = (
    Path(os.environ["RUNS_DIR"]).expanduser()
    if os.environ.get("RUNS_DIR")
    else Path(__file__).resolve().parents[1] / "data" / "runs"
)
# Where this laptop's single runs are saved: its person's shared-runs folder
RUNS_FILE = DATA_DIR / "history.jsonl" if os.environ.get("RUNS_DIR") else run_dirs.own_history_file()

_lock = threading.Lock()
_runs: list[RunResult] = []
_loaded = False


def history_files() -> list[Path]:
    """Every person's single-run history (only RUNS_FILE when RUNS_DIR is set)."""
    if os.environ.get("RUNS_DIR"):
        return [RUNS_FILE]
    return [d / "history.jsonl" for d in run_dirs.person_dirs()]


def read_history(path: Path) -> list[RunResult]:
    runs: list[RunResult] = []
    if not path.exists():
        return runs
    who = run_dirs.owner_of(path)
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                run = RunResult.model_validate_json(line)
            except Exception:
                continue
            if not run.ran_by and who:
                run.ran_by = who
            runs.append(run)
    return runs


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    with _lock:
        if _loaded:
            return
        if not os.environ.get("RUNS_DIR"):
            run_dirs.migrate_legacy()
        seen: set[str] = set()
        loaded: list[RunResult] = []
        for path in history_files():
            for run in read_history(path):
                if run.id not in seen:
                    seen.add(run.id)
                    loaded.append(run)
        # newest first, across everyone's files
        loaded.sort(key=lambda r: r.created_at or "", reverse=True)
        _runs.extend(loaded)
        _loaded = True


def add_run(run: RunResult) -> RunResult:
    _ensure_loaded()
    run.ran_by = run.ran_by or run_dirs.owner()
    run.machine = run.machine or run_dirs.machine()
    with _lock:
        _runs.insert(0, run)
        RUNS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with RUNS_FILE.open("a", encoding="utf-8") as f:
            f.write(run.model_dump_json() + "\n")
    return run


def list_runs(limit: int = 50, *, deleted: bool = False) -> list[RunResult]:
    """Newest first. Soft-deleted runs are left out, or with deleted=True are the only ones."""
    _ensure_loaded()
    gone = trash.deleted()
    rows = [r for r in _runs if (r.id in gone) == deleted][:limit]
    if deleted:
        rows = [r.model_copy(update={"deleted_at": (gone.get(r.id) or {}).get("deleted_at")}) for r in rows]
    return rows


def get_run(run_id: str) -> RunResult | None:
    _ensure_loaded()
    for run in _runs:
        if run.id == run_id:
            return run.model_copy(update={"deleted_at": trash.deleted_at(run_id)})
    return None
