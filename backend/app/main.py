from __future__ import annotations

import threading

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.config import settings
from app.datasets import registry
from app.llm import providers_status
from app.runners.dispatch import CONFIG_ERRORS, execute, preflight
from app.schemas import BatchRequest, BatchRun, RunRequest, RunResult
from app import batches, configs, lab, metrics, overview, run_dirs, spend_guard, store, trash

app = FastAPI(title="Agent Evaluation API", version="0.1.0")

# Benchmark data is not committed; a fresh clone fetches it on first start.
_datasets = {"downloading": False, "error": None, "checked": False}


def _bootstrap_datasets() -> None:
    _datasets["downloading"] = True
    try:
        from scripts.download_datasets import ensure_datasets

        for line in ensure_datasets():
            print(f"[datasets] {line}", flush=True)
        registry.reload()
    except Exception as exc:  # noqa: BLE001
        _datasets["error"] = f"{type(exc).__name__}: {exc}"
        print(f"[datasets] could not download: {exc}", flush=True)
    finally:
        _datasets["downloading"] = False
        _datasets["checked"] = True


@app.on_event("startup")
def _on_startup() -> None:
    threading.Thread(target=_bootstrap_datasets, name="datasets", daemon=True).start()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings()["cors_origins"],
    # The app on this machine, on any port: start.py moves the frontend to 3001, 3002...
    # when 3000 is taken, and an older backend/.env lists only 3000. Without this the
    # browser's preflight gets "400 Bad Request" and every API call fails.
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health_check():
    providers = providers_status()
    return {
        "status": "ok",
        "model": settings()["default_model"],
        "openai_configured": providers["openai"],
        "providers": providers,
        "spend": spend_guard.status(),
        "require_confirm": settings()["require_confirm"],
        # Whose runs this laptop saves (its folder under shared-runs/); only these can be deleted
        "run_owner": run_dirs.folder_name(run_dirs.owner()),
        "datasets": {
            **_datasets,
            "available": {b["id"]: b["available"] for b in registry.list_benchmarks(include_missing=True)},
        },
    }


@app.get("/api/datasets")
async def get_datasets():
    return {"benchmarks": registry.list_benchmarks()}


@app.get("/api/overview")
def get_overview():
    """Where each task stands, what changed, and what needs attention (see app.overview)."""
    counts = {b["id"]: b["task_count"] for b in registry.list_benchmarks(include_missing=True)}
    return overview.build(batches.all_batches(), counts)


class HideBody(BaseModel):
    configuration_id: str
    hidden: bool = True


@app.get("/api/overview/hidden")
def get_overview_hidden():
    return {"hidden_configuration_ids": sorted(overview.hidden())}


@app.post("/api/overview/hidden")
def set_overview_hidden(body: HideBody):
    """Keep a configuration (a test or scratch setup) off the Overview, or bring it back."""
    return {"hidden_configuration_ids": sorted(overview.set_hidden(body.configuration_id, body.hidden))}


class SettleBody(BaseModel):
    benchmark_id: str
    confirm: bool = False


@app.post("/api/overview/settle")
def settle_overview(body: SettleBody):
    """Settle a too-close single vs multi-agent comparison by running the missing questions.

    Without `confirm`: the plan (questions and estimated cost per side); nothing runs.
    With `confirm`: starts the top-up runs one after another and returns at once.
    """
    try:
        if not body.confirm:
            return overview.public_plan(overview.settle_plan(batches.all_batches(), body.benchmark_id))
        return overview.settle(batches.all_batches(), body.benchmark_id)
    except overview.SettleError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except CONFIG_ERRORS as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/lab/problems")
def get_lab_problems():
    """What's worth looking into: failures, flaky questions, too-close and unfinished runs."""
    return lab.problems(batches.all_batches())


@app.get("/api/lab/runs")
def get_lab_runs(benchmark: str):
    """Every finished, graded run on one task (top-ups excluded), newest first."""
    return lab.runs(batches.all_batches(), benchmark)


