"""Application configuration.

Invariant I16 & I17:
- Every model name lives here (one setting per agent role).
- API keys come from environment variables and are never logged or hardcoded.
"""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Provider & credentials (from env only)
    llm_provider: str = "gemini"
    gemini_api_key: str = Field(default="", repr=False)
    fernet_key: str = Field(default="", repr=False)

    # Optional fallback provider (off by default, availability only)
    enable_fallback_provider: bool = False
    fallback_provider: str = ""

    # Per-role model names (Gemini free-tier defaults)
    guard_model: str = "gemini-3.5-flash-lite"
    planner_model: str = "gemini-3.5-flash-lite"
    schema_model: str = "gemini-3.5-flash-lite"
    sql_model: str = "gemini-3.5-flash-lite"
    mongo_model: str = "gemini-3.5-flash-lite"
    verifier_model: str = "gemini-3.5-flash-lite"
    composer_model: str = "gemini-3.5-flash-lite"
    embedding_model: str = "gemini-embedding-001"

    # LLM call controls
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 3
    llm_cache_ttl_seconds: int = 300

    # Pipeline & execution limits
    max_graph_retries: int = 2
    default_row_limit: int = 100
    max_row_limit: int = 1000
    statement_timeout_ms: int = 15000
    max_result_bytes: int = 1_048_576  # 1 MB
    max_explain_rows: int = 100_000
    verifier_sample_size: int = 5

    # Verification scoring weights & thresholds
    weight_intent_vs_query: float = 0.35
    weight_result_sanity: float = 0.25
    weight_back_translation: float = 0.20
    weight_llm_judge: float = 0.20
    verifier_accept_threshold: float = 0.80
    verifier_retry_threshold: float = 0.50

    # App storage & security
    app_db_url: str = "sqlite:///./app_state.db"
    allow_private_db_hosts: bool = False
    default_tenant_id: str = "tenant_demo"
    max_connections_per_tenant: int = 10


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
