"""Unit tests for SQLAdapter, MongoAdapter, cross-DB join, and Vault."""

from pathlib import Path

from app.adapters.join import join_results
from app.adapters.mongo_adapter import MongoAdapter
from app.adapters.sql_adapter import SQLAdapter
from app.connections.vault import Vault
from app.demo_seed import build_demo_mongo_client, create_chinook_sqlite
from app.schemas import MongoQuery, QueryResult, SQLQuery


def test_sql_adapter_schema_and_execute(tmp_path: Path):
    db_file = create_chinook_sqlite(tmp_path / "chinook.db")
    adapter = SQLAdapter("c_sql", f"sqlite:///{db_file}", dialect="sqlite")
    schema = adapter.get_schema()
    names = {o.name for o in schema.objects}
    assert "Customer" in names
    assert "Invoice" in names
    assert len(schema.schema_hash) == 16

    res = adapter.execute(SQLQuery(connection_id="c_sql", dialect="sqlite", sql="SELECT COUNT(*) AS cnt FROM Track"))
    assert res.error is None
    assert res.row_count == 1
    assert res.rows[0]["cnt"] == 5


def test_mongo_adapter_schema_and_execute():
    client = build_demo_mongo_client()
    adapter = MongoAdapter("c_mongo", "", "analytics_reviews", client_override=client)
    schema = adapter.get_schema()
    assert len(schema.objects) == 1
    assert schema.objects[0].name == "customer_reviews"

    res = adapter.execute(
        MongoQuery(
            connection_id="c_mongo",
            collection="customer_reviews",
            operation="find",
            filter={"sentiment": "Positive"},
            limit=10,
        )
    )
    assert res.error is None
    assert res.row_count == 4


def test_deterministic_cross_db_join():
    left = QueryResult(
        connection_id="sql",
        columns=["CustomerId", "FirstName"],
        rows=[{"CustomerId": 1, "FirstName": "Helena"}, {"CustomerId": 2, "FirstName": "Richard"}],
        row_count=2,
    )
    right = QueryResult(
        connection_id="mongo",
        columns=["CustomerId", "sentiment"],
        rows=[{"CustomerId": 1, "sentiment": "Positive"}],
        row_count=1,
    )
    joined = join_results(left, right, left_key="CustomerId", right_key="CustomerId", how="inner")
    assert joined.row_count == 1
    assert joined.rows[0]["FirstName"] == "Helena"
    assert joined.rows[0]["sentiment"] == "Positive"


def test_vault_roundtrip():
    vault = Vault()
    token = vault.encrypt_secret({"conn_url": "postgresql://u:secret@host/db"})
    assert "secret" not in token
    decrypted = vault.decrypt_secret(token)
    assert decrypted["conn_url"] == "postgresql://u:secret@host/db"
