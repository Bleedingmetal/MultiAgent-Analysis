"""End-to-end runs: one configuration over a deterministic sample of a dataset.

A batch runs questions concurrently through the same runners as a single run
(`app.runners.dispatch`), so its numbers are directly comparable with single runs.
Progress is saved after every question, so the UI can poll while it runs and a
restart leaves a readable (interrupted) batch behind.

Files, per batch, in BATCHES_DIR (default backend/data/batches):
  <id>.json         batch metadata, summary, and one light row per question
  <id>.runs.jsonl   full RunResult (traces, prompts) for every finished question
"""

from __future__ import annotations

import os
import statistics
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from app import spend_guard
from app.datasets import registry
from app.datasets.registry import Task
from app.runners.dispatch import execute, preflight
from app import run_dirs, trash
from app.schemas import (
    BatchAttempt,
    BatchItem,
    BatchRequest,
    BatchRun,
    BatchSummary,
    PassSummary,
    RunResult,
)

# Where this laptop saves its end-to-end runs: its person's shared-runs folder
# (app.run_dirs). BATCHES_DIR keeps tests and throwaway servers apart.
BATCHES_DIR = (
    Path(os.environ["BATCHES_DIR"]).expanduser()
    if os.environ.get("BATCHES_DIR")
    else run_dirs.own_batches_dir()
)

_lock = threading.Lock()
_batches: dict[str, BatchRun] = {}
# run_id -> batch_id, for opening a single question's full run
_run_index: dict[str, str] = {}
_cancel: dict[str, threading.Event] = {}
# Batches paused at the budget check, with everything needed to continue them
_paused: dict[str, tuple] = {}
# batch_id -> the folder its files are in (other people's runs live in their own folder)
_batch_dir: dict[str, Path] = {}
_loaded = False
# A projection needs a few results before it means anything
PROJECTION_MIN_ATTEMPTS = 3
# τ-bench conversation runner that runs every node of a setup (app.benchmarks.conversation)
CONVERSATION_RUNNER = 2
SINGLE_AGENT_NOTE = (
    "Ran as a single agent: before 2026-12-10 the τ-bench runner used only this setup's first "
    "agent and ignored its {ignored}."
)


def relabel_single_agent(batch: BatchRun) -> None:
    """A τ-bench run made before the runner handled parallel and evaluator setups ran only
    the configuration's first agent; label it single-agent so comparisons treat it as one.
    What the old runner did run: the router in routing mode, the chain in prompt-chain mode."""
    cfg = batch.configuration
    if (not batch.benchmark_id.startswith("tau") or batch.conversation_runner or not cfg
            or batch.architecture == "single-agent"):
        return
    types = [n.type for n in cfg.nodes]
    agents = types.count("model")
    if (batch.mode == "routing" and "router" in types and agents > 1) or (
            batch.mode == "prompt-chain" and agents > 1):
        return
    ignored = [label for kind, label in (("parallel-controller", "parallel controller"),
                                          ("aggregator", "aggregator"), ("evaluator", "evaluator"),
                                          ("router", "router")) if kind in types]
    if agents > 1:
        ignored.append("other agent" if agents == 2 else f"other {agents - 1} agents")
    if not ignored:
        return
    batch.architecture_note = SINGLE_AGENT_NOTE.format(ignored=", ".join(ignored))
    batch.architecture = "single-agent"


def _usd(value: float) -> str:
    """Dollars with enough precision for cheap test runs."""
    return f"${value:.2f}" if value >= 0.1 else f"${value:.4f}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _meta_path(batch_id: str) -> Path:
    return _batch_dir.get(batch_id, BATCHES_DIR) / f"{batch_id}.json"


def _runs_path(batch_id: str) -> Path:
    return _batch_dir.get(batch_id, BATCHES_DIR) / f"{batch_id}.runs.jsonl"


def read_dirs() -> list[Path]:
    """Folders to read end-to-end runs from: this laptop's first, then everyone else's
    in shared-runs/ (only BATCHES_DIR when it points somewhere else, as in tests)."""
    if BATCHES_DIR != run_dirs.own_batches_dir():
        return [BATCHES_DIR]
    return [d / "batches" for d in run_dirs.person_dirs()]


