"""BYO-Database connection lifecycle, tenant isolation, and allowlist service (Invariant I1, I10, I13, I14)."""

from datetime import datetime, timezone
import uuid
from typing import Any
from urllib.parse import quote_plus

from app.adapters.mongo_adapter import MongoAdapter
from app.adapters.sql_adapter import SQLAdapter
from app.connections.network import check_host, extract_host_port
from app.connections.privileges import assert_read_only_mongo, assert_read_only_sql
from app.connections.vault import get_vault
from app.schemas import ConnectionCreate, ConnectionOut, SchemaDoc, TableSchema


class ConnectionRecord:
    """Internal connection record holding encrypted credentials (never returned to API/agents)."""

    def __init__(
        self,
        connection_id: str,
        tenant_id: str,
        name: str,
        engine: str,
        host: str | None,
        port: int | None,
        database: str,
        encrypted_secret: str,
        is_read_only: bool,
        schema_doc: SchemaDoc,
        allowlist: dict[str, list[str]],
        created_at: datetime,
        mongo_client_override: Any = None,
    ) -> None:
        self.connection_id = connection_id
        self.tenant_id = tenant_id
        self.name = name
        self.engine = engine
        self.host = host
        self.port = port
        self.database = database
        self.encrypted_secret = encrypted_secret
        self.is_read_only = is_read_only
        self.schema_doc = schema_doc
        self.allowlist = allowlist
        self.created_at = created_at
        self.mongo_client_override = mongo_client_override

    def to_out(self) -> ConnectionOut:
        return ConnectionOut(
            connection_id=self.connection_id,
            tenant_id=self.tenant_id,
            name=self.name,
            engine=self.engine,  # type: ignore[arg-type]
            host=self.host,
            port=self.port,
            database=self.database,
            is_read_only=self.is_read_only,
            schema_hash=self.schema_doc.schema_hash,
            allowlist=self.allowlist,
            discovered_objects=self.schema_doc.objects,
            created_at=self.created_at,
        )


def _build_conn_url(payload: ConnectionCreate, pinned_ip: str | None) -> str:
    if payload.engine == "sqlite":
        db_path = payload.database
        if db_path.startswith("sqlite:///"):
            return db_path
        return f"sqlite:///{db_path}"

    if payload.uri:
        return payload.uri

    host = pinned_ip or payload.host or "localhost"
    user = quote_plus(payload.username or "")
    pw = quote_plus(payload.password or "")
    auth = f"{user}:{pw}@" if user else ""

    if payload.engine == "postgres":
        port = payload.port or 5432
        ssl = "?sslmode=require" if payload.use_tls else ""
        return f"postgresql+psycopg2://{auth}{host}:{port}/{payload.database}{ssl}"
    if payload.engine == "mysql":
        port = payload.port or 3306
        return f"mysql+pymysql://{auth}{host}:{port}/{payload.database}"
    if payload.engine == "mongo":
        port = payload.port or 27017
        tls = "?tls=true" if payload.use_tls else ""
        return f"mongodb://{auth}{host}:{port}/{payload.database}{tls}"
    raise ValueError(f"Unsupported engine: {payload.engine}")


