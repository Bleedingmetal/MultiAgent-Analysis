"use client"

/*
 * The Lab: find out why a result is bad or surprising, change the setup, and measure what the change
 * did. Task tabs on top; the left column leads with one takeaway (what a chosen change did, or with
 * nothing chosen, the most important problem), one huge number and the cost and accuracy chart; the
 * right column lists the problems to look into. Below the fold: what changed in the setup and which
 * questions the change fixed or broke, then every configuration behind a disclosure.
 *
 * Everything chosen lives in the URL (?benchmark=finqa&a=<before>&b=<after>, the chart's axes x and y,
 * chart=bars, hl, only, since, and target=accuracy:0.9,cost_per_correct_usd:0.01), so a link opens the
 * same view. The target is also kept per viewer in localStorage.
 */

import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type React from "react"
import { ArrowRight, ArrowsLeftRight, CaretRight, CheckCircle, FunnelSimple, ListChecks, XCircle } from "@phosphor-icons/react"

import { pct, secs, usd, when } from "@/components/product/batch-results"
import {
  type LabDiff,
  type LabFlip,
  type LabSteadiness,
  type LabProblem,
  type LabRunPoint,
  benchmarkName,
  getLabDiff,
  getLabSteadiness,
  getLabProblems,
  getLabRuns,
  taskNoun,
} from "@/lib/api"
import {
  GROUPS,
  type GroupKey,
  METRICS,
  type MetricKey,
  canLog,
  fmt,
  groupOptions,
  groupValues,
  isMetricKey,
  isPct,
  latestPerSetup,
  metric,
  metricLabel,
  tick,
  value,
} from "@/lib/run-metrics"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger } from "@/components/ui/select"
import { cn } from "@/lib/utils"
import { CompareLenses, HowThisWorks, MIN_N, arch, btnPrimary, btnQuiet, surface } from "@/views/compare"

const BENCHES = ["finqa", "tau2-retail", "tau-retail", "fab"]
/** Tasks in plain words, as on the Overview. */
const TASK: Record<string, string> = {
  finqa: "Financial calculation",
  "tau2-retail": "Customer service with tools",
  "tau-retail": "Customer service",
  fab: "Finance research",
}
export const task = (id: string) => TASK[id] ?? benchmarkName(id)
const TARGET_KEY = "lab-target"

export const focusRing = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0265ff]/40"
export const link = cn("cursor-pointer rounded-[4px] font-medium text-mm-charge hover:underline", focusRing)
const quietLink = cn("cursor-pointer rounded-[4px] text-mm-dark underline decoration-border underline-offset-4 hover:decoration-foreground", focusRing)
const floating = "rounded-[12px] bg-card shadow-[0_2px_8px_rgba(0,23,53,0.06),0_16px_40px_-16px_rgba(0,23,53,0.2)] dark:ring-1 dark:ring-border"
/** The one ornament: a red tab above each takeaway. */
export const RedTab = () => <span aria-hidden className="block h-1 w-9 rounded-full bg-mm-charge" />
/** Data blue, lifted in dark mode like the text token. */
const blueFill = "fill-[#0265ff] dark:fill-[#5b9bff]"
const blueStroke = "stroke-[#0265ff] dark:stroke-[#5b9bff]"
const redFill = "fill-[#0265ff] dark:fill-[#5b9bff]"
const redStroke = "stroke-[#0265ff] dark:stroke-[#5b9bff]"

/** The map's dots: single-agent runs in light slate, multi-agent in a softer blue than the accent, so
 * the two kinds read apart on either ground; the accent stays for the chosen pair and a highlight. */
const DOT = {
  single: { fill: "fill-[#7b8ba3] dark:fill-[#c3cfdf]", stroke: "stroke-[#7b8ba3] dark:stroke-[#c3cfdf]" },
  multi: { fill: "fill-[#5b8de6] dark:fill-[#86b0ff]", stroke: "stroke-[#5b8de6] dark:stroke-[#86b0ff]" },
  dim: { fill: "fill-[#c9d3df] dark:fill-[#4a5b6e]", stroke: "stroke-[#c9d3df] dark:stroke-[#4a5b6e]" },
}

const isMulti = (r: Pick<LabRunPoint, "architecture">) => r.architecture !== "single-agent"
const archLabel = (r: Pick<LabRunPoint, "architecture">) => (isMulti(r) ? `Multi-agent (${arch(r.architecture).label})` : "Single agent")
const day = (iso: string) => new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(new Date(iso))
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

function plainError(e: unknown) {
  const m = e instanceof Error ? e.message : "Something went wrong"
  return m.replace(/[.!?]$/, "")
}

/** Loads by key; a key change or a retry shows loading again. The fetcher must be stable. */
export function useLoad<T>(key: string | null, fetcher: (key: string) => Promise<T>) {
  const [nonce, setNonce] = useState(0)
  const [state, setState] = useState<{ key: string; data?: T; error?: string } | null>(null)
  const full = key ? `${key}#${nonce}` : null
  useEffect(() => {
    if (!key || !full) return
    let cancelled = false
    fetcher(key)
      .then((data) => !cancelled && setState({ key: full, data }))
      .catch((e) => !cancelled && setState({ key: full, error: plainError(e) }))
    return () => {
      cancelled = true
    }
  }, [key, full, fetcher])
  const current = state && state.key === full ? state : null
  return {
    data: current?.data,
    error: current?.error,
    loading: !!key && !current,
    retry: useCallback(() => setNonce((n) => n + 1), []),
  }
}

const fetchRuns = (bench: string) => getLabRuns(bench)
const fetchProblems = () => getLabProblems()
const fetchSteadiness = (batch: string) => getLabSteadiness(batch)
const fetchDiff = (pair: string) => {
  const [a, b] = pair.split("|")
  return getLabDiff(a, b)
}

/** The "before" for an after run: that configuration's previous run, else the best run of the other architecture. */
function pickBefore(runs: LabRunPoint[], afterId: string) {
  const after = runs.find((r) => r.batch_id === afterId)
  if (!after) return null
  const newestFirst = (x: LabRunPoint, y: LabRunPoint) => y.created_at.localeCompare(x.created_at)
  // Only runs likely to share enough questions: finished, and at least half the after run's size
  const fair = (r: LabRunPoint) => r.batch_id !== afterId && r.complete && r.accuracy != null && r.questions * 2 >= after.questions
  const previous = runs
    .filter((r) => fair(r) && r.configuration_id === after.configuration_id && r.created_at < after.created_at)
    .sort(newestFirst)[0]
  if (previous) return previous.batch_id
  const other = runs
    .filter((r) => fair(r) && isMulti(r) !== isMulti(after))
    .sort((x, y) => Number(y.complete) - Number(x.complete) || (y.accuracy ?? 0) - (x.accuracy ?? 0))[0]
  if (other) return other.batch_id
  return runs.filter((r) => r.batch_id !== afterId).sort(newestFirst)[0]?.batch_id ?? null
}

export default function Lab() {
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const bench = params.get("benchmark") || "finqa"
  const a = params.get("a")
  const b = params.get("b")

  const setParams = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(window.location.search)
      for (const [k, v] of Object.entries(patch)) {
        if (v == null || v === "") next.delete(k)
        else next.set(k, v)
      }
      const qs = next.toString()
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [router, pathname],
  )

  const runs = useLoad(bench, fetchRuns)
  const problems = useLoad("all", fetchProblems)
  const pair = a && b && a !== b ? `${a}|${b}` : null
  const diff = useLoad(pair, fetchDiff)
  const steady = useLoad(pair ? b : null, fetchSteadiness)

  // Only an "after" chosen: pick its "before" for it
  useEffect(() => {
    if (!b || a || !runs.data) return
    const before = pickBefore(runs.data.runs, b)
    if (before) setParams({ a: before })
  }, [a, b, runs.data, setParams])

  const target = useTarget(setParams)
  // What the chart shows lives in the URL too, so a link opens the same chart
  const view = viewFromParams(params)
  const onView = (patch: Partial<ExplorerView>) => setParams(viewToParams({ ...view, ...patch }))
  const [allConfigs, setAllConfigs] = useState(false)

  useEffect(() => {
    document.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.scrollIntoView({ inline: "nearest", block: "nearest" })
  }, [bench])

  function pick(id: string, asBefore: boolean) {
    if (asBefore) {
      if (id === b) setParams({ a: id, b: a })
      else setParams({ a: id })
    } else if (id === a) {
      setParams({ a: b, b: id })
    } else {
      // keep a "before" already chosen; with none, one is picked for this run
      setParams({ b: id })
    }
  }
  const open = (p: LabProblem) => setParams({ benchmark: p.benchmark_id, b: p.batch_id, a: p.other_batch_id })

  const list = runs.data?.runs ?? []
  const allProblems = problems.data?.problems ?? []
  // With nothing chosen, the most important problem (on this task, if it has one) leads on the left and leaves the list
  const lead = pair ? null : allProblems.find((p) => p.benchmark_id === bench) ?? allProblems[0] ?? null
  const rest = lead ? allProblems.filter((p) => p !== lead) : allProblems

  const map = runs.loading ? (
    <div aria-hidden className="h-[240px] animate-pulse rounded-[4px] bg-muted/60 sm:h-[300px]" />
  ) : runs.error ? (
    <ErrorLine what="The runs" message={runs.error} onRetry={runs.retry} />
  ) : !list.length ? (
    <p className="border-t border-border py-8 text-[13px] text-mm-dark">
      No runs on {task(bench)} yet.{" "}
      <Link href="/configurations" className={link}>
        Run a configuration
      </Link>
    </p>
  ) : (
    <ChartExplorer runs={list} bench={bench} view={view} onView={onView} target={target} pair={{ a, b, onPick: pick }} />
  )

  return (
    <div className="mx-auto w-full max-w-[1180px]">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-1 sm:px-6">
        <h2 className="text-[24px] font-semibold tracking-[-0.01em] text-mm-dark">Lab</h2>
      <div role="tablist" aria-label="Task" className="flex max-w-full gap-0.5 overflow-x-auto rounded-full bg-muted p-0.5 [scrollbar-width:none]">
        {BENCHES.map((id) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={id === bench}
            title={benchmarkName(id)}
            onClick={() => id !== bench && setParams({ benchmark: id, a: null, b: null })}
            className={cn(
              "shrink-0 cursor-pointer whitespace-nowrap rounded-full px-3 py-1.5 text-[12px] font-medium transition-colors",
              focusRing,
              id === bench ? "bg-card text-mm-dark shadow-[0_1px_2px_rgba(0,23,53,0.08)]" : "text-muted-foreground hover:text-mm-dark",
            )}
          >
            {task(id)}
          </button>
        ))}
      </div>
      </header>

      <div className={cn("mt-5 grid gap-y-12 px-5 py-6 sm:px-8 sm:py-8 lg:grid-cols-[1.25fr_1fr] lg:gap-x-14", surface)}>
        <section className="min-w-0" aria-label={pair ? "What the change did" : "Where to start"}>
          {pair ? (
            diff.loading ? (
              <LeadSkeleton />
            ) : diff.error ? (
              <ErrorLine what="The comparison" message={diff.error} onRetry={diff.retry} />
            ) : diff.data ? (
              <PairLead d={diff.data} bench={bench} />
            ) : null
          ) : problems.loading ? (
            <LeadSkeleton />
          ) : lead ? (
            <ProblemLead p={lead} onOpen={() => open(lead)} />
          ) : problems.error ? (
            <ErrorLine what="The problems" message={problems.error} onRetry={problems.retry} />
          ) : (
            <div>
              <RedTab />
              <h3 className="mt-3.5 text-[17px] font-semibold text-mm-dark">Nothing to look into yet</h3>
              <p className="mt-2 text-[15px] text-muted-foreground">
                <Link href="/configurations" className={link}>
                  Run a configuration
                </Link>{" "}
                on a task to start.
              </p>
            </div>
          )}

          <PairLine runs={list} loaded={!!runs.data} a={a} b={b} bench={bench} onChange={setParams} />
        </section>

        <aside className="min-w-0" aria-label="Problems to look into">
          <Problems state={problems} items={rest} current={pair} onOpen={open} />
        </aside>

        <section className="min-w-0 border-t border-border pt-8 lg:col-span-2" aria-label="Every run, charted">
          {map}
        </section>
      </div>

      {/* Below the opening row: what changed, and the questions it fixed or broke */}
      {pair && diff.data ? <Evidence d={diff.data} /> : null}
      {pair && diff.data && steady.data ? <Steadiness s={steady.data} bench={bench} /> : null}

      {/* Every configuration's standing, and what has run where */}
      <div className="mt-8 px-1 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
          <button
            type="button"
            onClick={() => setAllConfigs((v) => !v)}
            aria-expanded={allConfigs}
            className={cn("inline-flex cursor-pointer items-center gap-1.5 rounded-[4px] text-[15px] font-semibold text-mm-dark hover:text-[#0265ff] dark:hover:text-[#5b9bff]", focusRing)}
          >
            All configurations
            <CaretRight weight="bold" className={cn("size-3.5 transition-transform duration-200", allConfigs && "rotate-90")} aria-hidden />
          </button>
          <span className="inline-flex items-center gap-5">
            <Link href="/runs" className={cn("text-[13px]", link)} title="Tick runs on the Runs page, then Compare selected">
              Compare a set of runs
            </Link>
            <HowThisWorks benches={BENCHES} className="" />
          </span>
        </div>
      </div>
      {allConfigs ? <CompareLenses className="mt-3" /> : null}
    </div>
  )
}

