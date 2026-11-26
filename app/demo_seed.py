"""Seeds a local Chinook SQLite demo database and an in-memory MongoDB reviews store."""

from pathlib import Path
import sqlite3
from typing import Any

from app.connections.service import get_connection_service
from app.memory.stores import get_memory_store
from app.schemas import ConnectionCreate

DEMO_DB_PATH = Path(__file__).resolve().parent.parent / "chinook_demo.db"


class InMemoryCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = list(docs)

    def sort(self, sort_spec: list[tuple[str, int]]) -> "InMemoryCursor":
        for field, direction in reversed(sort_spec):
            self._docs.sort(key=lambda d: d.get(field, ""), reverse=(direction < 0))
        return self

    def __iter__(self):
        return iter(self._docs)


class InMemoryCollection:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs

    @staticmethod
    def _matches(doc: dict[str, Any], flt: dict[str, Any]) -> bool:
        if not flt:
            return True
        for k, cond in flt.items():
            if k == "$and":
                if not all(InMemoryCollection._matches(doc, sub) for sub in cond):
                    return False
                continue
            if k == "$or":
                if not any(InMemoryCollection._matches(doc, sub) for sub in cond):
                    return False
                continue
            val = doc.get(k)
            if isinstance(cond, dict):
                for op, target in cond.items():
                    if op == "$eq" and val != target:
                        return False
                    elif op == "$ne" and val == target:
                        return False
                    elif op == "$gt" and not (val is not None and val > target):
                        return False
                    elif op == "$gte" and not (val is not None and val >= target):
                        return False
                    elif op == "$lt" and not (val is not None and val < target):
                        return False
                    elif op == "$lte" and not (val is not None and val <= target):
                        return False
                    elif op == "$in" and val not in target:
                        return False
                    elif op == "$nin" and val in target:
                        return False
            elif val != cond:
                return False
        return True

    def find(self, flt: dict[str, Any] | None = None, projection: dict[str, int] | None = None, limit: int = 100, **kwargs) -> InMemoryCursor:
        matched = [d for d in self._docs if self._matches(d, flt or {})][:limit]
        if projection:
            include = {k for k, v in projection.items() if v}
            if include:
                matched = [{k: d[k] for k in include if k in d} for d in matched]
        return InMemoryCursor(matched)

    def count_documents(self, flt: dict[str, Any] | None = None, **kwargs) -> int:
        return sum(1 for d in self._docs if self._matches(d, flt or {}))

    def aggregate(self, pipeline: list[dict[str, Any]], **kwargs) -> list[dict[str, Any]]:
        docs = list(self._docs)
        for stage in pipeline:
            if "$match" in stage:
                docs = [d for d in docs if self._matches(d, stage["$match"])]
            elif "$limit" in stage:
                docs = docs[: int(stage["$limit"])]
            elif "$sort" in stage:
                for field, direction in reversed(list(stage["$sort"].items())):
                    docs.sort(key=lambda d: d.get(field, ""), reverse=(direction < 0))
            elif "$count" in stage:
                docs = [{stage["$count"]: len(docs)}]
            elif "$group" in stage:
                spec = stage["$group"]
                group_key = spec.get("_id")
                buckets: dict[Any, list[dict[str, Any]]] = {}
                for d in docs:
                    key_val = d.get(group_key.lstrip("$")) if isinstance(group_key, str) and group_key.startswith("$") else group_key
                    buckets.setdefault(key_val, []).append(d)
                grouped: list[dict[str, Any]] = []
                for k, items in buckets.items():
                    row: dict[str, Any] = {"_id": k}
                    for out_field, expr in spec.items():
                        if out_field == "_id" or not isinstance(expr, dict):
                            continue
                        if "$sum" in expr:
                            arg = expr["$sum"]
                            row[out_field] = len(items) if arg == 1 else sum(float(i.get(str(arg).lstrip("$"), 0)) for i in items)
                        elif "$avg" in expr:
                            arg = str(expr["$avg"]).lstrip("$")
                            vals = [float(i[arg]) for i in items if arg in i]
                            row[out_field] = round(sum(vals) / len(vals), 2) if vals else 0.0
                    grouped.append(row)
                docs = grouped
        return docs


class InMemoryMongoDatabase:
    def __init__(self, collections: dict[str, list[dict[str, Any]]]) -> None:
        self._collections = {k: InMemoryCollection(v) for k, v in collections.items()}

    def list_collection_names(self) -> list[str]:
        return list(self._collections.keys())

    def __getitem__(self, name: str) -> InMemoryCollection:
        return self._collections[name]

    def command(self, name: str) -> dict[str, Any]:
        return {"authInfo": {"authenticatedUserRoles": [{"role": "read"}]}}


class InMemoryMongoClient:
    def __init__(self, db_name: str, collections: dict[str, list[dict[str, Any]]]) -> None:
        self._dbs = {db_name: InMemoryMongoDatabase(collections)}

    def __getitem__(self, name: str) -> InMemoryMongoDatabase:
        return self._dbs[name]

    def close(self) -> None:
        pass


