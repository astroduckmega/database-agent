"""Input Guard agent (node 1): injection classifier + deterministic rules."""

import time
from typing import Any

from app.memory.stores import get_memory_store
from app.schemas import PipelineStepTrace
from app.security.injection import scan_input


def guard_agent(state: dict[str, Any]) -> dict[str, Any]:
    """Scan user question for prompt injection or abuse."""
    t0 = time.perf_counter()
    question = state.get("question", "")
    tenant_id = state["tenant_id"]

    decision = scan_input(question)
    elapsed = round((time.perf_counter() - t0) * 1000, 2)

    trace = list(state.get("trace", []))
    if not decision.safe:
        get_memory_store().log_audit(
            tenant_id=tenant_id,
            event_type="guard_blocked",
            agent="guard",
            summary=f"Input blocked ({decision.category}): {decision.reason}",
        )
        trace.append(
            PipelineStepTrace(
                node="guard",
                trust_zone="Planning",
                status="blocked",
                duration_ms=elapsed,
                summary=decision.reason or "Blocked by Input Guard",
            ).model_dump()
        )
        return {
            "safe": False,
            "answer": "I cannot process this request due to security policy restrictions.",
            "trace": trace,
        }

    trace.append(
        PipelineStepTrace(
            node="guard",
            trust_zone="Planning",
            status="ok",
            duration_ms=elapsed,
            summary="Passed injection & policy scan",
        ).model_dump()
    )
    return {"safe": True, "trace": trace}