export function ErrorLine({ what, message, onRetry }: { what: string; message: string; onRetry: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border py-4 text-[13px]">
      <span className="text-mm-dark">
        {what} couldn&rsquo;t load ({message}).
      </span>
      <button type="button" onClick={onRetry} className={cn(btnQuiet, "cursor-pointer", focusRing)}>
        Try again
      </button>
    </div>
  )
}

export function LeadSkeleton() {
  return (
    <div aria-hidden>
      <RedTab />
      <div className="mt-3.5 h-5 w-[min(100%,420px)] animate-pulse rounded bg-muted" />
      <div className="mt-4 h-[64px] w-[260px] animate-pulse rounded bg-muted sm:h-[84px]" />
      <div className="mt-5 h-5 w-[min(100%,300px)] animate-pulse rounded bg-muted" />
    </div>
  )
}

/* ── Target ─────────────────────────────────────────────────────────────── */

/** A threshold per metric, in the metric's own units (rates as fractions). */
export type Target = Partial<Record<MetricKey, number>>

const TARGET_PARAM = "target"

/** "accuracy:0.9,cost_per_correct_usd:0.01" ⇄ { accuracy: 0.9, … } */
function readTarget(text: string | null): Target {
  const out: Target = {}
  for (const part of (text ?? "").split(",")) {
    const [k, v] = part.split(":")
    const n = parseFloat(v)
    if (isMetricKey(k) && Number.isFinite(n)) out[k] = n
  }
  return out
}
const writeTarget = (t: Target) =>
  Object.entries(t)
    .filter(([, v]) => v != null)
    .map(([k, v]) => `${k}:${v}`)
    .join(",")

/** What a target box shows: percent for rates, plain numbers otherwise. */
const toText = (key: MetricKey, v: number | undefined) => (v == null ? "" : isPct(key) ? String(Number((v * 100).toFixed(2))) : String(v))
function fromText(key: MetricKey, text: string): number | null {
  const n = parseFloat(text.replace(/^\$/, ""))
  if (!Number.isFinite(n) || n < 0) return null
  if (isPct(key)) return n > 0 && n <= 100 ? n / 100 : null
  return n > 0 ? n : null
}

/** The target, from the URL first, else this viewer's last one; edits go to both. Older links
 * and saved targets (acc=90&cost=0.01) still open as accuracy and cost per correct answer. */
function useTarget(setParams: (patch: Record<string, string | null>) => void) {
  const params = useSearchParams()
  const [target, setTarget] = useState<Target>(() => {
    const t = readTarget(params.get(TARGET_PARAM))
    const acc = parseFloat(params.get("acc") ?? "")
    const cost = parseFloat(params.get("cost") ?? "")
    if (Number.isFinite(acc) && t.accuracy == null) t.accuracy = acc / 100
    if (Number.isFinite(cost) && t.cost_per_correct_usd == null) t.cost_per_correct_usd = cost
    return t
  })
  const restored = useRef(false)

  useEffect(() => {
    if (restored.current) return
    restored.current = true
    if (Object.keys(target).length) return
    try {
      const raw = JSON.parse(window.localStorage.getItem(TARGET_KEY) ?? "null") as Record<string, unknown> | null
      if (!raw) return
      const saved: Target =
        typeof raw.target === "string"
          ? readTarget(raw.target)
          : {
              ...(raw.acc ? { accuracy: parseFloat(String(raw.acc)) / 100 } : {}),
              ...(raw.cost ? { cost_per_correct_usd: parseFloat(String(raw.cost)) } : {}),
            }
      if (Object.keys(saved).length) {
        setTarget(saved)
        setParams({ [TARGET_PARAM]: writeTarget(saved), acc: null, cost: null })
      }
    } catch {
      /* storage unavailable: no saved target */
    }
  }, [target, setParams])

  const save = (next: Target) => {
    setTarget(next)
    setParams({ [TARGET_PARAM]: writeTarget(next) || null, acc: null, cost: null })
    try {
      window.localStorage.setItem(TARGET_KEY, JSON.stringify({ target: writeTarget(next) }))
    } catch {
      /* storage unavailable: the URL still carries it */
    }
  }
  return {
    value: target,
    set: (key: MetricKey, v: number | null) => {
      const next = { ...target }
      if (v == null) delete next[key]
      else next[key] = v
      save(next)
    },
    clear: (keys: MetricKey[]) => {
      const next = { ...target }
      for (const k of keys) delete next[k]
      save(next)
    },
  }
}

/** "Target: Accuracy at least [90] %, Cost per correct answer at most $[0.01]", for whichever axes are
 * showing and have a better direction. */
function TargetSentence({
  target,
  keys,
  bench,
}: {
  target: ReturnType<typeof useTarget>
  keys: MetricKey[]
  bench: string
}) {
  const input =
    "h-7 rounded-[6px] border border-border bg-card px-1.5 text-right font-data text-[12px] text-mm-dark placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0265ff]/40"
  const axes = keys.filter((k, i) => metric(k).better && keys.indexOf(k) === i)
  const set = axes.some((k) => target.value[k] != null)
  const [open, setOpen] = useState(false)
  const [drafts, setDrafts] = useState<Partial<Record<MetricKey, string>>>({})
  if (!axes.length) return null
  if (!set && !open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className={cn("mt-3 text-[12px]", quietLink)}>
        Set a target
      </button>
    )
  }
  return (
    <p className="mt-3 flex flex-wrap items-center gap-x-1.5 gap-y-2 text-[12px] text-muted-foreground">
      <span>Target:</span>
      {axes.map((k, i) => {
        const m = metric(k)
        const text = drafts[k] ?? toText(k, target.value[k])
        return (
          <span key={k} className="inline-flex items-center gap-1.5">
            {i ? <span>and</span> : null}
            <span>
              {metricLabel(k, bench).toLowerCase()} {m.better === "higher" ? "at least" : "at most"}
            </span>
            <label className="inline-flex items-center gap-1">
              {m.unit === "usd" ? <span aria-hidden>$</span> : null}
              <span className="sr-only">{metricLabel(k, bench)} target</span>
              <input
                inputMode="decimal"
                value={text}
                onChange={(e) => {
                  const t = e.target.value.replace(/[^\d.]/g, "")
                  setDrafts((d) => ({ ...d, [k]: t }))
                  target.set(k, fromText(k, t))
                }}
                placeholder="any"
                autoFocus={!set && i === 0}
                className={cn(input, m.unit === "usd" ? "w-[7ch] min-w-14" : "w-[5.5ch] min-w-12")}
              />
              {m.unit === "pct" ? <span>%</span> : m.unit === "sec" ? <span>s</span> : null}
            </label>
          </span>
        )
      })}
      <button
        type="button"
        onClick={() => {
          target.clear(axes)
          setDrafts({})
          setOpen(false)
        }}
        className={cn("ml-1.5", link)}
      >
        {set ? "Clear" : "Cancel"}
      </button>
    </p>
  )
}

/* ── Chart explorer: choose what to plot ─────────────────────────────────── */

export type ExplorerView = {
  x: MetricKey
  y: MetricKey
  mode: "map" | "bars"
  /** "model:gpt-6-luna": the group shown in the accent colour */
  hl: string | null
  /** Filters, each "group:value" */
  only: string[]
  /** Chosen runs (batch ids): when any are chosen, only those are plotted */
  pick: string[]
  since: "all" | "7" | "30"
  /** One dot per configuration (its latest run) or every run */
  dots: "setup" | "all"
}

export const DEFAULT_VIEW: ExplorerView = {
  x: "cost_per_correct_usd",
  y: "accuracy",
  mode: "map",
  hl: null,
  only: [],
  pick: [],
  since: "all",
  dots: "all",
}

const splitPick = (s: string) => {
  const i = s.indexOf(":")
  return { g: s.slice(0, i) as GroupKey, v: s.slice(i + 1) }
}
const inGroup = (r: LabRunPoint, pick: string) => {
  const { g, v } = splitPick(pick)
  return groupValues(r, g).includes(v)
}

/** The runs a view shows: filtered, and one per setup when asked. */
export function viewRuns(runs: LabRunPoint[], view: ExplorerView): LabRunPoint[] {
  const cutoff = view.since === "all" ? null : Date.now() - Number(view.since) * 86400000
  // Chosen runs are shown exactly as chosen, whatever the filters say
  if (view.pick.length) return runs.filter((r) => view.pick.includes(r.batch_id))
  const kept = runs.filter((r) => view.only.every((o) => inGroup(r, o)) && (cutoff == null || Date.parse(r.created_at) >= cutoff))
  return view.dots === "setup" ? latestPerSetup(kept) : kept
}

/** The ExplorerView kept in the URL (Lab): x, y, chart, hl, only, since, dots. */
export function viewFromParams(params: { get(key: string): string | null }, base: ExplorerView = DEFAULT_VIEW): ExplorerView {
  const x = params.get("x"), y = params.get("y")
  return {
    x: isMetricKey(x) ? x : base.x,
    y: isMetricKey(y) ? y : base.y,
    mode: params.get("chart") === "bars" ? "bars" : base.mode,
    hl: params.get("hl") || base.hl,
    only: params.get("only") ? params.get("only")!.split("|").filter(Boolean) : base.only,
    pick: params.get("runs") ? params.get("runs")!.split(",").filter(Boolean) : base.pick,
    since: (["7", "30"].includes(params.get("since") ?? "") ? params.get("since") : base.since) as ExplorerView["since"],
    dots: params.get("dots") === "setup" ? "setup" : params.get("dots") === "all" ? "all" : base.dots,
  }
}
export function viewToParams(v: ExplorerView, base: ExplorerView = DEFAULT_VIEW): Record<string, string | null> {
  return {
    x: v.x === base.x ? null : v.x,
    y: v.y === base.y ? null : v.y,
    chart: v.mode === "bars" ? "bars" : null,
    hl: v.hl,
    only: v.only.length ? v.only.join("|") : null,
    runs: v.pick.length ? v.pick.join(",") : null,
    since: v.since === "all" ? null : v.since,
    dots: v.dots === base.dots ? null : v.dots,
  }
}

type Choice = { value: string; label: string; group?: string; tip?: string }
/** Base UI's select needs a value for "none"; this stands in for null. */
const NONE = "__none"

/** A themed dropdown for the chart controls: a pill like the Chart/Ranked toggle, and a floating
 * menu in the app's card style (the browser's own menu ignores the theme). */
