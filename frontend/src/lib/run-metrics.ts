/*
 * Every metric a chart can put on an axis, in plain words, with how to read it and which way is
 * better. The values come from the backend's run points (app/lab.py chart_metrics).
 */

import type { LabRunPoint } from "@/lib/api"

export type MetricKey =
  | "accuracy"
  | "cost_per_correct_usd"
  | "cost_per_question_usd"
  | "cost_usd"
  | "time_per_question_sec"
  | "time_p50_sec"
  | "time_p95_sec"
  | "right_every_pass"
  | "same_result_every_pass"
  | "error_rate"
  | "tokens_per_question"
  | "llm_calls_per_question"
  | "tool_calls_per_question"
  | "questions"
  | "agents"
  | "created_at"

type Unit = "pct" | "usd" | "sec" | "count" | "date"

export type Metric = {
  key: MetricKey
  /** Axis and menu name */
  label: string
  /** Which way is better, for targets and ranking; null when neither is */
  better: "higher" | "lower" | null
  unit: Unit
  group: string
  /** Shown on hover in the menu */
  tip: string
}

export const METRICS: Metric[] = [
  { key: "accuracy", label: "Accuracy", better: "higher", unit: "pct", group: "Results", tip: "Share of questions answered right. Partial Credit on Finance research." },
  { key: "right_every_pass", label: "Right every pass", better: "higher", unit: "pct", group: "Results", tip: "Questions answered right on every pass. Only for runs with more than one pass." },
  { key: "same_result_every_pass", label: "Same result every pass", better: "higher", unit: "pct", group: "Results", tip: "Questions that came out the same (right or wrong) on every pass. Only for runs with more than one pass." },
  { key: "error_rate", label: "Questions that didn't run", better: "lower", unit: "pct", group: "Results", tip: "Questions that ended in an error instead of an answer." },
  { key: "cost_per_correct_usd", label: "Cost per correct answer", better: "lower", unit: "usd", group: "Cost", tip: "Total cost divided by correct answers. Blank when nothing was right." },
  { key: "cost_per_question_usd", label: "Cost per question", better: "lower", unit: "usd", group: "Cost", tip: "Total cost divided by questions run, right or wrong." },
  { key: "cost_usd", label: "Total cost", better: "lower", unit: "usd", group: "Cost", tip: "Everything the run spent." },
  { key: "time_per_question_sec", label: "Average time per question", better: "lower", unit: "sec", group: "Speed", tip: "Mean time to answer one question." },
  { key: "time_p50_sec", label: "Typical time per question", better: "lower", unit: "sec", group: "Speed", tip: "Median time to answer one question." },
  { key: "time_p95_sec", label: "Slowest tenth", better: "lower", unit: "sec", group: "Speed", tip: "95th percentile: 1 in 20 questions took longer than this." },
  { key: "tokens_per_question", label: "Tokens per question", better: "lower", unit: "count", group: "Effort", tip: "Input and output tokens, averaged per question." },
  { key: "llm_calls_per_question", label: "Model calls per question", better: "lower", unit: "count", group: "Effort", tip: "Requests to a model, averaged per question." },
  { key: "tool_calls_per_question", label: "Tool calls per question", better: null, unit: "count", group: "Effort", tip: "Tool uses (calculator, filing search, store tools), averaged per question." },
  { key: "questions", label: "Questions in the run", better: null, unit: "count", group: "Run", tip: "How many questions the run covered." },
  { key: "agents", label: "Models in the setup", better: null, unit: "count", group: "Run", tip: "Model steps in the configuration, router included." },
  { key: "created_at", label: "Date run", better: null, unit: "date", group: "Run", tip: "When the run started." },
]

const BY_KEY = Object.fromEntries(METRICS.map((m) => [m.key, m])) as Record<MetricKey, Metric>
export const metric = (key: MetricKey) => BY_KEY[key]
export const isMetricKey = (v: string | null | undefined): v is MetricKey => !!v && v in BY_KEY

