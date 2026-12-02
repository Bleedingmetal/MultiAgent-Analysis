"use client"

/*
 * Compare a chosen set of runs: only these runs, on the questions every one of them graded.
 * Picked on the Runs page; the set lives in the URL (?runs=E2E-A,E2E-B,...) so a link opens the
 * same comparison. The left of the opening row says which run is best and whether its lead is real
 * (the Lab's paired too-close-to-call test, against each other run); the right is the trade-off map
 * of just these runs. Below, every run's accuracy with its 95% range, cost per correct answer,
 * median and slowest-tenth time and n, all on the shared questions.
 */

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { useMemo } from "react"

import { pct, secs, usd, when } from "@/components/product/batch-results"
import { type LabSet, type LabSetRun, getLabSet, taskNoun } from "@/lib/api"
import { cn } from "@/lib/utils"
import { arch, surface } from "@/views/compare"
import { ErrorLine, LeadSkeleton, RedTab, TradeOffMap, focusRing, link, task, useLoad } from "@/views/lab"

const fetchSet = (key: string) => getLabSet(key.split(","))
const NO_TARGET = { acc: null, cost: null }

/** The ids in ?runs=, in order, without repeats. */
export function parseRunIds(value: string | null) {
  return [...new Set((value ?? "").split(",").map((s) => s.trim()).filter(Boolean))]
}

const range = (r: LabSetRun) =>
  r.accuracy_low != null && r.accuracy_high != null ? `${(r.accuracy_low * 100).toFixed(0)}–${(r.accuracy_high * 100).toFixed(0)}%` : null

/** What the best run's lead over one other run amounts to, in a word or two. */
function standing(r: LabSetRun, best: string | null) {
  if (r.batch_id === best) return { word: "Best", tone: "best" as const, title: "Most accurate on the shared questions; ties go to the cheaper per correct answer" }
  switch (r.verdict) {
    case "real":
      return { word: "Behind", tone: "behind" as const, title: "The best run is ahead of this one by more than luck" }
    case "too-close":
      return {
        word: "Too close",
        tone: "close" as const,
        title: r.more_questions
          ? `Too close to call against the best run. About ${r.more_questions} more ${r.more_questions === 1 ? "question" : "questions"} would settle it${r.cost_to_settle_usd ? ` (about ${usd(r.cost_to_settle_usd)})` : ""}`
          : "Too close to call against the best run",
      }
    case "no-change":
      return { word: "Same", tone: "close" as const, title: "Exactly as accurate as the best run on every shared question" }
    default:
      return { word: "—", tone: "close" as const, title: "Too few shared questions to judge" }
  }
}

