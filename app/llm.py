"""Single LLM and embedding wrapper (Invariant I16 & I17).

- Gemini API via google-genai by default (free tier).
- All model names come from app/config.py.
- Never logs API keys, prompts with secrets, or raw row data.
- Includes timeout, exponential backoff on 429/5xx, structured Pydantic output,
  and an in-memory TTL response cache to conserve free-tier quota.
"""

import hashlib
import json
import logging
import time
from typing import Literal, TypeVar

from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

AgentRole = Literal["guard", "planner", "schema", "sql", "mongo", "verifier", "composer"]


class LLMUnavailableError(RuntimeError):
    """Raised when the hosted LLM API is unavailable or rate-limited."""


class _TTLCache:
    def __init__(self, ttl_seconds: int = 300, max_items: int = 512) -> None:
        self._ttl = ttl_seconds
        self._max = max_items
        self._store: dict[str, tuple[float, object]] = {}

    def get(self, key: str) -> object | None:
        item = self._store.get(key)
        if not item:
            return None
        ts, val = item
        if time.monotonic() - ts > self._ttl:
            self._store.pop(key, None)
            return None
        return val

    def set(self, key: str, val: object) -> None:
        if len(self._store) >= self._max:
            oldest = min(self._store.items(), key=lambda kv: kv[1][0])[0]
            self._store.pop(oldest, None)
        self._store[key] = (time.monotonic(), val)


_RESPONSE_CACHE = _TTLCache()
_EMBED_CACHE = _TTLCache(ttl_seconds=3600, max_items=2048)


def get_model_for_role(role: AgentRole) -> str:
    """Resolve configured model name for an agent role."""
    s = get_settings()
    mapping = {
        "guard": s.guard_model,
        "planner": s.planner_model,
        "schema": s.schema_model,
        "sql": s.sql_model,
        "mongo": s.mongo_model,
        "verifier": s.verifier_model,
        "composer": s.composer_model,
    }
    return mapping[role]


def has_llm_key() -> bool:
    """Return True if a hosted LLM API key is configured."""
    return bool(get_settings().gemini_api_key.strip())


def _is_retryable(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(code in msg for code in ("429", "500", "502", "503", "504", "rate", "quota", "timeout"))


def call_structured(
    role: AgentRole,
    system_prompt: str,
    user_prompt: str,
    response_model: type[T],
    use_cache: bool = True,
) -> T:
    """Call the configured LLM and parse a strict Pydantic structured output.

    Raises LLMUnavailableError on missing key or exhausted retries.
    Never falls back to skipping validation or verification.
    """
    settings = get_settings()
    if not settings.gemini_api_key.strip():
        raise LLMUnavailableError("GEMINI_API_KEY is not configured. Set it in .env to use hosted LLM agents.")

    model_name = get_model_for_role(role)
    cache_key = hashlib.sha256(
        f"{role}|{model_name}|{system_prompt}|{user_prompt}|{response_model.__name__}".encode("utf-8")
    ).hexdigest()

    if use_cache:
        cached = _RESPONSE_CACHE.get(cache_key)
        if cached is not None:
            return response_model.model_validate(cached)

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    last_err: Exception | None = None

    schema_dict = response_model.model_json_schema()
    has_dynamic_dict = "additionalProperties" in json.dumps(schema_dict)
    effective_system = system_prompt
    if has_dynamic_dict:
        effective_system = (
            f"{system_prompt}\n\n"
            f"Return ONLY valid JSON matching this JSON Schema:\n{json.dumps(schema_dict)}"
        )

    for attempt in range(settings.llm_max_retries):
        try:
            config_kwargs: dict = {
                "system_instruction": effective_system,
                "response_mime_type": "application/json",
                "temperature": 0.0,
            }
            if not has_dynamic_dict:
                config_kwargs["response_schema"] = response_model

            response = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            raw_text = response.text or ""
            parsed = response_model.model_validate_json(raw_text)
            if use_cache:
                _RESPONSE_CACHE.set(cache_key, parsed.model_dump())
            return parsed
        except Exception as exc:
            last_err = exc
            if attempt < settings.llm_max_retries - 1 and _is_retryable(exc):
                backoff = min(8.0, 1.0 * (2 ** attempt))
                logger.warning("LLM call retry %s for role=%s after error: %s", attempt + 1, role, type(exc).__name__)
                time.sleep(backoff)
                continue
            break

    raise LLMUnavailableError(f"LLM service busy or unavailable for role '{role}'. Please try again.") from last_err


def call_text(
    role: AgentRole,
    system_prompt: str,
    user_prompt: str,
    use_cache: bool = True,
) -> str:
    """Call the configured LLM for plain text output (e.g., Composer or Back-translation)."""
    settings = get_settings()
    if not settings.gemini_api_key.strip():
        raise LLMUnavailableError("GEMINI_API_KEY is not configured.")

    model_name = get_model_for_role(role)
    cache_key = hashlib.sha256(f"txt|{role}|{model_name}|{system_prompt}|{user_prompt}".encode("utf-8")).hexdigest()
    if use_cache:
        cached = _RESPONSE_CACHE.get(cache_key)
        if isinstance(cached, str):
            return cached

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    last_err: Exception | None = None

    for attempt in range(settings.llm_max_retries):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.1,
                ),
            )
            text = (response.text or "").strip()
            if use_cache and text:
                _RESPONSE_CACHE.set(cache_key, text)
            return text
        except Exception as exc:
            last_err = exc
            if attempt < settings.llm_max_retries - 1 and _is_retryable(exc):
                time.sleep(min(8.0, 1.0 * (2 ** attempt)))
                continue
            break

    raise LLMUnavailableError(f"LLM service busy or unavailable for role '{role}'.") from last_err


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed texts using the configured Gemini embedding model, with caching."""
    settings = get_settings()
    if not texts:
        return []
    if not settings.gemini_api_key.strip():
        raise LLMUnavailableError("GEMINI_API_KEY is not configured for embeddings.")

    results: list[list[float] | None] = [None] * len(texts)
    missing_indices: list[int] = []
    missing_texts: list[str] = []

    for i, t in enumerate(texts):
        key = hashlib.sha256(f"{settings.embedding_model}|{t}".encode("utf-8")).hexdigest()
        cached = _EMBED_CACHE.get(key)
        if isinstance(cached, list):
            results[i] = cached
        else:
            missing_indices.append(i)
            missing_texts.append(t)

    if missing_texts:
        from google import genai

        client = genai.Client(api_key=settings.gemini_api_key)
        resp = client.models.embed_content(
            model=settings.embedding_model,
            contents=missing_texts,
        )
        embeddings = [list(e.values) for e in resp.embeddings]
        for idx, vec in zip(missing_indices, embeddings):
            results[idx] = vec
            key = hashlib.sha256(f"{settings.embedding_model}|{texts[idx]}".encode("utf-8")).hexdigest()
            _EMBED_CACHE.set(key, vec)

    return [r or [] for r in results]


def clear_llm_caches() -> None:
    """Clear in-memory LLM and embedding caches."""
    _RESPONSE_CACHE._store.clear()
    _EMBED_CACHE._store.clear()
