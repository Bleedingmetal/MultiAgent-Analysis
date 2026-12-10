"""The Lab: problems worth looking into, the runs on one task, and what a change did.

Brief: .impeccable/briefs/lab.md. The maths of a run (accuracy, complete runs, question scores)
comes from app.overview, so the Lab and the Overview never disagree about a number.

- problems: each configuration's latest runs with the most failures, flaky questions, too-close
  single vs multi-agent comparisons and unfinished runs, in plain words;
- runs: every finished, graded run on one task (top-ups excluded);
- diff: run A (before) vs run B (after) on the questions both graded, paired question by
  question, with what flipped and what changed in the configuration;
- steadiness: how steady one setup is across all its runs. Separate runs of the same setup
  pool like passes of one run, so three one-pass runs give each question three tries.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from datetime import datetime
from typing import Any

from app import overview
from app.overview import FINISHED, accuracy, complete, is_topup
from app.schemas import AgentConfiguration, BatchItem, BatchRun

MAX_PROBLEMS = 8
MIN_DIFF_SHARED = 5
MAX_FLIPS = 50

TASK_NAMES = {
    "finqa": "Financial calculation",
    "tau2-retail": "Customer service with tools",
    "tau-retail": "Customer service",
    "fab": "Finance research",
}

ARCH_NAMES = {
    "single-agent": "Single agent",
    "prompt-chaining": "Prompt chain",
    "routing": "Routing",
    "parallelization": "Parallel",
    "evaluator-optimizer": "Evaluator",
    "autonomous-agent": "Autonomous",
    "custom": "Custom",
}


def task_name(benchmark_id: str) -> str:
    return TASK_NAMES.get(benchmark_id, benchmark_id)


def arch_name(architecture: str | None) -> str:
    return ARCH_NAMES.get(architecture or "", architecture or "")


def _date(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    return f"{d:%b} {d.day}"


def _detail(b: BatchRun, lead: str | None = None) -> str:
    parts = [lead, arch_name(b.architecture), ", ".join(b.models), _date(b.created_at)]
    return " · ".join(p for p in parts if p)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


# ---- runs -----------------------------------------------------------------------------


def run_point(b: BatchRun) -> dict[str, Any]:
    return {**overview._figures(b), **chart_metrics(b), "complete": complete(b)}


# ---- metrics for the customizable charts ------------------------------------------------

_USAGE_CACHE: dict[tuple[str, float], dict[str, float | None]] = {}


def _usage(b: BatchRun) -> dict[str, float | None]:
    """Per-question averages read from the run's stored executions (tokens, model calls,
    tool calls). Cached by file time, since the file only changes while a run is going."""
    from app.batches import _runs_path  # here, not at import: batches imports this module's peers

    empty: dict[str, float | None] = {"tokens_per_question": None, "llm_calls_per_question": None,
                                      "tool_calls_per_question": None}
    path = _runs_path(b.id)
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return empty
    if (b.id, stamp) not in _USAGE_CACHE:
        n = tokens = calls = tools = 0
        with path.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                run = json.loads(line)
                n += 1
                tokens += (run.get("prompt_tokens") or 0) + (run.get("completion_tokens") or 0)
                calls += run.get("llm_calls") or 0
                tools += sum(len(s.get("tool_calls") or []) for s in run.get("steps") or [])
        _USAGE_CACHE[(b.id, stamp)] = empty if not n else {
            "tokens_per_question": tokens / n, "llm_calls_per_question": calls / n,
            "tool_calls_per_question": tools / n,
        }
    return _USAGE_CACHE[(b.id, stamp)]


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def chart_metrics(b: BatchRun) -> dict[str, Any]:
    """Everything a chart axis can show for one run, plus what it can be grouped by.
    Reliability figures need more than one pass; they are None otherwise."""
    from app.batches import agent_count  # here, not at import (see _usage)

    s = b.summary
    attempts = [a for i in b.items for a in i.attempts]
    answered = [a for a in attempts if a.status != "error"]
    latencies = [a.latency_sec for a in answered if a.latency_sec]
    repeated = b.passes > 1
    settled = [i for i in b.items if i.status in {"passed", "failed", "mixed"}]
    return {
        "cost_usd": s.cost_usd,
        "cost_per_question_usd": (s.cost_usd / len(attempts)) if attempts else None,
        "time_p50_sec": _quantile(latencies, 0.5),
        "time_p95_sec": _quantile(latencies, 0.95),
        "right_every_pass": s.pass_all_rate if repeated else None,
        "same_result_every_pass": (sum(1 for i in settled if i.status != "mixed") / len(settled))
        if repeated and settled else None,
        "error_rate": (len(attempts) - len(answered)) / len(attempts) if attempts else None,
        "agents": agent_count(b.id),
        **_usage(b),
        "ran_by": b.ran_by,
        "multi_agent": b.architecture != "single-agent",
        "architecture_name": arch_name(b.architecture),
    }


def _graded(b: BatchRun) -> bool:
    return b.summary.passed + b.summary.failed > 0


def runs(batches: list[BatchRun], benchmark_id: str) -> dict[str, Any]:
    """Every finished, graded, non-top-up run on one task, newest first."""
    rows = [
        run_point(b) for b in batches
        if b.benchmark_id == benchmark_id and b.status in FINISHED and _graded(b) and not is_topup(b)
    ]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return {"benchmark_id": benchmark_id, "runs": rows}


# ---- problems -------------------------------------------------------------------------


def _problem(kind: str, title: str, detail: str, benchmark_id: str, configuration_id: str | None = None,
             batch_id: str | None = None, other_batch_id: str | None = None) -> dict[str, Any]:
    return {
        "kind": kind, "title": title, "detail": detail, "benchmark_id": benchmark_id,
        "configuration_id": configuration_id, "batch_id": batch_id, "other_batch_id": other_batch_id,
    }


def _latest_per_key(runs_: list[BatchRun], keep) -> list[BatchRun]:
    """Each (configuration, task)'s newest run that `keep` accepts. `runs_` is newest first."""
    seen: dict[tuple[str, str], BatchRun] = {}
    for b in runs_:
        key = (b.configuration_id, b.benchmark_id)
        if key not in seen and keep(b):
            seen[key] = b
    return list(seen.values())


