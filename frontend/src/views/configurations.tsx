"use client"

import {
  Bot,
  Clock3,
  Plus,
  Trash2,
  UserRound,
} from "lucide-react"

import Link from "next/link"

import {
  useEffect,
  useState,
} from "react"

import {
  Badge,
} from "@/components/ui/badge"

import {
  Button,
} from "@/components/ui/button"

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"

import {
  deleteConfiguration,
  getConfigurations,
} from "@/lib/configuration-storage"

import type {
  AgentConfiguration,
  ArchitectureType,
} from "@/types/configuration"

function architectureLabel(
  architecture:
    ArchitectureType,
) {
  switch (architecture) {
    case "single-agent":
      return "Single Agent"

    case "prompt-chaining":
      return "Prompt Chaining"

    case "routing":
      return "Routing"

    case "parallelization":
      return "Parallelization"

    case "evaluator-optimizer":
      return "Evaluator-Optimizer"

    case "autonomous-agent":
      return "Autonomous Agent"

    case "custom":
      return "Custom"
  }
}

function formatUpdatedDate(
  date: string,
) {
  return new Intl.DateTimeFormat(
    "en-US",
    {
      month: "short",
      day: "numeric",
      year: "numeric",

      hour: "numeric",
      minute: "2-digit",
    },
  ).format(
    new Date(date),
  )
}

const NODE_KIND: Record<string, string> = {
  router: "Router",
  "parallel-controller": "Controller",
  evaluator: "Evaluator",
  aggregator: "Aggregator",
  tool: "Tool",
}

/** The pipeline as a horizontal stepper: working nodes in run order on one rail,
 *  agents marked in the accent with their model, other nodes in grey. */
function Flow({ configuration }: { configuration: AgentConfiguration }) {
  const layerOrder = new Map(configuration.layers.map((l) => [l.id, l.order]))
  const nodes = [...configuration.nodes]
    .filter((n) => n.type !== "input" && n.type !== "output")
    .sort((a, b) => (layerOrder.get(a.layerId) ?? 0) - (layerOrder.get(b.layerId) ?? 0) || a.order - b.order)
  const shown = nodes.slice(0, 8)
  const more = nodes.length - shown.length
  const columns = Math.min(Math.max(shown.length + (more > 0 ? 1 : 0), 1), 4)
  return (
    <ol className="grid gap-y-4" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
      {shown.map((node, i) => {
        const agent = node.type === "model"
        const last = i === shown.length - 1 && more === 0
        return (
          <li key={node.id} className="relative min-w-0 pr-3">
            {/* the rail to the next step: a soft tone bar through the dots */}
            {!last ? <span aria-hidden className="absolute left-[9px] right-0 top-[3px] h-[3px] rounded-full bg-[#e9edf3]" /> : null}
            <span
              aria-hidden
              className={
                "relative block size-[9px] rounded-full ring-2 ring-white " + (agent ? "bg-mm-charge" : "bg-[#b9c2d0]")
              }
            />
            <p className="mt-2 truncate text-[13px] font-medium leading-5 text-mm-dark">{node.name}</p>
            <p className="truncate text-[12px] leading-4 text-muted-foreground">
              {agent ? node.modelSettings?.model ?? "model not set" : NODE_KIND[node.type] ?? node.type}
            </p>
          </li>
        )
      })}
      {more > 0 ? (
        <li className="relative min-w-0">
          <span aria-hidden className="relative block size-[9px] rounded-full bg-[#b9c2d0] ring-2 ring-white" />
          <p className="mt-2 text-[13px] text-muted-foreground">+{more} more</p>
        </li>
      ) : null}
    </ol>
  )
}

