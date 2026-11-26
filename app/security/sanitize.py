"""Sanitization for untrusted schema names, descriptions, and row samples (Invariant I11)."""

import re

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INSTRUCTION_PHRASES = re.compile(
    r"(ignore\s+(previous|prior|all)\s+instructions?|system\s*prompt|you\s+are\s+now|execute\s+drop)",
    re.I,
)


def sanitize_schema_text(text: str | None, max_len: int = 120) -> str:
    """Strip control characters, neutralize instruction-like phrases, and length-limit."""
    if not text:
        return ""
    cleaned = _CONTROL_CHARS.sub(" ", str(text))
    cleaned = " ".join(cleaned.split())
    cleaned = _INSTRUCTION_PHRASES.sub("[redacted]", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3] + "..."
    return cleaned


def wrap_as_data(label: str, content: str) -> str:
    """Wrap untrusted text in explicit data delimiters."""
    safe_label = re.sub(r"[^a-zA-Z0-9_-]", "_", label)
    return f"<{safe_label} type=\"untrusted_data\">\n{content}\n</{safe_label}>"