def _partner(b: BatchRun, runs_: list[BatchRun]) -> str | None:
    """The run to look into `b` against: the one sharing the most graded questions with it.

    Enough shared questions to judge comes first, then the same configuration's earlier run
    (what changed over time), then the most shared, then the newest. None when nothing overlaps.
    """
    mine = set(overview._question_scores(b))
    if not mine:
        return None
    best: tuple | None = None
    best_id: str | None = None
    for o in runs_:
        if o.id == b.id or o.benchmark_id != b.benchmark_id or is_topup(o) or o.status not in FINISHED or not _graded(o):
            continue
        shared = len(mine & set(overview._question_scores(o)))
        if not shared:
            continue
        key = (shared >= overview.MIN_N, o.configuration_id == b.configuration_id and o.created_at < b.created_at,
               shared, o.created_at)
        if best is None or key > best:
            best, best_id = key, o.id
    return best_id


def _eligible(b: BatchRun) -> bool:
    return not is_topup(b) and b.status in FINISHED and _graded(b)


def _digest(value: Any) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:12]


_PROMPT_CACHE: dict[tuple[str, float], str] = {}


FAB_HARNESS_KEYS = ("retrieval_chars", "max_output_tokens")


def _fab_harness(evaluation: Any) -> dict[str, Any]:
    """FAB harness settings a run recorded (how much of a filing a read saw, the output
    allowance). Part of the setup; runs that recorded none keep their old key."""
    ev = evaluation if isinstance(evaluation, dict) else {}
    return {k: ev[k] for k in FAB_HARNESS_KEYS if ev.get(k)}


CONTROL_KINDS = ("evaluator", "aggregator", "controller")


def control_prompts(steps: list) -> list[str]:
    """Digests of the system prompts the run's evaluator, aggregator and controller calls
    were given (steps as dicts or TraceSteps); [] when it has none."""
    def get(s, k):
        return s.get(k) if isinstance(s, dict) else getattr(s, k, None)

    return sorted({_digest(get(s, "system_prompt") or "") for s in steps or []
                   if get(s, "kind") in CONTROL_KINDS and get(s, "system_prompt")})


