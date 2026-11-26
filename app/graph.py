"""LangGraph pipeline definition with strict trust-zone state projections (Invariant I2)."""

from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app.agents.composer import composer_agent
from app.agents.executor import executor
from app.agents.guard import guard_agent
from app.agents.mongo_agent import mongo_agent
from app.agents.output_guard import output_guard
from app.agents.planner import planner_agent
from app.agents.schema_agent import schema_agent
from app.agents.sql_agent import sql_agent
from app.agents.validator import validator_node
from app.agents.verifier import verifier_agent
from app.config import get_settings


class State(TypedDict, total=False):
    tenant_id: str
    connection_ids: list[str]
    question: str
    show_pii: bool
    safe: bool
    intent: dict[str, Any] | None
    plan: list[dict[str, Any]]
    schema_contexts: dict[str, str]
    glossary_contexts: dict[str, str]
    few_shot_contexts: dict[str, list[dict[str, Any]]]
    queries: list[dict[str, Any]]
    valid: bool
    validation_errors: list[str]
    results: list[dict[str, Any]]  # Only executor, verifier (sample), composer, output_guard touch this
    verdict: dict[str, Any] | None
    retries: int
    answer: str
    pii_masked: bool
    trace: list[dict[str, Any]]


def _project_without_results(state: State) -> dict[str, Any]:
    """Invariant I2: strip `results` before passing state to Planning/Query-Gen agents."""
    return {k: v for k, v in state.items() if k != "results"}


def _planner_node(state: State) -> dict[str, Any]:
    return planner_agent(_project_without_results(state))


def _schema_node(state: State) -> dict[str, Any]:
    return schema_agent(_project_without_results(state))


def _sql_node(state: State) -> dict[str, Any]:
    return sql_agent(_project_without_results(state))


def _mongo_node(state: State) -> dict[str, Any]:
    return mongo_agent(_project_without_results(state))


def _route_after_guard(state: State) -> str:
    return "planner" if state.get("safe") else END


def _route_after_planner(state: State) -> str:
    intent = state.get("intent") or {}
    if intent.get("needs_clarification") or not state.get("plan"):
        return END
    return "schema"


def _route_after_schema(state: State) -> str:
    plan = state.get("plan", [])
    has_sql = any(t.get("engine") in ("postgres", "mysql", "sqlite") for t in plan)
    has_mongo = any(t.get("engine") == "mongo" for t in plan)
    if has_sql:
        return "sql_agent"
    if has_mongo:
        return "mongo_agent"
    return "validator"


def _route_after_sql(state: State) -> str:
    plan = state.get("plan", [])
    if any(t.get("engine") == "mongo" for t in plan):
        return "mongo_agent"
    return "validator"


def _route_after_validator(state: State) -> str:
    if state.get("valid"):
        return "executor"
    if state.get("retries", 0) < get_settings().max_graph_retries:
        return "planner"
    return END


def _route_after_verifier(state: State) -> str:
    verdict = state.get("verdict") or {}
    if verdict.get("ok"):
        return "composer"
    if state.get("retries", 0) < get_settings().max_graph_retries:
        return "planner"
    return END


def build_graph():
    """Compile and return the LangGraph pipeline."""
    g = StateGraph(State)
    g.add_node("guard", guard_agent)
    g.add_node("planner", _planner_node)
    g.add_node("schema", _schema_node)
    g.add_node("sql_agent", _sql_node)
    g.add_node("mongo_agent", _mongo_node)
    g.add_node("validator", validator_node)
    g.add_node("executor", executor)
    g.add_node("verifier", verifier_agent)
    g.add_node("composer", composer_agent)
    g.add_node("output_guard", output_guard)

    g.set_entry_point("guard")
    g.add_conditional_edges("guard", _route_after_guard, {"planner": "planner", END: END})
    g.add_conditional_edges("planner", _route_after_planner, {"schema": "schema", END: END})
    g.add_conditional_edges(
        "schema",
        _route_after_schema,
        {"sql_agent": "sql_agent", "mongo_agent": "mongo_agent", "validator": "validator"},
    )
    g.add_conditional_edges(
        "sql_agent",
        _route_after_sql,
        {"mongo_agent": "mongo_agent", "validator": "validator"},
    )
    g.add_edge("mongo_agent", "validator")
    g.add_conditional_edges(
        "validator",
        _route_after_validator,
        {"executor": "executor", "planner": "planner", END: END},
    )
    g.add_edge("executor", "verifier")
    g.add_conditional_edges(
        "verifier",
        _route_after_verifier,
        {"composer": "composer", "planner": "planner", END: END},
    )
    g.add_edge("composer", "output_guard")
    g.add_edge("output_guard", END)

    return g.compile()
