"""Executor (node 6): plain Python code, NO LLM, only holder of decrypted credentials (Invariant I1, I4)."""

import time
from typing import Any

from app.adapters.join import join_results
from app.connections.service import get_connection_service
from app.memory.stores import get_memory_store
from app.schemas import MongoQuery, PipelineStepTrace, QueryResult, SQLQuery


def executor(state: dict[str, Any]) -> dict[str, Any]:
    """Execute validated queries read-only and perform deterministic cross-DB joins if needed."""
    t0 = time.perf_counter()
    tenant_id = state["tenant_id"]
    queries = state.get("queries", [])
    plan = state.get("plan", [])

    conn_svc = get_connection_service()
    mem = get_memory_store()
    results: list[QueryResult] = []

    for q in queries:
        cid = q["connection_id"]
        adapter = conn_svc.build_adapter_for_executor(tenant_id, cid)

        if q.get("_engine") == "mongo" or "collection" in q:
            mq = MongoQuery(
                connection_id=cid,
                collection=q["collection"],
                operation=q["operation"],
                filter=q.get("filter"),
                pipeline=q.get("pipeline"),
                projection=q.get("projection"),
                sort=q.get("sort"),
                limit=q.get("limit", 100),
            )
            res = adapter.execute(mq)  # type: ignore[arg-type]
        else:
            sq = SQLQuery(
                connection_id=cid,
                dialect=q.get("dialect", "sqlite"),
                sql=q["sql"],
                params=q.get("params", {}),
            )
            res = adapter.execute(sq)  # type: ignore[arg-type]

        results.append(res)
        mem.log_audit(
            tenant_id=tenant_id,
            connection_id=cid,
            event_type="query_executed",
            agent="executor",
            summary=f"Rows={res.row_count}, elapsed={res.execution_ms}ms" + (f", err={res.error}" if res.error else ""),
        )

    # Deterministic cross-database join if plan specifies a join_key across 2+ results
    if len(results) >= 2:
        join_key = next((t.get("join_key") for t in plan if t.get("join_key")), None)
        if join_key:
            merged = results[0]
            for extra in results[1:]:
                merged = join_results(merged, extra, left_key=join_key, right_key=join_key, how="left")
            results = [merged]

    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    total_rows = sum(r.row_count for r in results)
    has_error = any(r.error for r in results)

    trace = list(state.get("trace", []))
    trace.append(
        PipelineStepTrace(
            node="executor",
            trust_zone="Execution",
            status="warn" if has_error else "ok",
            duration_ms=elapsed,
            summary=f"Executed {len(results)} query(s), {total_rows} row(s) returned",
        ).model_dump()
    )

    return {
        "results": [r.model_dump() for r in results],
        "trace": trace,
    }
