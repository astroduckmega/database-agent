"""Planner / Supervisor agent (node 2): intent extraction and sub-task routing.

Invariant I2: Never receives raw result rows.
"""

import time
from typing import Any

from pydantic import BaseModel, Field

from app.connections.service import get_connection_service
from app.llm import LLMUnavailableError, call_structured
from app.memory.stores import get_memory_store
from app.schemas import Intent, PipelineStepTrace, SubTask


class _PlannerOutput(BaseModel):
    intent: Intent
    subtasks: list[SubTask] = Field(default_factory=list)


_PLANNER_SYSTEM_PROMPT = """You are the Planner / Supervisor for a multi-agent SQL + NoSQL database Q&A system.
Given the user's question, the available database connections (their IDs and engines), and any glossary terms or previous retry feedback:
1. Extract a structured Intent(metric, entity, filters, group_by, time_range, needs_clarification).
   - Set needs_clarification ONLY if the question is genuinely ambiguous (e.g. "top customers" with no metric like spending or count, or no clear entity).
2. Break the work into 1 or more SubTask items, each tied to a specific connection_id and engine.
   - If the question spans both SQL and MongoDB connections, create one SubTask per connection and set join_key on the second task if they should be joined.
3. Never invent connection_ids or engines not listed in the available connections.
Return JSON matching _PlannerOutput."""


def planner_agent(state: dict[str, Any]) -> dict[str, Any]:
    """Extract structured Intent and sub-task plan (no access to results)."""
    t0 = time.perf_counter()
    tenant_id = state["tenant_id"]
    connection_ids = state["connection_ids"]
    question = state["question"]
    retries = state.get("retries", 0)
    verdict = state.get("verdict")
    validation_errors = state.get("validation_errors", [])

    conn_svc = get_connection_service()
    mem = get_memory_store()

    conn_summaries = []
    for cid in connection_ids:
        rec = conn_svc.get_record(tenant_id, cid)
        tables = list(rec.allowlist.keys())[:15]
        conn_summaries.append(f"- connection_id={cid}, engine={rec.engine}, name={rec.name}, objects={tables}")

    glossary_lines = []
    for cid in connection_ids:
        for g in mem.list_glossary(tenant_id, cid):
            glossary_lines.append(f"- {g.term}: {g.definition}")

    retry_context = ""
    if retries > 0:
        reasons = []
        if verdict and verdict.get("reasons"):
            reasons.extend(verdict["reasons"])
        if validation_errors:
            reasons.extend(validation_errors)
        if reasons:
            retry_context = f"\nPrevious attempt failed (retry {retries}): " + "; ".join(reasons)

    user_prompt = (
        f"Question: {question}\n"
        f"Available connections:\n" + "\n".join(conn_summaries) + "\n"
        + (f"Glossary:\n" + "\n".join(glossary_lines) + "\n" if glossary_lines else "")
        + retry_context
    )

    trace = list(state.get("trace", []))
    try:
        out = call_structured(
            role="planner",
            system_prompt=_PLANNER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_PlannerOutput,
            use_cache=(retries == 0),
        )
    except LLMUnavailableError as exc:
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        trace.append(
            PipelineStepTrace(
                node="planner",
                trust_zone="Planning",
                status="blocked",
                duration_ms=elapsed,
                summary=str(exc),
            ).model_dump()
        )
        return {
            "intent": None,
            "plan": [],
            "answer": f"LLM service unavailable: {exc}",
            "trace": trace,
        }

    # Ensure subtasks only reference authorized connection_ids (Invariant I10)
    allowed_cids = set(connection_ids)
    valid_tasks: list[dict[str, Any]] = []
    for i, task in enumerate(out.subtasks):
        if task.connection_id in allowed_cids:
            valid_tasks.append(task.model_dump())

    if not valid_tasks and connection_ids and not out.intent.needs_clarification:
        rec = conn_svc.get_record(tenant_id, connection_ids[0])
        valid_tasks.append(
            SubTask(
                task_id="task_1",
                connection_id=rec.connection_id,
                engine=rec.engine,  # type: ignore[arg-type]
                description=question,
            ).model_dump()
        )

    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    trace.append(
        PipelineStepTrace(
            node="planner",
            trust_zone="Planning",
            status="warn" if out.intent.needs_clarification else "ok",
            duration_ms=elapsed,
            summary=(
                f"Clarification needed: {out.intent.needs_clarification}"
                if out.intent.needs_clarification
                else f"Intent={out.intent.metric}({out.intent.entity}), {len(valid_tasks)} subtask(s)"
            ),
        ).model_dump()
    )

    update: dict[str, Any] = {
        "intent": out.intent.model_dump(),
        "plan": valid_tasks,
        "trace": trace,
    }
    if out.intent.needs_clarification:
        update["answer"] = out.intent.needs_clarification
    return update
