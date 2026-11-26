"""Deterministic SQL validator using sqlglot AST parsing (Invariant I5, I6, I8)."""

import sqlglot
from sqlglot import exp

from app.config import get_settings
from app.schemas import SQLQuery, ValidationResult

BLOCKED_SQL_FUNCS = {
    "pg_sleep",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "lo_import",
    "lo_export",
    "dblink",
    "dblink_exec",
    "load_file",
    "xp_cmdshell",
    "sleep",
    "benchmark",
    "randomblob",
    "zeroblob",
}

BLOCKED_SYSTEM_SCHEMAS = {"pg_catalog", "information_schema", "mysql", "sys", "performance_schema"}


def validate_sql(
    query: SQLQuery,
    allowed: dict[str, set[str]],
    default_limit: int | None = None,
) -> ValidationResult:
    """Validate a SQLQuery against strict AST, allowlist, function, and LIMIT rules."""
    settings = get_settings()
    limit_cap = default_limit or settings.default_row_limit
    reasons: list[str] = []

    sql_text = (query.sql or "").strip()
    if not sql_text:
        return ValidationResult(valid=False, reasons=["Empty SQL query."])

    try:
        stmts = sqlglot.parse(sql_text, read=query.dialect)
    except Exception as exc:
        return ValidationResult(valid=False, reasons=[f"SQL parse error: {exc}"])

    if len(stmts) != 1 or not isinstance(stmts[0], exp.Select):
        return ValidationResult(valid=False, reasons=["Only a single SELECT statement is allowed."])

    tree = stmts[0]

    # Disallow dangerous AST nodes (INTO OUTFILE, raw Command, DDL/DML)
    for bad_node in (exp.Into, exp.Command, exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter):
        if tree.find(bad_node):
            reasons.append(f"Disallowed SQL construct: {bad_node.__name__}")

    # Normalize allowed tables/columns to lowercase for case-insensitive matching
    allowed_lower: dict[str, set[str]] = {
        tbl.lower(): {c.lower() for c in cols} for tbl, cols in allowed.items()
    }

    # Collect CTE aliases so we don't reject CTE names as unknown tables
    cte_names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        if cte.alias_or_name:
            cte_names.add(cte.alias_or_name.lower())

    alias_to_table: dict[str, str] = {}
    referenced_tables: set[str] = set()

    for tbl in tree.find_all(exp.Table):
        schema_name = (tbl.db or "").lower()
        if schema_name in BLOCKED_SYSTEM_SCHEMAS:
            reasons.append(f"System schema not allowed: {schema_name}")
            continue
        tname = tbl.name.lower()
        if tname in cte_names:
            continue
        if tname not in allowed_lower:
            reasons.append(f"Table not allowed: {tbl.name}")
        else:
            referenced_tables.add(tname)
            if tbl.alias:
                alias_to_table[tbl.alias.lower()] = tname
            alias_to_table[tname] = tname

    # Validate qualified & unqualified columns when allowlist is column-specific
    for col in tree.find_all(exp.Column):
        cname = col.name.lower()
        if cname == "*":
            continue
        tbl_ref = (col.table or "").lower()
        if tbl_ref:
            resolved_tbl = alias_to_table.get(tbl_ref, tbl_ref)
            if resolved_tbl in cte_names:
                continue
            if resolved_tbl not in allowed_lower:
                reasons.append(f"Column references disallowed table: {col.table}.{col.name}")
                continue
            allowed_cols = allowed_lower[resolved_tbl]
            if "*" not in allowed_cols and cname not in allowed_cols:
                reasons.append(f"Column not allowed: {resolved_tbl}.{col.name}")

    # Block dangerous functions (check both sql_name and .name for exp.Anonymous)
    for func in tree.find_all(exp.Func):
        candidates = set()
        if hasattr(func, "sql_name"):
            candidates.add(str(func.sql_name()).lower())
        if getattr(func, "name", None):
            candidates.add(str(func.name).lower())
        for fname in candidates:
            if fname in BLOCKED_SQL_FUNCS:
                reasons.append(f"Blocked function: {fname}")

    # Enforce LIMIT
    limit_node = tree.args.get("limit")
    if limit_node is None:
        tree = tree.limit(limit_cap)
    else:
        try:
            expr_val = int(limit_node.expression.this)
            if expr_val > settings.max_row_limit:
                tree = tree.limit(settings.max_row_limit)
        except Exception:
            tree = tree.limit(limit_cap)

    if reasons:
        return ValidationResult(valid=False, reasons=reasons)

    normalized_sql = tree.sql(dialect=query.dialect)
    return ValidationResult(
        valid=True,
        reasons=[],
        normalized_query={"sql": normalized_sql, "params": query.params, "dialect": query.dialect},
    )
