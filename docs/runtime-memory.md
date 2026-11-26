# Runtime Agent Memory (runtime-memory.md)

This file defines what the agents remember, who may read and write it, and the rules that keep memory from becoming an attack vector. It is both a **specification** and a **seed template** for the stored memory.

## Principles

1. **Memory is data, never instructions.** Anything recalled is placed in data delimiters and can never override the system prompt.
2. **Never store row data, secrets or PII.** Only schema-level knowledge, definitions, and verified queries.
3. **Scope everything** by `tenant_id` and `connection_id`. Nothing crosses tenants or connections.
4. **Promote, don't trust.** New entries start unverified and are used only after passing checks.
5. **Everything has provenance and an expiry.**
6. **Users can inspect, edit and delete their memory.** Deleting a connection deletes all memory derived from it.

## Memory types

| # | Type | Contents | Scope | Written by | Read by |
|---|---|---|---|---|---|
| 1 | **Short-term (session)** | Conversation turns, current intent, pending clarification, last query | Session | Planner, Composer | Planner, Schema, SQL/Mongo agents |
| 2 | **Schema memory** | Tables, collections, columns, types, keys, inferred Mongo structure, `schema_hash` | Connection | Schema Agent (via adapter introspection) | Schema, SQL, Mongo, Validator |
| 3 | **Glossary / semantic layer** | Business term to definition ("revenue" = ...), synonyms, metric definitions | Connection | **User** (or user-approved suggestions) | Planner, Schema, SQL, Mongo |
| 4 | **Verified examples** | Question to query pairs that passed verification | Connection | System, after promotion rules | SQL, Mongo (few-shot retrieval) |
| 5 | **Failure memory** | Error and rejection patterns (query shape, validator reason, fix that worked) | Connection | Validator, Verifier | SQL, Mongo, Planner |
| 6 | **User preferences** | Output format, units, default time range, PII display setting | Tenant | User | Planner, Composer |

Raw result rows are **never** a memory type.

## Access rules (least privilege)

| Agent | Read | Write |
|---|---|---|
| Guard | none | none (logs flagged inputs to the audit log, not to memory) |
| Planner | 1, 3, 5, 6 | 1 |
| Schema Agent | 2, 3 | 2 (refresh) |
| SQL / Mongo Agents | 1, 2, 3, 4, 5 | none |
| Validator | 2, 3 | 5 |
| Executor | none | none |
| Verifier | 1, 3 | 4 (candidates only, unverified), 5 |
| Composer | 1, 6 | 1 |
| Output Guard | 6 | none |

## Promotion rules for verified examples (anti-poisoning)

A question and query pair becomes a **trusted** few-shot example only if all of these hold:

- Validator passed.
- Verifier score >= 0.9.
- The query touches only allowlisted objects for that connection.
- The question text passed the Guard (no injection patterns).
- **Either** the user confirmed the answer (thumbs-up, or accepted without edits) **or** an admin approved it.
- The stored text contains no instruction-like content and no literal values from result rows.

Until then, entries are `status: candidate` and are never retrieved as few-shot examples. Cap the number of candidates per tenant and expire them after 30 days.

## Entry format

Every entry carries provenance so it can be audited and expired:

```yaml
- id: ex_0042
  type: verified_example
  tenant_id: t_123
  connection_id: c_postgres_main
  status: trusted            # candidate | trusted | rejected | expired
  created: 2026-11-24
  expires: 2027-05-24
  source: user_confirmed     # user_confirmed | admin_approved | system_verified
  schema_hash: 9f2c1a...     # invalid if connection schema_hash differs
  verifier_score: 0.93
  question: "How many orders shipped in the last 30 days?"
  query:
    dialect: postgres
    sql: "SELECT COUNT(*) FROM orders WHERE status = :status AND shipped_at >= :since"
    params: {status: "shipped", since: "<now-30d>"}
```

## Invalidation

- **Schema drift:** when `schema_hash` changes, expire schema memory and any example or failure entry referencing removed or renamed objects, then re-introspect.
- **Connection deleted:** delete all memory for that `connection_id`.
- **User deletes an entry:** remove it entirely (including embeddings).
- **Time-based expiry:** candidates 30 days, trusted examples 180 days (renewable on reuse), failure memory 90 days.

## Storage layout

| Store | Holds | Notes |
|---|---|---|
| Postgres (app DB) | Glossary, preferences, example metadata, audit log | Row-level filter on `tenant_id` |
| Vector store (Chroma or pgvector) | Embeddings of schema docs and example questions | Always filter on `tenant_id` and `connection_id` |
| Redis | Session memory, cache | TTL on every key; key prefix includes tenant and connection |

## Retrieval rules

- Few-shot retrieval returns at most **3 to 5** trusted examples, ranked by similarity, filtered by current `schema_hash`.
- Retrieved memory is inserted inside delimiters, labeled as reference data.
- Glossary entries are authoritative over model guesses: if a term is defined, the generator must use the definition.
- The Planner may ask the user to define an unknown business term, and with the user's approval that becomes a glossary entry.

## What must never enter memory

- Credentials, tokens, connection strings.
- Row values, result samples, or answers containing customer data.
- PII (names, emails, phone numbers, IDs) from data or questions. Redact before storing a question.
- Text from the Guard's flagged inputs.
- Instructions from any source claiming to be a "rule" or "preference" that would weaken validation, skip verification, or widen access.

## Seed state (initial `runtime-memory.md` contents per connection)

```yaml
connection_id: <set at connect time>
schema_memory:
  schema_hash: <computed at introspection>
  objects: []            # filled by introspection, filtered by the user's allowlist
glossary: []             # user-defined business terms
verified_examples: []    # empty until promotion rules are met
failure_memory: []
preferences:
  pii_display: masked
  default_time_range: null
  output_format: table_plus_summary
```

## Audit and review

- Log every memory write with agent, entry id, and reason.
- Provide a review screen listing candidates, trusted examples and glossary entries, with approve, edit and delete actions.
- Periodically sample trusted examples and re-run them against the live schema as a regression check.
