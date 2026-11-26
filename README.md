# database-agent

Multi-agent Database AI Agent (SQL + NoSQL) built with **LangGraph**, **FastAPI**, **SQLGlot**, **Gemini**, and an **Obsidian Data Engine** web UI.

## Features
- **9-Node LangGraph Pipeline**: Input Guard → Planner → Schema RAG → SQL/Mongo Gen → Validator → Executor → Verifier → Composer → Output Guard.
- **Trust-Zone Isolation**: Planning and query-generation agents never see raw result rows; only the tool-less Composer reads sanitized rows.
- **SQL + NoSQL + Cross-DB Joins**: Supports PostgreSQL, MySQL, SQLite, and MongoDB with deterministic cross-database joins.
- **Security Controls**: AST-level SQL/Mongo validation (read-only enforced), SSRF host/IP pinning, Fernet-encrypted credentials, prompt-injection defense, and PII masking.
- **Demo Workspace**: Auto-seeds a Chinook SQLite database and an in-memory `customer_reviews` MongoDB collection on startup.

## Quickstart
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

copy .env.example .env
# Add your GEMINI_API_KEY in .env

uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000`.

## Tests
```powershell
pytest tests/unit tests/security tests/integration -v
```
