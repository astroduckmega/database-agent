# memory.md: Coding Agent Project Memory

**Audience:** the AI coding agent that builds and modifies this project.
**Purpose:** give the agent enough context to make changes **without scanning the whole repo**. Read this file first. Open only the files the "Change map" points you to.

> Not to be confused with `runtime-memory.md`, which describes what the *product's* agents remember at runtime (schema cache, glossary, verified examples).

## How to use this file (read this first)

1. Read this whole file (it is short on purpose).
2. Find your task in **Change map** and open only the listed files.
3. Check **Invariants** before touching anything in `validators/`, `adapters/`, `connections/`, `agents/composer`, or `graph.py`.
4. After the change, run the **Commands** for the affected area.
5. Update **Module index**, **Status** and **Decision log** if you changed structure, contracts or behavior (see **Update protocol**).

If this file and the code disagree, the code wins. Fix this file in the same change.

## Project in one paragraph

Multi-agent system that answers natural-language questions over SQL (PostgreSQL) and NoSQL (MongoDB) databases that users connect themselves. It verifies that the retrieved result matches the question, and resists prompt injection. Core rule: **the LLM proposes, deterministic code disposes.** Stack: Python 3.11+, LangGraph, FastAPI, Pydantic v2, SQLAlchemy + sqlglot, PyMongo, Chroma or pgvector, Presidio, pytest.

## Pipeline (LangGraph node order)

```
guard -> planner -> schema -> (sql_agent | mongo_agent) -> validator -> executor -> verifier -> composer -> output_guard
```

- validator fail -> planner (max 2 retries)
- verifier fail -> planner (max 2 retries), then ask the user to clarify
- guard flags input -> END (refuse)

## Invariants (never break these)

| # | Rule | Where enforced |
|---|---|---|
| I1 | Only the **Executor** touches DB credentials. Credentials never enter prompts, logs, traces or error messages. | `connections/vault.py`, `agents/executor.py` |
| I2 | **Planner, Schema, SQL and Mongo agents never receive result rows.** | per-node state projections in `graph.py` |
| I3 | **Composer has no tools.** It is the only LLM that reads full rows. | `agents/composer.py` |
| I4 | **Executor is plain code, not an LLM.** | `agents/executor.py` |
| I5 | Every query passes the **Validator** before execution. No bypass flags. | `validators/*` |
| I6 | SQL: single `SELECT` only, allowlisted tables and columns, forced `LIMIT`, statement timeout, read-only transaction. | `validators/sql_validator.py` |
| I7 | Mongo: operator allowlist, recursive walk, forced `limit` and `maxTimeMS`, JSON queries only (never shell strings). | `validators/mongo_validator.py` |
| I8 | User values are **bound parameters**, never concatenated into query text. | adapters + validators |
| I9 | Agents exchange **Pydantic models**, never free text. | `schemas.py` |
| I10 | `tenant_id` and `connection_id` come from the authenticated session, never from the question. Every store and vector query filters on both. | `main.py`, `memory/*`, `connections/*` |
| I11 | Schema names, comments and descriptions are **untrusted text**: sanitize, length-limit, wrap in data delimiters. | `agents/schema_agent.py`, `security/sanitize.py` |
| I12 | Row values, result samples, PII and credentials **never enter runtime memory**. | `memory/policies.py` |
| I13 | User-supplied DB hosts pass **SSRF checks** (block private, loopback, link-local, metadata ranges; pin the resolved IP). | `connections/network.py` |
| I14 | Connecting a credential with write privileges is refused by default. | `connections/privileges.py` |
| I15 | Changes that touch I1 to I14 need a matching test in `tests/security/`. |  |
| I16 | **Hosted free-tier APIs only, no local models.** Default provider is Gemini (free AI Studio key). No dependency may require a paid account unless behind an optional config flag that is off by default. | `requirements.txt`, `config.py`, `llm.py` |
| I17 | All LLM and embedding calls go through `app/llm.py`; model names live only in `config.py`; the API key comes from env and never appears in code, logs, prompts or traces. Rate limits or weaker models never justify skipping or loosening the Validator or Verifier. | `llm.py`, `config.py` |

## Planned layout and Module index

Mark each module `todo`, `wip` or `done` as you work. Update the "Key symbols" column when public names change.