class ConnectionService:
    """In-memory tenant-isolated connection registry."""

    def __init__(self) -> None:
        self._records: dict[str, ConnectionRecord] = {}

    def connect(
        self,
        tenant_id: str,
        payload: ConnectionCreate,
        allow_private_override: bool | None = None,
        mongo_client_override: Any = None,
    ) -> ConnectionOut:
        host, port = extract_host_port(payload.host, payload.port, payload.uri, payload.engine)
        if mongo_client_override is not None:
            pinned_ip = "127.0.0.1"
        else:
            pinned_ip = check_host(host, port=port, engine=payload.engine, allow_private=allow_private_override)
        conn_url = _build_conn_url(payload, pinned_ip)
        conn_id = f"conn_{uuid.uuid4().hex[:10]}"

        if payload.engine == "mongo":
            adapter = MongoAdapter(conn_id, conn_url, payload.database, client_override=mongo_client_override)
            client, should_close = adapter._get_client()
            try:
                is_ro = assert_read_only_mongo(client, payload.database, payload.acknowledge_write_risk)
            finally:
                if should_close:
                    client.close()
            schema_doc = adapter.get_schema()
        else:
            is_ro = assert_read_only_sql(conn_url, payload.engine, payload.acknowledge_write_risk)
            adapter = SQLAdapter(conn_id, conn_url, dialect=payload.engine)
            schema_doc = adapter.get_schema()

        # Default allowlist: all discovered tables/collections with ["*"]
        default_allowlist = {obj.name: ["*"] for obj in schema_doc.objects}
        encrypted = get_vault().encrypt_secret({"conn_url": conn_url, "database": payload.database})

        rec = ConnectionRecord(
            connection_id=conn_id,
            tenant_id=tenant_id,
            name=payload.name,
            engine=payload.engine,
            host=host,
            port=port,
            database=payload.database,
            encrypted_secret=encrypted,
            is_read_only=is_ro,
            schema_doc=schema_doc,
            allowlist=default_allowlist,
            created_at=datetime.now(timezone.utc),
            mongo_client_override=mongo_client_override,
        )
        self._records[conn_id] = rec
        return rec.to_out()

    def list_connections(self, tenant_id: str) -> list[ConnectionOut]:
        return [r.to_out() for r in self._records.values() if r.tenant_id == tenant_id]

    def get_record(self, tenant_id: str, connection_id: str) -> ConnectionRecord:
        rec = self._records.get(connection_id)
        if not rec or rec.tenant_id != tenant_id:
            raise KeyError(f"Connection '{connection_id}' not found for tenant.")
        return rec

    def update_allowlist(self, tenant_id: str, connection_id: str, allowlist: dict[str, list[str]]) -> ConnectionOut:
        rec = self.get_record(tenant_id, connection_id)
        valid_objects = {o.name for o in rec.schema_doc.objects}
        filtered: dict[str, list[str]] = {}
        for tbl, cols in allowlist.items():
            if tbl in valid_objects and cols:
                filtered[tbl] = cols
        rec.allowlist = filtered
        return rec.to_out()

    def get_allowed_map(self, tenant_id: str, connection_id: str) -> dict[str, set[str]]:
        rec = self.get_record(tenant_id, connection_id)
        return {tbl: set(cols) for tbl, cols in rec.allowlist.items()}

    def get_filtered_schema(self, tenant_id: str, connection_id: str) -> SchemaDoc:
        rec = self.get_record(tenant_id, connection_id)
        allowed_objs: list[TableSchema] = []
        for obj in rec.schema_doc.objects:
            if obj.name not in rec.allowlist:
                continue
            allowed_cols = set(rec.allowlist[obj.name])
            if "*" in allowed_cols:
                allowed_objs.append(obj)
            else:
                cols = [c for c in obj.columns if c.name in allowed_cols]
                allowed_objs.append(
                    TableSchema(
                        name=obj.name,
                        kind=obj.kind,
                        columns=cols,
                        description=obj.description,
                        row_count_estimate=obj.row_count_estimate,
                    )
                )
        return SchemaDoc(
            connection_id=rec.connection_id,
            engine=rec.engine,  # type: ignore[arg-type]
            objects=allowed_objs,
            schema_hash=rec.schema_doc.schema_hash,
        )

    def delete_connection(self, tenant_id: str, connection_id: str) -> None:
        rec = self.get_record(tenant_id, connection_id)
        del self._records[rec.connection_id]

    def build_adapter_for_executor(self, tenant_id: str, connection_id: str) -> SQLAdapter | MongoAdapter:
        """Decrypt credential ONLY for the Executor (Invariant I1)."""
        rec = self.get_record(tenant_id, connection_id)
        secret = get_vault().decrypt_secret(rec.encrypted_secret)
        conn_url = secret["conn_url"]
        if rec.engine == "mongo":
            return MongoAdapter(
                rec.connection_id,
                conn_url,
                rec.database,
                client_override=rec.mongo_client_override,
            )
        return SQLAdapter(rec.connection_id, conn_url, dialect=rec.engine)


_CONNECTION_SERVICE: ConnectionService | None = None


def get_connection_service() -> ConnectionService:
    global _CONNECTION_SERVICE
    if _CONNECTION_SERVICE is None:
        _CONNECTION_SERVICE = ConnectionService()
    return _CONNECTION_SERVICE
