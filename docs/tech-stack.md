# Tech Stack

Free tiers and open-source tools wherever possible. **All AI models are called through hosted APIs with a free tier (Gemini by default). Nothing model-related runs locally.** See **Free-tier API setup** below.

## Free-tier API setup (default)

| Need | Choice | Notes |
|---|---|---|
| LLM (all agents) | **Gemini API** via a free Google AI Studio key | Use a small, fast model for Guard, Router, Schema and Composer, and the strongest model your free tier allows for Planner, SQL/Mongo generation and Verifier. Check AI Studio for which models and limits your key gets, because they change. |
| Embeddings | **Gemini embedding model** via the same key | Free tier is rate-limited. Cache embeddings and only embed schema and examples once. |
| Injection classifier | A cheap Gemini call with structured (JSON) output, plus pattern rules | Replaces the local Hugging Face classifier. It is a soft control only (see `prompt-injection-defense.md`). |
| SQL / NoSQL | PostgreSQL and MongoDB in Docker for development | These are databases, not models. Hosted free tiers (Neon, Supabase, Atlas) also work. |
| Vector store | ChromaDB or pgvector | Stores vectors only. Embeddings come from the API. |
| Cache | Redis in Docker (or Valkey), or in-memory at first | Also caches LLM responses to save quota. |
| Credential encryption | **Fernet** (`cryptography`) with a key from `.env` | Cloud KMS is paid. |
| Tracing | **LangSmith** free plan or **Langfuse Cloud** free tier | Both have usage caps. Scrub secrets and row data before sending traces. |
| PII detection | Microsoft Presidio (a library, not a model service) | |
| Attack testing | garak, promptfoo (point them at the Gemini-backed app) | Mind the rate limits. |
| Evals | pytest + own labeled sets, Spider, BIRD | Run small samples on the free tier. |
| UI | Streamlit (or React + Vite) | |
| Hosting | Hugging Face Spaces free tier, Render or Railway free tiers | Limited and may sleep. |
| CI | GitHub Actions | Free for public repos, minutes cap on private. |

**Rules for the coding agent**

1. Keep every model name in `app/config.py` (one setting per agent role). Never hardcode a model name elsewhere.
2. Access the LLM and embeddings only through `app/llm.py`, so the provider can be swapped (Gemini, Claude, OpenAI, or another free-tier provider) by config.
3. The API key comes from the environment (`GEMINI_API_KEY`). Never commit it, log it, or put it in prompts or traces. Ship `.env.example` with a blank value.
4. **Free tiers have rate limits per project, so budget calls.** The pipeline can use many LLM calls per question. Reduce them:
   - run deterministic checks first (pattern rules, validators, result sanity) and call the LLM only when needed
   - merge small roles into one call where it does not weaken isolation (never merge the Composer with anything that plans queries)
   - cap retries at 2
   - cache identical questions and embeddings
   - use the small model for cheap roles
5. Wrap every LLM call with timeout, retry with exponential backoff on 429 and 5xx, and a clear user-facing "busy, try again" error. Never fall back to skipping validation or verification when the API is unavailable.
6. Request **structured output** (JSON schema) for every agent, and validate it with Pydantic. Reject anything that does not parse.
7. **Privacy on free tiers:** free API tiers may allow the provider to use submitted content to improve its products, so check the current terms. Use only test data (for example Chinook) during development. Before real users connect real databases, move to a tier or provider whose terms prevent training on your data, and tell users what is sent to the provider (see `byo-database.md`).
8. Do not add a dependency that needs a paid account or key, unless it is behind an optional config flag that is off by default.
9. Optional: configure a second free-tier provider as a fallback in `config.py`, used only for availability, never to bypass safety checks.

## Core

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.11+ | Best ecosystem for LLM, DB and security tooling |
| Agent orchestration | **LangGraph** | Conditional edges, retries, parallel branches, typed shared state |
| LLM access | LangChain wrappers or the Anthropic/OpenAI SDKs | Swap models per agent without rewriting nodes |
| API backend | **FastAPI** + Uvicorn | Async, streaming (SSE/WebSocket), Pydantic validation |
| Message schemas | **Pydantic v2** | Typed JSON between agents |
| Frontend | React + Vite, or **Streamlit** for the first demo | Streamlit is fastest to start |
| Auth | FastAPI + JWT (or a hosted provider such as Supabase Auth) | Needed for tenant isolation |

## Databases

| Need | Choice |
|---|---|
| SQL | **PostgreSQL** (SQLite for the first prototype) |
| SQL access | **SQLAlchemy** |
| SQL validation | **sqlglot** |
| NoSQL | **MongoDB** |
| Mongo access | **PyMongo** (Motor if async) |
| Mongo validation | Pydantic query models + operator allowlist |
| Test data | **Chinook** (SQL) and a Mongo copy of it |
| App database (users, connections, audit log) | Postgres, separate from user-connected databases |

## Retrieval and memory

| Need | Choice |
|---|---|
| Vector store | **ChromaDB** (simple) or **pgvector** (one fewer service) |
| Embeddings | Gemini embedding model via API (see Free-tier API setup) |
| Cache | Redis (in-memory dict at first) |

All stores are namespaced by `tenant_id` and `connection_id`. See `runtime-memory.md`.

## Security

| Need | Choice |
|---|---|
| Injection classifier | Cheap Gemini call with JSON output + pattern rules |
| Guardrails framework (optional) | NeMo Guardrails or Guardrails AI |
| PII detection | **Microsoft Presidio** |
| Attack testing | **garak**, **promptfoo** |
| Secrets and credential encryption | Cloud KMS or Fernet with a key from a secret manager; `.env` locally |
| SSRF protection | IP range checks, pinned resolution, egress proxy |

## Observability and evaluation

| Need | Choice |
|---|---|
| Tracing | **LangSmith** or **Langfuse** (self-hostable), with secrets scrubbed |
| Text-to-SQL benchmark | **Spider**, **BIRD** |
| Tests | **pytest** with fixed question and expected-result pairs |
| LLM-judge evals | LangSmith evals or DeepEval |

## Models per role

- Guard, Router, Schema: small, fast Gemini model.
- SQL/Mongo generation, Planner, Verifier: stronger model.
- Composer: mid-tier model.
- Fallback: another free-tier or paid provider, switched by config in `app/llm.py` (no local models).

## Deployment

- Dev: Docker Compose (`api`, `postgres`, `mongo`, `chroma`, `redis`).
- Demo: Render, Railway or a Hugging Face Space.
- CI: GitHub Actions running pytest plus an injection regression suite.

## Project layout

```
db-agent/
├── app/
│   ├── main.py                # FastAPI
│   ├── graph.py               # LangGraph definition
│   ├── agents/                # guard, planner, schema, sql, mongo, verifier, composer
│   ├── adapters/              # base.py, sql_adapter.py, mongo_adapter.py
│   ├── validators/            # sql_validator.py, mongo_validator.py
│   ├── connections/           # connect flow, SSRF checks, credential vault
│   ├── memory/                # stores and policies (see runtime-memory.md)
│   ├── security/              # injection.py, pii.py
│   ├── schemas.py             # Pydantic message types
│   ├── llm.py                 # single LLM + embedding wrapper (Gemini by default, swappable)
│   └── config.py              # model name per agent role
├── evals/                     # accuracy + injection test sets
├── docs/                      # these markdown files
├── docker-compose.yml
└── tests/
```

## Minimal starter dependencies

```
langgraph langchain fastapi uvicorn pydantic
sqlalchemy sqlglot pymongo chromadb google-genai
presidio-analyzer langsmith pytest cryptography
```