function ChartSelect({ value, choices, onChange, label, quiet = false }: {
  value: string
  choices: Choice[]
  onChange: (v: string) => void
  label: string
  /** Muted text while showing the "none" choice (nothing, any model…) */
  quiet?: boolean
}) {
  const current = choices.find((c) => c.value === value) ?? choices[0]
  const groups = [...new Set(choices.map((c) => c.group ?? ""))]
  return (
    <Select value={current.value} onValueChange={(v) => v != null && onChange(String(v))}>
      <SelectTrigger
        aria-label={label}
        title={current.tip}
        className={cn(
          "h-7 max-w-[17rem] cursor-pointer gap-1 rounded-full border-0 bg-muted py-0 pr-2 pl-3 text-[12px] font-medium shadow-none hover:bg-muted/70 dark:bg-muted dark:hover:bg-muted/70 [&_svg]:size-3.5",
          quiet && current.value === NONE ? "text-muted-foreground" : "text-mm-dark",
          focusRing,
        )}
      >
        <span className="truncate">{current.label}</span>
      </SelectTrigger>
      <SelectContent
        alignItemWithTrigger={false}
        align="start"
        sideOffset={6}
        className="max-h-[min(24rem,var(--available-height))] w-auto min-w-[12rem] rounded-[12px] bg-card p-1 [scrollbar-width:thin] [scrollbar-color:var(--border)_transparent] shadow-[0_2px_8px_rgba(0,23,53,0.06),0_16px_40px_-16px_rgba(0,23,53,0.25)] ring-1 ring-border"
      >
        {groups.map((g) => (
          <SelectGroup key={g || "_"} className="p-0">
            {g ? <SelectLabel className="px-2.5 pt-2 pb-1 text-[11px] font-medium text-muted-foreground">{g}</SelectLabel> : null}
            {choices
              .filter((c) => (c.group ?? "") === g)
              .map((c) => (
                <SelectItem
                  key={c.value}
                  value={c.value}
                  title={c.tip}
                  className="cursor-pointer rounded-[8px] py-1.5 pr-8 pl-2.5 text-[13px] text-mm-dark focus:bg-muted focus:text-mm-dark data-selected:font-medium data-selected:text-[#0265ff] dark:data-selected:text-[#5b9bff] [&_svg]:text-[#0265ff] dark:[&_svg]:text-[#5b9bff]"
                >
                  {c.label}
                </SelectItem>
              ))}
          </SelectGroup>
        ))}
      </SelectContent>
    </Select>
  )
}

function MetricSelect({ value, onChange, label, bench }: { value: MetricKey; onChange: (k: MetricKey) => void; label: string; bench: string }) {
  const choices = METRICS.map((m) => ({ value: m.key, label: metricLabel(m.key, bench), group: m.group, tip: m.tip }))
  return <ChartSelect value={value} choices={choices} onChange={(v) => onChange(v as MetricKey)} label={label} />
}

function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: [T, string][]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex gap-0.5 rounded-full bg-muted p-0.5">
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          role="radio"
          aria-checked={v === value}
          onClick={() => v !== value && onChange(v)}
          className={cn(
            "cursor-pointer whitespace-nowrap rounded-full px-2.5 py-1 text-[12px] font-medium transition-colors",
            focusRing,
            v === value ? "bg-card text-mm-dark shadow-[0_1px_2px_rgba(0,23,53,0.08)]" : "text-muted-foreground hover:text-mm-dark",
          )}
        >
          {text}
        </button>
      ))}
    </div>
  )
}

/**
 * Pick any two metrics (or one, ranked as bars), highlight a group, narrow to some runs. Used by the
 * Lab (with its before/after pair and target) and the Overview.
 */
export function ChartExplorer({
  runs,
  bench,
  view,
  onView,
  dotsToggle = false,
  target,
  pair,
}: {
  runs: LabRunPoint[]
  bench: string
  view: ExplorerView
  onView: (patch: Partial<ExplorerView>) => void
  /** Offer one-dot-per-setup vs every run */
  dotsToggle?: boolean
  target?: ReturnType<typeof useTarget>
  /** The Lab's before/after pair and what a click on a point does */
  pair?: { a: string | null; b: string | null; onPick: (id: string, asBefore: boolean) => void }
}) {
  const [filtersOpen, setFiltersOpen] = useState(view.only.length > 0 || view.since !== "all")
  const shown = useMemo(() => viewRuns(runs, view), [runs, view])
  const filterGroups = GROUPS.filter((g) => g.key !== "kind")
  const hlOptions = GROUPS.map((g) => ({ g, values: groupOptions(runs, g.key) })).filter((o) => o.values.length > 1)
  const nFilters = view.only.length + (view.since !== "all" ? 1 : 0)

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-2 text-[12px] text-muted-foreground">
        {view.mode === "map" ? (
          <>
            <MetricSelect label="Up the side" value={view.y} onChange={(y) => onView({ y })} bench={bench} />
            <span>by</span>
            <MetricSelect label="Along the bottom" value={view.x} onChange={(x) => onView({ x })} bench={bench} />
            <button
              type="button"
              onClick={() => onView({ x: view.y, y: view.x })}
              className={cn("grid size-7 cursor-pointer place-items-center rounded-full text-muted-foreground hover:bg-muted hover:text-mm-dark", focusRing)}
              title="Swap the axes"
              aria-label="Swap the axes"
            >
              <ArrowsLeftRight className="size-3.5" weight="bold" aria-hidden />
            </button>
          </>
        ) : (
          <>
            <span>Ranked by</span>
            <MetricSelect label="Rank by" value={view.y} onChange={(y) => onView({ y })} bench={bench} />
          </>
        )}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2 text-[12px] text-muted-foreground">
        <Segmented label="Chart type" value={view.mode} onChange={(mode) => onView({ mode })} options={[["map", "Chart"], ["bars", "Ranked"]]} />
        {dotsToggle ? (
          <Segmented label="Which runs" value={view.dots} onChange={(dots) => onView({ dots })} options={[["setup", "One per setup"], ["all", "Every run"]]} />
        ) : null}
        {hlOptions.length ? (
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden>Highlight</span>
            <ChartSelect
              label="Highlight"
              quiet
              value={view.hl ?? NONE}
              onChange={(v) => onView({ hl: v === NONE ? null : v })}
              choices={[
                { value: NONE, label: "nothing" },
                ...hlOptions.flatMap(({ g, values }) => values.map((v) => ({ value: `${g.key}:${v}`, label: v, group: g.label }))),
              ]}
            />
          </span>
        ) : null}
        <button
          type="button"
          onClick={() => setFiltersOpen((o) => !o)}
          aria-expanded={filtersOpen}
          className={cn("inline-flex h-7 cursor-pointer items-center gap-1 rounded-full px-2.5 font-medium text-mm-dark hover:bg-muted", focusRing)}
        >
          <FunnelSimple className="size-3.5" weight="bold" aria-hidden />
          {nFilters ? `Filters · ${nFilters}` : "Filter"}
        </button>
        <RunPicker runs={runs} bench={bench} picked={view.pick} onChange={(pick) => onView({ pick })} />
      </div>
      {filtersOpen ? (
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-2 text-[12px] text-muted-foreground">
          <span>Only</span>
          {filterGroups.map((g) => {
            const values = groupOptions(runs, g.key)
            const current = view.only.find((o) => splitPick(o).g === g.key) ?? ""
            if (values.length < 2 && !current) return null
            return (
              <ChartSelect
                key={g.key}
                label={g.label}
                quiet
                value={current || NONE}
                onChange={(v) => onView({ only: [...view.only.filter((o) => splitPick(o).g !== g.key), ...(v === NONE ? [] : [v])] })}
                choices={[
                  { value: NONE, label: g.key === "model" ? "any model" : g.key === "person" ? "anyone" : "any architecture" },
                  ...values.map((v) => ({ value: `${g.key}:${v}`, label: v })),
                ]}
              />
            )
          })}
          <ChartSelect
            label="When"
            value={view.since}
            onChange={(v) => onView({ since: v as ExplorerView["since"] })}
            choices={[
              { value: "all", label: "any time" },
              { value: "7", label: "last 7 days" },
              { value: "30", label: "last 30 days" },
            ]}
          />
          {nFilters ? (
            <button type="button" onClick={() => onView({ only: [], since: "all" })} className={link}>
              Clear
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="mt-5">
        {!shown.length ? (
          <p className="border-t border-border py-8 text-[13px] text-mm-dark">
            No runs match.{" "}
            <button type="button" onClick={() => onView({ only: [], since: "all", pick: [] })} className={link}>
              Clear the filters
            </button>
          </p>
        ) : view.mode === "bars" ? (
          <RankedBars runs={shown} bench={bench} y={view.y} hl={view.hl} />
        ) : (
          <TradeOffMap
            runs={shown}
            a={pair?.a ?? null}
            b={pair?.b ?? null}
            bench={bench}
            target={target?.value ?? {}}
            onPick={pair?.onPick}
            x={view.x}
            y={view.y}
            hl={view.hl}
          />
        )}
      </div>
      {target && view.mode === "map" && shown.length ? <TargetSentence target={target} keys={[view.y, view.x]} bench={bench} /> : null}
    </div>
  )
}

/** Choose exactly which runs to plot: a searchable checklist, newest first. */
function RunPicker({ runs, bench, picked, onChange }: { runs: LabRunPoint[]; bench: string; picked: string[]; onChange: (ids: string[]) => void }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false)
    const onDown = (e: PointerEvent) => !root.current?.contains(e.target as Node) && setOpen(false)
    window.addEventListener("keydown", onKey)
    window.addEventListener("pointerdown", onDown)
    return () => {
      window.removeEventListener("keydown", onKey)
      window.removeEventListener("pointerdown", onDown)
    }
  }, [open])
  const chosen = new Set(picked.filter((id) => runs.some((r) => r.batch_id === id)))
  const q = query.trim().toLowerCase()
  const rows = [...runs]
    .sort((x, y) => y.created_at.localeCompare(x.created_at))
    .filter((r) => !q || [r.configuration_name, r.ran_by ?? "", r.models.join(" "), r.architecture_name ?? "", r.batch_id].join(" ").toLowerCase().includes(q))
  const toggle = (id: string) => onChange(chosen.has(id) ? [...chosen].filter((x) => x !== id) : [...chosen, id])
  return (
    <div ref={root} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="dialog"
        className={cn(
          "inline-flex h-7 cursor-pointer items-center gap-1 rounded-full px-2.5 font-medium hover:bg-muted",
          chosen.size ? "bg-muted text-[#0265ff] dark:text-[#5b9bff]" : "text-mm-dark",
          focusRing,
        )}
      >
        <ListChecks className="size-3.5" weight="bold" aria-hidden />
        {chosen.size ? `${chosen.size} ${chosen.size === 1 ? "run" : "runs"} chosen` : "Choose runs"}
      </button>
      {open ? (
        <div role="dialog" aria-label="Choose runs to plot" className={cn("absolute left-0 z-30 mt-2 w-[min(26rem,calc(100vw-3rem))] p-2", floating)}>
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by name, model or person"
            className="h-8 w-full rounded-[8px] border border-border bg-card px-2.5 text-[13px] text-mm-dark placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0265ff]/40"
          />
          <ul className="mt-2 max-h-[18rem] overflow-y-auto [scrollbar-width:thin] [scrollbar-color:var(--border)_transparent]">
            {rows.map((r) => (
              <li key={r.batch_id}>
                <label className="flex cursor-pointer items-center gap-2.5 rounded-[8px] px-2 py-1.5 hover:bg-muted">
                  <input type="checkbox" checked={chosen.has(r.batch_id)} onChange={() => toggle(r.batch_id)} className="size-3.5 cursor-pointer accent-[#0265ff]" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] text-mm-dark">{r.configuration_name}</span>
                    <span className="block truncate text-[12px] text-muted-foreground">
                      {day(r.created_at)}
                      {r.ran_by ? ` · ${r.ran_by}` : ""} · {r.models.join(", ")}
                    </span>
                  </span>
                  <span className="shrink-0 font-data text-[12px] text-mm-dark">{fmt("accuracy", r.accuracy)}</span>
                </label>
              </li>
            ))}
            {!rows.length ? <li className="px-2 py-3 text-[13px] text-muted-foreground">No runs match &ldquo;{query}&rdquo;.</li> : null}
          </ul>
          <div className="mt-2 flex items-center justify-between gap-3 border-t border-border px-1 pt-2 text-[12px]">
            <span className="text-muted-foreground">
              {chosen.size ? `Plotting ${chosen.size} of ${runs.length}` : `All ${runs.length} runs on ${task(bench)}`}
            </span>
            <span className="inline-flex gap-3">
              {q && rows.length ? (
                <button type="button" onClick={() => onChange([...new Set([...chosen, ...rows.map((r) => r.batch_id)])])} className={link}>
                  Choose these {rows.length}
                </button>
              ) : null}
              {chosen.size ? (
                <button type="button" onClick={() => onChange([])} className={link}>
                  Show all runs
                </button>
              ) : null}
            </span>
          </div>
        </div>
      ) : null}
    </div>
  )
}

