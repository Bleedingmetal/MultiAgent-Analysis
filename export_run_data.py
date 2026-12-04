#!/usr/bin/env python3
"""Export one team member's batch runs to exports/<name>_runs.csv.

Reads shared-runs/<name>/batches/*.json (the summary of each run). The matching
.runs.jsonl is read only for consistency, which is not stored on the batch JSON.
Reliability (pass^3) comes from the graded attempts already on the batch.

Formulas match backend/app/metrics.py: pass^k, pairwise output agreement, and
(normalised Levenshtein + Jaccard) / 2 for the execution path. A missing metric
is left blank. Nothing here is written back to the run files.
"""

from __future__ import annotations

import csv
import json
import math
import re
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

K = 3
OUTPUT_WEIGHT = 0.70
EXECUTION_WEIGHT = 0.30
RELATIVE_TOLERANCE = 0.01
ABSOLUTE_TOLERANCE = 1e-4

ROOT = Path(__file__).resolve().parent
DATA_DIR_NAMES = ("shared-runs", "share_runs")

COLUMNS = [
    "Configuration name",
    "Benchmark",
    "Model",
    "Provider",
    "Agent architecture",
    "Accuracy",
    "Latency (seconds)",
    "Cost (USD)",
    "Cost per success (USD)",
    "Consistency",
    "Output consistency",
    "Execution consistency",
    "Reliability (pass^3)",
    "Number of tasks",
    "Run ID",
    "Run date",
]

OPERATIONS = {
    "add", "subtract", "multiply", "divide", "exp", "greater",
    "table_sum", "table_average", "table_max", "table_min",
}
_CALL_RE = re.compile(r"([A-Za-z][\w-]*)\s*\((.*)\)", re.DOTALL)
_DECLINED = re.compile(
    r"(not\s+determinable|cannot\s+be\s+determined|can't\s+be\s+determined|insufficient|^n/?a\b|^none\b)",
    re.I,
)
_NUMBER = re.compile(r"[-+]?(?:\d[\d,]*)(?:\.\d+)?")
_SCALES = (
    (re.compile(r"\bbillions?\b", re.I), 1e9),
    (re.compile(r"\bmillions?\b", re.I), 1e6),
    (re.compile(r"\bthousands?\b", re.I), 1e3),
)


def main() -> int:
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        print("Usage: python export_run_data.py <team-member-folder>", file=sys.stderr)
        return 2
    name = sys.argv[1].strip()
    if "/" in name or "\\" in name or name in {".", ".."}:
        print(f"Error: {name!r} is not a folder name.", file=sys.stderr)
        return 1

    data_root = next((ROOT / n for n in DATA_DIR_NAMES if (ROOT / n).is_dir()), None)
    if data_root is None:
        print("Error: no shared-runs directory next to this script.", file=sys.stderr)
        return 1

    folder = resolve_member(data_root, name)
    if folder is None:
        available = sorted(p.name for p in data_root.iterdir() if p.is_dir())
        print(f"Error: no team member folder {name!r} in {data_root.name}/.", file=sys.stderr)
        if available:
            print("Available folders:", file=sys.stderr)
            for item in available:
                print(f"  {item}", file=sys.stderr)
        else:
            print("No team member folders found.", file=sys.stderr)
        return 1

    batches_dir = folder / "batches"
    if not batches_dir.is_dir():
        print(f"Error: {folder.name} has no batches folder.", file=sys.stderr)
        return 1

    rows, skipped = collect(batches_dir)
    out_dir = ROOT / "exports"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / f"{name}_runs.csv"
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Processed {len(rows)} run{'s' if len(rows) != 1 else ''}.")
    if skipped:
        print(f"Skipped {len(skipped)} file{'s' if len(skipped) != 1 else ''}:")
        for path, reason in skipped:
            print(f"  {path}: {reason}")
    else:
        print("Skipped 0 files.")
    print(f"Wrote {out_path}")
    return 0


def resolve_member(data_root: Path, name: str) -> Path | None:
    exact = data_root / name
    if exact.is_dir():
        return exact
    folded = name.casefold()
    matches = [p for p in data_root.iterdir() if p.is_dir() and p.name.casefold() == folded]
    if len(matches) == 1:
        return matches[0]
    return None


