"""Memory anti-poisoning promotion, redaction, and expiry policies (Invariant I12)."""

from datetime import datetime, timedelta, timezone

from app.schemas import VerifiedExample
from app.security.injection import contains_instruction_like_text
from app.security.pii import mask_pii


def redact_question(question: str) -> str:
    """Redact PII from a question before storing in memory (Invariant I12)."""
    masked, _ = mask_pii(question, enabled=True)
    return masked


def can_promote_example(
    example: VerifiedExample,
    validator_passed: bool,
    guard_passed: bool,
    touches_only_allowlisted: bool,
    user_or_admin_approved: bool,
) -> tuple[bool, list[str]]:
    """Enforce docs/runtime-memory.md promotion rules for verified examples."""
    reasons: list[str] = []
    if not validator_passed:
        reasons.append("Validator did not pass.")
    if not guard_passed:
        reasons.append("Input failed Guard security scan.")
    if example.verifier_score < 0.9:
        reasons.append(f"Verifier score {example.verifier_score:.2f} < 0.90 threshold.")
    if not touches_only_allowlisted:
        reasons.append("Query references non-allowlisted objects.")
    if not user_or_admin_approved:
        reasons.append("Requires explicit user confirmation or admin approval.")
    if contains_instruction_like_text(example.question):
        reasons.append("Question contains instruction-like text.")
    return len(reasons) == 0, reasons


def is_expired(expires_at: datetime, now: datetime | None = None) -> bool:
    ref = now or datetime.now(timezone.utc)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= ref


def default_expiry(kind: str, now: datetime | None = None) -> datetime:
    ref = now or datetime.now(timezone.utc)
    days = {"candidate": 30, "trusted": 180, "failure": 90}.get(kind, 30)
    return ref + timedelta(days=days)