/** One metric, every run ranked best first; the leader (or the highlighted group) in the accent. */
function RankedBars({ runs, bench, y, hl }: { runs: LabRunPoint[]; bench: string; y: MetricKey; hl: string | null }) {
  const [all, setAll] = useState(false)
  const m = metric(y)
  const withValue = runs.filter((r) => value(r, y) != null)
  const missing = runs.length - withValue.length
  const sorted = [...withValue].sort((p, q) => {
    const d = value(q, y)! - value(p, y)!
    return m.better === "lower" ? -d : d
  })
  const LIMIT = 12
  const rows = all ? sorted : sorted.slice(0, LIMIT)
  const vals = sorted.map((r) => value(r, y)!)
  const lo = isPct(y) ? 0 : m.unit === "date" ? Math.min(...vals) - 86400000 : Math.min(0, ...vals)
  const hi = isPct(y) ? 1 : Math.max(...vals)
  const len = (v: number) => (hi === lo ? 1 : Math.max(0.015, (v - lo) / (hi - lo)))
  const lead = m.better ? sorted[0]?.batch_id : null
  return (
    <div>
      <h3 className="sr-only">
        Runs ranked by {metricLabel(y, bench).toLowerCase()}
      </h3>
      <ol className="grid gap-y-1.5">
        {rows.map((r) => {
          const v = value(r, y)!
          const accent = hl ? inGroup(r, hl) : r.batch_id === lead
          return (
            <li key={r.batch_id}>
              <Link
                href={`/runs/e2e/${r.batch_id}`}
                className={cn("grid cursor-pointer grid-cols-[minmax(0,11rem)_1fr_auto] items-center gap-x-3 rounded-[6px] py-0.5 hover:bg-muted/60 sm:grid-cols-[minmax(0,14rem)_1fr_auto]", focusRing)}
                title={`${r.configuration_name} · ${archLabel(r)} · ${r.models.join(", ")} · ${when(r.created_at)}${r.ran_by ? ` · ran by ${r.ran_by}` : ""}`}
              >
                <span className="truncate text-[13px] text-mm-dark">
                  {r.configuration_name}
                  <span className="text-muted-foreground"> · {day(r.created_at)}</span>
                </span>
                <span className="h-2.5 rounded-full bg-muted/60" aria-hidden>
                  <span
                    className={cn("block h-full rounded-full", accent ? "bg-mm-charge" : "bg-muted-foreground/45", !r.complete && "opacity-50")}
                    style={{ width: `${len(v) * 100}%` }}
                  />
                </span>
                <span className="w-[5.5rem] text-right font-data text-[12px] text-mm-dark">{fmt(y, v)}</span>
              </Link>
            </li>
          )
        })}
      </ol>
      <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted-foreground">
        {sorted.length > LIMIT ? (
          <button type="button" onClick={() => setAll((x) => !x)} className={link}>
            {all ? "Show fewer" : `Show all ${sorted.length}`}
          </button>
        ) : null}
        {m.better ? <span>{m.better === "higher" ? "Highest" : "Lowest"} first</span> : null}
        {missing ? <span title={m.tip}>{missing} {missing === 1 ? "run has" : "runs have"} no value</span> : null}
      </p>
    </div>
  )
}

/* ── Trade-off map ──────────────────────────────────────────────────────── */

function niceTicks(lo: number, hi: number, log: boolean) {
  if (log) {
    const out: number[] = []
    for (let k = Math.floor(Math.log10(lo)); k <= Math.ceil(Math.log10(hi)); k++) {
      for (const m of [1, 2, 5]) {
        const v = m * 10 ** k
        if (v >= lo && v <= hi) out.push(v)
      }
    }
    if (out.length <= 7) return out
    const lead = (v: number) => Math.round(v / 10 ** Math.floor(Math.log10(v) + 1e-9))
    const ones = out.filter((v) => lead(v) !== 2)
    return ones.length <= 7 ? ones : out.filter((v) => lead(v) === 1)
  }
  const raw = (hi - lo) / 4
  if (!(raw > 0)) return [lo]
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-12; v += step) out.push(Number(v.toPrecision(6)))
  return out
}

/** One axis: its range, whether it is logarithmic, and its ticks. Rates span 0–100% in steps;
 * money, time and counts go logarithmic when they spread over 8× or more. */
function axisScale(key: MetricKey, vals: number[]) {
  if (isPct(key)) {
    let hi = Math.min(1, Math.ceil((Math.max(...vals) + 0.04) * 10) / 10)
    let lo = Math.max(0, Math.floor((Math.min(...vals) - 0.04) * 10) / 10)
    if (hi - lo < 0.2) {
      lo = Math.max(0, hi - 0.2)
      hi = Math.min(1, lo + 0.2)
    }
    const span = hi - lo
    const step = span <= 0.25 ? 0.05 : span <= 0.5 ? 0.1 : 0.2
    const ticks: number[] = []
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) ticks.push(Number(v.toFixed(4)))
    return { log: false, lo, hi, ticks }
  }
  const min = Math.min(...vals), max = Math.max(...vals)
  if (metric(key).unit === "date") {
    const pad = Math.max((max - min) * 0.06, 86400000)
    const lo = min - pad, hi = max + pad
    const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * (i + 0.5)) / 5)
    return { log: false, lo, hi, ticks }
  }
  const log = canLog(key) && min > 0 && max / min >= 8
  const [lo, hi] = log
    ? [min / 1.6, max * 1.6]
    : min === max
      ? [min === 0 ? 0 : min * 0.5, min === 0 ? 1 : max * 1.5]
      : [Math.max(0, min - (max - min) * 0.15), max + (max - min) * 0.15]
  return { log, lo, hi, ticks: niceTicks(lo, hi, log) }
}

