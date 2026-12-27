"""List prices (USD per 1M tokens) used to estimate cost per call.

Checked against the providers' pricing pages on 2026-12-26. Update when prices change.
Thinking/reasoning tokens are billed as output tokens and are included in output_tokens.
"""

PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    # Anthropic
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
    # OpenAI
    "gpt-6.2-sol": (2.00, 10.00),
    # Offline fake provider
    "fake-qa-model": (0.0, 0.0),
}


# Providers billed per account rather than per token (NVIDIA API catalog free credits).
FREE_PROVIDERS = {"nvidia", "fake"}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int, provider: str | None = None) -> float | None:
    if provider in FREE_PROVIDERS:
        return 0.0
    prices = PRICES_PER_MTOK.get(model)
    if prices is None:
        # Providers sometimes echo a dated snapshot id; match on prefix.
        prices = next((p for name, p in PRICES_PER_MTOK.items() if model.startswith(name)), None)
    if prices is None:
        return None
    input_price, output_price = prices
    return round((input_tokens * input_price + output_tokens * output_price) / 1_000_000, 6)