export default function RunSet() {
  const params = useSearchParams()
  const router = useRouter()
  const ids = useMemo(() => parseRunIds(params.get("runs")), [params])
  const key = ids.length >= 2 ? ids.join(",") : null
  const set = useLoad(key, fetchSet)
  const back = `/runs?runs=${ids.map(encodeURIComponent).join(",")}`
  const bench = set.data?.benchmark_id

  /** Open one run against the best (or, for the best, against the runner-up) in the Lab's pair view. */
  function openInLab(id: string, asBefore = true) {
    const d = set.data
    if (!d?.best) return
    const other = id === d.best ? d.runner_up : d.best
    if (!other) return
    const [a, b] = asBefore ? [id, other] : [other, id]
    router.push(`/compare?benchmark=${encodeURIComponent(d.benchmark_id)}&a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`)
  }

  return (
    <div className="mx-auto w-full max-w-[1180px]">
      <header className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2 px-1 sm:px-6">
        <h2 className="text-[24px] font-semibold tracking-[-0.01em] text-mm-dark">
          Compare runs
          {bench ? <span className="ml-2 text-[15px] font-normal tracking-normal text-muted-foreground">{task(bench)}</span> : null}
        </h2>
        <Link href={back} className={cn("text-[13px]", link)}>
          Change the runs
        </Link>
      </header>

      {!key ? (
        <div className={cn("mt-5 px-5 py-8 sm:px-8", surface)}>
          <RedTab />
          <h3 className="mt-3.5 text-[17px] font-semibold text-mm-dark">Pick at least two runs</h3>
          <p className="mt-2 text-[15px] text-muted-foreground">
            Tick end-to-end runs on{" "}
            <Link href={back} className={link}>
              Runs
            </Link>
            , then choose Compare selected.
          </p>
        </div>
      ) : (
        <>
          <div className={cn("mt-5 grid gap-y-10 px-5 py-6 sm:px-8 sm:py-8 lg:grid-cols-[1fr_1.15fr] lg:gap-x-14", surface)}>
            <section className="min-w-0" aria-label="Which run is best">
              {set.loading ? (
                <LeadSkeleton />
              ) : set.error ? (
                <ErrorLine what="The comparison" message={set.error} onRetry={set.retry} />
              ) : set.data ? (
                <SetLead d={set.data} />
              ) : null}
            </section>
            <section className="min-w-0" aria-label="Cost and accuracy of these runs">
              {set.loading ? (
                <div aria-hidden className="h-[240px] animate-pulse rounded-[4px] bg-muted/60 sm:h-[300px]" />
              ) : set.data && set.data.shared ? (
                <TradeOffMap
                  runs={set.data.runs}
                  a={set.data.runner_up}
                  b={set.data.best}
                  bench={set.data.benchmark_id}
                  target={NO_TARGET}
                  onPick={openInLab}
                  words={{ a: "Runner-up", b: "Best" }}
                  arrow={false}
                />
              ) : null}
            </section>
          </div>
          {set.data && set.data.shared ? <SetTable d={set.data} /> : null}
        </>
      )}
    </div>
  )
}

function SetLead({ d }: { d: LabSet }) {
  const noun = (n: number) => taskNoun(d.benchmark_id, n)
  const best = d.runs.find((r) => r.batch_id === d.best)
  if (!d.comparable || !best || best.accuracy == null) {
    return (
      <div>
        <RedTab />
        <h3 className="mt-3.5 text-[15px] font-semibold leading-snug text-muted-foreground text-balance">These runs can&rsquo;t be compared fairly</h3>
        <p className="mt-3 tabular-nums text-[64px] font-semibold leading-[0.95] tracking-[-0.03em] text-mm-dark sm:text-[88px]">
          {d.shared}
          <span className="ml-3 text-[22px] font-normal tracking-normal text-muted-foreground sm:text-[28px]">{noun(d.shared)} in common</span>
        </p>
        <p className="mt-4 text-[15px] text-muted-foreground text-pretty">
          Runs are compared only on the {noun(2)} all of them graded, and these share too few to judge.
        </p>
      </div>
    )
  }
  const tied = d.runs.filter((r) => d.tied_with_best.includes(r.batch_id))
  const names = (rs: LabSetRun[]) =>
    rs.length <= 2 ? rs.map((r) => r.configuration_name).join(" and ") : `${rs.length - 1} others and ${rs[rs.length - 1].configuration_name}`
  const headline =
    d.lead === "real"
      ? `${best.configuration_name} is the most accurate, ahead of every other run by more than luck`
      : d.lead === "no-change"
        ? `Every run is exactly as accurate as ${best.configuration_name}`
        : `${best.configuration_name} leads, but it’s too close to call against ${names(tied)}`
  const r = range(best)
  return (
    <div>
      <RedTab />
      <h3 className="mt-3.5 text-[15px] font-semibold leading-snug text-muted-foreground text-balance">{headline}</h3>
      <p
        className="mt-3 cursor-help tabular-nums text-[64px] font-semibold leading-[0.95] tracking-[-0.03em] text-mm-dark sm:text-[88px]"
        title={`${best.configuration_name}, ${when(best.created_at)}: accuracy on the ${d.shared} shared ${noun(d.shared)}`}
      >
        {pct(best.accuracy, 1)}
      </p>
      <p className="mt-4 text-[20px] text-mm-dark sm:text-[22px]">
        <span className="cursor-help" title="Cost per correct answer on the shared questions">
          {usd(best.cost_per_correct_usd)} per correct answer
        </span>
        <span className="text-muted-foreground">{" · "}</span>
        <span className="cursor-help" title={`Median time per ${noun(1)}; the slowest tenth took ${secs(best.time_p95_sec)}`}>
          {secs(best.time_median_sec)} median
        </span>
      </p>
      <p className="mt-2.5 text-[15px] text-muted-foreground text-pretty">
        {r ? `95% range ${r}. ` : ""}
        Same {d.shared} {noun(d.shared)} across {d.runs.length} runs.
      </p>
    </div>
  )
}

