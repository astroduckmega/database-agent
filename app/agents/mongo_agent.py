"""Mongo Agent (node 4b): generates typed MongoQuery JSON objects.

Invariant I2: Never receives raw result rows.
Invariant I7 & I9: Outputs typed MongoQuery JSON, never shell strings.
"""

import json
import time
from typing import Any

from app.adapters.mongo_adapter import MongoAdapter
from app.llm import LLMUnavailableError, call_structured
from app.schemas import MongoQuery, PipelineStepTrace

_MONGO_SYSTEM_PROMPT = """You are an expert MongoDB query generator.
Rules:
1. Generate a read-only JSON MongoQuery (operation: 'find', 'aggregate', or 'count').
2. Use ONLY collections and fields present in the provided <schema_*> untrusted data block.
3. Allowed pipeline/query operators ONLY: $match, $group, $project, $sort, $limit, $skip, $count, $unwind, $addFields, $lookup, $eq, $ne, $gt, $gte, $lt, $lte, $in, $nin, $and, $or, $sum, $avg, $min, $max, $regex.
4. NEVER use $where, $function, $accumulator, $out, or $merge.
5. Always set limit <= 100.
Return JSON matching MongoQuery(connection_id, collection, operation, filter, pipeline, projection, sort, limit)."""


def mongo_agent(state: dict[str, Any]) -> dict[str, Any]:
    """Generate MongoQuery objects for all MongoDB sub-tasks in the plan."""
    t0 = time.perf_counter()
    question = state["question"]
    plan = state.get("plan", [])
    schema_contexts = state.get("schema_contexts", {})
    glossary_contexts = state.get("glossary_contexts", {})
    retries = state.get("retries", 0)
    validation_errors = state.get("validation_errors", [])
    verdict = state.get("verdict")

    mongo_tasks = [t for t in plan if t.get("engine") == "mongo"]
    if not mongo_tasks:
        return {}

    existing = list(state.get("queries", []))
    new_queries = [
        q for q in existing if q.get("connection_id") not in {t["connection_id"] for t in mongo_tasks}
    ]

    for task in mongo_tasks:
        cid = task["connection_id"]
        hints = MongoAdapter(cid, "", "").dialect_hints()

        retry_notes = ""
        if retries > 0:
            errs = validation_errors or (verdict.get("reasons", []) if verdict else [])
            if errs:
                retry_notes = "\nPrevious attempt failed because: " + "; ".join(errs)

        user_prompt = (
            f"connection_id: {cid}\n"
            f"{hints}\n"
            f"Original question: {question}\n"
            f"Sub-task: {task.get('description', question)}\n"
            f"Intent: {json.dumps(state.get('intent', {}))}\n"
            f"{schema_contexts.get(cid, '')}\n"
            f"{glossary_contexts.get(cid, '')}\n"
            + retry_notes
        )

        try:
            q_obj = call_structured(
                role="mongo",
                system_prompt=_MONGO_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                response_model=MongoQuery,
                use_cache=(retries == 0),
            )
            q_dict = q_obj.model_dump()
            q_dict["connection_id"] = cid
            q_dict["_engine"] = "mongo"
            new_queries.append(q_dict)
        except LLMUnavailableError as exc:
            elapsed = round((time.perf_counter() - t0) * 1000, 2)
            trace = list(state.get("trace", []))
            trace.append(
                PipelineStepTrace(
                    node="mongo_agent",
                    trust_zone="Planning",
                    status="blocked",
                    duration_ms=elapsed,
                    summary=str(exc),
                ).model_dump()
            )
            return {"queries": new_queries, "answer": f"LLM service unavailable: {exc}", "trace": trace}

    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    trace = list(state.get("trace", []))
    trace.append(
        PipelineStepTrace(
            node="mongo_agent",
            trust_zone="Planning",
            status="ok",
            duration_ms=elapsed,
            summary=f"Generated {len(mongo_tasks)} MongoDB query(s)",
        ).model_dump()
    )
    return {"queries": new_queries, "trace": trace}
