"""Schema Agent (node 3): retrieves allowlisted schema + glossary, sanitized (Invariant I11).

Invariant I2: Never receives raw result rows.
"""

import time
from typing import Any

from app.connections.service import get_connection_service
from app.memory.stores import get_memory_store
from app.schemas import PipelineStepTrace
from app.security.sanitize import sanitize_schema_text, wrap_as_data


def _format_sanitized_schema(schema_doc, question: str) -> str:
    """Format allowlisted tables/collections, prioritizing those relevant to the question."""
    q_tokens = set(question.lower().replace("_", " ").split())
    scored_objs = []
    for obj in schema_doc.objects:
        obj_tokens = set(obj.name.lower().replace("_", " ").split())
        col_tokens = set()
        for c in obj.columns:
            col_tokens.update(c.name.lower().replace("_", " ").split())
        overlap = len(q_tokens & (obj_tokens | col_tokens))
        scored_objs.append((overlap, obj))

    scored_objs.sort(key=lambda x: x[0], reverse=True)
    # Include up to 15 most relevant objects (or all if <= 15)
    selected = [o for _, o in scored_objs[:15]]

    lines: list[str] = []
    for obj in selected:
        safe_name = sanitize_schema_text(obj.name, max_len=64)
        col_parts = []
        for c in obj.columns:
            cname = sanitize_schema_text(c.name, max_len=64)
            ctype = sanitize_schema_text(c.data_type, max_len=32)
            fk = f" FK->{sanitize_schema_text(c.foreign_key, 64)}" if c.foreign_key else ""
            pk = " PK" if c.is_primary_key else ""
            col_parts.append(f"{cname} ({ctype}{pk}{fk})")
        lines.append(f"{obj.kind.upper()} {safe_name}: " + ", ".join(col_parts))

    return wrap_as_data(f"schema_{schema_doc.connection_id}", "\n".join(lines))


def schema_agent(state: dict[str, Any]) -> dict[str, Any]:
    """Retrieve sanitized schema context, glossary, and trusted few-shot examples per connection."""
    t0 = time.perf_counter()
    tenant_id = state["tenant_id"]
    question = state["question"]
    plan = state.get("plan", [])

    conn_svc = get_connection_service()
    mem = get_memory_store()

    schema_contexts: dict[str, str] = {}
    glossary_contexts: dict[str, str] = {}
    few_shot_contexts: dict[str, list[dict[str, Any]]] = {}

    seen_cids = {task["connection_id"] for task in plan} or set(state.get("connection_ids", []))
    total_objects = 0

    for cid in seen_cids:
        filtered_schema = conn_svc.get_filtered_schema(tenant_id, cid)
        total_objects += len(filtered_schema.objects)
        schema_contexts[cid] = _format_sanitized_schema(filtered_schema, question)

        glossary = mem.list_glossary(tenant_id, cid)
        if glossary:
            g_text = "\n".join(
                f"- {sanitize_schema_text(g.term, 60)}: {sanitize_schema_text(g.definition, 200)}"
                for g in glossary
            )
            glossary_contexts[cid] = wrap_as_data(f"glossary_{cid}", g_text)

        trusted = mem.retrieve_trusted_examples(
            tenant_id=tenant_id,
            connection_id=cid,
            schema_hash=filtered_schema.schema_hash,
            question=question,
            top_k=3,
        )
        if trusted:
            few_shot_contexts[cid] = [
                {"question": e.question, "query": e.query} for e in trusted
            ]

    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    trace = list(state.get("trace", []))
    trace.append(
        PipelineStepTrace(
            node="schema",
            trust_zone="Planning",
            status="ok",
            duration_ms=elapsed,
            summary=f"Retrieved {total_objects} allowlisted object(s) across {len(seen_cids)} connection(s)",
        ).model_dump()
    )

    return {
        "schema_contexts": schema_contexts,
        "glossary_contexts": glossary_contexts,
        "few_shot_contexts": few_shot_contexts,
        "trace": trace,
    }
