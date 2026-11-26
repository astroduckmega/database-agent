"""Tenant- and connection-scoped runtime memory store (Invariant I10, I12)."""

from datetime import datetime, timezone
import uuid
from typing import Any

from app.memory.policies import can_promote_example, default_expiry, is_expired, redact_question
from app.schemas import AuditLogEntry, FailureEntry, GlossaryEntry, UserPreferences, VerifiedExample


class MemoryStore:
    """In-memory tenant- and connection-scoped store for glossary, examples, failures, preferences, and audit logs."""

    def __init__(self) -> None:
        self._glossary: dict[str, GlossaryEntry] = {}
        self._examples: dict[str, VerifiedExample] = {}
        self._failures: dict[str, FailureEntry] = {}
        self._preferences: dict[str, UserPreferences] = {}
        self._audit: list[AuditLogEntry] = []

    # ---- Glossary ----
    def add_glossary(
        self,
        tenant_id: str,
        connection_id: str,
        term: str,
        definition: str,
        synonyms: list[str] | None = None,
    ) -> GlossaryEntry:
        entry = GlossaryEntry(
            id=f"gl_{uuid.uuid4().hex[:8]}",
            tenant_id=tenant_id,
            connection_id=connection_id,
            term=term.strip(),
            definition=definition.strip(),
            synonyms=synonyms or [],
            created_at=datetime.now(timezone.utc),
        )
        self._glossary[entry.id] = entry
        return entry

    def list_glossary(self, tenant_id: str, connection_id: str | None = None) -> list[GlossaryEntry]:
        return [
            g for g in self._glossary.values()
            if g.tenant_id == tenant_id and (connection_id is None or g.connection_id == connection_id)
        ]

    def delete_glossary(self, tenant_id: str, entry_id: str) -> None:
        g = self._glossary.get(entry_id)
        if not g or g.tenant_id != tenant_id:
            raise KeyError("Glossary entry not found.")
        del self._glossary[entry_id]

    # ---- Verified Examples ----
    def add_candidate_example(
        self,
        tenant_id: str,
        connection_id: str,
        schema_hash: str,
        verifier_score: float,
        question: str,
        query: dict[str, Any],
    ) -> VerifiedExample:
        now = datetime.now(timezone.utc)
        entry = VerifiedExample(
            id=f"ex_{uuid.uuid4().hex[:8]}",
            tenant_id=tenant_id,
            connection_id=connection_id,
            status="candidate",
            created_at=now,
            expires_at=default_expiry("candidate", now),
            source="system_verified",
            schema_hash=schema_hash,
            verifier_score=verifier_score,
            question=redact_question(question),
            query=query,
        )
        self._examples[entry.id] = entry
        return entry

    def promote_example(
        self,
        tenant_id: str,
        example_id: str,
        user_or_admin_approved: bool = True,
        validator_passed: bool = True,
        guard_passed: bool = True,
        touches_only_allowlisted: bool = True,
    ) -> VerifiedExample:
        ex = self._examples.get(example_id)
        if not ex or ex.tenant_id != tenant_id:
            raise KeyError("Example not found.")
        ok, reasons = can_promote_example(
            ex,
            validator_passed=validator_passed,
            guard_passed=guard_passed,
            touches_only_allowlisted=touches_only_allowlisted,
            user_or_admin_approved=user_or_admin_approved,
        )
        if not ok:
            raise ValueError("; ".join(reasons))
        ex.status = "trusted"
        ex.source = "admin_approved"
        ex.expires_at = default_expiry("trusted")
        return ex

    def reject_example(self, tenant_id: str, example_id: str) -> VerifiedExample:
        ex = self._examples.get(example_id)
        if not ex or ex.tenant_id != tenant_id:
            raise KeyError("Example not found.")
        ex.status = "rejected"
        return ex

    def list_examples(self, tenant_id: str, connection_id: str | None = None) -> list[VerifiedExample]:
        return [
            e for e in self._examples.values()
            if e.tenant_id == tenant_id and (connection_id is None or e.connection_id == connection_id)
        ]

    def retrieve_trusted_examples(
        self,
        tenant_id: str,
        connection_id: str,
        schema_hash: str,
        question: str,
        top_k: int = 3,
    ) -> list[VerifiedExample]:
        q_tokens = set(question.lower().split())
        candidates = [
            e for e in self._examples.values()
            if e.tenant_id == tenant_id
            and e.connection_id == connection_id
            and e.status == "trusted"
            and e.schema_hash == schema_hash
            and not is_expired(e.expires_at)
        ]
        scored = sorted(
            candidates,
            key=lambda e: len(q_tokens & set(e.question.lower().split())),
            reverse=True,
        )
        return scored[:top_k]

    # ---- Failure Memory ----
    def record_failure(
        self,
        tenant_id: str,
        connection_id: str,
        query_shape: str,
        reason: str,
        fix_that_worked: str | None = None,
    ) -> FailureEntry:
        now = datetime.now(timezone.utc)
        entry = FailureEntry(
            id=f"fail_{uuid.uuid4().hex[:8]}",
            tenant_id=tenant_id,
            connection_id=connection_id,
            query_shape=query_shape[:240],
            reason=reason[:300],
            fix_that_worked=fix_that_worked,
            created_at=now,
            expires_at=default_expiry("failure", now),
        )
        self._failures[entry.id] = entry
        return entry

    def list_failures(self, tenant_id: str, connection_id: str) -> list[FailureEntry]:
        return [
            f for f in self._failures.values()
            if f.tenant_id == tenant_id and f.connection_id == connection_id and not is_expired(f.expires_at)
        ][-5:]

    # ---- Preferences ----
    def get_preferences(self, tenant_id: str) -> UserPreferences:
        return self._preferences.get(tenant_id, UserPreferences())

    def set_preferences(self, tenant_id: str, prefs: UserPreferences) -> UserPreferences:
        self._preferences[tenant_id] = prefs
        return prefs

    # ---- Audit Log ----
    def log_audit(
        self,
        tenant_id: str,
        event_type: str,
        agent: str,
        summary: str,
        connection_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditLogEntry:
        entry = AuditLogEntry(
            id=f"aud_{uuid.uuid4().hex[:8]}",
            tenant_id=tenant_id,
            connection_id=connection_id,
            event_type=event_type,
            agent=agent,
            summary=summary,
            details=details or {},
            created_at=datetime.now(timezone.utc),
        )
        self._audit.append(entry)
        return entry

    def list_audit(self, tenant_id: str, limit: int = 100) -> list[AuditLogEntry]:
        items = [a for a in self._audit if a.tenant_id == tenant_id]
        return list(reversed(items[-limit:]))

    # ---- Lifecycle / Invalidation ----
    def purge_connection(self, tenant_id: str, connection_id: str) -> None:
        """Delete all memory derived from a deleted connection (docs/runtime-memory.md)."""
        for store in (self._glossary, self._examples, self._failures):
            to_del = [k for k, v in store.items() if v.tenant_id == tenant_id and v.connection_id == connection_id]
            for k in to_del:
                del store[k]

    def invalidate_on_schema_drift(self, tenant_id: str, connection_id: str, new_schema_hash: str) -> None:
        for ex in self._examples.values():
            if ex.tenant_id == tenant_id and ex.connection_id == connection_id and ex.schema_hash != new_schema_hash:
                ex.status = "expired"


_MEMORY_STORE: MemoryStore | None = None


def get_memory_store() -> MemoryStore:
    global _MEMORY_STORE
    if _MEMORY_STORE is None:
        _MEMORY_STORE = MemoryStore()
    return _MEMORY_STORE
