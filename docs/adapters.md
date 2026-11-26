# Adapters: one interface for SQL and NoSQL

The agents never care which engine they are talking to. Everything engine-specific lives behind this interface.

```python
class DBAdapter(Protocol):
    connection_id: str

    def get_schema(self) -> SchemaDoc: ...          # tables/columns or collections/fields
    def dialect_hints(self) -> str: ...             # rules injected into the generator prompt
    def validate(self, query) -> ValidationResult: ...
    def execute(self, query) -> Result: ...         # read-only, limited, timed out
    def explain(self, query) -> PlanInfo: ...       # cost estimate / dry run
    def schema_hash(self) -> str: ...               # detects schema drift
```

## SQL adapter

- **SQLAlchemy** for connections and schema reflection (tables, columns, types, keys, foreign keys).
- **sqlglot** parses generated SQL into an AST for validation.
- Dialect hints cover quoting, date functions, `LIMIT` vs `TOP`, and similar.
- `explain()` runs `EXPLAIN` (without `ANALYZE`) to estimate row counts and detect full scans.

```python
import sqlglot
from sqlglot import exp

def validate_sql(sql: str, allowed: dict[str, set[str]], dialect: str) -> None:
    stmts = sqlglot.parse(sql, read=dialect)
    if len(stmts) != 1 or not isinstance(stmts[0], exp.Select):
        raise ValueError("Only a single SELECT is allowed")
    for t in stmts[0].find_all(exp.Table):
        if t.name not in allowed:
            raise ValueError(f"Table not allowed: {t.name}")
    for c in stmts[0].find_all(exp.Column):
        tbl = c.table or None
        if tbl and c.name not in allowed.get(tbl, set()):
            raise ValueError(f"Column not allowed: {tbl}.{c.name}")
    for bad in (exp.Into, exp.Command):
        if stmts[0].find(bad):
            raise ValueError("Disallowed construct")
```

Also enforce: forced `LIMIT`, no `pg_sleep`-style functions, no system catalogs unless allowlisted, a statement timeout, and a read-only transaction.

## Mongo adapter

- **PyMongo** (or Motor for async).
- The LLM outputs **JSON** (`MongoQuery`), never a shell string, which makes validation tractable.
- **Operator allowlist:** `$match`, `$group`, `$project`, `$sort`, `$limit`, `$skip`, `$count`, `$unwind`, `$addFields`, `$lookup` (approved collections only).
- **Blocklist:** `$where`, `$function`, `$accumulator`, `$out`, `$merge`, and any operator not on the allowlist.
- Walk the pipeline recursively, because bad operators can be nested.

```python
ALLOWED = {"$match","$group","$project","$sort","$limit","$skip",
           "$count","$unwind","$addFields","$lookup",
           "$eq","$ne","$gt","$gte","$lt","$lte","$in","$nin","$and","$or",
           "$sum","$avg","$min","$max","$first","$last","$regex"}

def check_ops(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k.startswith("$") and k not in ALLOWED:
                raise ValueError(f"Operator not allowed: {k}")
            check_ops(v)
    elif isinstance(node, list):
        for x in node:
            check_ops(x)
```

Cap `$regex` complexity (ReDoS), force `limit`, and set `maxTimeMS`.

## Schema for schemaless databases

MongoDB has no catalog, so build one:

1. Sample about 50 documents per collection.
2. Infer fields, types, optional vs always-present, and nested structure.
3. Store as a `SchemaDoc` and refresh on a schedule or on drift.

## Schema retrieval

Embed table, collection and column descriptions plus glossary terms, then retrieve only what the question needs. Include sample *values* only for low-cardinality columns, and only if the user allows it.

## Cross-database joins

A deterministic function in code joins results from the SQL and Mongo sub-queries on declared keys. The LLM never performs the join.