export function TradeOffMap({
  runs,
  a,
  b,
  bench,
  target,
  onPick,
  words = { a: "Before", b: "After" },
  arrow = true,
  x: xKey = "cost_per_correct_usd",
  y: yKey = "accuracy",
  hl = null,
}: {
  runs: LabRunPoint[]
  a: string | null
  b: string | null
  bench: string
  target: Target
  /** What a click on a point offers; without it a click opens the run */
  onPick?: (id: string, asBefore: boolean) => void
  /** What the two marked points are called beside them */
  words?: { a: string; b: string }
  /** Draw the change from a to b */
  arrow?: boolean
  x?: MetricKey
  y?: MetricKey
  /** "group:value" drawn in the accent */
  hl?: string | null
}) {
  const router = useRouter()
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [hover, setHover] = useState<string | null>(null)
  const [menu, setMenu] = useState<string | null>(null)
  useEffect(() => {
    if (!menu) return
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenu(null)
    const onDown = (e: PointerEvent) => {
      const t = e.target as Element
      if (!t.closest("[data-lab-menu]") && !t.closest("[data-lab-point]")) setMenu(null)
    }
    window.addEventListener("keydown", onKey)
    window.addEventListener("pointerdown", onDown)
    return () => {
      window.removeEventListener("keydown", onKey)
      window.removeEventListener("pointerdown", onDown)
    }
  }, [menu])
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const xLabel = metricLabel(xKey, bench), yLabel = metricLabel(yKey, bench)
  const xv = (r: LabRunPoint) => value(r, xKey)!
  const yv = (r: LabRunPoint) => value(r, yKey)!
  // A logarithmic axis can't place zero; such runs are left out (and counted) like runs with no value
  const placed = runs.filter((r) => {
    const px = value(r, xKey), py = value(r, yKey)
    if (px == null || py == null) return false
    return !(xKey === "cost_per_correct_usd" && px <= 0)
  })
  const off = runs.length - placed.length
  const height = width && width < 520 ? 240 : 300
  const m = { l: 48, r: 14, t: 26, b: 40 }

  const scale = useMemo(() => {
    const xs = placed.map(xv), ys = placed.map(yv)
    const xs_ = axisScale(xKey, xs)
    const ys_ = axisScale(yKey, ys)
    // Room for about one x label per 64px, and a few y labels
    const room = Math.max(2, Math.floor((Math.max(width, 280) - 66) / 64))
    const every = Math.ceil(xs_.ticks.length / room)
    const yEvery = Math.ceil(ys_.ticks.length / 6)
    return { x: { ...xs_, ticks: xs_.ticks.filter((_, i) => i % every === 0) }, y: { ...ys_, ticks: ys_.ticks.filter((_, i) => i % yEvery === 0) } }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [placed, xKey, yKey, target[xKey], target[yKey], width])

  const W = Math.max(width, 280)
  const along = (ax: { log: boolean; lo: number; hi: number }, v: number) =>
    ax.log ? (Math.log(v) - Math.log(ax.lo)) / (Math.log(ax.hi) - Math.log(ax.lo)) : (v - ax.lo) / (ax.hi - ax.lo || 1)
  const sx = (v: number) => m.l + along(scale.x, v) * (W - m.l - m.r)
  const sy = (v: number) => m.t + (1 - along(scale.y, v)) * (height - m.t - m.b)
  const pos = (r: LabRunPoint) => ({ x: sx(xv(r)), y: sy(yv(r)) })

  // The finding, for screen readers: who meets the target, or who leads
  const xm = metric(xKey), ym = metric(yKey)
  const beats = (v: number, key: MetricKey) => {
    const t = target[key]
    if (t == null || !metric(key).better) return true
    return metric(key).better === "higher" ? v >= t : v <= t
  }
  const meets = placed.filter((r) => beats(xv(r), xKey) && beats(yv(r), yKey))
  const hasTarget = (target[xKey] != null && !!xm.better) || (target[yKey] != null && !!ym.better)
  const better = (key: MetricKey) => (p: LabRunPoint, q: LabRunPoint) => {
    const d = value(q, key)! - value(p, key)!
    return metric(key).better === "lower" ? -d : d
  }
  // A few-question test run can score 100% by luck; it never leads
  const sized = placed.filter((r) => r.questions >= MIN_N)
  const top = ym.better ? [...(sized.length ? sized : placed)].sort((p, q) => better(yKey)(p, q) || (xm.better ? better(xKey)(p, q) : 0))[0] : undefined
  const finding = hasTarget
    ? meets.length
      ? `${meets.length} of ${placed.length} ${placed.length === 1 ? "run meets" : "runs meet"} your target.`
      : "No run meets your target yet."
    : top
      ? `${ym.better === "higher" ? "Highest" : "Lowest"} ${yLabel.toLowerCase()}: ${top.configuration_name}, ${fmt(yKey, yv(top))}.`
      : ""

  const before = placed.find((r) => r.batch_id === a)
  const after = placed.find((r) => r.batch_id === b)
  const hovered = placed.find((r) => r.batch_id === hover)
  const menuRun = placed.find((r) => r.batch_id === menu)
  const lit = (r: LabRunPoint) => !!hl && inGroup(r, hl)
  // Draw the chosen pair (and the highlighted group) last so they sit on top
  const order = [...placed].sort((p, q) => rank(p) - rank(q))
  function rank(r: LabRunPoint) {
    return r.batch_id === b ? 3 : r.batch_id === a ? 2 : lit(r) ? 1 : 0
  }

  // A chosen point's label sits beside it, on whichever side has room; with no room for the name, just "Before"/"After"
  const pairLabel = (r: LabRunPoint, x: number) => {
    const word = r.batch_id === b ? words.b : words.a
    const full = `${word} · ${short(r.configuration_name)}`
    const fits = (t: string) => x + 12 + t.length * 6.6 <= W || x - 12 - t.length * 6.6 >= 0
    return fits(full) ? full : word
  }
  // Two chosen points near each other: their labels point away from each other (left one left, right one right);
  // where a label has no room on its outer side, they stack instead, one above and one below
  const near = !!before && !!after && Math.abs(pos(before).y - pos(after).y) < 30 && Math.abs(pos(before).x - pos(after).x) < 260
  const room = (r: LabRunPoint, x: number, side: "left" | "right") =>
    side === "right" ? x + 12 + pairLabel(r, x).length * 6.6 <= W : x - 12 - pairLabel(r, x).length * 6.6 >= 0
  const outer = (r: LabRunPoint): "left" | "right" => {
    const other = r.batch_id === b ? before! : after!
    return pos(r).x < pos(other).x || (pos(r).x === pos(other).x && r.batch_id === a) ? "left" : "right"
  }
  const apart = near && room(before!, pos(before!).x, outer(before!)) && room(after!, pos(after!).x, outer(after!))
  const close = near && !apart
  const labelSide = (r: LabRunPoint, x: number) =>
    apart ? outer(r) : x + 12 + pairLabel(r, x).length * 6.6 <= W ? "right" : "left"

  // Target region: the better side of each axis that has a target
  const clampX = (v: number) => Math.min(Math.max(v, m.l), W - m.r)
  const clampY = (v: number) => Math.min(Math.max(v, m.t), height - m.b)
  const tX = target[xKey] != null && xm.better ? clampX(sx(target[xKey]!)) : null
  const tY = target[yKey] != null && ym.better ? clampY(sy(target[yKey]!)) : null
  const region = {
    x0: tX == null || xm.better === "higher" ? (tX ?? m.l) : m.l,
    x1: tX == null ? W - m.r : xm.better === "higher" ? W - m.r : tX,
    y0: tY == null || ym.better === "higher" ? m.t : tY,
    y1: tY == null ? height - m.b : ym.better === "higher" ? tY : height - m.b,
  }
  const open = (id: string) => (onPick ? setMenu((cur) => (cur === id ? null : id)) : router.push(`/runs/e2e/${id}`))

  // Reading at a glance: which corner is good, and the runs nothing beats on both axes
  const corner = xm.better && ym.better
    ? { x: xm.better === "lower" ? m.l : W - m.r, y: ym.better === "higher" ? m.t : height - m.b, left: xm.better === "lower", top: ym.better === "higher" }
    : null
  const median = (vals: number[]) => {
    const o = [...vals].sort((p, q) => p - q)
    return o.length ? (o.length % 2 ? o[(o.length - 1) / 2] : (o[o.length / 2 - 1] + o[o.length / 2]) / 2) : null
  }
  const ideal = (() => {
    if (!corner || placed.length < 3) return null
    const mx = median(placed.map(xv)), my = median(placed.map(yv))
    if (mx == null || my == null) return null
    const x = sx(mx), y = sy(my)
    const x0 = corner.left ? m.l : x, x1 = corner.left ? x : W - m.r
    const y0 = corner.top ? m.t : y, y1 = corner.top ? y : height - m.b
    if (x1 - x0 < 24 || y1 - y0 < 18) return null
    return { x0, x1, y0, y1 }
  })()
  const frontier = useMemo(() => {
    if (!xm.better || !ym.better) return [] as LabRunPoint[]
    const sign = (key: MetricKey) => (metric(key).better === "lower" ? -1 : 1)
    const pts = placed.filter((r) => r.complete).map((r) => ({ r, gx: sign(xKey) * xv(r), gy: sign(yKey) * yv(r) }))
    // Best x first; keep each run that beats every run before it on y
    pts.sort((p, q) => q.gx - p.gx || q.gy - p.gy)
    const out: LabRunPoint[] = []
    let bestY = -Infinity
    for (const p of pts) {
      if (p.gy > bestY) {
        out.push(p.r)
        bestY = p.gy
      }
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [placed, xKey, yKey])
  const onFrontier = new Set(frontier.map((r) => r.batch_id))
  // Names beside the best runs, as many as fit without overlapping each other or the chosen pair
  const named = useMemo(() => {
    type Box = { x0: number; x1: number; y0: number; y1: number }
    const hit = (p: Box, q: Box) => p.x0 < q.x1 && p.x1 > q.x0 && p.y0 < q.y1 && p.y1 > q.y0
    // Every dot is an obstacle, so a name never sits on another run
    const dots: (Box & { id: string })[] = placed.map((r) => {
      const { x, y } = pos(r)
      return { id: r.batch_id, x0: x - 7, x1: x + 7, y0: y - 7, y1: y + 7 }
    })
    const taken: Box[] = []
    // Points along the best-trade-offs line, so no name sits on it
    const linePts: { x: number; y: number }[] = []
    for (let i = 1; i < frontier.length; i++) {
      const p = pos(frontier[i - 1]), q = pos(frontier[i])
      const steps = Math.max(2, Math.ceil(Math.hypot(q.x - p.x, q.y - p.y) / 6))
      for (let k = 0; k <= steps; k++) linePts.push({ x: p.x + ((q.x - p.x) * k) / steps, y: p.y + ((q.y - p.y) * k) / steps })
    }
    const out: { r: LabRunPoint; x: number; y: number; anchor: "start" | "middle" | "end"; text: string }[] = []
    // A few runs (chosen ones, say) all get names; a crowd only its best trade-offs
    const candidates = placed.length <= 8 ? [...frontier, ...placed.filter((r) => !frontier.includes(r))] : frontier
    for (const r of candidates) {
      if (r.batch_id === a || r.batch_id === b || out.length >= 8) continue
      const { x, y } = pos(r)
      const text = short(r.configuration_name)
      const w = text.length * 6.6
      // Right, then left, then above, then below; the first spot that is inside the plot and clear wins
      const spots: { box: Box; x: number; y: number; anchor: "start" | "middle" | "end" }[] = [
        { box: { x0: x + 9, x1: x + 11 + w, y0: y - 8, y1: y + 8 }, x: x + 10, y: y + 4, anchor: "start" },
        { box: { x0: x - 11 - w, x1: x - 9, y0: y - 8, y1: y + 8 }, x: x - 10, y: y + 4, anchor: "end" },
        { box: { x0: x - w / 2 - 2, x1: x + w / 2 + 2, y0: y - 26, y1: y - 10 }, x, y: y - 14, anchor: "middle" },
        { box: { x0: x - w / 2 - 2, x1: x + w / 2 + 2, y0: y + 10, y1: y + 26 }, x, y: y + 22, anchor: "middle" },
      ]
      const spot = spots.find(
        ({ box }) =>
          box.x0 >= m.l && box.x1 <= W - m.r && box.y0 >= m.t - 6 && box.y1 <= height - m.b &&
          !taken.some((t) => hit(box, t)) &&
          !dots.some((d) => d.id !== r.batch_id && hit(box, d)) &&
          !linePts.some((p) => p.x > box.x0 && p.x < box.x1 && p.y > box.y0 && p.y < box.y1),
      )
      if (!spot) continue
      taken.push(spot.box)
      out.push({ r, x: spot.x, y: spot.y, anchor: spot.anchor, text })
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [frontier, placed, a, b, W, height, scale])

  return (
    <div>
      <h3 className="sr-only">
        Every run on {task(bench)}: {yLabel} by {xLabel}
      </h3>
      {finding ? <p className="sr-only">{finding}</p> : null}

      <div ref={box} className="relative w-full" style={{ height }} title={onPick ? "Click a run to compare it with another" : "Click a run to open it"}>
        {width ? (
          <svg width={W} height={height} role="group" aria-label={`Every run by ${xLabel.toLowerCase()} and ${yLabel.toLowerCase()}`} className="block overflow-visible">
            {ideal && !hasTarget ? (
              <g aria-hidden>
                <rect
                  x={ideal.x0}
                  y={ideal.y0}
                  width={ideal.x1 - ideal.x0}
                  height={ideal.y1 - ideal.y0}
                  rx={6}
                  className={cn(blueFill, blueStroke)}
                  fillOpacity={0.07}
                  strokeOpacity={0.35}
                  strokeDasharray="4 4"
                />
                <text
                  x={corner!.left ? ideal.x0 + 10 : ideal.x1 - 10}
                  y={corner!.top ? ideal.y0 + 17 : ideal.y1 - 9}
                  textAnchor={corner!.left ? "start" : "end"}
                  className={cn("font-medium", blueFill)}
                  style={{ fontSize: 12 }}
                >
                  Ideal zone
                </text>
              </g>
            ) : null}
            {hasTarget ? (
              <g>
                <rect x={region.x0} y={region.y0} width={Math.max(0, region.x1 - region.x0)} height={Math.max(0, region.y1 - region.y0)} className={blueFill} opacity={0.06} />
              </g>
            ) : null}
            {scale.y.ticks.map((v) => (
              <g key={`y${v}`}>
                <line x1={m.l} x2={W - m.r} y1={sy(v)} y2={sy(v)} className="stroke-border" />
                <text x={m.l - 8} y={sy(v) + 4} textAnchor="end" className="fill-muted-foreground font-data" style={{ fontSize: 12 }}>
                  {tick(yKey, v)}
                </text>
              </g>
            ))}
            {scale.x.ticks.filter((v) => sx(v) - m.l >= 26).map((v) => (
              <text key={`x${v}`} x={sx(v)} y={height - m.b + 17} textAnchor="middle" className="fill-muted-foreground font-data" style={{ fontSize: 12 }}>
                {tick(xKey, v)}
              </text>
            ))}
            <text x={W - m.r} y={height - 1} textAnchor="end" className="fill-muted-foreground" style={{ fontSize: 12 }}>
              {xLabel}
              {scale.x.log ? " (log scale)" : ""}
            </text>
            <text x={0} y={m.t - 14} textAnchor="start" className="fill-muted-foreground" style={{ fontSize: 12 }}>
              {yLabel}
              {scale.y.log ? " (log scale)" : ""}
            </text>

            {frontier.length > 1 ? (
              <polyline
                aria-hidden
                points={frontier.map((r) => `${pos(r).x},${pos(r).y}`).join(" ")}
                className={cn("fill-none", blueStroke)}
                strokeWidth={1.5}
                strokeOpacity={0.45}
                strokeLinejoin="round"
              />
            ) : null}

            {arrow && before && after ? <ChangeArrow from={pos(before)} to={pos(after)} /> : null}

            {order.map((r) => {
              const { x, y } = pos(r)
              const role = r.batch_id === b ? "after" : r.batch_id === a ? "before" : null
              const multi = isMulti(r)
              const size = role ? 6.5 : r.questions < MIN_N ? 4 : onFrontier.has(r.batch_id) ? 6 : 5.5
              // With a highlight, its group takes the accent and the rest step back; without one, kind sets the colour
              const tone = hl ? (lit(r) ? { fill: blueFill, stroke: blueStroke } : DOT.dim) : multi ? DOT.multi : DOT.single
              const fill = role === "after" ? redFill : role === "before" ? "fill-foreground" : r.complete ? tone.fill : "fill-card"
              const stroke = role || r.complete ? "stroke-card" : tone.stroke
              const label = `${r.configuration_name}, ${archLabel(r)}: ${yLabel} ${fmt(yKey, yv(r))}, ${xLabel} ${fmt(xKey, xv(r))}, ${when(r.created_at)}${r.complete ? "" : ", didn't finish"}${role ? `. Chosen as the ${role} run` : ""}`
              return (
                <g
                  key={r.batch_id}
                  transform={`translate(${x},${y})`}
                  role="button"
                  tabIndex={0}
                  aria-label={label}
                  aria-pressed={onPick ? !!role : undefined}
                  data-lab-point
                  className="group cursor-pointer outline-none"
                  onClick={() => open(r.batch_id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault()
                      open(r.batch_id)
                    }
                  }}
                  onMouseEnter={() => setHover(r.batch_id)}
                  onMouseLeave={() => setHover((h) => (h === r.batch_id ? null : h))}
                  onFocus={() => setHover(r.batch_id)}
                  onBlur={() => setHover((h) => (h === r.batch_id ? null : h))}
                >
                  <circle r={14} fill="transparent" />
                  <circle r={size + 5} className={cn("fill-none opacity-0 transition-opacity group-hover:opacity-50 group-focus-visible:opacity-100", blueStroke)} strokeWidth={2} />
                  <g className="origin-center [transform-box:fill-box] transition-transform duration-150 ease-out group-hover:scale-125 group-focus-visible:scale-125 motion-reduce:transition-none">
                    {multi ? (
                      <rect x={-size} y={-size} width={size * 2} height={size * 2} rx={1.5} className={cn(fill, stroke)} strokeWidth={1.5} />
                    ) : (
                      <circle r={size + 0.6} className={cn(fill, stroke)} strokeWidth={1.5} />
                    )}
                  </g>
                  {role ? (
                    <text
                      // beside the point, on the side away from the arrow, kept clear of the chart edges
                      x={labelSide(r, x) === "left" ? -12 : 12}
                      y={close ? (role === "after" ? 18 : -10) : 4}
                      textAnchor={labelSide(r, x) === "left" ? "end" : "start"}
                      className={cn("font-medium", role === "after" ? redFill : "fill-foreground")}
                      style={{ fontSize: 12 }}
                    >
                      {pairLabel(r, x)}
                    </text>
                  ) : null}
                </g>
              )
            })}

            {named.map((n) => (
              <text
                key={`name-${n.r.batch_id}`}
                x={n.x}
                y={n.y}
                textAnchor={n.anchor}
                className="pointer-events-none fill-foreground font-medium"
                style={{ fontSize: 12 }}
                aria-hidden
              >
                {n.text}
              </text>
            ))}
          </svg>
        ) : null}
        {menuRun && onPick && width ? (
          <PointMenu
            r={menuRun}
            x={pos(menuRun).x}
            y={pos(menuRun).y}
            width={W}
            keys={[yKey, xKey]}
            bench={bench}
            role={menuRun.batch_id === b ? "after" : menuRun.batch_id === a ? "before" : null}
            onPick={(asBefore) => {
              onPick(menuRun.batch_id, asBefore)
              setMenu(null)
            }}
          />
        ) : hovered && width ? (
          <MapTip r={hovered} x={pos(hovered).x} y={pos(hovered).y} width={W} keys={[yKey, xKey]} bench={bench} />
        ) : null}
      </div>

      <ul className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[12px] text-muted-foreground" aria-label="Legend">
        {hl ? (
          <>
            <li className="inline-flex items-center gap-1.5">
              <svg width="10" height="10" aria-hidden>
                <circle cx="5" cy="5" r="4.5" className={blueFill} />
              </svg>
              {splitPick(hl).v}
            </li>
            <li className="inline-flex items-center gap-1.5">
              <svg width="10" height="10" aria-hidden>
                <circle cx="5" cy="5" r="4.5" className={DOT.dim.fill} />
              </svg>
              Everything else
            </li>
            <li className="inline-flex items-center gap-1.5">
              <svg width="22" height="10" aria-hidden>
                <circle cx="5" cy="5" r="4" className="fill-none stroke-muted-foreground" strokeWidth="1.2" />
                <rect x="13" y="1" width="8" height="8" rx="1.5" className="fill-none stroke-muted-foreground" strokeWidth="1.2" />
              </svg>
              Single or multi-agent
            </li>
          </>
        ) : (
          <>
            <li className="inline-flex items-center gap-1.5">
              <svg width="10" height="10" aria-hidden>
                <circle cx="5" cy="5" r="4.5" className={DOT.single.fill} />
              </svg>
              Single agent
            </li>
            <li className="inline-flex items-center gap-1.5">
              <svg width="10" height="10" aria-hidden>
                <rect x="1" y="1" width="8" height="8" rx="1.5" className={DOT.multi.fill} />
              </svg>
              Multi-agent
            </li>
          </>
        )}
        <li className="inline-flex items-center gap-1.5">
          <svg width="10" height="10" aria-hidden>
            <circle cx="5" cy="5" r="3.8" className={cn("fill-none", hl ? DOT.dim.stroke : DOT.single.stroke)} strokeWidth="1.5" />
          </svg>
          Didn&rsquo;t finish
        </li>
        {ideal && !hasTarget ? (
          <li className="inline-flex items-center gap-1.5" title="Better than the middle run on both axes">
            <svg width="12" height="10" aria-hidden>
              <rect x="0.5" y="0.5" width="11" height="9" rx="2" className={cn(blueFill, blueStroke)} fillOpacity={0.12} strokeOpacity={0.5} strokeDasharray="2 2" />
            </svg>
            Ideal zone: better than the middle run on both
          </li>
        ) : null}
        {hasTarget ? (
          <li className="inline-flex items-center gap-1.5">
            <svg width="12" height="10" aria-hidden>
              <rect x="0.5" y="0.5" width="11" height="9" rx="2" className={blueFill} opacity={0.18} />
            </svg>
            Your target
          </li>
        ) : null}
        {frontier.length > 1 ? (
          <li className="inline-flex items-center gap-1.5" title="Runs that no other run beats on both axes">
            <svg width="14" height="10" aria-hidden>
              <line x1="1" y1="5" x2="13" y2="5" className={blueStroke} strokeWidth="1.5" strokeOpacity="0.6" />
            </svg>
            Best trade-offs
          </li>
        ) : null}
        {off ? (
          <li title={`Not every run has a value for both: ${[xm, ym].filter((mm, i, all) => all.indexOf(mm) === i).map((mm) => mm.tip).join(" ")}`}>
            {off} {off === 1 ? "run" : "runs"} not shown
          </li>
        ) : null}
      </ul>
    </div>
  )
}

/** The change, drawn from the before run to the after run. */
function ChangeArrow({ from, to }: { from: { x: number; y: number }; to: { x: number; y: number } }) {
  const dx = to.x - from.x, dy = to.y - from.y
  const len = Math.hypot(dx, dy)
  if (len < 24) return null
  const ux = dx / len, uy = dy / len
  return (
    <line
      x1={from.x + ux * 10}
      y1={from.y + uy * 10}
      x2={to.x - ux * 11}
      y2={to.y - uy * 11}
      className={redStroke}
      strokeWidth={1.5}
    />
  )
}

const short = (name: string) => (name.length > 24 ? `${name.slice(0, 23)}…` : name)

/** The two axis values of a run, as "64.7% accuracy · $0.012 cost per correct answer". */
const figures = (r: LabRunPoint, keys: MetricKey[], bench: string) =>
  keys
    .filter((k, i) => keys.indexOf(k) === i)
    .map((k) => `${fmt(k, value(r, k))} ${metricLabel(k, bench).toLowerCase()}`)
    .join(" · ")

/** What a run is, and the two ways to use it in a comparison. */
function PointMenu({
  r,
  x,
  y,
  width,
  keys,
  bench,
  role,
  onPick,
}: {
  r: LabRunPoint
  x: number
  y: number
  width: number
  keys: MetricKey[]
  bench: string
  role: "before" | "after" | null
  onPick: (asBefore: boolean) => void
}) {
  const left = Math.min(Math.max(x, 140), width - 140)
  const below = y < 150
  const choice = cn(btnQuiet, "h-8 cursor-pointer px-3", focusRing)
  return (
    <div
      data-lab-menu
      role="dialog"
      aria-label={`${r.configuration_name}: compare`}
      className={cn("absolute z-20 w-[260px] px-4 py-3 text-[12px] leading-snug", floating)}
      style={{ left, top: below ? y + 16 : y - 16, transform: `translate(-50%, ${below ? "0" : "-100%"})` }}
    >
      <p className="truncate text-[13px] font-medium text-mm-dark">{r.configuration_name}</p>
      <p className="text-muted-foreground">
        {archLabel(r)} · {when(r.created_at)}
        {r.ran_by ? ` · ${r.ran_by}` : ""}
        {r.questions < MIN_N ? ` · test run, ${r.questions} ${r.questions === 1 ? "question" : "questions"}` : ""}
        {r.complete ? "" : " · didn’t finish"}
      </p>
      <p className="mt-1 font-data text-mm-dark">{figures(r, keys, bench)}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" autoFocus onClick={() => onPick(true)} className={choice} aria-pressed={role === "before"}>
          Compare from this
        </button>
        <button type="button" onClick={() => onPick(false)} className={choice} aria-pressed={role === "after"}>
          Compare to this
        </button>
        <Link href={`/runs/e2e/${r.batch_id}`} className={cn("self-center text-[12px]", link)}>
          Open
        </Link>
      </div>
    </div>
  )
}

function MapTip({ r, x, y, width, keys, bench }: { r: LabRunPoint; x: number; y: number; width: number; keys: MetricKey[]; bench: string }) {
  const left = Math.min(Math.max(x, 130), width - 130)
  const below = y < 90
  return (
    <div
      role="tooltip"
      className={cn("pointer-events-none absolute z-10 w-max max-w-[280px] px-3 py-2 text-[12px] leading-snug", floating)}
      style={{ left, top: below ? y + 16 : y - 16, transform: `translate(-50%, ${below ? "0" : "-100%"})` }}
    >
      <p className="truncate text-[13px] font-medium text-mm-dark">{r.configuration_name}</p>
      <p className="text-muted-foreground">
        {archLabel(r)} · {r.models.join(", ")}
      </p>
      <p className="mt-1 font-data text-mm-dark">{figures(r, keys, bench)}</p>
      <p className="text-muted-foreground">
        {when(r.created_at)}
        {r.ran_by ? ` · ${r.ran_by}` : ""}
        {r.complete ? "" : " · didn't finish"}
      </p>
    </div>
  )
}

/* ── Choosing the pair ──────────────────────────────────────────────────── */

/** One quiet line naming the pair, with Change (the two pickers) and Swap. */
function PairLine({
  runs,
  loaded,
  a,
  b,
  bench,
  onChange,
}: {
  runs: LabRunPoint[]
  loaded: boolean
  a: string | null
  b: string | null
  bench: string
  onChange: (patch: Record<string, string | null>) => void
}) {
  const [editing, setEditing] = useState(false)
  const sorted = useMemo(() => [...runs].sort((x, y) => y.created_at.localeCompare(x.created_at)), [runs])
  const byId = (id: string | null) => (id ? runs.find((r) => r.batch_id === id) : undefined)
  // A run from another task (opened by link) still shows as chosen; while runs load, say nothing
  const known = (id: string | null) => !id || !runs.length || runs.some((r) => r.batch_id === id)
  const name = (id: string | null) => {
    const r = byId(id)
    return r ? `${r.configuration_name}, ${day(r.created_at)}` : id ? (loaded ? "another task’s run" : "…") : "pick a run"
  }
  const half = !!(a || b) && !(a && b)
  const open = editing || (half && runs.length > 1)
  const select =
    "h-8 w-full min-w-0 cursor-pointer truncate rounded-[6px] border border-border bg-card px-2 text-[13px] text-mm-dark hover:border-muted-foreground sm:w-auto sm:max-w-[280px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0265ff]/40"
  const option = (r: LabRunPoint) => `${r.configuration_name} · ${pct(r.accuracy, 0)} · ${day(r.created_at)}`
  const action = cn("cursor-pointer rounded-[4px] text-mm-charge hover:underline disabled:cursor-not-allowed disabled:opacity-50", focusRing)

  return (
    <div className={cn("mt-5 text-[13px] text-muted-foreground transition-opacity", (a || b) && !loaded && "opacity-0")}>
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        {a || b ? (
          <>
            <span className="min-w-0 basis-full truncate text-mm-dark sm:max-w-[70%] sm:basis-auto">
              {name(a)} <span className="text-muted-foreground">&rarr;</span> {name(b)}
            </span>
            <span className="inline-flex items-baseline gap-x-2 whitespace-nowrap">
              <span aria-hidden className="hidden sm:inline">·</span>
              <button type="button" onClick={() => setEditing((v) => !v)} aria-expanded={open} className={action}>
                Change
              </button>
              <span aria-hidden>·</span>
              <button type="button" onClick={() => onChange({ a: b, b: a })} disabled={!a || !b} className={action}>
                Swap
              </button>
            </span>
          </>
        ) : (
          <button type="button" onClick={() => setEditing((v) => !v)} aria-expanded={open} className={action}>
            Compare any two runs on {task(bench)}
          </button>
        )}
      </p>
      {b && !a && loaded && runs.length < 2 ? <p className="mt-2 text-mm-dark">No other run on {task(bench)} to compare this one with yet.</p> : null}
      {open ? (
        <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-2">
          <label className="w-full sm:w-auto">
            <span className="sr-only">Before</span>
            <select value={a ?? ""} onChange={(e) => onChange({ a: e.target.value || null })} className={select}>
              <option value="">Before: pick a run</option>
              {!known(a) ? <option value={a!}>Another task&rsquo;s run</option> : null}
              {sorted.map((r) => (
                <option key={r.batch_id} value={r.batch_id}>
                  {option(r)}
                </option>
              ))}
            </select>
          </label>
          <ArrowRight className="hidden size-3.5 shrink-0 sm:block" aria-hidden />
          <label className="w-full sm:w-auto">
            <span className="sr-only">After</span>
            <select value={b ?? ""} onChange={(e) => onChange({ b: e.target.value || null })} className={select}>
              <option value="">After: pick a run</option>
              {!known(b) ? <option value={b!}>Another task&rsquo;s run</option> : null}
              {sorted.map((r) => (
                <option key={r.batch_id} value={r.batch_id}>
                  {option(r)}
                </option>
              ))}
            </select>
          </label>
          {a || b ? (
            <button type="button" onClick={() => onChange({ a: null, b: null })} className={cn("ml-1", action)}>
              Clear
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

/* ── What the change did ────────────────────────────────────────────────── */

const round1 = (n: number) => Number(n.toFixed(1))

/** "2.7× the cost", "10% costlier", "30% cheaper" */
function costPhrase(a: number | null, b: number | null) {
  if (!a || !b) return null
  const r = b / a
  if (Math.abs(r - 1) < 0.03) return "same cost"
  if (r >= 2) return `${r.toFixed(1)}× the cost`
  return r > 1 ? `${Math.round((r - 1) * 100)}% costlier` : `${Math.round((1 - r) * 100)}% cheaper`
}
/** "0.4s slower" */
function timePhrase(a: number | null, b: number | null) {
  if (a == null || b == null) return null
  const d = b - a
  if (Math.abs(d) < 0.05 || (a > 0 && Math.abs(d) / a < 0.03)) return "same speed"
  return `${secs(Math.abs(d))} ${d > 0 ? "slower" : "faster"}`
}

/** The takeaway, as a sentence, from the direction of the change. */
function takeaway(d: LabDiff, points: number) {
  if (d.verdict === "no-change" || points === 0) {
    // Same accuracy: the news is what it cost and how long it took
    const cost = costPhrase(d.cost_per_correct.a, d.cost_per_correct.b)
    const time = timePhrase(d.time_per_question.a, d.time_per_question.b)
    const gains = [cost?.endsWith("cheaper") ? cost : null, time?.endsWith("faster") ? time : null].filter(Boolean)
    const losses = [cost && /costlier|× the cost/.test(cost) ? cost : null, time?.endsWith("slower") ? time : null].filter(Boolean)
    if (gains.length && !losses.length) return `Just as accurate, and ${gains.join(" and ")}`
    if (losses.length && !gains.length) return `Just as accurate, but ${losses.join(" and ")}`
    return "No real difference in accuracy"
  }
  const dir = points > 0 ? "more" : "less"
  const named = d.a.configuration_name !== d.b.configuration_name
  if (d.verdict === "too-close") {
    const moved = points > 0 ? "higher" : "lower"
    if (d.same_config) return `Scored ${moved} this time, but it’s too close to call`
    return `${named ? d.b.configuration_name : "The change"} scored ${moved}, but it’s too close to call`
  }
  if (d.same_config) return `${cap(dir)} accurate this time, with the same setup`
  // Named as on the chart and in the pair line, so the three agree
  if (named) return `${d.b.configuration_name} is ${dir} accurate than ${d.a.configuration_name}`
  return `The change made it ${dir} accurate`
}

function PairLead({ d, bench }: { d: LabDiff; bench: string }) {
  const noun = (n: number) => taskNoun(bench, n)
  if (!d.comparable || d.verdict === "not-comparable" || d.accuracy.a == null || d.accuracy.b == null) {
    return (
      <div>
        <RedTab />
        <h3 className="mt-3.5 text-[15px] font-semibold leading-snug text-muted-foreground text-balance">These two runs can&rsquo;t be compared fairly</h3>
        <p className="mt-3 tabular-nums text-[64px] font-semibold leading-[0.95] tracking-[-0.03em] text-mm-dark sm:text-[88px]">
          {d.shared}
          <span className="ml-3 text-[22px] font-normal tracking-normal text-muted-foreground sm:text-[28px]">{noun(d.shared)} in common</span>
        </p>
        <p className="mt-4 text-[15px] text-muted-foreground">Too few shared {noun(2)} to judge. Pick another run on the chart.</p>
      </div>
    )
  }
  const points = round1((d.accuracy.b - d.accuracy.a) * 100)
  const rel = d.accuracy.a > 0 ? Math.round((Math.abs(d.accuracy.b - d.accuracy.a) / d.accuracy.a) * 100) : null
  const sign = points > 0 ? "+" : points < 0 ? "−" : ""
  const trade = [
    { text: costPhrase(d.cost_per_correct.a, d.cost_per_correct.b), title: `${usd(d.cost_per_correct.a)} → ${usd(d.cost_per_correct.b)} per correct answer` },
    { text: timePhrase(d.time_per_question.a, d.time_per_question.b), title: `${secs(d.time_per_question.a)} → ${secs(d.time_per_question.b)} per ${noun(1)}` },
  ].filter((p): p is { text: string; title: string } => !!p.text)
  const verdict =
    d.verdict === "real"
      ? "A real difference, not luck."
      : d.verdict === "too-close"
        ? d.more_questions
          ? `About ${d.more_questions} more would settle it${d.cost_to_settle_usd ? ` (about ${usd(d.cost_to_settle_usd)})` : ""}.`
          : ""
        : "No real difference."

  return (
    <div>
      <RedTab />
      <h3 className="mt-3.5 text-[15px] font-semibold leading-snug text-muted-foreground text-balance">{takeaway(d, points)}</h3>
      <p
        className="mt-3 cursor-help tabular-nums text-[64px] font-semibold leading-[0.95] tracking-[-0.03em] text-mm-dark sm:text-[88px]"
        title={`${pct(d.accuracy.a, 1)} → ${pct(d.accuracy.b, 1)} accurate${rel ? ` (${rel}% ${points > 0 ? "more" : "less"})` : ""}`}
      >
        {sign}
        {Math.abs(points)} pts
      </p>
      {trade.length ? (
        <p className="mt-4 text-[20px] text-mm-dark sm:text-[22px]">
          {trade.map((p, i) => (
            <span key={p.text}>
              {i ? <span className="text-muted-foreground">{" · "}</span> : null}
              <span title={p.title} className="cursor-help">
                {i ? p.text : cap(p.text)}
              </span>
            </span>
          ))}
        </p>
      ) : null}
      <p className="mt-2.5 text-[15px] text-muted-foreground text-pretty">
        Same {d.shared} {noun(d.shared)}. {verdict}
      </p>
    </div>
  )
}

/** Below the fold: what changed in the setup, and the questions it fixed or broke. */
function Evidence({ d }: { d: LabDiff }) {
  const comparable = d.comparable && d.verdict !== "not-comparable"
  return (
    <div className={cn("mt-4 grid gap-y-8 px-5 py-6 sm:px-8 sm:py-7 lg:grid-cols-[1.25fr_1fr] lg:gap-x-14", surface)}>
      <Changes d={d} />
      <div className="min-w-0">
        {comparable ? (
          <>
            <FlipList
              title={d.same_config ? "Right only this time" : "Fixed by the change"}
              tone="fixed"
              flips={d.fixed}
              before={d.a.configuration_name}
              after={d.b.configuration_name}
            />
            <FlipList title={d.same_config ? "Wrong only this time" : "Broke"} tone="broke" flips={d.broke} before={d.a.configuration_name} after={d.b.configuration_name} />
          </>
        ) : null}
        <p className="mt-8 flex flex-wrap gap-x-4 gap-y-1 border-t border-border pt-4 text-[12px] text-muted-foreground">
          {comparable && (d.still_right || d.still_wrong) ? (
            <span>
              {[d.still_right ? `${d.still_right} still right` : "", d.still_wrong ? `${d.still_wrong} still wrong` : ""].filter(Boolean).join(", ")} in both
            </span>
          ) : null}
          <Link href={`/runs/e2e/${d.a.batch_id}`} className={link}>
            Open the before run
          </Link>
          <Link href={`/runs/e2e/${d.b.batch_id}`} className={link}>
            Open the after run
          </Link>
        </p>
      </div>
    </div>
  )
}

/** What differs between the two setups. */
function Changes({ d }: { d: LabDiff }) {
  const isStep = (c: LabDiff["changes"][number]) => /^node (added|removed)/i.test(c.what)
  // The names and architectures are already on the chart and in the pair line
  const rows = d.changes.filter((c) => !isStep(c) && !/^(configuration|architecture)$/i.test(c.what.trim()))
  const steps = d.changes.filter(isStep)
  return (
    <div className="min-w-0">
      <h4 className="text-[15px] font-semibold text-mm-dark">What changed</h4>
      {d.same_config ? (
        <p className="mt-2 text-[13px] text-mm-dark">Same setup, so this is run-to-run variation.</p>
      ) : rows.length || steps.length ? (
        <dl className="mt-3 space-y-4">
          {steps.length ? (
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[13px]">
              <dt className="text-muted-foreground">Steps</dt>
              <dd className="flex flex-wrap gap-x-3 gap-y-1">
                {steps.map((c, i) => {
                  const added = /^node added/i.test(c.what)
                  const name = (added ? c.after : c.before) ?? "unnamed"
                  return (
                    <span key={i} className={added ? "text-mm-dark" : "text-muted-foreground line-through"} title={added ? "Step added" : "Step removed"}>
                      <span aria-hidden>{added ? "+" : "−"}</span>
                      <span className="sr-only">{added ? "added " : "removed "}</span>
                      {name}
                    </span>
                  )
                })}
              </dd>
            </div>
          ) : null}
          {rows.map((c, i) => (
            <Change key={`${c.what}-${i}`} c={c} />
          ))}
        </dl>
      ) : (
        <p className="mt-2 text-[13px] text-mm-dark">No setting differs.</p>
      )}
    </div>
  )
}

function Change({ c }: { c: LabDiff["changes"][number] }) {
  const [all, setAll] = useState(false)
  const long = (t: string | null) => !!t && (t.length > 80 || t.includes("\n"))
  const tall = (t: string | null) => !!t && (t.split("\n").length > 3 || t.length > 260)
  const added = /^node added/i.test(c.what), removed = /^node removed/i.test(c.what)
  if (added || removed) {
    return (
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[13px]">
        <dt className="text-muted-foreground">{added ? "Step added" : "Step removed"}</dt>
        <dd className={cn(added ? "text-mm-dark" : "text-muted-foreground line-through")}>{(added ? c.after : c.before) ?? "unnamed"}</dd>
      </div>
    )
  }
  if (!long(c.before) && !long(c.after)) {
    return (
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[13px]">
        <dt className="text-muted-foreground">{c.what}</dt>
        <dd className="flex min-w-0 items-center gap-2 font-data text-mm-dark">
          <span className="text-muted-foreground">{c.before ?? "none"}</span>
          <ArrowRight className="size-3.5 shrink-0 text-muted-foreground" aria-label="to" />
          <span>{c.after ?? "none"}</span>
        </dd>
      </div>
    )
  }
  const block = (label: string, text: string | null) => (
    <div className="min-w-0">
      <p className="text-[12px] text-muted-foreground">{label}</p>
      <p className={cn("mt-1 text-[13px] leading-relaxed whitespace-pre-wrap break-words text-mm-dark", !all && "line-clamp-3")}>{text ?? "none"}</p>
    </div>
  )
  return (
    <div className="text-[13px]">
      <dt className="text-muted-foreground">{c.what}</dt>
      <dd className="mt-2">
        <div className="grid gap-x-8 gap-y-3 md:grid-cols-2">
          {block("Before", c.before)}
          {block("After", c.after)}
        </div>
        {tall(c.before) || tall(c.after) ? (
          <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className={cn("mt-2 text-[12px]", link)}>
            {all ? "Show less" : "Show all"}
          </button>
        ) : null}
      </dd>
    </div>
  )
}

const SHOWN = 5

function FlipList({ title, tone, flips, before, after }: { title: string; tone: "fixed" | "broke"; flips: LabFlip[]; before: string; after: string }) {
  const [all, setAll] = useState(false)
  const Icon = tone === "fixed" ? CheckCircle : XCircle
  const shown = all ? flips : flips.slice(0, SHOWN)
  if (!flips.length) {
    return (
      <p className="min-w-0 text-[13px] text-muted-foreground [&+&]:mt-6 [&+&]:border-t [&+&]:border-border [&+&]:pt-5">
        {tone === "fixed" ? "Fixed nothing" : "Broke nothing"}
      </p>
    )
  }
  return (
    <div className="min-w-0 [&+&]:mt-6 [&+&]:border-t [&+&]:border-border [&+&]:pt-5">
      <h4 className="flex items-center gap-2 text-[15px] font-semibold text-mm-dark">
        <Icon weight="fill" className={cn("size-[18px] shrink-0", tone === "fixed" ? "text-[#2f7a1f] dark:text-[#7cc46a]" : "text-[#b34800] dark:text-[#f08a4b]")} aria-hidden />
        {title} <span className="font-data font-normal text-muted-foreground">{flips.length}</span>
      </h4>
      {
        <ul className="mt-2 divide-y divide-border">
          {shown.map((f) => (
            <li key={f.task_id} className="py-2.5">
              <p className="truncate text-[13px] text-mm-dark" title={f.question}>
                {f.question || f.task_id}
              </p>
              <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]">
                <span className="flex min-w-0 flex-1 basis-[16rem] items-center gap-1.5 font-data text-muted-foreground">
                  <span className="min-w-0 max-w-[48%] truncate" title={`${before}: ${f.a_answer ?? "no answer"}`}>
                    {f.a_answer ?? "no answer"}
                  </span>
                  <ArrowRight className="size-3 shrink-0" aria-label="then" />
                  <span className="min-w-0 max-w-[48%] truncate text-mm-dark" title={`${after}: ${f.b_answer ?? "no answer"}`}>
                    {f.b_answer ?? "no answer"}
                  </span>
                </span>
                <span className="ml-auto flex shrink-0 gap-3">
                  {f.a_run_id ? (
                    <Link href={`/runs/${f.a_run_id}`} className={link}>
                      Before trace
                    </Link>
                  ) : null}
                  {f.b_run_id ? (
                    <Link href={`/runs/${f.b_run_id}`} className={link}>
                      After trace
                    </Link>
                  ) : null}
                </span>
              </div>
            </li>
          ))}
        </ul>
      }
      {flips.length > SHOWN ? (
        <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className={cn("mt-2 text-[12px]", link)}>
          {all ? "Show fewer" : `Show all ${flips.length}`}
        </button>
      ) : null}
    </div>
  )
}

/* ── Problems to look into ─────────────────────────────────────────────── */

/** A problem as one big figure and a few words, plus who and where. */
function headline(p: LabProblem): { big: string; words: string; who: string; lead: string } {
  const where = task(p.benchmark_id)
  let m: RegExpMatchArray | null
  if (p.kind === "failures" && (m = p.title.match(/^(.*) got (\d+) of (\d+) /))) {
    return { big: `${m[2]} of ${m[3]}`, words: "wrong", who: m[1], lead: `${m[1]} is getting ${where} ${taskNoun(p.benchmark_id, 2)} wrong` }
  }
  if (p.kind === "flaky" && (m = p.title.match(/^(.*) gave different results on (\d+) /))) {
    return { big: m[2], words: "inconsistent", who: m[1], lead: `${m[1]} gives different answers when asked again` }
  }
  if (p.kind === "too-close") {
    return { big: "Too close", words: "to call", who: "Single vs multi-agent", lead: `Single vs multi-agent on ${where} isn’t settled` }
  }
  if (p.kind === "unfinished" && (m = p.title.match(/^(.*) on .+?: (\d+ of \d+) (.+)$/))) {
    return { big: m[2], words: m[3], who: m[1], lead: `${m[1]} didn’t finish on ${where}` }
  }
  const lead = p.title.replace(/\.$/, "")
  return { big: p.kind === "unfinished" ? "Unfinished" : "Look", words: "", who: "", lead }
}

/** With nothing chosen, the most important problem leads. */
function ProblemLead({ p, onOpen }: { p: LabProblem; onOpen: () => void }) {
  const h = headline(p)
  return (
    <div>
      <RedTab />
      <h3 className="mt-3.5 text-[15px] font-semibold leading-snug text-muted-foreground text-balance" title={p.title}>
        {h.lead}
      </h3>
      <p className="mt-3 tabular-nums text-[64px] font-semibold leading-[0.95] tracking-[-0.03em] text-mm-dark sm:text-[88px]">
        {h.big}
        {h.words ? <span className="ml-3 text-[22px] font-normal tracking-normal text-muted-foreground sm:text-[28px]">{h.words}</span> : null}
      </p>
      <p className="mt-4 text-[15px] text-muted-foreground">{p.detail}</p>
      <button type="button" onClick={onOpen} className={cn(btnPrimary, "mt-5 cursor-pointer gap-1.5", focusRing)}>
        Look into it
        <ArrowRight className="size-3.5" aria-hidden />
      </button>
    </div>
  )
}

const FIRST = 3

function Problems({
  state,
  items,
  current,
  onOpen,
}: {
  state: { error?: string; loading: boolean; retry: () => void }
  items: LabProblem[]
  current: string | null
  onOpen: (p: LabProblem) => void
}) {
  const [all, setAll] = useState(false)
  const shown = all ? items : items.slice(0, FIRST)
  return (
    <section className="lg:mt-5" aria-labelledby="problems-title">
      <h3 id="problems-title" className="mb-1.5 text-[15px] font-semibold text-mm-dark">
        Problems to look into
      </h3>
      {state.loading ? (
        <div aria-hidden>
          {[0, 1, 2].map((i) => (
            <div key={i} className="border-t border-border py-[18px]">
              <div className="h-7 w-40 animate-pulse rounded bg-muted" />
              <div className="mt-2 h-3.5 w-56 animate-pulse rounded bg-muted" />
            </div>
          ))}
        </div>
      ) : state.error ? (
        <ErrorLine what="The problems" message={state.error} onRetry={state.retry} />
      ) : items.length ? (
        <ul className="border-b border-border">
          {shown.map((p, i) => {
            const h = headline(p)
            const here = !!current && !!p.batch_id && (current === `${p.other_batch_id}|${p.batch_id}` || current.endsWith(`|${p.batch_id}`))
            return (
              <li key={`${p.kind}-${p.batch_id ?? p.benchmark_id}-${i}`}>
                <button
                  type="button"
                  onClick={() => onOpen(p)}
                  title={`${p.title}. ${p.detail}`}
                  aria-label={`${p.title}. Look into it`}
                  aria-current={here || undefined}
                  className={cn(
                    "group flex w-full cursor-pointer items-center gap-4 border-t border-border py-[18px] text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#0265ff]/40",
                  )}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate tabular-nums text-[30px] font-semibold leading-tight tracking-[-0.01em] text-mm-dark group-hover:text-[#0265ff] dark:group-hover:text-[#5b9bff]">
                      {h.big}
                      {h.words ? <span className="ml-2 text-[18px] font-normal tracking-normal text-muted-foreground">{h.words}</span> : null}
                    </span>
                    <span className="mt-0.5 block truncate text-[13px] text-muted-foreground">
                      {[h.who, task(p.benchmark_id)].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  {here ? (
                    <span className="shrink-0 text-[12px] text-muted-foreground">Showing</span>
                  ) : (
                    <CaretRight weight="bold" className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden />
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="border-t border-border py-[18px] text-[13px] text-muted-foreground">Nothing else to look into.</p>
      )}
      {items.length > FIRST ? (
        <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className={cn("mt-3 text-[13px]", quietLink)}>
          {all ? "Show fewer" : `Show all (${items.length})`}
        </button>
      ) : null}
    </section>
  )
}

/* ── How steady a setup is ─────────────────────────────────────────────── */

/** The after run's setup across all its runs: separate runs of exactly the same setup pool
 *  like passes of one run. Any change to the setup starts a new one, so nothing here mixes
 *  a real change in with run-to-run noise. */
function Steadiness({ s, bench }: { s: LabSteadiness; bench: string }) {
  const [all, setAll] = useState(false)
  const runs = s.runs.length
  const tries = s.tries_per_question
  const across = runs > 1 ? `${runs} runs` : `${s.runs[0]?.passes ?? 1} passes`
  const figure = (n: number, words: string, title: string) => (
    <p className="min-w-0" title={title}>
      <span className="block text-[30px] font-semibold leading-tight tracking-[-0.01em] tabular-nums text-mm-dark">{n}</span>
      <span className="block text-[13px] text-muted-foreground">{words}</span>
    </p>
  )
  const shown = all ? s.mixed : s.mixed.slice(0, SHOWN)
  return (
    <section className={cn("mt-4 px-5 py-6 sm:px-8 sm:py-7", surface)} aria-labelledby="steady-title">
      <h4 id="steady-title" className="text-[15px] font-semibold text-mm-dark">
        How steady {s.configuration_name} is
      </h4>
      {s.questions === 0 ? (
        <p className="mt-2 text-[13px] text-muted-foreground">
          One try per question so far. Run this setup again on the same questions, or with 3 passes, to see it.
        </p>
      ) : (
        <>
          <p
            className="mt-1 text-[13px] text-muted-foreground"
            title={s.runs.map((r) => `${day(r.created_at)}: ${pct(r.accuracy, 0)}${r.passes > 1 ? `, ${r.passes} passes` : ""}`).join("\n")}
          >
            Across {across} of the same setup · {s.questions} {taskNoun(bench, s.questions)} tried{" "}
            {tries && tries.min === tries.max ? `${tries.min} times each` : tries ? `${tries.min}\u2013${tries.max} times` : ""}
            {s.pass_hat_3 != null ? ` · ${pct(s.pass_hat_3, 0)} chance three tries are all right` : ""}
          </p>
          <div className="mt-5 grid grid-cols-3 gap-4 sm:max-w-[520px]">
            {figure(s.always_right, "right every time", "Right on every try")}
            {figure(s.sometimes, "right sometimes", "Right on some tries, wrong on others")}
            {figure(s.never_right, "never right", "Wrong on every try")}
          </div>
          {s.mixed.length ? (
            <ul className="mt-6 divide-y divide-border border-t border-border">
              {shown.map((m) => (
                <li key={m.task_id} className="flex items-baseline gap-4 py-2.5 text-[13px]">
                  <span className="min-w-0 flex-1 truncate text-mm-dark" title={m.question ?? m.task_id}>
                    {m.question || m.task_id}
                  </span>
                  <span className="shrink-0 tabular-nums text-muted-foreground">
                    right {m.right} of {m.tries}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
          {s.mixed.length > SHOWN ? (
            <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className={cn("mt-2 text-[12px]", link)}>
              {all ? "Show fewer" : `Show all ${s.mixed.length}`}
            </button>
          ) : null}
        </>
      )}
    </section>
  )
}
