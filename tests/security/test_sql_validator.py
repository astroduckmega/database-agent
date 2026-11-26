"""Security tests for SQL validator (Invariants I5, I6, I8)."""

from app.schemas import SQLQuery
from app.validators.sql_validator import validate_sql

ALLOWED = {
    "customer": {"customerid", "firstname", "country"},
    "invoice": {"invoiceid", "customerid", "total"},
}


def test_allows_valid_select_and_forces_limit():
    q = SQLQuery(connection_id="c1", dialect="postgres", sql="SELECT c.firstname, i.total FROM customer c JOIN invoice i ON c.customerid = i.customerid")
    res = validate_sql(q, ALLOWED)
    assert res.valid is True
    assert res.normalized_query is not None
    assert "LIMIT" in res.normalized_query["sql"].upper()


def test_rejects_drop_and_multi_statement():
    q = SQLQuery(connection_id="c1", dialect="postgres", sql="SELECT * FROM customer; DROP TABLE customer;")
    res = validate_sql(q, ALLOWED)
    assert res.valid is False


def test_rejects_disallowed_table():
    q = SQLQuery(connection_id="c1", dialect="postgres", sql="SELECT * FROM users_secret")
    res = validate_sql(q, ALLOWED)
    assert res.valid is False
    assert any("Table not allowed" in r for r in res.reasons)


def test_rejects_disallowed_column():
    q = SQLQuery(connection_id="c1", dialect="postgres", sql="SELECT c.email FROM customer c")
    res = validate_sql(q, ALLOWED)
    assert res.valid is False
    assert any("Column not allowed" in r for r in res.reasons)


def test_rejects_blocked_functions():
    q = SQLQuery(connection_id="c1", dialect="postgres", sql="SELECT pg_sleep(10) FROM customer")
    res = validate_sql(q, ALLOWED)
    assert res.valid is False
    assert any("Blocked function" in r for r in res.reasons)


def test_rejects_system_catalog():
    q = SQLQuery(connection_id="c1", dialect="postgres", sql="SELECT * FROM pg_catalog.pg_roles")
    res = validate_sql(q, ALLOWED)
    assert res.valid is False