function ConfigurationCard({
  configuration,
  onDelete,
}: {
  configuration:
    AgentConfiguration

  onDelete: (
    id: string,
  ) => void
}) {
  const modelCount =
    configuration.nodes.filter(
      (node) =>
        node.type === "model",
    ).length

  return (
    <Card
      className="
        flex
        flex-col
        transition-colors
        hover:border-mm-charge/50
      "
    >
      <CardHeader>
        <div
          className="
            flex items-start
            justify-between
            gap-3
          "
        >
          <div className="min-w-0">
            <CardTitle
              className="
                truncate
                text-base
              "
            >
              {
                configuration.name
              }
            </CardTitle>
            {configuration.description ? (
              <CardDescription className="mt-1.5 line-clamp-2">
                {configuration.description}
              </CardDescription>
            ) : null}
          </div>

          <Badge
            variant="secondary"
            className="shrink-0"
          >
            {architectureLabel(
              configuration.architecture,
            )}
          </Badge>
        </div>
      </CardHeader>

      <CardContent
        className="
          flex flex-1
          flex-col
          gap-5
        "
      >
        <Flow configuration={configuration} />

        <div className="mt-auto flex flex-col gap-3">

        <div
          className="
            flex flex-wrap
            gap-4
            text-xs
            text-muted-foreground
          "
        >
          <div className="flex items-center gap-1.5">
            <Bot className="size-3.5" />

            <span>
              {modelCount}{" "}
              {modelCount === 1
                ? "model"
                : "models"}
            </span>
          </div>

          <div className="flex items-center gap-1.5">
            <Clock3 className="size-3.5" />

            <span>
              {formatUpdatedDate(
                configuration.updatedAt,
              )}
            </span>
          </div>

          {configuration.createdBy ? (
            <div className="flex items-center gap-1.5">
              <UserRound className="size-3.5" />

              <span>
                {configuration.mine
                  ? `${configuration.createdBy} (you)`
                  : configuration.createdBy}
              </span>
            </div>
          ) : null}
        </div>

        <div className="flex items-center gap-2">
          <Button
            render={
              <Link
                href={`/configurations/${configuration.id}`}
              />
            }
            className="flex-1"
          >
            Open
          </Button>

          {configuration.mine !== false ? (
            <Button
              variant="outline"
              size="icon"
              onClick={() =>
                onDelete(
                  configuration.id,
                )
              }
              aria-label="Delete configuration"
            >
              <Trash2 className="size-4" />
            </Button>
          ) : null}
        </div>
        </div>
      </CardContent>
    </Card>
  )
}

export default function Configurations() {
  const [
    configurations,
    setConfigurations,
  ] =
    useState<
      AgentConfiguration[]
    >([])

  const [
    loadError,
    setLoadError,
  ] = useState<string | null>(null)

  function reload() {
    getConfigurations()
      .then((list) => {
        setConfigurations(list)
        setLoadError(null)
      })
      .catch((err: unknown) =>
        setLoadError(
          err instanceof Error ? err.message : "The backend did not answer.",
        ),
      )
  }

  useEffect(() => {
    reload()
  }, [])

  async function handleDelete(
    id: string,
  ) {
    const configuration =
      configurations.find(
        (item) =>
          item.id === id,
      )

    if (!configuration) {
      return
    }

    const confirmed =
      window.confirm(
        `Delete "${configuration.name}"?`,
      )

    if (!confirmed) {
      return
    }

    try {
      await deleteConfiguration(
        id,
      )
    } catch (err) {
      window.alert(
        `Delete failed: ${err instanceof Error ? err.message : "the backend did not answer."}`,
      )
    }

    reload()
  }

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6">
      <div className="rise-in">
        <h2 className="text-[28px] font-semibold tracking-tight text-mm-dark">
          Configurations
        </h2>
      </div>

      <div
        className="
          grid gap-4
          md:grid-cols-2
          xl:grid-cols-3
        "
      >
        <Link
          href="/configurations/new"
          className="block"
        >
          <Card
            className="
              flex min-h-[220px]
              h-full
              cursor-pointer
              items-center
              justify-center
              border-dashed
              border-mm-charge/40
              transition-colors
              hover:border-mm-charge
              hover:bg-mm-charge/5
            "
          >
            <CardContent
              className="
                flex flex-col
                items-center
                justify-center
                gap-3
                py-8
                text-center
              "
            >
              <div
                className="
                  flex size-11
                  items-center
                  justify-center
                  rounded-lg
                  border
                  bg-muted
                "
              >
                <Plus className="size-5" />
              </div>

              <div>
                <p className="text-sm font-medium">
                  New Configuration
                </p>

                <p
                  className="
                    mt-1
                    text-xs
                    text-muted-foreground
                  "
                >
                  Create a new agent
                  architecture.
                </p>
              </div>
            </CardContent>
          </Card>
        </Link>

        {configurations.map(
          (configuration) => (
            <ConfigurationCard
              key={
                configuration.id
              }
              configuration={
                configuration
              }
              onDelete={
                handleDelete
              }
            />
          ),
        )}
      </div>

      {loadError ? (
        <p className="text-center text-sm text-destructive">
          Couldn&apos;t load configurations: {loadError}
        </p>
      ) : null}

      {!loadError && configurations.length ===
        0 && (
        <p
          className="
            text-center
            text-xs
            text-muted-foreground
          "
        >
          No saved configurations yet.
          Create one to get started.
        </p>
      )}
    </div>
  )
}