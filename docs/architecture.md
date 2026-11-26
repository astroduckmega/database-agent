# Architecture

## Pipeline

```
User question
  -> 1. Input Guard          (injection classifier + rules)
  -> 2. Planner / Supervisor (structured intent, routing, sub-tasks)
  -> 3. Schema Agent         (schema RAG + glossary for the user's connection)
  -> 4. SQL Agent | Mongo Agent (query generation)
  -> 5. Validator            (AST checks, allowlists, permissions)   -- fail --> back to Planner
  -> 6. Executor             (plain code, read-only, timeout, limit)
  -> 7. Verifier             (does the result match the intent?)     -- fail --> back to Planner
  -> 8. Composer             (quarantined, no tools)
  -> 9. Output Guard         (PII masking, leak check)
  -> Answer + the query used
```

Each numbered step is a LangGraph node. Retry edges are conditional edges, capped at 2 retries. After that the system asks the user a clarifying question instead of guessing.

## Shared state

```python
class State(TypedDict):
    tenant_id: str            # who is asking
    connection_ids: list[str] # which of the user's databases are in scope
    question: str
    safe: bool
    intent: dict              # structured: metric, entity, filters, range, group_by
    plan: list[dict]          # sub-tasks, each tied to one connection
    queries: list[dict]       # generated queries (typed JSON)
    valid: bool
    results: list[dict]       # row data: only Executor, Verifier (sample) and Composer touch this
    verdict: dict             # {ok, score, reasons}
    retries: int
    answer: str
```

## Message rules

- Agents exchange **typed JSON (Pydantic models)**, never free text, so injected instructions cannot travel between agents.
- `results` is not passed to the Planner, Schema Agent, or SQL/Mongo Agents.
- The Verifier receives a **small sample** plus metadata (row count, column types), not the full result.

## Trust zones

| Zone | Agents / components | Sees raw rows? | Has DB credentials? |
|---|---|---|---|
| Untrusted input | User text | n/a | no |
| Planning | Guard, Planner, Schema, SQL, Mongo | **No** | no |
| Enforcement | Validator | No | no |
| Execution | Executor (plain code) | Yes | **Yes, the only holder** |
| Judging | Verifier | Sample only | no |
| Presentation | Composer (no tools), Output Guard | Yes (quarantined) | no |

## Cross-database questions

For "which customers (SQL) left reviews (Mongo) mentioning delays?":

1. SQL Agent fetches the customer IDs.
2. Mongo Agent queries reviews filtered by those IDs, passed as validated parameters.
3. A **deterministic join in code** merges the results.
4. The Verifier checks the merged result against the original question.

Independent sub-tasks run in parallel LangGraph branches (`Send`).

## Failure handling

| Failure | Response |
|---|---|
| Guard flags input | Refuse with a generic message, log |
| Validator rejects query | Retry with the reason, max 2 |
| Executor timeout or error | Retry with a simplified plan, max 1 |
| Verifier low score | Retry with reasons, then ask a clarifying question |
| Output Guard finds PII | Mask, or withhold and explain |
