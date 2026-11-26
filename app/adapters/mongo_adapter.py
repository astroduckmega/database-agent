"""MongoDB adapter using PyMongo with sample-based schema inference (docs/adapters.md)."""

import hashlib
import json
import time
from typing import Any

from app.config import get_settings
from app.schemas import ColumnInfo, MongoQuery, PlanInfo, QueryResult, SchemaDoc, TableSchema, ValidationResult
from app.validators.mongo_validator import validate_mongo


class MongoAdapter:
    """Read-only adapter for MongoDB (or an in-memory mock collection store for tests)."""

    def __init__(
        self,
        connection_id: str,
        conn_uri: str,
        database: str,
        client_override: Any = None,
    ) -> None:
        self.connection_id = connection_id
        self.conn_uri = conn_uri
        self.database = database
        self._client_override = client_override

    def _get_client(self):
        if self._client_override is not None:
            return self._client_override, False
        from pymongo import MongoClient

        settings = get_settings()
        client = MongoClient(
            self.conn_uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            socketTimeoutMS=settings.statement_timeout_ms,
        )
        return client, True

    def get_schema(self) -> SchemaDoc:
        client, should_close = self._get_client()
        try:
            db = client[self.database]
            objects: list[TableSchema] = []
            for coll_name in sorted(db.list_collection_names()):
                coll = db[coll_name]
                sample_docs = list(coll.find({}, limit=50))
                field_types: dict[str, set[str]] = {}
                field_counts: dict[str, int] = {}
                for doc in sample_docs:
                    for k, v in doc.items():
                        field_types.setdefault(k, set()).add(type(v).__name__)
                        field_counts[k] = field_counts.get(k, 0) + 1

                total_sampled = max(1, len(sample_docs))
                cols = [
                    ColumnInfo(
                        name=fname,
                        data_type=" | ".join(sorted(ftypes)),
                        nullable=field_counts[fname] < total_sampled,
                        is_primary_key=(fname == "_id"),
                    )
                    for fname, ftypes in sorted(field_types.items())
                ]
                objects.append(
                    TableSchema(
                        name=coll_name,
                        kind="collection",
                        columns=cols,
                        row_count_estimate=coll.count_documents({}) if hasattr(coll, "count_documents") else len(sample_docs),
                    )
                )

            doc = SchemaDoc(
                connection_id=self.connection_id,
                engine="mongo",
                objects=objects,
            )
            doc.schema_hash = self._compute_hash(doc)
            return doc
        finally:
            if should_close:
                client.close()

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
        return (
            "Engine: MongoDB. Output a JSON MongoQuery with collection, operation ('find', 'aggregate', or 'count'), "
            "filter or pipeline (using only $match, $group, $project, $sort, $limit, $skip, $count, $unwind, $addFields, $lookup), "
            "and limit <= 100. Never use $where, $function, $out, or $merge."
        )

    def validate(self, query: MongoQuery, allowed: dict[str, set[str]]) -> ValidationResult:
        return validate_mongo(query, allowed=allowed)

    def explain(self, query: MongoQuery) -> PlanInfo:
        return PlanInfo(raw_plan="MongoDB explain skipped for lightweight execution.")

    def execute(self, query: MongoQuery) -> QueryResult:
        settings = get_settings()
        t0 = time.perf_counter()
        client, should_close = self._get_client()
        try:
            db = client[self.database]
            coll = db[query.collection]
            limit = min(query.limit or settings.default_row_limit, settings.max_row_limit)

            if query.operation == "count":
                cnt = coll.count_documents(query.filter or {}, maxTimeMS=settings.statement_timeout_ms)
                rows = [{"count": cnt}]
            elif query.operation == "aggregate":
                pipeline = list(query.pipeline or [])
                if not any("$limit" in s for s in pipeline if isinstance(s, dict)):
                    pipeline.append({"$limit": limit})
                rows = list(coll.aggregate(pipeline, maxTimeMS=settings.statement_timeout_ms))
            else:
                cursor = coll.find(
                    query.filter or {},
                    projection=query.projection,
                    limit=limit,
                    max_time_ms=settings.statement_timeout_ms,
                )
                if query.sort:
                    cursor = cursor.sort(query.sort)
                rows = list(cursor)

            # Convert ObjectId / non-JSON types to str
            clean_rows: list[dict[str, Any]] = []
            for r in rows:
                clean_rows.append({k: (str(v) if k == "_id" else v) for k, v in r.items()})

            cols: list[str] = []
            for r in clean_rows:
                for k in r.keys():
                    if k not in cols:
                        cols.append(k)

            elapsed = round((time.perf_counter() - t0) * 1000, 2)
            return QueryResult(
                connection_id=self.connection_id,
                columns=cols,
                rows=clean_rows,
                row_count=len(clean_rows),
                truncated=len(clean_rows) >= limit,
                execution_ms=elapsed,
            )
        except Exception as exc:
            elapsed = round((time.perf_counter() - t0) * 1000, 2)
            return QueryResult(
                connection_id=self.connection_id,
                execution_ms=elapsed,
                error=f"MongoDB execution error: {type(exc).__name__}",
            )
        finally:
            if should_close:
                client.close()