def _sent_prompt(b: BatchRun) -> str:
    """A digest of the system prompt the run actually sent (the app adds the task's own
    instructions at run time, so it is not in the saved configuration). Read from the
    run's first stored execution, as app.metrics groups them."""
    from app.batches import _runs_path  # here, not at import: batches imports this module's peers

    path = _runs_path(b.id)
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return ""
    if (b.id, stamp) not in _PROMPT_CACHE:
        prompt = ""
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    run = json.loads(line)
                    steps = run.get("steps") or []
                    prompt = (steps[0].get("system_prompt") if steps else None) or run.get("system_prompt") or ""
                    # A stage offered fewer tools (a FAB chain stage working from notes) is a
                    # different setup from one that researched. Runs without any keep the old key.
                    scopes = sorted({s["tool_scope"] for s in steps if s.get("tool_scope")})
                    if scopes:
                        prompt = json.dumps([prompt, scopes])
                    # So is how much of a filing each FAB read saw (FAB_RETRIEVAL_CHARS)
                    harness = _fab_harness(run.get("evaluation"))
                    if harness:
                        prompt = json.dumps([prompt, harness])
                    # And what the evaluator, aggregator and controller were told (a
                    # solve-first evaluator is not the old one). Runs without them keep the old key.
                    control = control_prompts(steps)
                    if control:
                        prompt = json.dumps([prompt, control])
                    break
        _PROMPT_CACHE[(b.id, stamp)] = _digest(prompt)
    return _PROMPT_CACHE[(b.id, stamp)]


def setup_key(b: BatchRun) -> tuple:
    """Runs with the same key ran exactly the same setup, so their results can pool.

    Any change makes a new setup: the configuration's contents (architecture, every step,
    its model, temperature and prompt, the connections), the mode, the models, and the
    system prompt actually sent. Pooling runs that differ would count a real change as noise.
    """
    cfg = b.configuration.model_dump() if b.configuration else {}
    layout = {k: cfg.get(k) for k in ("architecture", "nodes", "edges", "layers")}
    return (b.benchmark_id, b.configuration_id, b.mode, ",".join(b.models), _digest(layout), _sent_prompt(b))


def _setup_runs(b: BatchRun, runs_: list[BatchRun]) -> list[BatchRun]:
    """Every finished run of `b`'s setup (b included), oldest first."""
    key = setup_key(b)
    group = [o for o in runs_ if _eligible(o) and setup_key(o) == key]
    if b not in group:
        group.append(b)
    return sorted(group, key=lambda o: o.created_at)


def _tries(group: list[BatchRun]) -> dict[str, list[int]]:
    """task_id -> every graded try at it across the runs (1 right, 0 wrong), passes included."""
    out: dict[str, list[int]] = {}
    for run in group:
        for item in run.items:
            for a in item.attempts:
                if a.status in ("passed", "failed"):
                    right = a.score >= 1 if a.score is not None else a.status == "passed"
                    out.setdefault(item.task_id, []).append(int(right))
    return out


def steadiness(batches: list[BatchRun], batch_id: str) -> dict[str, Any]:
    """How steady a run's setup is across all its runs, on questions tried more than once."""
    b = next((x for x in batches if x.id == batch_id), None)
    if b is None:
        raise LabError(f"No run with id {batch_id}.", 404)
    group = _setup_runs(b, [x for x in batches if x.benchmark_id == b.benchmark_id])
    tries = {t: o for t, o in _tries(group).items() if len(o) > 1}
    always = sum(1 for o in tries.values() if all(o))
    never = sum(1 for o in tries.values() if not any(o))
    questions = {i.task_id: i.question for run in group for i in run.items}
    mixed = sorted(
        ((t, o) for t, o in tries.items() if 0 < sum(o) < len(o)),
        key=lambda x: abs(sum(x[1]) / len(x[1]) - 0.5),  # the closest to a coin flip first
    )
    counts = sorted({len(o) for o in tries.values()})
    return {
        "batch_id": b.id,
        "configuration_name": b.configuration_name,
        "runs": [{"batch_id": r.id, "created_at": r.created_at, "passes": r.passes, "accuracy": accuracy(r)} for r in group],
        "questions": len(tries),
        "tries_per_question": {"min": counts[0], "max": counts[-1]} if counts else None,
        "always_right": always,
        "never_right": never,
        "sometimes": len(mixed),
        # pass^3 (τ-bench): the chance three tries at a question are all right, averaged over questions
        "pass_hat_3": (
            statistics.fmean(math.comb(sum(o), 3) / math.comb(len(o), 3) for o in tries.values() if len(o) >= 3)
            if any(len(o) >= 3 for o in tries.values()) else None
        ),
        "mixed": [
            {"task_id": t, "question": questions.get(t), "right": sum(o), "tries": len(o)}
            for t, o in mixed[:MAX_FLIPS]
        ],
    }


