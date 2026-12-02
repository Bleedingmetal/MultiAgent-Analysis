import { Suspense } from "react"

import Runs from "@/views/runs"

export default function Page() {
  return (
    <Suspense fallback={<div className="surface p-6 text-sm text-muted-foreground">Loading runs…</div>}>
      <Runs />
    </Suspense>
  )
}
