import {
  deleteConfigurationApi,
  getConfigurationApi,
  listConfigurationsApi,
  saveConfigurationApi,
} from "@/lib/api"
import {
  providerForModel,
} from "@/lib/provider-models"
import {
  singleAgentTemplate,
} from "@/data/configuration-templates"

import type {
  AgentConfiguration,
} from "@/types/configuration"

// Configurations are saved by the backend in shared-runs/<name>/configurations/, next
// to that person's runs, so they are shared through git like runs: commit and push to
// share yours, pull to get everyone's. <name> is the same RUN_OWNER the runs use. Anyone
// can open and run anyone's configuration; only its creator can change or delete it.

// Before this, configurations lived only in this browser. They are uploaded to this
// person's folder the first time the list loads, then the old copy is left alone.
const OLD_STORAGE_KEY =
  "massmutual-agent-configurations-v1"
const MOVED_KEY =
  "massmutual-configurations-moved-to-shared-runs-v1"

let moving: Promise<void> | null = null

function moveBrowserConfigurations(): Promise<void> {
  if (typeof window === "undefined") return Promise.resolve()
  moving ??= (async () => {
    let stored: AgentConfiguration[] = []
    try {
      if (localStorage.getItem(MOVED_KEY)) return
      stored = JSON.parse(localStorage.getItem(OLD_STORAGE_KEY) ?? "[]")
    } catch {
      return
    }
    if (Array.isArray(stored) && stored.length) {
      const { configurations: existing } = await listConfigurationsApi<AgentConfiguration>()
      const known = new Set(existing.map((c) => c.id))
      for (const configuration of stored) {
        if (configuration?.id && !known.has(configuration.id)) {
          await saveConfigurationApi(configuration)
        }
      }
    }
    try {
      localStorage.setItem(MOVED_KEY, new Date().toISOString())
    } catch {
      /* storage unavailable: the upload skips ids already saved next time */
    }
  })().catch(() => {
    moving = null // backend offline: try again on the next load
  })
  return moving
}

/** Everyone's configurations, newest change first, each with `createdBy`. */
export async function getConfigurations(): Promise<AgentConfiguration[]> {
  await moveBrowserConfigurations()
  const { configurations } = await listConfigurationsApi<AgentConfiguration>()
  return configurations
}

export async function getConfiguration(
  id: string,
): Promise<AgentConfiguration | undefined> {
  await moveBrowserConfigurations()
  return getConfigurationApi<AgentConfiguration>(id)
}

/** Save one of your own configurations. Someone else's is saved as your own copy. */
export async function saveConfiguration(
  configuration: AgentConfiguration,
): Promise<AgentConfiguration> {
  const toSave =
    configuration.mine === false
      ? asOwnCopy(configuration)
      : configuration
  return saveConfigurationApi({
    ...toSave,
    updatedAt: new Date().toISOString(),
  })
}

export async function deleteConfiguration(
  id: string,
): Promise<void> {
  await deleteConfigurationApi(id)
}

function asOwnCopy(
  configuration: AgentConfiguration,
): AgentConfiguration {
  const now = new Date().toISOString()
  const { createdBy, mine, ...rest } = configuration
  void mine
  return {
    ...rest,
    id: crypto.randomUUID(),
    name: `${configuration.name} (copy of ${createdBy ?? "a teammate"}'s)`,
    createdAt: now,
    updatedAt: now,
  }
}

export function createNewConfiguration():
  AgentConfiguration {
  const now =
    new Date().toISOString()

  return {
    ...structuredClone(
      singleAgentTemplate,
    ),

    id:
      crypto.randomUUID(),

    name:
      "Untitled Configuration",

    description:
      undefined,

    createdAt:
      now,

    updatedAt:
      now,
  }
}

/** Clone a run's config snapshot into a new configuration of yours, for edit + rerun. */
export async function cloneConfigurationFromSnapshot(
  snapshot: AgentConfiguration,
  options?: {
    name?: string
    modelOverride?: string
  },
): Promise<AgentConfiguration> {
  const now = new Date().toISOString()
  const cloned = structuredClone(snapshot)
  delete cloned.createdBy
  delete cloned.mine

  if (options?.modelOverride) {
    const modelNode = cloned.nodes.find((n) => n.type === "model")
    if (modelNode) {
      modelNode.modelSettings = {
        provider: providerForModel(options.modelOverride),
        model: options.modelOverride,
        temperature: modelNode.modelSettings?.temperature ?? 0.2,
        maxTokens: modelNode.modelSettings?.maxTokens,
        systemPrompt: modelNode.modelSettings?.systemPrompt,
      }
    }
  }

  return saveConfiguration({
    ...cloned,
    id: crypto.randomUUID(),
    name:
      options?.name ??
      `${cloned.name || "Config"} (from run)`,
    createdAt: now,
    updatedAt: now,
  })
}
