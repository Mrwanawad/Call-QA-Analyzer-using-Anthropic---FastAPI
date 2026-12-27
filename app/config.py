"""Application configuration loaded from environment variables (.env supported)."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "anthropic" | "openai" | "fake" (fake = deterministic offline provider for tests/demo)
    llm_provider: str = "anthropic"

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    # Opus 5.5 always thinks; effort controls depth and spend. low | medium | high | xhigh | max
    anthropic_effort: str = "medium"

    openai_api_key: str = ""
    openai_model: str = "gpt-6.2-sol"
    # none | minimal | low | medium | high
    openai_reasoning_effort: str = "medium"

    # NVIDIA API catalog (build.nvidia.com), OpenAI-compatible Chat Completions.
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = ""
    # json_schema | json_object | none (how structured output is requested)
    nvidia_json_mode: str = "json_schema"
    # on | off. Reasoning models think for minutes on NVIDIA's free tier; off answers in seconds.
    nvidia_thinking: str = "off"

    # Ordered failover chain, e.g. "anthropic,nvidia". Empty = just LLM_PROVIDER.
    # Providers without a key are skipped, so one setting works in every environment.
    llm_provider_chain: str = ""
    circuit_failure_threshold: int = 3  # failures in a row before a provider is skipped
    circuit_cooldown_seconds: float = 60.0  # how long it is skipped before one trial call

    max_output_tokens: int = 16000
    llm_timeout_seconds: float = 90.0  # per attempt, enforced by the SDK client
    call_deadline_seconds: float = 240.0  # hard cap per call, across all attempts and queueing
    llm_max_attempts: int = 3  # total attempts for transient errors and malformed replies
    llm_retry_base_seconds: float = 1.0  # exponential backoff start (with jitter)
    max_concurrent_llm_calls: int = 8  # process-wide cap across all requests
    max_batch_size: int = 50
    max_transcript_chars: int = 50_000

    # Postgres for results. Empty = results are not persisted (API still works).
    database_url: str = ""
    # Bearer token for GET /analyses*. Empty = those endpoints are disabled.
    admin_token: str = ""

    # Public demo guard rails (in-memory, per process).
    rate_limit_per_ip_per_hour: int = 0  # 0 = disabled
    daily_call_budget: int = 0  # 0 = disabled; max LLM analyses per UTC day across all users

    log_level: str = "INFO"

    def provider_chain(self) -> list[str]:
        names = self.llm_provider_chain or self.llm_provider
        return [n.strip().lower() for n in names.split(",") if n.strip()]


settings = Settings()
