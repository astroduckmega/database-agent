"""Output Guard (node 9): PII masking and system-prompt leak check."""

import time
from typing import Any

from app.memory.stores import get_memory_store
from app.schemas import PipelineStepTrace
from app.security.pii import check_prompt_leak, mask_pii


def output_guard(state: dict[str, Any]) -> dict[str, Any]:
    """Mask PII in answer and result rows (unless show_pii=True) and block prompt leaks."""
    t0 = time.perf_counter()
    tenant_id = state["tenant_id"]
    answer = state.get("answer", "")
    show_pii = bool(state.get("show_pii", False))

    if check_prompt_leak(answer):
        get_memory_store().log_audit(
            tenant_id=tenant_id,
            event_type="output_leak_blocked",
            agent="output_guard",
            summary="Blocked potential system prompt leak in Composer output.",
        )
        answer = "The generated response was withheld by the Output Guard security policy."

    masked_answer, was_masked = mask_pii(answer, enabled=(not show_pii))

    # Also mask PII in returned result rows when show_pii is False
    results = state.get("results", [])
    if not show_pii and results:
        masked_results = []
        for res in results:
            new_rows = []
            for row in res.get("rows", []):
                new_row = {}
                for k, v in row.items():
                    if isinstance(v, str):
                        mv, ch = mask_pii(v, enabled=True)
                        if ch:
                            was_masked = True
                        new_row[k] = mv
                    else:
                        new_row[k] = v
                new_rows.append(new_row)
            masked_results.append({**res, "rows": new_rows})
        results = masked_results

    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    trace = list(state.get("trace", []))
    trace.append(
        PipelineStepTrace(
            node="output_guard",
            trust_zone="Presentation",
            status="ok",
            duration_ms=elapsed,
            summary="PII masked" if was_masked else "Output verified clean",
        ).model_dump()
    )

    return {
        "answer": masked_answer,
        "results": results,
        "pii_masked": was_masked,
        "trace": trace,
    }