def create_chinook_sqlite(db_path: Path = DEMO_DB_PATH) -> Path:
    """Create a compact Chinook SQLite database for immediate demo & testing."""
    if db_path.exists():
        return db_path

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE Genre (
            GenreId INTEGER PRIMARY KEY,
            Name TEXT NOT NULL
        );
        CREATE TABLE Artist (
            ArtistId INTEGER PRIMARY KEY,
            Name TEXT NOT NULL
        );
        CREATE TABLE Album (
            AlbumId INTEGER PRIMARY KEY,
            Title TEXT NOT NULL,
            ArtistId INTEGER NOT NULL REFERENCES Artist(ArtistId)
        );
        CREATE TABLE Track (
            TrackId INTEGER PRIMARY KEY,
            Name TEXT NOT NULL,
            AlbumId INTEGER NOT NULL REFERENCES Album(AlbumId),
            GenreId INTEGER NOT NULL REFERENCES Genre(GenreId),
            UnitPrice REAL NOT NULL
        );
        CREATE TABLE Customer (
            CustomerId INTEGER PRIMARY KEY,
            FirstName TEXT NOT NULL,
            LastName TEXT NOT NULL,
            Country TEXT NOT NULL,
            Email TEXT NOT NULL
        );
        CREATE TABLE Invoice (
            InvoiceId INTEGER PRIMARY KEY,
            CustomerId INTEGER NOT NULL REFERENCES Customer(CustomerId),
            InvoiceDate TEXT NOT NULL,
            Total REAL NOT NULL
        );
        CREATE TABLE InvoiceLine (
            InvoiceLineId INTEGER PRIMARY KEY,
            InvoiceId INTEGER NOT NULL REFERENCES Invoice(InvoiceId),
            TrackId INTEGER NOT NULL REFERENCES Track(TrackId),
            UnitPrice REAL NOT NULL,
            Quantity INTEGER NOT NULL
        );

        INSERT INTO Genre VALUES (1, 'Rock'), (2, 'Jazz'), (3, 'Blues');
        INSERT INTO Artist VALUES (1, 'AC/DC'), (2, 'Miles Davis'), (3, 'Led Zeppelin');
        INSERT INTO Album VALUES (1, 'Back in Black', 1), (2, 'Kind of Blue', 2), (3, 'Led Zeppelin IV', 3);
        INSERT INTO Track VALUES
            (1, 'Hells Bells', 1, 1, 0.99),
            (2, 'Shoot to Thrill', 1, 1, 0.99),
            (3, 'So What', 2, 2, 1.29),
            (4, 'Stairway to Heaven', 3, 1, 1.99),
            (5, 'Black Dog', 3, 1, 0.99);
        INSERT INTO Customer VALUES
            (1, 'Helena', 'Holý', 'Czech Republic', 'helena.holy@example.com'),
            (2, 'Richard', 'Cunningham', 'USA', 'richard.c@example.com'),
            (3, 'Luis', 'Rojas', 'Chile', 'luis.rojas@example.com'),
            (4, 'Emma', 'Jones', 'UK', 'emma.jones@example.com'),
            (5, 'Aaron', 'Mitchell', 'Canada', 'aaron.m@example.com');
        INSERT INTO Invoice VALUES
            (101, 1, '2026-10-15', 14.95),
            (102, 2, '2026-10-22', 9.90),
            (103, 3, '2026-11-01', 19.80),
            (104, 4, '2026-11-10', 4.95),
            (105, 5, '2026-11-18', 11.88);
        INSERT INTO InvoiceLine VALUES
            (1, 101, 1, 0.99, 5),
            (2, 101, 4, 1.99, 5),
            (3, 102, 2, 0.99, 10),
            (4, 103, 4, 1.99, 10),
            (5, 104, 3, 1.29, 4),
            (6, 105, 5, 0.99, 12);
        """
    )
    conn.commit()
    conn.close()
    return db_path


def build_demo_mongo_client() -> InMemoryMongoClient:
    """Create an in-memory MongoDB client with customer_reviews."""
    return InMemoryMongoClient(
        "analytics_reviews",
        {
            "customer_reviews": [
                {"_id": "rev_1", "CustomerId": 1, "rating": 4.9, "sentiment": "Positive", "comment": "Vinyl packaging was stellar and fast shipping."},
                {"_id": "rev_2", "CustomerId": 2, "rating": 4.6, "sentiment": "Positive", "comment": "Great Rock catalog selection."},
                {"_id": "rev_3", "CustomerId": 3, "rating": 3.2, "sentiment": "Neutral", "comment": "Good audio quality, slight shipping delay."},
                {"_id": "rev_4", "CustomerId": 4, "rating": 4.8, "sentiment": "Positive", "comment": "Love the Jazz remasters."},
                {"_id": "rev_5", "CustomerId": 5, "rating": 4.7, "sentiment": "Positive", "comment": "Prompt customer support."},
            ]
        },
    )


def seed_demo_workspace(tenant_id: str) -> None:
    """Register demo SQLite + MongoDB connections and glossary terms if tenant has none."""
    conn_svc = get_connection_service()
    if conn_svc.list_connections(tenant_id):
        return

    db_path = create_chinook_sqlite()
    sql_conn = conn_svc.connect(
        tenant_id,
        ConnectionCreate(name="Chinook SQL (Demo)", engine="sqlite", database=str(db_path)),
        allow_private_override=True,
    )
    mongo_conn = conn_svc.connect(
        tenant_id,
        ConnectionCreate(name="Customer Reviews (Mongo Demo)", engine="mongo", host="demo-mongo", port=27017, database="analytics_reviews", use_tls=False),
        allow_private_override=True,
        mongo_client_override=build_demo_mongo_client(),
    )

    mem = get_memory_store()
    mem.add_glossary(
        tenant_id,
        sql_conn.connection_id,
        term="revenue",
        definition="SUM(Invoice.Total)",
        synonyms=["sales", "total spend"],
    )
    mem.add_glossary(
        tenant_id,
        mongo_conn.connection_id,
        term="positive_review",
        definition="customer_reviews where sentiment = 'Positive' and rating >= 4.0",
        synonyms=["happy customer"],
    )
    mem.log_audit(
        tenant_id=tenant_id,
        event_type="system_seed",
        agent="system",
        summary="Seeded demo Chinook SQLite and Customer Reviews MongoDB connections.",
    )