function SetTable({ d }: { d: LabSet }) {
  const head = "px-3 py-2.5 font-medium first:pl-0 last:pr-0"
  const cell = "px-3 py-3 first:pl-0 last:pr-0"
  const num = "text-right font-data tabular-nums"
  const lab = (id: string) => {
    const other = id === d.best ? d.runner_up : d.best
    return other ? `/compare?benchmark=${encodeURIComponent(d.benchmark_id)}&a=${encodeURIComponent(id)}&b=${encodeURIComponent(other)}` : null
  }
  return (
    <section className={cn("mt-6 px-5 py-6 sm:px-8", surface)} aria-label="Every run in this comparison">
      <h3 className="text-[15px] font-semibold text-mm-dark">
        On the {d.shared} shared {taskNoun(d.benchmark_id, d.shared)}
      </h3>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[820px] text-left text-[13px]">
          <thead className="border-b border-border text-[12px] text-muted-foreground">
            <tr>
              <th className={head}>Run</th>
              <th className={cn(head, "text-right")} title="Accuracy with its 95% Wilson range">
                Accuracy
              </th>
              <th className={cn(head, "text-right")}>Cost per correct</th>
              <th className={cn(head, "text-right")}>Median time</th>
              <th className={cn(head, "text-right")} title="95th percentile time per question">
                Slowest tenth
              </th>
              <th className={cn(head, "text-right")}>n</th>
              <th className={head}>Against the best</th>
            </tr>
          </thead>
          <tbody>
            {d.runs.map((r) => {
              const s = standing(r, d.best)
              const href = lab(r.batch_id)
              return (
                <tr key={r.batch_id} className="border-b border-border last:border-0">
                  <td className={cn(cell, "max-w-[300px]")}>
                    <Link href={`/runs/e2e/${r.batch_id}`} className={cn("block truncate font-medium text-mm-dark hover:underline", focusRing)} title={r.configuration_name}>
                      {r.configuration_name}
                    </Link>
                    <span className="block truncate text-[12px] text-muted-foreground" title={`${r.batch_id} · ${r.models.join(", ")}`}>
                      {arch(r.architecture).label} · {r.models.join(", ")} · {when(r.created_at)}
                      {r.ran_by ? ` · ${r.ran_by}` : ""}
                    </span>
                  </td>
                  <td className={cn(cell, num)}>
                    <span className="text-mm-dark">{pct(r.accuracy, 1)}</span>
                    {range(r) ? <span className="block text-[12px] text-muted-foreground">{range(r)}</span> : null}
                  </td>
                  <td className={cn(cell, num, "text-mm-dark")}>{usd(r.cost_per_correct_usd)}</td>
                  <td className={cn(cell, num, "text-mm-dark")}>{secs(r.time_median_sec)}</td>
                  <td className={cn(cell, num, "text-muted-foreground")}>{secs(r.time_p95_sec)}</td>
                  <td className={cn(cell, num, "text-muted-foreground")} title={r.passes > 1 ? `${r.passes} passes per question` : undefined}>
                    {r.passes > 1 ? `${r.n} × ${r.passes}` : r.n}
                  </td>
                  <td className={cell}>
                    <span className="inline-flex items-center gap-3 whitespace-nowrap">
                      <span
                        title={s.title}
                        className={cn(
                          "cursor-help",
                          s.tone === "best" ? "font-medium text-mm-charge" : s.tone === "behind" ? "text-muted-foreground" : "text-mm-dark",
                        )}
                      >
                        {s.word}
                      </span>
                      {href ? (
                        <Link href={href} className={cn("text-[12px]", link)} title={r.batch_id === d.best ? "Open against the runner-up in the Lab" : "Open against the best in the Lab"}>
                          Open in Lab
                        </Link>
                      ) : null}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}
