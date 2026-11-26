"""FastAPI application entrypoint (Invariant I10: tenant_id from auth/header, never from question)."""

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.connections.network import SSRFError
from app.connections.privileges import OverPrivilegedCredentialError
from app.connections.service import get_connection_service
from app.demo_seed import seed_demo_workspace
from app.graph import build_graph
from app.memory.stores import get_memory_store
from app.schemas import (
    AllowlistUpdate,
    ConnectionCreate,
    GlossaryCreate,
    QueryRequest,
    QueryResponse,
)

app = FastAPI(title="Database AI Agent (SQL + NoSQL)", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_GRAPH = build_graph()
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def _resolve_tenant(x_tenant_id: str | None) -> str:
    """Resolve tenant_id from request header (never from question text)."""
    return (x_tenant_id or get_settings().default_tenant_id).strip()


@app.on_event("startup")
def _startup() -> None:
    seed_demo_workspace(get_settings().default_tenant_id)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "database-ai-agent"}


# ---------------------------------------------------------------------------
# Query endpoint
# ---------------------------------------------------------------------------

@app.post("/api/query", response_model=QueryResponse)
def run_query(req: QueryRequest, x_tenant_id: str | None = Header(default=None)) -> QueryResponse:
    tenant_id = _resolve_tenant(x_tenant_id)
    conn_svc = get_connection_service()
    mem = get_memory_store()

    # Verify all requested connection_ids belong to this tenant (Invariant I10)
    for cid in req.connection_ids:
        try:
            conn_svc.get_record(tenant_id, cid)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"Connection '{cid}' not found.")

    initial_state = {
        "tenant_id": tenant_id,
        "connection_ids": req.connection_ids,
        "question": req.question,
        "show_pii": req.show_pii,
        "retries": 0,
        "trace": [],
        "queries": [],
        "validation_errors": [],
    }

    final_state = _GRAPH.invoke(initial_state)

    results = final_state.get("results", [])
    columns = results[0].get("columns", []) if results else []
    rows = results[0].get("rows", []) if results else []
    row_count = sum(r.get("row_count", 0) for r in results)

    verdict = final_state.get("verdict")
    queries = final_state.get("queries", [])

    # Record candidate verified example if verified with high score
    if final_state.get("safe") and verdict and verdict.get("ok") and verdict.get("score", 0) >= 0.8 and queries:
        try:
            cid = req.connection_ids[0]
            rec = conn_svc.get_record(tenant_id, cid)
            mem.add_candidate_example(
                tenant_id=tenant_id,
                connection_id=cid,
                schema_hash=rec.schema_doc.schema_hash,
                verifier_score=verdict["score"],
                question=req.question,
                query=queries[0],
            )
        except Exception:
            pass

    intent_data = final_state.get("intent")
    return QueryResponse(
        answer=final_state.get("answer", ""),
        safe=bool(final_state.get("safe", False)),
        needs_clarification=intent_data.get("needs_clarification") if intent_data else None,
        intent=intent_data,
        queries=queries,
        verdict=verdict,
        columns=columns,
        rows=rows,
        row_count=row_count,
        retries=int(final_state.get("retries", 0)),
        pii_masked=bool(final_state.get("pii_masked", False)),
        trace=final_state.get("trace", []),
    )


# ---------------------------------------------------------------------------
# Connections / BYO-DB endpoints
# ---------------------------------------------------------------------------

@app.get("/api/connections")
def list_connections(x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    seed_demo_workspace(tenant_id)
    return get_connection_service().list_connections(tenant_id)


@app.post("/api/connections")
def create_connection(payload: ConnectionCreate, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    try:
        conn = get_connection_service().connect(tenant_id, payload)
        get_memory_store().log_audit(
            tenant_id=tenant_id,
            connection_id=conn.connection_id,
            event_type="connection_created",
            agent="connections",
            summary=f"Connected {conn.engine} database '{conn.name}' (read_only={conn.is_read_only})",
        )
        return conn
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=f"SSRF Policy Blocked: {exc}")
    except OverPrivilegedCredentialError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Connection failed: {exc}")


@app.put("/api/connections/{connection_id}/allowlist")
def update_allowlist(
    connection_id: str,
    payload: AllowlistUpdate,
    x_tenant_id: str | None = Header(default=None),
):
    tenant_id = _resolve_tenant(x_tenant_id)
    try:
        return get_connection_service().update_allowlist(tenant_id, connection_id, payload.allowlist)
    except KeyError:
        raise HTTPException(status_code=404, detail="Connection not found.")


@app.post("/api/connections/{connection_id}/test")
def test_connection(connection_id: str, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    try:
        adapter = get_connection_service().build_adapter_for_executor(tenant_id, connection_id)
        new_hash = adapter.schema_hash()
        get_memory_store().invalidate_on_schema_drift(tenant_id, connection_id, new_hash)
        return {"ok": True, "schema_hash": new_hash}
    except KeyError:
        raise HTTPException(status_code=404, detail="Connection not found.")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Health check failed: {exc}")


@app.delete("/api/connections/{connection_id}")
def delete_connection(connection_id: str, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    try:
        get_connection_service().delete_connection(tenant_id, connection_id)
        get_memory_store().purge_connection(tenant_id, connection_id)
        return {"deleted": True, "connection_id": connection_id}
    except KeyError:
        raise HTTPException(status_code=404, detail="Connection not found.")


# ---------------------------------------------------------------------------
# Runtime Memory & Audit Log endpoints
# ---------------------------------------------------------------------------

@app.get("/api/memory/glossary")
def list_glossary(connection_id: str | None = None, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    return get_memory_store().list_glossary(tenant_id, connection_id)


@app.post("/api/memory/glossary")
def add_glossary(payload: GlossaryCreate, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    return get_memory_store().add_glossary(
        tenant_id=tenant_id,
        connection_id=payload.connection_id,
        term=payload.term,
        definition=payload.definition,
        synonyms=payload.synonyms,
    )


@app.delete("/api/memory/glossary/{entry_id}")
def delete_glossary(entry_id: str, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    try:
        get_memory_store().delete_glossary(tenant_id, entry_id)
        return {"deleted": True}
    except KeyError:
        raise HTTPException(status_code=404, detail="Glossary entry not found.")


@app.get("/api/memory/examples")
def list_examples(connection_id: str | None = None, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    return get_memory_store().list_examples(tenant_id, connection_id)


@app.post("/api/memory/examples/{example_id}/promote")
def promote_example(example_id: str, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    try:
        return get_memory_store().promote_example(tenant_id, example_id, user_or_admin_approved=True)
    except KeyError:
        raise HTTPException(status_code=404, detail="Example not found.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/memory/examples/{example_id}/reject")
def reject_example(example_id: str, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    try:
        return get_memory_store().reject_example(tenant_id, example_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Example not found.")


@app.get("/api/memory/audit")
def list_audit(limit: int = 100, x_tenant_id: str | None = Header(default=None)):
    tenant_id = _resolve_tenant(x_tenant_id)
    return get_memory_store().list_audit(tenant_id, limit=limit)


# ---------------------------------------------------------------------------
# Serve Stitch Frontend
# ---------------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "Frontend not found. API is running at /api/health."}
