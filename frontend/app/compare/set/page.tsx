import { Suspense } from "react"

import RunSet from "@/views/run-set"

export const metadata = { title: "Compare runs · MassMutual" }

export default function Page() {
  return (
    <Suspense fallback={<div className="surface p-6 text-sm text-muted-foreground">Loading the comparison…</div>}>
      <RunSet />
    </Suspense>
  )
}