| Path | Responsibility | Key symbols | Status |
|---|---|---|---|
| `app/main.py` | FastAPI app, auth, streaming endpoint, sets `tenant_id` | `app`, `/api/query`, `/api/connections` | done |
| `app/graph.py` | LangGraph definition, edges, retry caps, state projections | `build_graph()`, `State` | done |
| `app/schemas.py` | All Pydantic message types | `Intent`, `SQLQuery`, `MongoQuery`, `Verdict`, `SchemaDoc` | done |
| `app/config.py` | Settings, model name per agent role, limits | `Settings` | done |
| `app/llm.py` | Single LLM + embedding wrapper, Gemini by default; timeout, backoff on 429/5xx, structured output, response cache | `get_model_for_role()`, `call_structured()`, `call_text()`, `embed_texts()` | done |
| `app/agents/guard.py` | Input injection classifier + rules | `guard_agent` | done |
| `app/agents/planner.py` | Intent extraction, routing, retry decisions | `planner_agent` | done |
| `app/agents/schema_agent.py` | Schema RAG + glossary retrieval | `schema_agent` | done |
| `app/agents/sql_agent.py` | SQL generation | `sql_agent` | done |
| `app/agents/mongo_agent.py` | Mongo JSON query generation | `mongo_agent` | done |
| `app/agents/validator.py` | Validator LangGraph node | `validator_node` | done |
| `app/agents/executor.py` | Run validated query (plain code) | `executor` | done |
| `app/agents/verifier.py` | Score intent vs query vs result sample | `verifier_agent` | done |
| `app/agents/composer.py` | Quarantined answer writer, no tools | `composer_agent` | done |
| `app/agents/output_guard.py` | PII masking, leak check | `output_guard` | done |
| `app/adapters/base.py` | `DBAdapter` protocol | `DBAdapter` | done |
| `app/adapters/sql_adapter.py` | SQLAlchemy connect, reflect, execute, explain | `SQLAdapter` | done |
| `app/adapters/mongo_adapter.py` | PyMongo connect, sample-infer schema, execute | `MongoAdapter` | done |
| `app/adapters/join.py` | Deterministic cross-DB join | `join_results()` | done |
| `app/validators/sql_validator.py` | sqlglot AST checks | `validate_sql()` | done |
| `app/validators/mongo_validator.py` | Operator walk, limits | `validate_mongo()` | done |
| `app/connections/network.py` | SSRF checks, IP pinning | `check_host()` | done |
| `app/connections/privileges.py` | Verify credential is read-only | `assert_read_only_sql()`, `assert_read_only_mongo()` | done |
| `app/connections/vault.py` | Encrypt and decrypt credentials | `Vault` | done |
| `app/connections/service.py` | Connect flow, allowlist selection | `ConnectionService` | done |
| `app/memory/stores.py` | Tenant-scoped glossary, examples, failures, audit log | `MemoryStore` | done |
| `app/memory/policies.py` | Promotion, expiry, never-store rules | `can_promote_example()`, `redact_question()` | done |
| `app/security/injection.py` | Classifier wrapper + pattern rules | `scan_input()` | done |
| `app/security/sanitize.py` | Sanitize untrusted schema text | `sanitize_schema_text()` | done |
| `app/security/pii.py` | PII masking & leak check | `mask_pii()`, `check_prompt_leak()` | done |
| `frontend/` | Obsidian Data Engine UI generated via Stitch | `index.html`, `app.js` | done |
| `tests/` | `unit/`, `security/`, `integration/` | | done |

## Contracts (source of truth is `app/schemas.py`)

```python
Intent(metric, entity, filters, group_by, time_range, needs_clarification)
SQLQuery(connection_id, dialect, sql, params)
MongoQuery(connection_id, collection, operation, filter, pipeline, limit)
Verdict(ok, score, reasons, suggested_fix)
```

```python
class DBAdapter(Protocol):
    connection_id: str
    def get_schema(self) -> SchemaDoc: ...
    def dialect_hints(self) -> str: ...
    def validate(self, query) -> ValidationResult: ...
    def execute(self, query) -> Result: ...      # read-only, limited, timed out
    def explain(self, query) -> PlanInfo: ...
    def schema_hash(self) -> str: ...
```

`State` fields: `tenant_id, connection_ids, question, safe, intent, plan, queries, valid, results, verdict, retries, answer`.
Only `executor`, `verifier` (sample only) and `composer` may read `results`.

## Change map (task -> files to open)

| If you are asked to... | Open these | Also check |
|---|---|---|
| Add or change an allowed SQL construct or function rule | `validators/sql_validator.py`, `tests/security/test_sql_validator.py` | I5, I6, `docs/prompt-injection-defense.md` |
| Add or change an allowed Mongo operator | `validators/mongo_validator.py`, `tests/security/test_mongo_validator.py` | I7 |
| Support a new database engine | new `adapters/<engine>_adapter.py`, `adapters/base.py`, new validator, `connections/service.py`, `schemas.py` (dialect Literal) | I5 to I8, `docs/adapters.md` |
| Change how queries are generated (prompts, few-shot) | `agents/sql_agent.py` or `agents/mongo_agent.py` | I2, I11; run accuracy evals |
| Change intent fields | `schemas.py` (`Intent`), `agents/planner.py`, `agents/verifier.py` | Verifier intent-vs-query checks use these fields |
| Tune verification scoring or thresholds | `agents/verifier.py`, `config.py`, `evals/verifier/` | `docs/retrieval-verification.md` |
| Add a graph node or change routing or retry caps | `graph.py`, the new agent file, `schemas.py` | I2 (state projections), `tests/integration/test_graph.py` |
| Change injection detection | `security/injection.py`, `agents/guard.py`, `evals/injection/` | Hard controls must hold with Guard disabled |
| Change PII handling | `security/pii.py`, `agents/output_guard.py` | I12 |
| Change connection flow or credential handling | `connections/*` | I1, I10, I13, I14; `docs/byo-database.md` |
| Add an API endpoint | `main.py` | Tenant comes from auth (I10) |
| Change runtime memory (examples, glossary, expiry) | `memory/stores.py`, `memory/policies.py` | I10, I12; `docs/runtime-memory.md` |
| Change models per agent | `config.py` | Cost and latency evals |
| Add a dependency | `pyproject.toml` or `requirements.txt`, `docs/tech-stack.md` | Keep the list minimal; I16 (must be free) |
| Switch or add an LLM provider or model | `config.py`, `llm.py` | I16, I17; rerun evals and record in `evals/results/` |
| Reduce LLM calls or handle rate limits | `llm.py`, `graph.py`, `config.py` | Never skip validator or verifier (I5, I17) |