def collect(batches_dir: Path) -> tuple[list[dict[str, str]], list[tuple[str, str]]]:
    rows: list[dict[str, str]] = []
    skipped: list[tuple[str, str]] = []
    seen: set[str] = set()
    for path in sorted(batches_dir.rglob("*.json")):
        if path.name.endswith(".runs.json"):
            continue
        try:
            batch = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            skipped.append((str(path), f"could not read ({exc.__class__.__name__})"))
            continue
        if not isinstance(batch, dict) or not batch.get("id") or not isinstance(batch.get("summary"), dict):
            skipped.append((str(path), "not a batch run"))
            continue
        run_id = str(batch["id"])
        if run_id in seen:
            skipped.append((str(path), f"duplicate of {run_id}"))
            continue
        seen.add(run_id)
        traces = load_traces(path.with_name(path.stem + ".runs.jsonl"))
        rows.append(to_row(batch, traces))
    rows.sort(key=lambda row: (row["Run date"], row["Run ID"]))
    return rows, skipped


def load_traces(path: Path) -> dict[str, list[dict]]:
    """Completed executions from the JSONL, grouped by task. Empty if there is no file."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    if not path.is_file():
        return grouped
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                run = json.loads(line)
            except json.JSONDecodeError:
                continue
            if run.get("status") != "completed" or not run.get("task_id"):
                continue
            grouped[str(run["task_id"])].append(compact_trace(run))
    return grouped


def compact_trace(run: dict) -> dict:
    benchmark = run.get("benchmark_id") or ""
    answer = run.get("answer") or ""
    return {
        "benchmark": benchmark,
        "output": output_of(benchmark, answer, run.get("db_changes"), run.get("evaluation")),
        "path": path_of(benchmark, answer, run.get("steps")),
    }


def to_row(batch: dict, traces: dict[str, list[dict]]) -> dict[str, str]:
    summary = batch.get("summary") or {}
    config = batch.get("configuration") if isinstance(batch.get("configuration"), dict) else {}
    name = (config.get("name") or "").strip() or batch.get("configuration_name") or ""
    models = [str(m) for m in (batch.get("models") or []) if m]
    accuracy = summary.get("mean_score")
    if accuracy is None:
        accuracy = summary.get("pass_rate")
    output, execution, combined = consistency(traces)
    return {
        "Configuration name": name,
        "Benchmark": str(batch.get("benchmark_id") or ""),
        "Model": ", ".join(models),
        "Provider": providers(models),
        "Agent architecture": str(batch.get("architecture") or ""),
        "Accuracy": number(accuracy),
        "Latency (seconds)": number(summary.get("p50_latency_sec")),
        "Cost (USD)": number(summary.get("cost_usd")),
        "Cost per success (USD)": number(summary.get("cost_per_pass_usd")),
        "Consistency": number(combined),
        "Output consistency": number(output),
        "Execution consistency": number(execution),
        "Reliability (pass^3)": number(reliability(batch)),
        "Number of tasks": number(batch.get("size") if batch.get("size") is not None else summary.get("total")),
        "Run ID": str(batch.get("id") or ""),
        "Run date": str(batch.get("created_at") or ""),
    }


def providers(models: list[str]) -> str:
    found: list[str] = []
    for model in models:
        name = model.lower()
        if name.startswith("claude"):
            provider = "anthropic"
        elif name.startswith("gemini"):
            provider = "google"
        elif name.startswith("gpt") or re.match(r"o\d", name):
            provider = "openai"
        else:
            provider = ""
        if provider and provider not in found:
            found.append(provider)
    return ", ".join(found)


def number(value) -> str:
    """Blank when the metric was not computed. A real zero stays zero."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return ""
        # Shortest text that reads back as the same value.
        return json.dumps(value)
    if isinstance(value, int):
        return str(value)
    return ""


# ---- reliability: pass^k over this run's own graded attempts -------------------------


def reliability(batch: dict, k: int = K) -> float | None:
    by_task: dict[str, list[bool]] = defaultdict(list)
    for item in batch.get("items") or []:
        task = str(item.get("task_id") or item.get("index"))
        for attempt in item.get("attempts") or []:
            if attempt.get("status") not in ("passed", "failed"):
                continue
            success = attempt.get("success")
            by_task[task].append(bool(success) if isinstance(success, bool) else attempt["status"] == "passed")
    scores = []
    for outcomes in by_task.values():
        value = pass_hat_k(sum(outcomes), len(outcomes), k)
        if value is not None:
            scores.append(value)
    if not scores:
        return None
    return sum(scores) / len(scores)


