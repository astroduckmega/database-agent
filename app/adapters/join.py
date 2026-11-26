"""Deterministic cross-database join in Python code (docs/adapters.md).

The LLM never performs the join.
"""

from typing import Any

from app.schemas import QueryResult


def join_results(
    left: QueryResult,
    right: QueryResult,
    left_key: str,
    right_key: str | None = None,
    how: str = "inner",
) -> QueryResult:
    """Join two QueryResult objects deterministically on declared keys."""
    rkey = right_key or left_key
    right_index: dict[Any, list[dict[str, Any]]] = {}
    for row in right.rows:
        val = row.get(rkey)
        if val is not None:
            right_index.setdefault(val, []).append(row)

    merged_rows: list[dict[str, Any]] = []
    for lrow in left.rows:
        lval = lrow.get(left_key)
        matches = right_index.get(lval, [])
        if matches:
            for rrow in matches:
                combined = dict(lrow)
                for k, v in rrow.items():
                    if k == rkey:
                        continue
                    out_key = k if k not in combined else f"{right.connection_id}_{k}"
                    combined[out_key] = v
                merged_rows.append(combined)
        elif how == "left":
            merged_rows.append(dict(lrow))

    columns: list[str] = []
    for r in merged_rows:
        for k in r.keys():
            if k not in columns:
                columns.append(k)

    return QueryResult(
        connection_id=f"{left.connection_id}+{right.connection_id}",
        columns=columns,
        rows=merged_rows,
        row_count=len(merged_rows),
        truncated=left.truncated or right.truncated,
        execution_ms=round(left.execution_ms + right.execution_ms, 2),
    )
