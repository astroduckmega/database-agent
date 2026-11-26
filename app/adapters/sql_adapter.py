"""SQL adapter using SQLAlchemy and sqlglot (Invariant I6, I8)."""

import hashlib
import json
import time
from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from app.config import get_settings
from app.schemas import ColumnInfo, PlanInfo, QueryResult, SchemaDoc, SQLQuery, TableSchema, ValidationResult
from app.validators.sql_validator import validate_sql


class SQLAdapter:
    """Read-only adapter for PostgreSQL, MySQL, and SQLite."""

    def __init__(
        self,
        connection_id: str,
        conn_url: str,
        dialect: str = "sqlite",
    ) -> None:
        self.connection_id = connection_id
        self.conn_url = conn_url
        self.dialect = dialect  # "postgres" | "mysql" | "sqlite"

    def _create_engine(self) -> Engine:
        connect_args: dict[str, Any] = {}
        if self.dialect == "sqlite":
            connect_args["check_same_thread"] = False
        elif self.dialect == "postgres":
            connect_args["options"] = f"-c statement_timeout={get_settings().statement_timeout_ms}"
        return create_engine(self.conn_url, pool_pre_ping=True, connect_args=connect_args)

    def get_schema(self) -> SchemaDoc:
        eng = self._create_engine()
        try:
            insp = inspect(eng)
            objects: list[TableSchema] = []
            for table_name in sorted(insp.get_table_names()):
                pk_cols = set(insp.get_pk_constraint(table_name).get("constrained_columns") or [])
                fk_map: dict[str, str] = {}
                for fk in insp.get_foreign_keys(table_name):
                    ref_tbl = fk.get("referred_table")
                    ref_cols = fk.get("referred_columns") or []
                    for i, col in enumerate(fk.get("constrained_columns") or []):
                        if ref_tbl and i < len(ref_cols):
                            fk_map[col] = f"{ref_tbl}.{ref_cols[i]}"

                cols: list[ColumnInfo] = []
                for col in insp.get_columns(table_name):
                    cname = col["name"]
                    cols.append(
                        ColumnInfo(
                            name=cname,
                            data_type=str(col.get("type", "TEXT")),
                            nullable=bool(col.get("nullable", True)),
                            is_primary_key=cname in pk_cols,
                            foreign_key=fk_map.get(cname),
                        )
                    )
                objects.append(TableSchema(name=table_name, kind="table", columns=cols))

            doc = SchemaDoc(
                connection_id=self.connection_id,
                engine=self.dialect,  # type: ignore[arg-type]
                objects=objects,
            )
            doc.schema_hash = self._compute_hash(doc)
            return doc
        finally:
            eng.dispose()

    @staticmethod
    def _compute_hash(doc: SchemaDoc) -> str:
        payload = [
            {"name": o.name, "cols": [(c.name, c.data_type) for c in o.columns]}
            for o in doc.objects
        ]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    def schema_hash(self) -> str:
        return self.get_schema().schema_hash

    def dialect_hints(self) -> str:
        if self.dialect == "postgres":
            return (
                "Dialect: PostgreSQL. Use double quotes for mixed-case identifiers if needed, "
                "standard LIMIT N, CURRENT_DATE - INTERVAL '30 days' for dates, and :param_name placeholders."
            )
        if self.dialect == "mysql":
            return (
                "Dialect: MySQL. Use backticks for identifiers if needed, LIMIT N, "
                "DATE_SUB(CURDATE(), INTERVAL 30 DAY) for dates, and :param_name placeholders."
            )
        return (
            "Dialect: SQLite. Use double quotes for identifiers if needed, LIMIT N, "
            "date('now', '-30 days') for relative dates, and :param_name named parameters."
        )

    def validate(self, query: SQLQuery, allowed: dict[str, set[str]]) -> ValidationResult:
        return validate_sql(query, allowed=allowed)

    def explain(self, query: SQLQuery) -> PlanInfo:
        eng = self._create_engine()
        try:
            with eng.connect() as conn:
                prefix = "EXPLAIN QUERY PLAN " if self.dialect == "sqlite" else "EXPLAIN "
                res = conn.execute(text(prefix + query.sql), query.params)
                lines = [" | ".join(str(x) for x in row) for row in res.fetchall()]
                raw = "\n".join(lines)
                full_scan = "SCAN " in raw.upper() or "SEQ SCAN" in raw.upper()
                return PlanInfo(full_scan_detected=full_scan, raw_plan=raw)
        except Exception as exc:
            return PlanInfo(raw_plan=f"EXPLAIN unavailable: {exc}")
        finally:
            eng.dispose()

    def execute(self, query: SQLQuery) -> QueryResult:
        settings = get_settings()
        t0 = time.perf_counter()
        eng = self._create_engine()
        try:
            with eng.connect() as conn:
                if self.dialect == "postgres":
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                elif self.dialect == "sqlite":
                    conn.execute(text("PRAGMA query_only = ON"))

                result = conn.execute(text(query.sql), query.params)
                columns = list(result.keys())
                raw_rows = result.fetchmany(settings.max_row_limit + 1)
                truncated = len(raw_rows) > settings.max_row_limit
                raw_rows = raw_rows[: settings.max_row_limit]
                rows = [dict(zip(columns, r)) for r in raw_rows]
                elapsed = round((time.perf_counter() - t0) * 1000, 2)
                return QueryResult(
                    connection_id=self.connection_id,
                    columns=columns,
                    rows=rows,
                    row_count=len(rows),
                    truncated=truncated,
                    execution_ms=elapsed,
                )
        except Exception as exc:
            elapsed = round((time.perf_counter() - t0) * 1000, 2)
            return QueryResult(
                connection_id=self.connection_id,
                execution_ms=elapsed,
                error=f"SQL execution error: {type(exc).__name__}",
            )
        finally:
            eng.dispose()