def pass_hat_k(successes: int, attempts: int, k: int) -> float | None:
    if attempts < k or k < 1:
        return None
    return math.comb(successes, k) / math.comb(attempts, k)


# ---- consistency: mean over tasks, then 0.70 / 0.30 ----------------------------------


def consistency(traces: dict[str, list[dict]]) -> tuple[float | None, float | None, float | None]:
    outputs: list[float] = []
    executions: list[float] = []
    for runs in traces.values():
        output = output_consistency(runs)
        if output is None:
            continue
        outputs.append(output)
        execution = execution_consistency(runs)
        if execution is not None:
            executions.append(execution)
    output = sum(outputs) / len(outputs) if outputs else None
    execution = sum(executions) / len(executions) if executions else None
    combined = (
        OUTPUT_WEIGHT * output + EXECUTION_WEIGHT * execution
        if output is not None and execution is not None
        else None
    )
    return output, execution, combined


def output_consistency(runs: list[dict]) -> float | None:
    outputs = [run["output"] for run in runs if run.get("output") is not None]
    if len(outputs) < 2:
        return None
    agree = outputs_agree if runs[0]["benchmark"] == "finqa" else lambda a, b: a == b
    pairs = list(combinations(outputs, 2))
    return sum(1.0 if agree(a, b) else 0.0 for a, b in pairs) / len(pairs)


def execution_consistency(runs: list[dict]) -> float | None:
    paths = [run["path"] for run in runs if run.get("path")]
    if len(paths) < 2:
        return None
    scores = []
    for left, right in combinations(paths, 2):
        sequence = sequence_similarity(left, right)
        arguments = argument_similarity(left, right)
        scores.append(sequence if arguments is None else (sequence + arguments) / 2)
    return sum(scores) / len(scores)


def sequence_similarity(left: list, right: list) -> float:
    longest = max(len(left), len(right))
    if longest == 0:
        return 1.0
    return 1.0 - levenshtein([c[0] for c in left], [c[0] for c in right]) / longest


def argument_similarity(left: list, right: list) -> float | None:
    aligned = min(len(left), len(right))
    if aligned == 0:
        return None
    total = 0.0
    for (name_a, args_a), (name_b, args_b) in zip(left[:aligned], right[:aligned]):
        if name_a != name_b:
            continue
        union = args_a | args_b
        total += 1.0 if not union else len(args_a & args_b) / len(union)
    return total / aligned


def levenshtein(left: list[str], right: list[str]) -> int:
    previous = list(range(len(right) + 1))
    for i, x in enumerate(left, 1):
        current = [i]
        for j, y in enumerate(right, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


# ---- what an attempt produced, and the path it took ----------------------------------


def output_of(benchmark: str, answer: str, db_changes, evaluation) -> object | None:
    if benchmark == "finqa":
        return finqa_output(answer)
    if benchmark == "fab":
        criteria = (evaluation or {}).get("criteria") if isinstance(evaluation, dict) else None
        if not criteria:
            return None
        return frozenset(c.get("id") for c in criteria if c.get("passed"))
    if not isinstance(db_changes, list):
        return None
    return frozenset(
        json.dumps(
            {"path": c.get("path"), "change": c.get("change"), "to": c.get("to", c.get("value"))},
            sort_keys=True,
            default=str,
        )
        for c in db_changes
        if isinstance(c, dict)
    )


def path_of(benchmark: str, answer: str, steps) -> list | None:
    if benchmark == "finqa":
        return finqa_path(answer)
    return tool_path(steps)


def tool_path(steps) -> list | None:
    calls = []
    for step in steps or []:
        for call in step.get("tool_calls") or []:
            if not isinstance(call, dict) or not call.get("name"):
                continue
            args = call.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"value": args}
            if not isinstance(args, dict):
                args = {"value": args}
            calls.append((
                str(call["name"]),
                frozenset((str(k), json.dumps(v, sort_keys=True, default=str)) for k, v in args.items()),
            ))
    return calls or None


def finqa_output(answer: str):
    span = final_span(answer)
    lowered = span.strip().lower()
    if lowered in {"yes", "no"}:
        return ("yes_no", lowered)
    parsed = parse_quantity(span)
    if parsed is not None:
        return ("number", parsed)
    if _DECLINED.search(span or ""):
        return ("declined",)
    text = re.sub(r"\s+", " ", lowered)
    return ("text", text) if text else None


