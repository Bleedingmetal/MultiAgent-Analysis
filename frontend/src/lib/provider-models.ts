import type { ModelProvider } from "@/types/configuration"

// Default for new agents, templates, and anything without its own model: the
// cheapest Claude. Each provider's list starts with its cheapest model, which is
// what a node gets when its provider changes.
export const DEFAULT_PROVIDER: ModelProvider = "anthropic"
export const DEFAULT_MODEL = "claude-haiku-5-5"

export const PROVIDER_MODELS: Record<
  ModelProvider,
  { id: string; label: string }[]
> = {
  // Current models first (cheapest → most capable), then older ones kept so existing
  // configurations still show their model. Prices live in backend/app/pricing.py.
  openai: [
    { id: "gpt-6-luna", label: "GPT-6 Luna" },
    { id: "gpt-6.1-terra", label: "GPT-6.1 Terra" },
    { id: "gpt-6.2-sol", label: "GPT-6.2 Sol" },
    { id: "gpt-6.2-astra", label: "GPT-6.2 Astra" },
    { id: "gpt-5.6-luna", label: "GPT-5.6 Luna" },
    { id: "gpt-5.6-terra", label: "GPT-5.6 Terra" },
    { id: "gpt-5.6-sol", label: "GPT-5.6 Sol" },
    { id: "gpt-4o-mini", label: "gpt-4o-mini (older)" },
    { id: "gpt-4o", label: "gpt-4o (older)" },
    { id: "gpt-4.1-mini", label: "gpt-4.1-mini (older)" },
    { id: "gpt-4.1", label: "gpt-4.1 (older)" },
    { id: "o4-mini", label: "o4-mini (older)" },
  ],
  anthropic: [
    { id: "claude-haiku-5-5", label: "Claude Haiku 5.5" },
    { id: "claude-sonnet-5-5", label: "Claude Sonnet 5.5" },
    { id: "claude-opus-5-5", label: "Claude Opus 5.5" },
    { id: "claude-fable-5-2", label: "Claude Fable 5.2" },
    { id: "claude-sonnet-4-6", label: "Claude Sonnet 4.6 (older)" },
    { id: "claude-haiku-4-5", label: "Claude Haiku 4.5 (older)" },
  ],
  google: [
    { id: "gemini-3.1-flash-lite", label: "Gemini 3.1 Flash-Lite" },
    { id: "gemini-3.8-flash", label: "Gemini 3.8 Flash" },
    { id: "gemini-4-hydrogen", label: "Gemini 4 Hydrogen" },
    { id: "gemini-4-neon", label: "Gemini 4 Neon" },
    { id: "gemini-4-carbon", label: "Gemini 4 Carbon" },
    { id: "gemini-2.0-flash", label: "Gemini 2.0 Flash (older)" },
    { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash (older)" },
    { id: "gemini-2.5-pro", label: "Gemini 2.5 Pro (older)" },
  ],
  local: [
    { id: "llama3.1", label: "Llama 3.1" },
    { id: "mistral", label: "Mistral" },
  ],
  other: [
    { id: "custom", label: "Custom" },
  ],
}

export function modelsForProvider(provider: ModelProvider) {
  return PROVIDER_MODELS[provider] ?? PROVIDER_MODELS.other
}

export function defaultModelForProvider(provider: ModelProvider) {
  return modelsForProvider(provider)[0]?.id ?? DEFAULT_MODEL
}

/** Provider for a model id (matches the backend's infer_provider). */
export function providerForModel(model: string): ModelProvider {
  const m = model.toLowerCase()
  if (m.startsWith("claude")) return "anthropic"
  if (m.startsWith("gemini")) return "google"
  return "openai"
}

// Providers the backend can call (app/llm.py). Google also needs GOOGLE_API_KEY.
export const EXECUTABLE_PROVIDERS: ModelProvider[] = ["openai", "anthropic", "google"]

export function isExecutableProvider(provider?: ModelProvider | string | null) {
  return EXECUTABLE_PROVIDERS.includes(provider as ModelProvider)
}