/** FAB's accuracy is Partial Credit; everywhere else it is the pass rate. */
export function metricLabel(key: MetricKey, bench?: string) {
  if (key === "accuracy" && bench === "fab") return "Partial credit"
  return BY_KEY[key].label
}

/** A run's value on a metric, or null when it has none (dates become milliseconds). */
export function value(r: LabRunPoint, key: MetricKey): number | null {
  if (key === "created_at") {
    const t = Date.parse(r.created_at)
    return Number.isFinite(t) ? t : null
  }
  const v = (r as unknown as Record<string, unknown>)[key]
  return typeof v === "number" && Number.isFinite(v) ? v : null
}

const sig = (v: number, digits = 2) => Number(v.toPrecision(digits))

/** A value as shown in labels and tips. */
export function fmt(key: MetricKey, v: number | null | undefined): string {
  if (v == null) return "—"
  const unit = BY_KEY[key].unit
  if (unit === "pct") return `${(v * 100).toFixed(v >= 0.995 || v === 0 ? 0 : 1)}%`
  if (unit === "usd") return v === 0 ? "$0" : v >= 100 ? `$${Math.round(v)}` : `$${sig(v)}`
  if (unit === "sec") return v >= 120 ? `${(v / 60).toFixed(1)}m` : v >= 10 ? `${Math.round(v)}s` : `${v.toFixed(1)}s`
  if (unit === "date") return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(new Date(v))
  if (v >= 10000) return `${sig(v / 1000, 3)}k`
  return v >= 100 || Number.isInteger(v) ? `${Math.round(v)}` : v.toFixed(1)
}

/** Tick labels: shorter than fmt where it helps. */
export function tick(key: MetricKey, v: number): string {
  const unit = BY_KEY[key].unit
  if (unit === "pct") return `${Math.round(v * 100)}%`
  return fmt(key, v)
}

/** Percentages run 0–100%; money, time and counts spread over orders of magnitude often. */
export const isPct = (key: MetricKey) => BY_KEY[key].unit === "pct"
export const canLog = (key: MetricKey) => ["usd", "sec", "count"].includes(BY_KEY[key].unit)

/* ── Groups: what a chart can highlight or filter by ──────────────────────────────── */

export type GroupKey = "kind" | "model" | "person" | "architecture"

export const GROUPS: { key: GroupKey; label: string }[] = [
  { key: "kind", label: "Single or multi-agent" },
  { key: "architecture", label: "Architecture" },
  { key: "model", label: "Model" },
  { key: "person", label: "Ran by" },
]

/** The values a run has for a group (a run with two models is in both model groups). */
export function groupValues(r: LabRunPoint, g: GroupKey): string[] {
  if (g === "kind") return [r.architecture === "single-agent" ? "Single agent" : "Multi-agent"]
  if (g === "architecture") return [r.architecture_name || r.architecture]
  if (g === "model") return r.models.length ? r.models : ["unknown model"]
  return [r.ran_by || "unknown"]
}

/** Every value of a group present in these runs, most common first. */
export function groupOptions(runs: LabRunPoint[], g: GroupKey): string[] {
  const counts = new Map<string, number>()
  for (const r of runs) for (const v of groupValues(r, g)) counts.set(v, (counts.get(v) ?? 0) + 1)
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([v]) => v)
}

/** Each configuration's newest complete run, else its newest run: one dot per setup. */
export function latestPerSetup(runs: LabRunPoint[]): LabRunPoint[] {
  const best = new Map<string, LabRunPoint>()
  for (const r of runs) {
    const cur = best.get(r.configuration_id)
    const better = !cur || (r.complete && !cur.complete) || (r.complete === cur.complete && r.created_at > cur.created_at)
    if (better) best.set(r.configuration_id, r)
  }
  return [...best.values()]
}
