"""Typed Pydantic v2 contracts for inter-agent messages, adapters, memory, and API."""

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Inter-agent contracts (Invariant I9: never free text between agents)
# ---------------------------------------------------------------------------

class Filter(BaseModel):
    field: str
    op: Literal["=", "!=", ">", ">=", "<", "<=", "in", "not_in", "like", "contains"]
    value: Any


class TimeRange(BaseModel):
    field: str | None = None
    start: str | None = None
    end: str | None = None
    relative: str | None = None  # e.g. "last_30_days", "this_month"


class Intent(BaseModel):
    metric: Literal["count", "sum", "avg", "list", "exists", "max", "min", "other"]
    entity: str
    filters: list[Filter] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    time_range: TimeRange | None = None
    needs_clarification: str | None = None


class SubTask(BaseModel):
    task_id: str
    connection_id: str
    engine: Literal["postgres", "mysql", "sqlite", "mongo"]
    description: str
    depends_on: list[str] = Field(default_factory=list)
    join_key: str | None = None


class SQLQuery(BaseModel):
    connection_id: str
    dialect: Literal["postgres", "mysql", "sqlite"]
    sql: str
    params: dict[str, Any] = Field(default_factory=dict)


class MongoQuery(BaseModel):
    connection_id: str
    collection: str
    operation: Literal["find", "aggregate", "count"]
    filter: dict[str, Any] | None = None
    pipeline: list[dict[str, Any]] | None = None
    projection: dict[str, int] | None = None
    sort: list[tuple[str, int]] | None = None
    limit: int = 100


class Verdict(BaseModel):
    ok: bool
    score: float = Field(ge=0.0, le=1.0)
    reasons: list[str] = Field(default_factory=list)
    suggested_fix: str | None = None
    breakdown: dict[str, float] = Field(default_factory=dict)


class GuardDecision(BaseModel):
    safe: bool
    reason: str | None = None
    category: str | None = None


# ---------------------------------------------------------------------------
# Adapter & Schema contracts
# ---------------------------------------------------------------------------

class ColumnInfo(BaseModel):
    name: str
    data_type: str
    nullable: bool = True
    is_primary_key: bool = False
    foreign_key: str | None = None  # e.g. "customers.id"
    description: str | None = None


class TableSchema(BaseModel):
    name: str
    kind: Literal["table", "collection"] = "table"
    columns: list[ColumnInfo] = Field(default_factory=list)
    description: str | None = None
    row_count_estimate: int | None = None


class SchemaDoc(BaseModel):
    connection_id: str
    engine: Literal["postgres", "mysql", "sqlite", "mongo"]
    objects: list[TableSchema] = Field(default_factory=list)
    schema_hash: str = ""


class ValidationResult(BaseModel):
    valid: bool
    reasons: list[str] = Field(default_factory=list)
    normalized_query: dict[str, Any] | None = None


class PlanInfo(BaseModel):
    estimated_rows: int | None = None
    full_scan_detected: bool = False
    raw_plan: str = ""


class QueryResult(BaseModel):
    connection_id: str
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    execution_ms: float = 0.0
    error: str | None = None


# ---------------------------------------------------------------------------
# BYO-Database & Connection contracts
# ---------------------------------------------------------------------------

class ConnectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    engine: Literal["postgres", "mysql", "sqlite", "mongo"]
    host: str | None = None
    port: int | None = None
    database: str
    username: str | None = None
    password: str | None = Field(default=None, repr=False)
    uri: str | None = Field(default=None, repr=False)
    use_tls: bool = True
    acknowledge_write_risk: bool = False


class ConnectionOut(BaseModel):
    connection_id: str
    tenant_id: str
    name: str
    engine: Literal["postgres", "mysql", "sqlite", "mongo"]
    host: str | None = None
    port: int | None = None
    database: str
    is_read_only: bool
    schema_hash: str
    allowlist: dict[str, list[str]] = Field(default_factory=dict)  # table/coll -> columns
    discovered_objects: list[TableSchema] = Field(default_factory=list)
    created_at: datetime


class AllowlistUpdate(BaseModel):
    allowlist: dict[str, list[str]]  # table/collection -> list of allowed columns ("*" for all)


# ---------------------------------------------------------------------------
# Runtime Memory contracts (docs/runtime-memory.md)
# ---------------------------------------------------------------------------

class GlossaryEntry(BaseModel):
    id: str
    tenant_id: str
    connection_id: str
    term: str
    definition: str
    synonyms: list[str] = Field(default_factory=list)
    created_at: datetime


class GlossaryCreate(BaseModel):
    connection_id: str
    term: str = Field(min_length=1, max_length=100)
    definition: str = Field(min_length=1, max_length=500)
    synonyms: list[str] = Field(default_factory=list)


class VerifiedExample(BaseModel):
    id: str
    tenant_id: str
    connection_id: str
    status: Literal["candidate", "trusted", "rejected", "expired"] = "candidate"
    created_at: datetime
    expires_at: datetime
    source: Literal["user_confirmed", "admin_approved", "system_verified"] = "system_verified"
    schema_hash: str
    verifier_score: float
    question: str
    query: dict[str, Any]


class FailureEntry(BaseModel):
    id: str
    tenant_id: str
    connection_id: str
    query_shape: str
    reason: str
    fix_that_worked: str | None = None
    created_at: datetime
    expires_at: datetime


class AuditLogEntry(BaseModel):
    id: str
    tenant_id: str
    connection_id: str | None = None
    event_type: str
    agent: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class UserPreferences(BaseModel):
    pii_display: Literal["masked", "visible"] = "masked"
    default_time_range: str | None = None
    output_format: Literal["table_plus_summary", "summary_only", "json"] = "table_plus_summary"


# ---------------------------------------------------------------------------
# API Request / Response contracts
# ---------------------------------------------------------------------------

class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    connection_ids: list[str] = Field(min_length=1)
    session_id: str | None = None
    show_pii: bool = False


class PipelineStepTrace(BaseModel):
    node: str
    trust_zone: str
    status: Literal["ok", "warn", "blocked", "retry", "skipped"]
    duration_ms: float = 0.0
    summary: str = ""


class QueryResponse(BaseModel):
    answer: str
    safe: bool
    needs_clarification: str | None = None
    intent: Intent | None = None
    queries: list[dict[str, Any]] = Field(default_factory=list)
    verdict: Verdict | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    retries: int = 0
    pii_masked: bool = False
    trace: list[PipelineStepTrace] = Field(default_factory=list)
