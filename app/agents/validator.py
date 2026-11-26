"""Validator LangGraph node (node 5): deterministic AST, allowlist, and limit enforcement (Invariant I5)."""

import time
from typing import Any

from app.connections.service import get_connection_service
from app.memory.stores import get_memory_store
from app.schemas import MongoQuery, PipelineStepTrace, SQLQuery
from app.validators.mongo_validator import validate_mongo
from app.validators.sql_validator import validate_sql


def validator_node(state: dict[str, Any]) -> dict[str, Any]:
    """Validate all generated queries against allowlists, AST rules, and operator allowlists."""
    t0 = time.perf_counter()
    tenant_id = state["tenant_id"]
    queries = state.get("queries", [])
    retries = state.get("retries", 0)

    conn_svc = get_connection_service()
    mem = get_memory_store()

    if not queries:
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        trace = list(state.get("trace", []))
        trace.append(
            PipelineStepTrace(
                node="validator",
                trust_zone="Enforcement",
                status="blocked",
                duration_ms=elapsed,
                summary="No queries generated to validate.",
            ).model_dump()
        )
        return {
            "valid": False,
            "validation_errors": ["No queries were generated."],
            "retries": retries + 1,
            "trace": trace,
        }

    errors: list[str] = []
    normalized_queries: list[dict[str, Any]] = []

    for q in queries:
        cid = q.get("connection_id", "")
        try:
            allowed = conn_svc.get_allowed_map(tenant_id, cid)
        except KeyError:
            errors.append(f"Unauthorized connection_id: {cid}")
            continue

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
            res = validate_mongo(mq, allowed=allowed)
            if not res.valid:
                errors.extend(res.reasons)
                mem.record_failure(tenant_id, cid, mq.collection, "; ".join(res.reasons))
            else:
                norm = res.normalized_query or mq.model_dump()
                norm["_engine"] = "mongo"
                normalized_queries.append(norm)
        else:
            sq = SQLQuery(
                connection_id=cid,
                dialect=q.get("dialect", "sqlite"),
                sql=q["sql"],
                params=q.get("params", {}),
            )
            res = validate_sql(sq, allowed=allowed)
            if not res.valid:
                errors.extend(res.reasons)
                mem.record_failure(tenant_id, cid, sq.sql, "; ".join(res.reasons))
            else:
                norm = res.normalized_query or sq.model_dump()
                norm["connection_id"] = cid
                norm["_engine"] = sq.dialect
                normalized_queries.append(norm)

    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    trace = list(state.get("trace", []))

    if errors:
        mem.log_audit(
            tenant_id=tenant_id,
            event_type="validator_rejected",
            agent="validator",
            summary="; ".join(errors),
        )
        trace.append(
            PipelineStepTrace(
                node="validator",
                trust_zone="Enforcement",
                status="retry" if retries < 2 else "blocked",
                duration_ms=elapsed,
                summary=f"Rejected: {'; '.join(errors[:2])}",
            ).model_dump()
        )
        return {
            "valid": False,
            "validation_errors": errors,
            "retries": retries + 1,
            "trace": trace,
        }

    trace.append(
        PipelineStepTrace(
            node="validator",
            trust_zone="Enforcement",
            status="ok",
            duration_ms=elapsed,
            summary=f"AST & allowlist passed ({len(normalized_queries)} query)",
        ).model_dump()
    )
    return {
        "valid": True,
        "validation_errors": [],
        "queries": normalized_queries,
        "trace": trace,
    }