@app.get("/api/lab/diff")
def get_lab_diff(a: str, b: str):
    """Run `a` (before) vs run `b` (after) on the questions both graded."""
    before, after = batches.get(a), batches.get(b)
    for batch_id, batch in ((a, before), (b, after)):
        if batch is None:
            raise HTTPException(status_code=404, detail=f"No run with id {batch_id}.")
    try:
        return lab.diff(before, after)
    except lab.LabError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/api/lab/set")
def get_lab_set(runs: str):
    """Only these runs (comma-separated batch ids), scored on the questions all of them graded."""
    ids = [i.strip() for i in runs.split(",") if i.strip()]
    chosen = []
    for batch_id in ids:
        batch = batches.get(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail=f"No run with id {batch_id}.")
        if batch.deleted_at:
            raise HTTPException(status_code=404, detail=f"Run {batch_id} was deleted. Restore it under Runs to compare it.")
        chosen.append(batch)
    try:
        return lab.run_set(chosen)
    except lab.LabError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/api/lab/steadiness")
def get_lab_steadiness(batch: str):
    """How steady a run's setup is across all its runs (separate runs pool like passes)."""
    try:
        return lab.steadiness(batches.all_batches(), batch)
    except lab.LabError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/api/metrics/repeatability")
async def get_repeatability(benchmark: str | None = None, k: int = metrics.DEFAULT_K):
    """Reliability (pass^k) and consistency per configuration, over every stored execution."""
    if k < 1 or k > 20:
        raise HTTPException(status_code=400, detail="k must be between 1 and 20")
    runs = metrics.load_runs(batches.read_dirs(), store.history_files())
    return {"k": k, "groups": metrics.repeatability(runs, benchmark_id=benchmark, k=k)}


@app.get("/api/datasets/{benchmark_id}/tasks")
async def get_tasks(benchmark_id: str, limit: int = 20, q: str | None = None):
    try:
        # With q, search the whole benchmark; without it, the first `limit` tasks.
        tasks = (
            registry.search_tasks(benchmark_id, q, limit=limit)
            if q and q.strip()
            else registry.list_tasks(benchmark_id, limit=limit)
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "benchmark_id": benchmark_id,
        "tasks": [
            {
                "id": t.id,
                "question": t.question,
                "expected_answer": t.expected_answer,
                "expected_display": t.expected_display,
                "scored": benchmark_id in registry.SCORED_BENCHMARKS
                and (t.expected_answer is not None or benchmark_id != "finqa"),
                # Ground-truth programs/evidence are evaluation-only and must
                # not be exposed to the client before a run.
                "metadata": {
                    key: value
                    for key, value in t.metadata.items()
                    if key
                    not in {
                        "program",
                        "program_re",
                        "steps",
                        "expected_evidence",
                        "table",
                    }
                },
            }
            for t in tasks
        ],
    }


# Sync handler: FastAPI runs it in a worker thread, so multi-call runs
# don't block other requests (health, run history) while they execute.
@app.post("/api/runs", response_model=RunResult)
def create_run(body: RunRequest):
    if settings()["require_confirm"] and not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirm required. Re-click Run after the browser confirm dialog.",
        )

    try:
        task = registry.get_task(body.benchmark_id, body.task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    # Reject unrunnable chain / routing configs before they consume a run slot.
    try:
        preflight(body.configuration, body.mode, body.model_override)
    except CONFIG_ERRORS as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        spend_guard.begin_run()
    except RuntimeError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    ok = False
    meter = spend_guard.RunMeter()
    try:
        result = execute(
            body.configuration,
            task,
            mode=body.mode,
            meter=meter,
            model_override=body.model_override,
            parent_run_id=body.parent_run_id,
        )
        # A chain that fails midway is still a run that spent money on earlier steps.
        ok = result.status == "completed" or result.cost_usd > 0
        return store.add_run(result)
    except (RuntimeError, *CONFIG_ERRORS) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"LLM provider error: {exc}") from exc
    finally:
        spend_guard.end_run(cost_usd=meter.cost_usd, ok=ok)


