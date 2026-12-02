from __future__ import annotations

from datetime import date

from app.config import settings

# USD per 1M tokens (input, output). List prices from each vendor's pricing page,
# checked 2026-12-02: openai.com/api/pricing (developers.openai.com/api/docs/pricing),
# Anthropic's model table, aistudio.google.com/docs/pricing. Update when vendors change them.
MODEL_PRICES: dict[str, tuple[float, float]] = {
    # OpenAI, current
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6.2-sol": (2.00, 10.00),
    "gpt-6.1-sol": (2.00, 10.00),
    "gpt-6-sol": (2.00, 10.00),
    "gpt-6.2-astra": (8.00, 40.00),
    "gpt-6-astra": (10.00, 50.00),
    "gpt-5.6-luna": (0.20, 1.20),
    "gpt-5.6-terra": (2.00, 12.00),
    "gpt-5.6-sol": (5.00, 30.00),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5": (1.25, 10.00),
    # OpenAI, older (kept so earlier runs and configurations still price)
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "o4-mini": (1.10, 4.40),
    "o3": (2.00, 8.00),
    # Anthropic
    "claude-haiku-5-5": (0.10, 0.50),  # prompts <= 100K tokens ($0.50 / $2.50 beyond)
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-fable-5-2": (8.00, 40.00),
    "claude-fable-5-1": (10.00, 50.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-opus-4-7": (5.00, 25.00),
    "claude-opus-4-6": (5.00, 25.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-opus-4-5": (5.00, 25.00),
    # Google, current (Gemini 3.1 Pro Preview: prompts <= 200K; $4 / $18 beyond)
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),  # introductory; see PRICE_CHANGES
    "gemini-3.6-flash": (0.75, 3.75),  # introductory; see PRICE_CHANGES
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-3.1-pro-preview": (2.00, 12.00),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
    # Google, older
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
}

# Announced price changes: from that date (UTC) the model costs the new price.
PRICE_CHANGES: dict[str, tuple[str, tuple[float, float]]] = {
    # Google: introductory Flash pricing ends 2026-12-31
    "gemini-3.8-flash": ("2027-01-01", (1.50, 7.50)),
    "gemini-3.6-flash": ("2027-01-01", (1.50, 7.50)),
}

# Cached-input price per 1M tokens where the vendor lists one that differs from
# CACHE_READ_MULTIPLIER below (the newer models discount cache reads much more).
CACHE_READ_PRICES: dict[str, float] = {
    "gpt-6-luna": 0.01,
    "gpt-6.1-terra": 0.05,
    "gpt-6.2-sol": 0.10,
    "gpt-6.1-sol": 0.10,
    "gpt-6-sol": 0.20,
    "gpt-6.2-astra": 0.40,
    "gpt-6-astra": 1.00,
    "gpt-5.6-luna": 0.02,
    "gpt-5.6-terra": 0.20,
    "gpt-5.6-sol": 0.50,
    "gpt-5-mini": 0.025,
    "gpt-5": 0.125,
    "gpt-4.1": 0.50,
    "gpt-4.1-mini": 0.10,
    "o3": 0.50,
    "claude-opus-5-5": 0.20,
    "claude-fable-5-2": 0.20,
    "claude-sonnet-5-5": 0.10,
}


def _base_name(model: str) -> str | None:
    """The price-table name for a model id, allowing dated snapshots
    (claude-sonnet-4-5-20250929, gpt-4o-mini-2024-07-18)."""
    if model in MODEL_PRICES:
        return model
    for name in sorted(MODEL_PRICES, key=len, reverse=True):
        if model.startswith(name):
            return name
    return None


def price_for(model: str, today: str | None = None) -> tuple[float, float]:
    model = model.split("/")[-1]  # litellm spells models "anthropic/claude-..."
    name = _base_name(model)
    if name is None:
        s = settings()
        return s["price_input_per_mtok"], s["price_output_per_mtok"]
    change = PRICE_CHANGES.get(name)
    if change and (today or date.today().isoformat()) >= change[0]:
        return change[1]
    return MODEL_PRICES[name]


# Prompt caching: what a cached input token costs relative to a fresh one.
# Anthropic: cache reads 10%, cache writes 125%. OpenAI: reads 50%. Google: reads 25%.
CACHE_READ_MULTIPLIER = {"anthropic": 0.10, "openai": 0.50, "google": 0.25}
CACHE_WRITE_MULTIPLIER = {"anthropic": 1.25, "openai": 1.00, "google": 1.00}


def _provider_of(model: str) -> str:
    m = model.lower()
    if m.startswith("claude"):
        return "anthropic"
    if m.startswith("gemini"):
        return "google"
    return "openai"


def cost_usd(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    *,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """`prompt_tokens` is every input token, cached ones included."""
    price_in, price_out = price_for(model)
    provider = _provider_of(model)
    fresh = max(0, prompt_tokens - cache_read_tokens - cache_write_tokens)
    name = _base_name(model.split("/")[-1])
    read_price = CACHE_READ_PRICES.get(name or "", price_in * CACHE_READ_MULTIPLIER[provider])
    return (
        (fresh + cache_write_tokens * CACHE_WRITE_MULTIPLIER[provider]) / 1_000_000 * price_in
        + cache_read_tokens / 1_000_000 * read_price
        + completion_tokens / 1_000_000 * price_out
    )
