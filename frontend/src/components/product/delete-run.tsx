"use client"

import { useEffect, useState } from "react"
import { ArrowCounterClockwise, Trash } from "@phosphor-icons/react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { deleteRun, getHealth, restoreRun } from "@/lib/api"

/** This laptop's person (folder under shared-runs/), fetched once per page load. */
let ownerPromise: Promise<string | null> | null = null
export function useRunOwner() {
  const [owner, setOwner] = useState<string | null>(null)
  useEffect(() => {
    ownerPromise ??= getHealth()
      .then((h) => h.run_owner ?? null)
      .catch(() => null)
    let live = true
    ownerPromise.then((o) => live && setOwner(o))
    return () => {
      live = false
    }
  }, [])
  return owner
}

/** Whether this laptop's person may delete or restore a run (only their own). */
export function canManage(owner: string | null, ranBy?: string | null) {
  return Boolean(owner && ranBy && owner === ranBy)
}

/**
 * Soft delete with double confirmation: the button opens a dialog that says what happens,
 * and the Delete button there stays disabled until the run's id is typed.
 */
export function DeleteRunButton({
  runId,
  running = false,
  compact = false,
  className,
  onDone,
}: {
  runId: string
  className?: string
  /** An end-to-end run still going: deleting it also stops it */
  running?: boolean
  /** Icon-only, for table rows */
  compact?: boolean
  onDone?: () => void
}) {
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const matches = typed.trim().toUpperCase() === runId.toUpperCase()

  function close(next: boolean) {
    setOpen(next)
    if (!next) {
      setTyped("")
      setError(null)
    }
  }

  async function confirm() {
    if (!matches) return
    setBusy(true)
    setError(null)
    try {
      await deleteRun(runId)
      close(false)
      onDone?.()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the run")
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      {compact ? (
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Delete ${runId}`}
          title="Delete run"
          className="text-muted-foreground hover:text-destructive"
          onClick={() => setOpen(true)}
        >
          <Trash />
        </Button>
      ) : (
        <Button variant="destructive" className={className} onClick={() => setOpen(true)}>
          <Trash data-icon="inline-start" />
          Delete run
        </Button>
      )}
      <Dialog open={open} onOpenChange={close}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Delete {runId}?</DialogTitle>
            <DialogDescription>
              {running ? "The run is still going; deleting it stops it first. " : ""}
              It disappears from Runs, the Overview, the Lab and every metric, for the whole team once you
              push. Nothing is erased: it stays under Runs → Deleted, where you can restore it.
            </DialogDescription>
          </DialogHeader>
          <form
            className="grid gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              void confirm()
            }}
          >
            <label htmlFor={`confirm-${runId}`} className="text-[13px] text-muted-foreground">
              To confirm, type <span className="font-data font-medium text-foreground">{runId}</span>
            </label>
            <Input
              id={`confirm-${runId}`}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              className="font-data"
              autoFocus
            />
            {error ? <p className="text-[13px] text-destructive">{error}</p> : null}
          </form>
          <DialogFooter>
            <Button variant="outline" onClick={() => close(false)} disabled={busy}>
              Cancel
            </Button>
            <Button variant="destructive" disabled={!matches || busy} onClick={() => void confirm()}>
              {busy ? "Deleting…" : "Delete run"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

export function RestoreRunButton({
  runId,
  compact = false,
  className,
  onDone,
}: {
  runId: string
  compact?: boolean
  className?: string
  onDone?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function restore() {
    setBusy(true)
    setError(null)
    try {
      await restoreRun(runId)
      onDone?.()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not restore the run")
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className="inline-flex items-center gap-2">
      <Button variant="outline" size={compact ? "sm" : "default"} className={className} disabled={busy} onClick={() => void restore()}>
        <ArrowCounterClockwise data-icon="inline-start" />
        {busy ? "Restoring…" : "Restore"}
      </Button>
      {error ? <span className="text-[12px] text-destructive">{error}</span> : null}
    </span>
  )
}

/** Shown at the top of a deleted run's page. */
export function DeletedBanner({
  runId,
  deletedAt,
  canRestore,
  onRestored,
}: {
  runId: string
  deletedAt: string
  canRestore: boolean
  onRestored?: () => void
}) {
  const when = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
    .format(new Date(deletedAt))
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-destructive/25 bg-destructive/5 px-5 py-3.5">
      <p className="text-sm text-mm-dark">
        <span className="font-semibold">Deleted {when}.</span>{" "}
        <span className="text-muted-foreground">
          Hidden from Runs, the Overview, the Lab and metrics; its results are kept.
        </span>
      </p>
      {canRestore ? <RestoreRunButton runId={runId} onDone={onRestored} className="h-9 rounded-full px-4" /> : null}
    </div>
  )
}