def outputs_agree(left, right) -> bool:
    if left[0] != right[0]:
        return False
    if left[0] == "number":
        return any(
            numeric_match(x, y) and numeric_match(y, x)
            for x in left[1]
            for y in right[1]
        )
    return left == right


def numeric_match(expected: float, candidate: float) -> bool:
    tolerance = max(ABSOLUTE_TOLERANCE, abs(expected) * RELATIVE_TOLERANCE)
    return abs(expected - candidate) <= tolerance


def final_span(text: str) -> str:
    raw = re.sub(r"\*\*|__", "", text or "")
    raw = re.sub(r"(?m)^\s*#+\s*", "", raw).strip()
    marked = list(re.finditer(r"(?im)^(?:final\s*answer|answer)\s*:\s*(.+)\s*$", raw))
    if marked:
        return marked[-1].group(1).strip().rstrip(".")
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    return lines[-1].rstrip(".") if lines else ""


def parse_quantity(span: str) -> tuple[float, ...] | None:
    cleaned = span.strip().replace("−", "-").replace("–", "-")
    cleaned = re.sub(r"^(?:approximately|approx\.?|about|around|roughly|nearly|~|≈)\s*", "", cleaned, flags=re.I)
    match = _NUMBER.search(cleaned.replace(",", ""))
    if not match:
        return None
    try:
        value = float(match.group(0))
    except ValueError:
        return None
    scale = 1.0
    for pattern, factor in _SCALES:
        if pattern.search(cleaned):
            scale = factor
            break
    is_percent = "%" in cleaned
    candidates = [value * scale]
    if is_percent:
        candidates.append(value / 100.0 * scale)
    if scale != 1.0:
        candidates.append(value)
    return tuple(candidates)


def finqa_path(answer: str) -> list | None:
    program = extract_program(answer)
    if not program:
        return None
    try:
        calls = parse_program(program)
    except ValueError:
        return None
    if len(calls) > 1 and is_percent_conversion(calls[-1]):
        calls = calls[:-1]
    return [
        (op, frozenset((str(i), operand(arg)) for i, arg in enumerate(args)))
        for op, args in calls
    ] or None


def extract_program(text: str) -> str | None:
    match = re.search(r"(?im)^\s*(?:finqa\s+)?program\s*:\s*`?(.+?)`?\s*$", text)
    if not match:
        return None
    program = match.group(1).strip().strip("`")
    program = re.sub(r"\)\s+\([^()]*\)\s*\.?$", ")", program)
    return program or None


def is_percent_conversion(call: tuple[str, list[str]]) -> bool:
    operation, arguments = call
    return operation == "multiply" and len(arguments) == 2 and "const_100" in [a.strip().lower() for a in arguments]


def operand(text: str) -> str:
    raw = text.strip().lower()
    try:
        return f"{float(raw.replace(',', '').replace('$', '')):.6g}"
    except ValueError:
        return raw


def parse_program(program: str) -> list[tuple[str, list[str]]]:
    """FinQA program steps, nested calls flattened the same way as the app."""
    top = split_top_level(program.strip().strip("`"))
    if not top:
        raise ValueError("empty")
    calls: list[tuple[str, list[str]]] = []
    position: dict[int, int] = {}

    def emit(raw_call: str) -> int:
        match = _CALL_RE.fullmatch(raw_call.strip())
        if not match:
            raise ValueError("invalid")
        operation = match.group(1).lower().replace("-", "_")
        if operation not in OPERATIONS:
            raise ValueError("unsupported")
        arguments: list[str] = []
        for part in split_top_level(match.group(2)):
            part = part.strip()
            if _CALL_RE.fullmatch(part) and not operation.startswith("table_"):
                arguments.append(f"#{emit(part)}")
                continue
            ref = re.fullmatch(r"#(\d+)", part)
            if ref and int(ref.group(1)) in position:
                part = f"#{position[int(ref.group(1))]}"
            arguments.append(part)
        calls.append((operation, arguments))
        return len(calls) - 1

    for index, raw_call in enumerate(top):
        position[index] = emit(raw_call)
    return calls


def split_top_level(text: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("unbalanced")
        elif char == "," and depth == 0:
            part = text[start:index].strip()
            if part:
                parts.append(part)
            start = index + 1
    if depth != 0:
        raise ValueError("unbalanced")
    final = text[start:].strip()
    if final:
        parts.append(final)
    return parts


if __name__ == "__main__":
    sys.exit(main())