@app.get("/api/runs")
async def get_runs(limit: int = 50, deleted: bool = False):
    return {"runs": store.list_runs(limit=limit, deleted=deleted)}


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str):
    # Questions from end-to-end runs live with their batch, not in run history.
    run = store.get_run(run_id) or batches.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@app.post("/api/batches", response_model=BatchRun)
def create_batch(body: BatchRequest):
    if settings()["require_confirm"] and not body.confirm:
        raise HTTPException(status_code=400, detail="Confirm required.")
    try:
        return batches.start(body)
    except CONFIG_ERRORS as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/batches")
def list_batches(configuration_id: str | None = None, limit: int = 20, deleted: bool = False):
    return {"batches": batches.list_batches(configuration_id, limit=limit, deleted=deleted)}


@app.get("/api/batches/{batch_id}", response_model=BatchRun)
def get_batch(batch_id: str):
    batch = batches.get(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="End-to-end run not found")
    return batch


class ContinueBody(BaseModel):
    budget_usd: float | None = None


@app.post("/api/batches/{batch_id}/continue", response_model=BatchRun)
def continue_batch(batch_id: str, body: ContinueBody | None = None):
    try:
        batch = batches.resume(batch_id, body.budget_usd if body else None)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not batch:
        raise HTTPException(status_code=404, detail="End-to-end run not found")
    return batch


@app.post("/api/batches/{batch_id}/cancel", response_model=BatchRun)
def cancel_batch(batch_id: str):
    batch = batches.cancel(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="End-to-end run not found")
    return batch


# Saved configurations (app.configs): shared-runs/<name>/configurations/<id>.json, shared
# through git like runs. Everyone's are listed; only your own can be changed or deleted.

def _config_error(exc: configs.ConfigError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@app.get("/api/configurations")
def list_configurations():
    return {"owner": run_dirs.folder_name(run_dirs.owner()), "configurations": configs.list_all()}


@app.get("/api/configurations/{config_id}")
def get_configuration(config_id: str):
    try:
        config = configs.get(config_id)
    except configs.ConfigError as exc:
        raise _config_error(exc) from exc
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    return config


@app.put("/api/configurations/{config_id}")
def save_configuration(config_id: str, body: dict = Body(...)):
    try:
        return configs.save(config_id, body)
    except configs.ConfigError as exc:
        raise _config_error(exc) from exc


@app.delete("/api/configurations/{config_id}")
def delete_configuration(config_id: str):
    try:
        configs.delete(config_id)
    except configs.ConfigError as exc:
        raise _config_error(exc) from exc
    return {"id": config_id, "deleted": True}


# Soft delete (app.trash): a deleted run disappears from every list and analysis for the
# whole team but keeps its files, and can be restored. Only your own runs.

def _own_or_403(ran_by: str | None) -> None:
    if run_dirs.folder_name(ran_by or "") != run_dirs.folder_name(run_dirs.owner()):
        raise HTTPException(status_code=403, detail=f"Only {ran_by or 'whoever ran it'} can delete or restore this run.")


def _find(run_id: str):
    """(ran_by, kind) of a run or end-to-end run, or 404."""
    batch = batches.get(run_id)
    if batch:
        return batch.ran_by, "batch"
    run = store.get_run(run_id)
    if run:
        return run.ran_by, "run"
    raise HTTPException(status_code=404, detail="Run not found")


@app.post("/api/runs/{run_id}/delete")
def delete_run(run_id: str):
    ran_by, kind = _find(run_id)
    _own_or_403(ran_by)
    if kind == "batch" and batches.get(run_id).status in {"running", "paused"}:
        batches.cancel(run_id)  # an accidental run should stop spending, not just hide
    return {"id": run_id, "deleted_at": trash.delete(run_id)}


@app.post("/api/runs/{run_id}/restore")
def restore_run(run_id: str):
    ran_by, _ = _find(run_id)
    _own_or_403(ran_by)
    trash.restore(run_id)
    return {"id": run_id, "deleted_at": None}