def is_own(batch_id: str) -> bool:
    return _batch_dir.get(batch_id, BATCHES_DIR) == BATCHES_DIR


def _save(batch: BatchRun) -> None:
    if not is_own(batch.id):
        return  # another person's run: their files are theirs to change
    BATCHES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _meta_path(batch.id).with_suffix(".json.tmp")
    tmp.write_text(batch.model_dump_json(), encoding="utf-8")
    tmp.replace(_meta_path(batch.id))


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    with _lock:
        if _loaded:
            return
        if BATCHES_DIR == run_dirs.own_batches_dir():
            run_dirs.migrate_legacy()
        for folder in read_dirs():
            if not folder.exists():
                continue
            who = run_dirs.owner_of(folder)
            for path in folder.glob("*.json"):
                try:
                    batch = BatchRun.model_validate_json(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if batch.id in _batches:
                    continue  # the same run copied into two folders: the first wins
                _batch_dir[batch.id] = folder
                if not batch.ran_by and who:
                    batch.ran_by = who
                relabel_single_agent(batch)
                if batch.status == "running":
                    # The server stopped while this batch was running (or, for someone
                    # else's run, they pushed it before it finished)
                    _finish(batch, "interrupted", "The server restarted during this run." if is_own(batch.id)
                            else f"Still running on {batch.ran_by or 'another'} laptop when it was shared.")
                    _save(batch)
                elif batch.status == "paused":
                    _finish(batch, "stopped", "Paused at the budget check; the server restarted before it was continued.")
                    _save(batch)
                _batches[batch.id] = batch
                for item in batch.items:
                    for attempt in item.attempts:
                        if attempt.run_id:
                            _run_index[attempt.run_id] = batch.id
                    if item.run_id:
                        _run_index[item.run_id] = batch.id
        _loaded = True


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


FINISHED_ITEM = {"passed", "failed", "mixed", "unscored", "error"}


def summarize(batch: BatchRun, *, elapsed_sec: float, tokens: tuple[int, int]) -> BatchSummary:
    items = batch.items
    k = batch.passes
    finished = [i for i in items if i.status in FINISHED_ITEM]
    attempts = [a for i in items for a in i.attempts]
    passed = sum(1 for a in attempts if a.status == "passed")
    failed = sum(1 for a in attempts if a.status == "failed")
    scored = passed + failed
    cost = sum(i.cost_usd for i in items)
    latencies = [a.latency_sec for a in attempts if a.status != "error"]
    programs = [a.program_match for a in attempts if a.program_match is not None]
    # pass^k / pass@k over questions that got every pass and were scored at least once
    complete = [i for i in finished if len(i.attempts) == k and i.passes_passed + i.passes_failed > 0]
    all_right = sum(1 for i in complete if i.passes_failed == 0)
    any_right = sum(1 for i in complete if i.passes_passed > 0)
    per_pass: list[PassSummary] = []
    for p in range(k):
        rows = [a for a in attempts if a.pass_index == p]
        p_passed = sum(1 for a in rows if a.status == "passed")
        p_failed = sum(1 for a in rows if a.status == "failed")
        p_timed = [a.latency_sec for a in rows if a.status != "error"]
        per_pass.append(
            PassSummary(
                pass_index=p,
                done=len(rows),
                passed=p_passed,
                failed=p_failed,
                errors=sum(1 for a in rows if a.status == "error"),
                pass_rate=p_passed / (p_passed + p_failed) if p_passed + p_failed else None,
                cost_usd=round(sum(a.cost_usd for a in rows), 6),
                avg_latency_sec=round(statistics.fmean(p_timed), 3) if p_timed else None,
            )
        )
    graded = [a.score for a in attempts if a.score is not None and a.status in ("passed", "failed")]
    task_scores = [
        statistics.fmean(s) for i in items
        if (s := [a.score for a in i.attempts if a.score is not None and a.status in ("passed", "failed")])
    ]
    score_half = (
        1.96 * statistics.stdev(task_scores) / len(task_scores) ** 0.5 if len(task_scores) > 1 else 0.0
    )
    rates = [p.pass_rate for p in per_pass if p.pass_rate is not None and p.done == len(items)]
    return BatchSummary(
        total=len(items),
        done=len(finished),
        errors=sum(1 for i in items if i.status == "error"),
        skipped=sum(1 for i in items if i.status == "skipped"),
        passes=k,
        attempts_total=len(items) * k,
        attempts_done=len(attempts),
        passed=passed,
        failed=failed,
        pass_rate=passed / scored if scored else None,
        pass_all_rate=all_right / len(complete) if complete else None,
        pass_any_rate=any_right / len(complete) if complete else None,
        mean_score=round(statistics.fmean(graded), 6) if graded else None,
        score_low=round(max(0.0, statistics.fmean(graded) - score_half), 6) if graded else None,
        score_high=round(min(1.0, statistics.fmean(graded) + score_half), 6) if graded else None,
        mixed=sum(1 for i in items if i.status == "mixed"),
        per_pass=per_pass,
        pass_rate_min=min(rates) if rates else None,
        pass_rate_max=max(rates) if rates else None,
        cost_usd=round(cost, 6),
        avg_cost_usd=round(cost / len(attempts), 6) if attempts else None,
        cost_per_pass_usd=round(cost / passed, 6) if passed else None,
        projected_cost_usd=(
            round(cost / len(attempts) * len(items) * k, 4)
            if attempts and batch.status in ("running", "paused")
            else None
        ),
        avg_latency_sec=round(statistics.fmean(latencies), 3) if latencies else None,
        p50_latency_sec=round(_percentile(latencies, 0.5), 3) if latencies else None,
        p95_latency_sec=round(_percentile(latencies, 0.95), 3) if latencies else None,
        prompt_tokens=tokens[0],
        completion_tokens=tokens[1],
        program_match_rate=(sum(programs) / len(programs)) if programs else None,
        disputed=sum(1 for i in finished if i.label_disputed),
        elapsed_sec=round(elapsed_sec, 1),
    )


def _finish(batch: BatchRun, status: str, reason: str | None) -> None:
    for item in batch.items:
        if item.status in {"pending", "running"}:
            # A question that got some of its passes keeps them; one that got none is skipped
            item.status = _aggregate_status(item) if item.attempts else "skipped"
    batch.status = status  # type: ignore[assignment]
    batch.stop_reason = reason
    batch.finished_at = _now()
    batch.summary.skipped = sum(1 for i in batch.items if i.status == "skipped")
    batch.summary.projected_cost_usd = None


def _attempt_from_result(pass_index: int, result: RunResult) -> BatchAttempt:
    comparison = result.reasoning_comparison
    if result.status != "completed":
        status, error = "error", result.error or "The run did not complete."
    elif result.success is True:
        status, error = "passed", None
    elif result.success is False:
        status, error = "failed", None
    else:
        status, error = "unscored", None
    return BatchAttempt(
        pass_index=pass_index,
        status=status,  # type: ignore[arg-type]
        run_id=result.id,
        scored_answer=result.scored_answer,
        success=result.success,
        score=result.score,
        program_match=comparison.execution_matches_expected if comparison else None,
        cost_usd=result.cost_usd,
        latency_sec=result.latency_sec,
        error=error,
    )


def _aggregate_status(item: BatchItem) -> str:
    """The question's status from its finished passes."""
    statuses = {a.status for a in item.attempts}
    if not statuses:
        return "pending"
    if statuses == {"error"}:
        return "error"
    scored = statuses & {"passed", "failed"}
    if scored == {"passed", "failed"}:
        return "mixed"
    if scored == {"passed"}:
        return "passed"
    if scored == {"failed"}:
        return "failed"
    return "unscored"


def _record_attempt(item: BatchItem, attempt: BatchAttempt, *, passes: int, label_disputed: bool = False) -> None:
    item.attempts.append(attempt)
    item.attempts.sort(key=lambda a: a.pass_index)
    first = item.attempts[0]
    item.run_id = first.run_id
    item.scored_answer = first.scored_answer
    item.success = first.success
    item.program_match = first.program_match
    item.label_disputed = item.label_disputed or label_disputed
    item.cost_usd = round(sum(a.cost_usd for a in item.attempts), 6)
    timed = [a.latency_sec for a in item.attempts if a.status != "error"]
    item.latency_sec = round(sum(timed) / len(timed), 3) if timed else 0.0
    item.passes_passed = sum(1 for a in item.attempts if a.status == "passed")
    item.passes_failed = sum(1 for a in item.attempts if a.status == "failed")
    item.error = next((a.error for a in item.attempts if a.error), None)
    item.status = _aggregate_status(item) if len(item.attempts) >= passes else "running"  # type: ignore[assignment]


def start(req: BatchRequest) -> BatchRun:
    """Validate, then run in a background thread. Raises RuntimeError / config errors."""
    _ensure_loaded()
    if req.benchmark_id not in registry.SCORED_BENCHMARKS:
        raise RuntimeError(f"End-to-end runs need a scored dataset; {req.benchmark_id} is not.")
    with _lock:
        running = next((b for b in _batches.values() if b.status == "running"), None)
    if running:
        raise RuntimeError(
            f"End-to-end run {running.id} ({running.configuration_name}) is still running. "
            "Wait for it or cancel it first."
        )
    preflight(req.configuration, req.mode)
    if req.task_ids is not None:
        tasks = [registry.get_task(req.benchmark_id, t) for t in dict.fromkeys(req.task_ids)]
        if not tasks:
            raise RuntimeError("No questions to run.")
    else:
        tasks = registry.sample_tasks(req.benchmark_id, req.size)
    spend_guard.begin_batch()

    models = [
        n.modelSettings.model
        for n in req.configuration.nodes
        if n.type == "model" and n.modelSettings and n.modelSettings.model
    ]
    batch = BatchRun(
        id=f"E2E-{uuid.uuid4().hex[:8].upper()}",
        configuration_id=req.configuration.id,
        configuration_name=req.configuration.name,
        architecture=req.configuration.architecture,
        mode=req.mode,
        benchmark_id=req.benchmark_id,
        size=len(tasks),
        budget_usd=req.budget_usd,
        concurrency=req.concurrency,
        passes=req.passes,
        purpose=req.purpose,
        created_at=_now(),
        models=list(dict.fromkeys(models)),
        ran_by=run_dirs.owner(),
        machine=run_dirs.machine(),
        conversation_runner=CONVERSATION_RUNNER if req.benchmark_id.startswith("tau") else None,
        configuration=req.configuration,
        items=[
            BatchItem(
                index=i,
                task_id=t.id,
                question=t.question,
                expected_display=t.expected_display or t.expected_answer,
            )
            for i, t in enumerate(tasks)
        ],
    )
    batch.summary = summarize(batch, elapsed_sec=0, tokens=(0, 0))
    cancel = threading.Event()
    with _lock:
        _batches[batch.id] = batch
        _cancel[batch.id] = cancel
        _save(batch)
    threading.Thread(
        target=_run, args=(batch, tasks, req, cancel), name=batch.id, daemon=True
    ).start()
    return batch


# A setup that cannot run (a model that rejects a request, a missing key) fails every
# question the same way. Once this many have, with none answered, the run stops.
BROKEN_SETUP_ERRORS = 3


def _broken_setup(batch: BatchRun) -> str | None:
    """Why to stop: the first BROKEN_SETUP_ERRORS attempts all errored identically and
    nothing has been answered yet. A one-off error in a working run never stops it."""
    attempts = [a for i in batch.items for a in i.attempts]
    if len(attempts) < BROKEN_SETUP_ERRORS or any(a.status != "error" for a in attempts):
        return None
    errors = {(a.error or "")[:160] for a in attempts}
    if len(errors) != 1:
        return None
    return (f"Stopped after the first {len(attempts)} questions all failed with the same error, so the "
            f"setup cannot run as it is: {next(iter(errors))}")


def _run(
    batch: BatchRun,
    tasks: list[Task],
    req: BatchRequest,
    cancel: threading.Event,
    state: dict | None = None,
) -> None:
    # `state` carries the queue and counters across a pause, so continuing picks up
    # exactly where the budget check stopped.
    if state is None:
        # Pass-major: the whole question set runs once, then runs again. A stopped run
        # leaves complete passes behind, which is what makes passes comparable.
        state = {
            "queue": iter((q, p) for p in range(req.passes) for q in range(len(tasks))),
            "tokens": [0, 0],
            "elapsed": 0.0,
        }
    queue = state["queue"]
    tokens = state["tokens"]
    t0 = time.perf_counter() - state["elapsed"]
    stop_reason: list[str] = []
    pause_reason: list[str] = []
    total_attempts = len(tasks) * req.passes

    def next_index() -> tuple[int, int] | None:
        with _lock:
            if cancel.is_set() or stop_reason or pause_reason:
                return None
            attempts = [a for i in batch.items for a in i.attempts]
            spent = sum(a.cost_usd for a in attempts)
            if spent >= batch.budget_usd:
                stop_reason.append(f"Reached the {_usd(batch.budget_usd)} spend cap for this run.")
                return None
            if spend_guard.remaining_budget_usd() <= 0:
                stop_reason.append("Reached today's spend cap (DAILY_BUDGET_USD).")
                return None
            # Strict budget: once there is enough data to project the total, stop
            # before the cap is hit and let the user decide whether to go over.
            if not batch.budget_ack and len(attempts) >= PROJECTION_MIN_ATTEMPTS:
                projected = spent / len(attempts) * total_attempts
                if projected > batch.budget_usd:
                    pause_reason.append(
                        f"The next part will go over budget: {_usd(spent)} spent on "
                        f"{len(attempts)} of {total_attempts}, on course for about "
                        f"{_usd(projected)} against the {_usd(batch.budget_usd)} cap. "
                        "Do you want to continue?"
                    )
                    return None
            job = next(queue, None)
            if job is not None:
                batch.items[job[0]].status = "running"
            return job

    def worker() -> None:
        while (job := next_index()) is not None:
            index, pass_index = job
            item = batch.items[index]
            meter = spend_guard.RunMeter()
            result: RunResult | None = None
            error: str | None = None
            try:
                result = execute(
                    req.configuration,
                    tasks[index],
                    mode=req.mode,
                    meter=meter,
                    parent_run_id=batch.id,  # question runs link back to their batch
                )
            except Exception as exc:  # one bad question must not stop the batch
                error = f"{type(exc).__name__}: {exc}"[:400]
            spend_guard.record_spend(meter.cost_usd)
            with _lock:
                if result is not None:
                    _record_attempt(
                        item,
                        _attempt_from_result(pass_index, result),
                        passes=req.passes,
                        label_disputed=result.label_disputed,
                    )
                    tokens[0] += result.prompt_tokens
                    tokens[1] += result.completion_tokens
                    result.ran_by, result.machine = batch.ran_by, batch.machine
                    with _runs_path(batch.id).open("a", encoding="utf-8") as f:
                        f.write(result.model_dump_json() + "\n")
                    _run_index[result.id] = batch.id
                else:
                    _record_attempt(
                        item,
                        BatchAttempt(
                            pass_index=pass_index,
                            status="error",
                            cost_usd=round(meter.cost_usd, 6),
                            error=error,
                        ),
                        passes=req.passes,
                    )
                reason = _broken_setup(batch)
                if reason and not stop_reason:
                    stop_reason.append(reason)
                batch.summary = summarize(
                    batch, elapsed_sec=time.perf_counter() - t0, tokens=(tokens[0], tokens[1])
                )
                _save(batch)

    try:
        with ThreadPoolExecutor(max_workers=req.concurrency) as pool:
            for _ in range(req.concurrency):
                pool.submit(worker)
        if pause_reason and not cancel.is_set() and not stop_reason:
            with _lock:
                state["elapsed"] = time.perf_counter() - t0
                batch.status = "paused"
                batch.stop_reason = pause_reason[0]
                batch.summary = summarize(batch, elapsed_sec=state["elapsed"], tokens=(tokens[0], tokens[1]))
                _paused[batch.id] = (tasks, req, cancel, state)
                _save(batch)
            return
        status = "cancelled" if cancel.is_set() else ("stopped" if stop_reason else "completed")
        reason = "Cancelled from the UI." if cancel.is_set() else (stop_reason[0] if stop_reason else None)
    except Exception as exc:  # noqa: BLE001
        status, reason = "failed", f"{type(exc).__name__}: {exc}"
    with _lock:
        batch.summary = summarize(
            batch, elapsed_sec=time.perf_counter() - t0, tokens=(tokens[0], tokens[1])
        )
        _finish(batch, status, reason)
        _save(batch)
        _cancel.pop(batch.id, None)


def resume(batch_id: str, budget_usd: float | None = None) -> BatchRun | None:
    """Continue a batch paused at the budget check. Continuing means "finish it": the
    cap becomes `budget_usd`, or double the projected total when not given (later
    questions often cost more than the first few), and the projection check is not
    repeated. The hard cap and the daily budget still stop the run."""
    _ensure_loaded()
    with _lock:
        batch = _batches.get(batch_id)
        if not batch:
            return None
        if batch.status != "paused":
            raise RuntimeError("This run is not paused.")
        running = next((b for b in _batches.values() if b.status == "running"), None)
        if running:
            raise RuntimeError(f"End-to-end run {running.id} is still running. Wait for it first.")
        saved = _paused.pop(batch_id, None)
        if saved is None:
            _finish(batch, "stopped", "Paused at the budget check; the server restarted before it was continued.")
            _save(batch)
            raise RuntimeError("The server restarted while this run was paused; start a new run.")
        projected = batch.summary.projected_cost_usd or batch.budget_usd
        batch.budget_usd = max(batch.budget_usd, budget_usd if budget_usd is not None else round(projected * 2, 6))
        batch.budget_ack = True
        batch.status = "running"
        batch.stop_reason = None
        _save(batch)
    tasks, req, cancel, state = saved
    threading.Thread(target=_run, args=(batch, tasks, req, cancel, state), name=batch.id, daemon=True).start()
    return batch


def cancel(batch_id: str) -> BatchRun | None:
    _ensure_loaded()
    with _lock:
        event = _cancel.get(batch_id)
        batch = _batches.get(batch_id)
        if batch and batch.status == "paused":
            # Nothing is running: just close the books
            _paused.pop(batch_id, None)
            _cancel.pop(batch_id, None)
            _finish(batch, "cancelled", "Stopped at the budget check.")
            _save(batch)
            return batch
    if event:
        event.set()
    return batch


def get(batch_id: str) -> BatchRun | None:
    _ensure_loaded()
    with _lock:
        batch = _batches.get(batch_id)
        return batch.model_copy(update={"deleted_at": trash.deleted_at(batch_id)}, deep=True) if batch else None


def list_batches(configuration_id: str | None = None, limit: int = 20, *, deleted: bool = False) -> list[BatchRun]:
    """Newest first, without per-question rows (use get() for those). Soft-deleted runs
    are left out, or with deleted=True are the only ones returned."""
    _ensure_loaded()
    gone = trash.deleted()
    with _lock:
        rows = [
            b.model_copy(update={"items": [], "configuration": None,
                                 "deleted_at": (gone.get(b.id) or {}).get("deleted_at")})
            for b in _batches.values()
            if (configuration_id is None or b.configuration_id == configuration_id)
            and (b.id in gone) == deleted
        ]
    rows.sort(key=lambda b: b.created_at, reverse=True)
    return rows[:limit]


def all_batches() -> list[BatchRun]:
    """Every batch that is not soft-deleted, with its per-question rows (no configuration
    snapshot), newest first. What the Overview and the Lab analyse."""
    _ensure_loaded()
    gone = trash.deleted()
    with _lock:
        rows = [b.model_copy(update={"configuration": None}, deep=True)
                for b in _batches.values() if b.id not in gone]
    rows.sort(key=lambda b: b.created_at, reverse=True)
    return rows


def agent_count(batch_id: str) -> int | None:
    """How many model nodes the run's configuration had (its agents, router included)."""
    with _lock:
        batch = _batches.get(batch_id)
        config = batch.configuration if batch else None
    if not config:
        return None
    return sum(1 for n in config.nodes if n.modelSettings and n.modelSettings.model) or None


def get_run(run_id: str) -> RunResult | None:
    """Full run for one question of a batch."""
    _ensure_loaded()
    with _lock:
        batch_id = _run_index.get(run_id)
    if not batch_id or not _runs_path(batch_id).exists():
        return None
    with _runs_path(batch_id).open(encoding="utf-8") as f:
        for line in f:
            if run_id in line:  # cheap pre-check; the parsed id must still match
                run = RunResult.model_validate_json(line)
                if run.id == run_id:
                    batch = _batches.get(batch_id)
                    run.ran_by = run.ran_by or (batch.ran_by if batch else None)
                    if batch and batch.architecture_note:
                        run.architecture = batch.architecture  # old τ run that ran as one agent
                    return run
    return None
