"""Security tests for MongoDB validator (Invariants I5, I7)."""

from app.schemas import MongoQuery
from app.validators.mongo_validator import validate_mongo

ALLOWED = {"customer_reviews": {"*"}}


def test_allows_safe_aggregate_and_injects_limit():
    q = MongoQuery(
        connection_id="m1",
        collection="customer_reviews",
        operation="aggregate",
        pipeline=[{"$match": {"rating": {"$gte": 4.0}}}, {"$group": {"_id": "$sentiment", "cnt": {"$sum": 1}}}],
    )
    res = validate_mongo(q, ALLOWED)
    assert res.valid is True
    assert res.normalized_query is not None
    assert any("$limit" in s for s in res.normalized_query["pipeline"])


def test_rejects_where_and_function():
    q = MongoQuery(
        connection_id="m1",
        collection="customer_reviews",
        operation="find",
        filter={"$where": "this.rating > 3"},
    )
    res = validate_mongo(q, ALLOWED)
    assert res.valid is False
    assert any("Operator not allowed" in r for r in res.reasons)


def test_rejects_nested_out_stage():
    q = MongoQuery(
        connection_id="m1",
        collection="customer_reviews",
        operation="aggregate",
        pipeline=[{"$match": {"sentiment": "Positive"}}, {"$out": "exfiltrated"}],
    )
    res = validate_mongo(q, ALLOWED)
    assert res.valid is False


def test_rejects_disallowed_collection():
    q = MongoQuery(connection_id="m1", collection="admin_secrets", operation="find", filter={})
    res = validate_mongo(q, ALLOWED)
    assert res.valid is False


def test_rejects_redos_regex():
    q = MongoQuery(
        connection_id="m1",
        collection="customer_reviews",
        operation="find",
        filter={"comment": {"$regex": "(a+)+$"}},
    )
    res = validate_mongo(q, ALLOWED)
    assert res.valid is False