def _is_mixed(item: BatchItem) -> bool:
    if item.status == "mixed":
        return True
    graded = {a.status for a in item.attempts if a.status in ("passed", "failed")}
    return len(graded) == 2


def _failures(runs_: list[BatchRun]) -> list[dict[str, Any]]:
    rows = []
    for b in _latest_per_key(runs_, complete):
        wrong = sum(1 for i in b.items if i.status == "failed")
        if not wrong:
            continue
        rows.append((accuracy(b) if accuracy(b) is not None else 1.0, -wrong, b, wrong))
    rows.sort(key=lambda r: (r[0], r[1]))
    return [
        _problem(
            "failures",
            f"{b.configuration_name} got {wrong} of {b.size} {task_name(b.benchmark_id)} questions wrong",
            _detail(b), b.benchmark_id, b.configuration_id, b.id, _partner(b, runs_),
        )
        for _, _, b, wrong in rows
    ]


def _flaky(runs_: list[BatchRun]) -> list[dict[str, Any]]:
    rows = []
    # Each setup once, through its newest run; its tries pool every run of that setup
    for b in _latest_per_key(runs_, _eligible):
        group = _setup_runs(b, runs_)
        tries = _tries(group)
        mixed = sum(1 for outcomes in tries.values() if len(outcomes) > 1 and 0 < sum(outcomes) < len(outcomes))
        if mixed:
            rows.append((mixed, b, group))
    rows.sort(key=lambda r: -r[0])
    out = []
    for mixed, b, group in rows:
        across = f"{len(group)} runs" if len(group) > 1 else f"{b.passes} passes"
        earlier = [g for g in group if g.id != b.id]
        out.append(_problem(
            "flaky",
            f"{b.configuration_name} gave different results on {_plural(mixed, task_name(b.benchmark_id) + ' question')}"
            f" across {across}",
            _detail(b, across), b.benchmark_id, b.configuration_id, b.id,
            # another run of the same setup when there is one, so the Lab shows run-to-run change
            earlier[-1].id if earlier else _partner(b, runs_),
        ))
    return out


def _too_close(runs_: list[BatchRun]) -> list[dict[str, Any]]:
    out = []
    for bench in dict.fromkeys(b.benchmark_id for b in runs_):
        bench_runs = [b for b in runs_ if b.benchmark_id == bench]
        _, single, multi = overview._sides(bench_runs)
        if not single or not multi:
            continue
        c = overview._compare_sides(bench_runs, single, multi)
        if not c.get("comparable") or c.get("verdict") != "too-close":
            continue
        more, cost = c.get("more_questions"), c.get("cost_to_settle_usd")
        if more:
            detail = f"About {_plural(more, 'more question')} each would settle it"
            if cost:
                detail += f", roughly ${cost:.2f}"
        else:
            detail = f"Compared on {c['shared']} shared questions"
        out.append(_problem(
            "too-close", f"Single vs multi-agent on {task_name(bench)} is too close to call", detail,
            bench, None, single.id, multi.id,
        ))
    return out


def _unfinished(runs_: list[BatchRun]) -> list[dict[str, Any]]:
    out = []
    for b in _latest_per_key(runs_, lambda b: not is_topup(b)):
        why = overview._not_finished_reason(b)
        finished_test = b.status == "completed" and b.size < overview.MIN_N  # nothing to act on
        if why and b.status != "running" and not finished_test:
            out.append(_problem(
                "unfinished", f"{b.configuration_name} on {task_name(b.benchmark_id)}: {why}",
                _detail(b), b.benchmark_id, b.configuration_id, b.id, _partner(b, runs_),
            ))
    return out


# How many of each kind come first; the rest fill any space left, in the same order
QUOTA = {"failures": 3, "flaky": 2, "too-close": 2, "unfinished": 2}


