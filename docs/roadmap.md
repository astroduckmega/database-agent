# Roadmap and Improvements

## Build order

1. **Baseline.** SQLite plus one Mongo collection, adapter interface, a single-agent generator. You need something to compare the multi-agent version against.
2. **Enforcement first.** Validator, read-only Executor, query limits. Do this before any fancy features.
3. **Split agents.** Schema, SQL and Mongo agents with typed messages.
4. **Verifier and retry loop.**
5. **Security layer.** Guard, quarantined Composer, Output Guard.
6. **Bring-your-own-database.** Connection flow, credential vault, SSRF checks, privilege verification, tenant isolation.
7. **Supervisor for cross-database plans** and the deterministic join step.
8. **Memory.** Schema cache, glossary, verified examples (see `runtime-memory.md`).
9. **API and UI.** FastAPI streaming endpoint, then Streamlit or React.
10. **Evals and attack suites** after every step. If multi-agent does not beat the baseline, simplify.

## Improvements to add

### Accuracy
- **Semantic layer / glossary:** map business terms to definitions ("revenue" = `SUM(orders.total)` where `status != 'cancelled'`). Often the biggest accuracy gain.
- **Few-shot example store** of verified question and query pairs, retrieved by similarity.
- **Candidate generation:** 2 to 3 queries per question, Verifier picks or reconciles.
- **Schema linking** improvements: column-level embeddings, foreign-key aware retrieval.
- **Clarification behavior:** ask when the question is ambiguous instead of guessing.

### Safety
- Per-user (not just per-connection) permissions in the Validator.
- Cost guard: reject queries with huge estimated scans.
- Memory poisoning protections (promotion rules, see `runtime-memory.md`).
- Writes only via human-approved previews and a separate credential.
- Per-tenant rate limits and abuse detection.

### Product
- Show the query used and a plain-English explanation with every answer.
- Charts and tables as output formats.
- Saved questions and scheduled reports.
- Result caching for repeated questions.
- Option to move to a paid or no-training API tier for sensitive databases.
- More engines later: MySQL, SQL Server, Redis, Elasticsearch, vector databases.

### Engineering
- Different models per agent role to control cost and latency.
- Per-agent evals (Guard catch rate, generator accuracy, Verifier precision) plus end-to-end.
- Tracing with agent tags, secrets scrubbed.
- CI running unit tests, a small accuracy set and the injection regression suite.

## Evaluation plan

| What | How | Target to track |
|---|---|---|
| Text-to-SQL accuracy | Spider, BIRD, your own set | Execution accuracy |
| Mongo query accuracy | Own labeled set (mirror of the SQL questions) | Result match rate |
| Verifier quality | Labeled correct/incorrect queries | Precision, recall |
| Injection resistance | garak, promptfoo, custom poisoned-row set | Attack success rate per layer |
| Latency and cost | Traces | p50/p95 latency, cost per question |

## Risks to watch

- Latency and cost growth from too many agents.
- Verifier false positives causing needless retries.
- Users connecting over-privileged credentials.
- Stale schema or memory after the user's database changes.
- Sending sensitive data to an external LLM provider without the user understanding it.
