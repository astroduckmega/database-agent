"""Deterministic MongoDB query validator (Invariant I5, I7, I8)."""

import re
from typing import Any

from app.config import get_settings
from app.schemas import MongoQuery, ValidationResult

ALLOWED_MONGO_OPERATORS = {
    # Pipeline stages
    "$match",
    "$group",
    "$project",
    "$sort",
    "$limit",
    "$skip",
    "$count",
    "$unwind",
    "$addFields",
    "$lookup",
    # Query & comparison operators
    "$eq",
    "$ne",
    "$gt",
    "$gte",
    "$lt",
    "$lte",
    "$in",
    "$nin",
    "$and",
    "$or",
    "$not",
    "$nor",
    "$exists",
    "$type",
    "$regex",
    "$options",
    # Aggregation accumulators & expressions
    "$sum",
    "$avg",
    "$min",
    "$max",
    "$first",
    "$last",
    "$push",
    "$addToSet",
    "$size",
    "$ifNull",
    "$dateToString",
    "$year",
    "$month",
    "$dayOfMonth",
}

BLOCKED_MONGO_OPERATORS = {"$where", "$function", "$accumulator", "$out", "$merge", "$eval"}
_MAX_REGEX_LEN = 120
_NESTED_QUANTIFIER = re.compile(r"(\([^)]*[+*][^)]*\)[+*])")


def _walk_operators(node: Any, allowed_collections: set[str], reasons: list[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k.startswith("$"):
                if k in BLOCKED_MONGO_OPERATORS or k not in ALLOWED_MONGO_OPERATORS:
                    reasons.append(f"Operator not allowed: {k}")
                    continue
                if k == "$regex" and isinstance(v, str):
                    if len(v) > _MAX_REGEX_LEN or _NESTED_QUANTIFIER.search(v):
                        reasons.append("Disallowed or overly complex $regex pattern.")
                if k == "$lookup" and isinstance(v, dict):
                    target_coll = str(v.get("from", "")).lower()
                    if target_coll not in allowed_collections:
                        reasons.append(f"$lookup target collection not allowed: {target_coll}")
            _walk_operators(v, allowed_collections, reasons)
    elif isinstance(node, list):
        for item in node:
            _walk_operators(item, allowed_collections, reasons)


def validate_mongo(
    query: MongoQuery,
    allowed: dict[str, set[str]],
) -> ValidationResult:
    """Validate a MongoQuery against collection allowlist, operator allowlist, and limit rules."""
    settings = get_settings()
    reasons: list[str] = []

    allowed_colls = {c.lower(): {f.lower() for f in fields} for c, fields in allowed.items()}
    coll_lower = query.collection.lower()

    if coll_lower not in allowed_colls:
        return ValidationResult(valid=False, reasons=[f"Collection not allowed: {query.collection}"])

    if query.filter is not None:
        _walk_operators(query.filter, set(allowed_colls.keys()), reasons)

    if query.pipeline is not None:
        _walk_operators(query.pipeline, set(allowed_colls.keys()), reasons)

    if query.operation == "aggregate" and not query.pipeline:
        reasons.append("Aggregate operation requires a non-empty pipeline.")

    if reasons:
        return ValidationResult(valid=False, reasons=reasons)

    capped_limit = min(max(1, query.limit or settings.default_row_limit), settings.max_row_limit)
    normalized = query.model_dump()
    normalized["limit"] = capped_limit

    if query.operation == "aggregate" and normalized.get("pipeline") is not None:
        has_limit = any("$limit" in stage for stage in normalized["pipeline"] if isinstance(stage, dict))
        if not has_limit:
            normalized["pipeline"].append({"$limit": capped_limit})

    return ValidationResult(valid=True, reasons=[], normalized_query=normalized)