def problems(batches: list[BatchRun]) -> dict[str, Any]:
    _, runs_ = overview._visible(batches)  # hidden configurations stay out, as on the Overview
    by_kind = {
        "failures": _failures(runs_),
        "flaky": _flaky(runs_),
        "too-close": _too_close(runs_),
        "unfinished": _unfinished(runs_),
    }
    first = [p for kind, rows in by_kind.items() for p in rows[:QUOTA[kind]]]
    rest = [p for kind, rows in by_kind.items() for p in rows[QUOTA[kind]:]]
    return {"problems": (first + rest)[:MAX_PROBLEMS]}


# ---- what changed in the configuration --------------------------------------------------


def _s(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _node_fields(node) -> dict[str, Any]:
    """Label suffix -> value for the parts of a node worth reporting."""
    ms = node.modelSettings
    meta = node.metadata or {}
    step = node.promptStep
    router = node.routerSettings
    return {
        "type": node.type,
        "provider": ms.provider if ms else None,
        "model": ms.model if ms else None,
        "system prompt": ms.systemPrompt if ms else None,
        "temperature": ms.temperature if ms else None,
        "role": meta.get("role"),
        "instructions": meta.get("instructions") or (step.instructions if step else None)
        or (router.instructions if router else None),
        "objective": step.objective if step else None,
    }


def _nodes_by_name(cfg: AgentConfiguration) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n in sorted(cfg.nodes, key=lambda n: n.order):
        name, k = n.name, 2
        while name in out:
            name, k = f"{n.name} ({k})", k + 1
        out[name] = n
    return out


def config_changes(a: BatchRun, b: BatchRun, ca: AgentConfiguration | None,
                   cb: AgentConfiguration | None) -> list[dict[str, Any]]:
    """Human-readable differences between the two runs' configuration snapshots."""
    if ca is None and cb is None:
        return []
    changes: list[dict[str, Any]] = []

    def add(what: str, before: Any, after: Any) -> None:
        before, after = _s(before), _s(after)
        if before != after:
            changes.append({"what": what, "before": before, "after": after})

    if a.configuration_id != b.configuration_id:
        add("Configuration", a.configuration_name, b.configuration_name)
    add("Architecture", arch_name(ca.architecture if ca else a.architecture),
        arch_name(cb.architecture if cb else b.architecture))
    if ca is None or cb is None:
        # only one snapshot saved: compare what the runs themselves record
        add("Models", ", ".join(a.models), ", ".join(b.models))
        return changes

    na, nb = _nodes_by_name(ca), _nodes_by_name(cb)
    for name in na:
        if name not in nb:
            changes.append({"what": "Node removed", "before": name, "after": None})
    for name in nb:
        if name not in na:
            changes.append({"what": "Node added", "before": None, "after": name})
    for name in na:
        if name not in nb:
            continue
        fa, fb = _node_fields(na[name]), _node_fields(nb[name])
        for field in fa:
            add(f"{name} {field}", fa[field], fb[field])
    add("Layers", len(ca.layers), len(cb.layers))
    return changes


# ---- diff -----------------------------------------------------------------------------


class LabError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _first_graded(item: BatchItem):
    return next((x for x in item.attempts if x.status in ("passed", "failed")), None)


def _mean_latency(item: BatchItem) -> float | None:
    graded = [x.latency_sec for x in item.attempts if x.status in ("passed", "failed")]
    return statistics.fmean(graded) if graded else None


def _rel(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or a == 0:
        return None
    return (b - a) / a


def _paired(sa: overview.Scores, sb: overview.Scores, shared: list[str]) -> tuple[str, int | None, float | None]:
    """Paired test of b against a on the shared questions, as overview.compare:
    (verdict, more questions to settle it, roughly what they would cost)."""
    n = len(shared)
    if n < MIN_DIFF_SHARED:
        return "not-comparable", None, None
    diffs = [sb[t][0] - sa[t][0] for t in shared]
    mean = statistics.fmean(diffs)
    sd = statistics.stdev(diffs) if n > 1 else 0.0
    se = sd / math.sqrt(n)
    if mean == 0:
        return "no-change", None, None
    if se == 0 or abs(mean) > 1.96 * se:
        return "real", None, None
    more = max(0, math.ceil((1.96 * sd / abs(mean)) ** 2) - n)
    cost = sum(sa[t][1] for t in shared) + sum(sb[t][1] for t in shared)
    return "too-close", more, (round(more * cost / n, 4) if more else None)


def diff(a: BatchRun, b: BatchRun) -> dict[str, Any]:
    """Run A (before) vs run B (after) on the questions both graded. Raises LabError."""
    if a.benchmark_id != b.benchmark_id:
        raise LabError(
            f"These runs are on different tasks ({task_name(a.benchmark_id)} and {task_name(b.benchmark_id)}), "
            "so they can't be compared question by question."
        )
    sa, sb = overview._question_scores(a), overview._question_scores(b)
    shared = [t for t in sa if t in sb]
    n = len(shared)
    comparable = n >= MIN_DIFF_SHARED

    acc_a = statistics.fmean(sa[t][0] for t in shared) if n else None
    acc_b = statistics.fmean(sb[t][0] for t in shared) if n else None
    cost_a = sum(sa[t][1] for t in shared)
    cost_b = sum(sb[t][1] for t in shared)
    right_a = sum(sa[t][0] for t in shared)
    right_b = sum(sb[t][0] for t in shared)
    cpc_a = cost_a / right_a if right_a else None
    cpc_b = cost_b / right_b if right_b else None
    lat_a = [v for t in shared if (v := _mean_latency(sa[t][2])) is not None]
    lat_b = [v for t in shared if (v := _mean_latency(sb[t][2])) is not None]
    time_a = statistics.fmean(lat_a) if lat_a else None
    time_b = statistics.fmean(lat_b) if lat_b else None

    verdict, more, settle_cost = _paired(sa, sb, shared)

    def flip(t: str) -> dict[str, Any]:
        ia, ib = sa[t][2], sb[t][2]
        fa, fb = _first_graded(ia), _first_graded(ib)
        return {
            "task_id": t,
            "question": ia.question,
            "a_score": round(sa[t][0], 4),
            "b_score": round(sb[t][0], 4),
            "a_answer": fa.scored_answer if fa else ia.scored_answer,
            "b_answer": fb.scored_answer if fb else ib.scored_answer,
            "a_run_id": (fa.run_id if fa else None) or ia.run_id,
            "b_run_id": (fb.run_id if fb else None) or ib.run_id,
        }

    fixed = sorted((t for t in shared if sb[t][0] > sa[t][0]), key=lambda t: -(sb[t][0] - sa[t][0]))
    broke = sorted((t for t in shared if sb[t][0] < sa[t][0]), key=lambda t: -(sa[t][0] - sb[t][0]))
    same = [t for t in shared if sb[t][0] == sa[t][0]]
    still_right = sum(1 for t in same if sa[t][0] >= 1)

    changes = config_changes(a, b, a.configuration, b.configuration)
    same_setup = setup_key(a) == setup_key(b)
    if not changes and not same_setup:
        # Nothing in the saved configuration differs, but the runs did not run the same thing:
        # the system prompt the app sent (or the mode) changed between them
        if _sent_prompt(a) != _sent_prompt(b):
            changes.append({"what": "System prompt sent", "before": "earlier version", "after": "newer version"})
        else:
            changes.append({"what": "Run settings", "before": a.mode, "after": b.mode})
    return {
        "a": run_point(a),
        "b": run_point(b),
        "shared": n,
        "comparable": comparable,
        "accuracy": {
            "a": acc_a,
            "b": acc_b,
            "points": (acc_b - acc_a) * 100 if n else None,
            "relative": _rel(acc_a, acc_b),
        },
        "cost_per_correct": {"a": cpc_a, "b": cpc_b, "relative": _rel(cpc_a, cpc_b)},
        "time_per_question": {
            "a": time_a,
            "b": time_b,
            "relative": _rel(time_a, time_b),
            "seconds": time_b - time_a if time_a is not None and time_b is not None else None,
        },
        "verdict": verdict,
        "more_questions": more,
        "cost_to_settle_usd": settle_cost,
        "fixed": [flip(t) for t in fixed[:MAX_FLIPS]],
        "broke": [flip(t) for t in broke[:MAX_FLIPS]],
        "still_wrong": len(same) - still_right,
        "still_right": still_right,
        "changes": changes,
        "same_config": same_setup,
    }


# ---- a chosen set of runs ---------------------------------------------------------------

MAX_SET = 12


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson interval for k right of n, as the Compare page draws it. FAB's partial
    credit passes its summed score as k, which makes the interval approximate there."""
    if not n:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def run_set(chosen: list[BatchRun]) -> dict[str, Any]:
    """Only these runs, scored on the questions every one of them graded (paired, as `diff`).

    Per run: accuracy with a 95% Wilson interval, cost per correct answer, median and p95
    time per question, and n. The best is the most accurate (then the cheapest per correct
    answer); its lead over each other run is the Lab's paired too-close-to-call test.
    Raises LabError.
    """
    from app.batches import _percentile  # here, not at import: batches imports this module's peers

    if len(chosen) < 2:
        raise LabError("Pick at least two runs to compare.")
    if len(chosen) > MAX_SET:
        raise LabError(f"Pick at most {MAX_SET} runs to compare.")
    if len({b.id for b in chosen}) != len(chosen):
        raise LabError("The same run is picked twice.")
    tasks = dict.fromkeys(b.benchmark_id for b in chosen)
    if len(tasks) > 1:
        raise LabError(
            "These runs are on different tasks (" + ", ".join(task_name(t) for t in tasks)
            + "), so they can't be compared question by question."
        )
    scores = {b.id: overview._question_scores(b) for b in chosen}
    first = scores[chosen[0].id]
    shared = [t for t in first if all(t in scores[b.id] for b in chosen)]
    n = len(shared)
    comparable = n >= MIN_DIFF_SHARED

    rows = []
    for b in chosen:
        sc = scores[b.id]
        right = sum(sc[t][0] for t in shared)
        cost = sum(sc[t][1] for t in shared)
        lat = [v for t in shared if (v := _mean_latency(sc[t][2])) is not None]
        acc = right / n if n else None
        low, high = wilson(right, n) if n else (None, None)
        rows.append({
            **run_point(b),
            "ran_by": b.ran_by,
            # the figures on the shared questions; the run's own figures stay under run_*
            "run_accuracy": accuracy(b),
            "run_cost_per_correct_usd": b.summary.cost_per_pass_usd,
            "run_questions": b.size,
            "accuracy": acc,
            "accuracy_low": low,
            "accuracy_high": high,
            "cost_per_correct_usd": cost / right if right else None,
            "cost_usd": cost,
            "time_median_sec": _percentile(lat, 0.5) if lat else None,
            "time_p95_sec": _percentile(lat, 0.95) if lat else None,
            "time_per_question_sec": statistics.fmean(lat) if lat else None,
            "n": n,
            "verdict": None,
            "more_questions": None,
            "cost_to_settle_usd": None,
        })

    best = None
    if n:
        best = min(rows, key=lambda r: (-(r["accuracy"] or 0), r["cost_per_correct_usd"] or math.inf))
        for r in rows:
            if r is best:
                continue
            # the best run's lead over this one, paired as the Lab pairs two runs (this run before, the best after)
            verdict, more, settle = _paired(scores[r["batch_id"]], scores[best["batch_id"]], shared)
            r.update(verdict=verdict, more_questions=more, cost_to_settle_usd=settle)
    rows.sort(key=lambda r: (r is not best, -(r["accuracy"] or 0), r["cost_per_correct_usd"] or math.inf))

    others = [r for r in rows if r is not best]
    runner_up = others[0] if others and best else None
    tied = [r["batch_id"] for r in others if r["verdict"] in ("too-close", "no-change")]
    if not best or not comparable:
        lead = "not-comparable"
    elif not tied:
        lead = "real"  # ahead of every other run by more than luck
    elif all(r["verdict"] == "no-change" for r in others):
        lead = "no-change"
    else:
        lead = "too-close"
    return {
        "benchmark_id": chosen[0].benchmark_id,
        "shared": n,
        "comparable": comparable,
        "runs": rows,
        "best": best["batch_id"] if best else None,
        "runner_up": runner_up["batch_id"] if runner_up else None,
        "lead": lead,
        # runs the best is not clearly ahead of
        "tied_with_best": tied,
    }