## Conventions

- Python 3.11+, type hints everywhere, Pydantic v2 models for all cross-module data.
- Agents are pure functions `State -> partial State update`. No hidden globals, no direct DB access outside adapters.
- Anything that executes a query goes through `adapters/` and `validators/`. Never call SQLAlchemy or PyMongo from an agent.
- Prompts live next to their agent as module-level constants, with untrusted text inside clearly labeled delimiters.
- Errors shown to users are generic. Details go to the audit log with secrets scrubbed.
- Tests: `tests/unit` for logic, `tests/security` for every invariant and every attack that ever got through, `tests/integration` for the graph on Chinook (SQL) and its Mongo copy.
- Naming: `snake_case` modules, `PascalCase` classes, one agent per file.

## Commands (fill in as the repo is created)

```bash
# setup
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# services (Postgres, Mongo, Chroma, Redis)
docker compose up -d

# run API
uvicorn app.main:app --reload

# tests
pytest tests/unit
pytest tests/security          # must always pass
pytest tests/integration

# evals
python -m evals.run --suite sql_accuracy
python -m evals.run --suite injection
```

## Status

| Area | State | Notes |
|---|---|---|
| Docs (README, architecture, agents, adapters, verification, injection, byo-db, tech-stack, roadmap, runtime-memory) | done | In `docs/` |
| Repo scaffold | todo | |
| Baseline single-agent + adapters | todo | Roadmap step 1 |
| Validators + read-only Executor | todo | Roadmap step 2 |
| Multi-agent split | todo | |
| Verifier + retry loop | todo | |
| Security layer | todo | |
| Bring-your-own-database | todo | |
| Runtime memory | todo | |
| API + UI | todo | |
| Evals + attack suites | todo | |

Next up: scaffold the repo, then build the validators and the read-only Executor before any LLM features.

## Decision log

Newest first. One line each: date, decision, reason.

- 2026-11-26: All models via hosted free-tier APIs (Gemini default, key in env), nothing runs locally. Reason: user's choice. Consequence: rate limits, so budget LLM calls, cache, and keep deterministic checks first. Use test data only on free tiers (provider may train on free-tier content). See `docs/tech-stack.md`.
- 2026-11-25: Split `runtime-memory.md` (product's agent memory) from `memory.md` (coding agent memory). Reason: they serve different audiences.
- 2026-11-24: Multi-agent design with quarantined Composer and plain-code Executor. Reason: keeps poisoned rows and hijacked LLMs away from tools and credentials.
- 2026-11-24: Users bring their own databases (tenant-isolated, read-only credentials). Reason: product requirement.
- 2026-11-24: Stack: LangGraph, FastAPI, Pydantic v2, SQLAlchemy + sqlglot, PyMongo, Chroma or pgvector, Presidio.

## Open questions

- Postgres only for SQL at first, or also MySQL?
- Chroma or pgvector for the vector store?
- Which Gemini models fit each role within free-tier limits (check AI Studio)? When to move to a paid or no-training tier before real user data?
- Auth provider: self-built JWT or hosted (for example Supabase Auth)?

## Update protocol (for the coding agent)

Update this file **in the same change** when you:

- add, rename, move or delete a module -> update **Module index** (path, responsibility, key symbols, status)
- change a Pydantic model, `State`, or `DBAdapter` -> update **Contracts**
- add a new kind of task that needs specific files -> add a row to **Change map**
- add a rule that must never be broken -> add it to **Invariants** with where it is enforced and a test
- make a non-obvious choice -> add a line to **Decision log**
- finish or start a feature -> update **Status**

Keep it compact. Prefer one line per fact. Do not paste code bodies, only signatures. If a section grows past about a screen, move the detail to `docs/` and link it.

## Where the deep docs are

| Topic | File |
|---|---|
| Overview and goals | `docs/README.md` |
| Pipeline, state, trust zones | `docs/architecture.md` |
| Agent roster, contracts, graph code | `docs/agents.md` |
| Adapters, validators, Mongo schema inference | `docs/adapters.md` |
| Verification checks and scoring | `docs/retrieval-verification.md` |
| Threat model and controls | `docs/prompt-injection-defense.md` |
| Connecting user databases | `docs/byo-database.md` |
| Libraries and deployment | `docs/tech-stack.md` |
| Build order and improvements | `docs/roadmap.md` |
| Product runtime memory design | `docs/runtime-memory.md` |

Open a deep doc only when the Change map says so or the task is new territory.
