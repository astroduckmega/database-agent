# Database AI Agent (SQL + NoSQL)

A multi-agent system that answers natural-language questions over **both SQL and NoSQL databases**, checks that what it retrieved actually matches the question, and defends against prompt injection. Users **bring their own databases** and connect them to the system.

## Goals

1. One interface over SQL (PostgreSQL) and NoSQL (MongoDB) through a shared adapter layer.
2. **Retrieval verification:** every answer is checked against the user's intent before it is returned.
3. **Prompt-injection resistance:** the LLM proposes, deterministic code disposes. Security never depends on the model behaving.
4. **Multi-agent design:** separate roles, tools and trust levels.
5. **Bring-your-own-database:** safe, tenant-isolated connections to databases the user owns.

## Document index

| File | What it covers |
|---|---|
| [architecture.md](architecture.md) | End-to-end pipeline, shared state, data flow |
| [agents.md](agents.md) | Agent roster, contracts, permissions, LangGraph skeleton |
| [adapters.md](adapters.md) | SQL and Mongo adapters, schema inference, cross-database joins |
| [retrieval-verification.md](retrieval-verification.md) | How the system checks retrieval matches the prompt |
| [prompt-injection-defense.md](prompt-injection-defense.md) | Threat model, hard and soft controls, validators, attack tests |
| [byo-database.md](byo-database.md) | Connecting user-owned databases safely |
| [tech-stack.md](tech-stack.md) | Libraries, tools, deployment |
| [roadmap.md](roadmap.md) | Build order and planned improvements |
| [runtime-memory.md](runtime-memory.md) | Runtime memory design for the product's own agents (schema cache, glossary, verified examples) |
| [memory.md](memory.md) | Project map and context for the coding agent that builds this project |

## Core principle

> Agents that **plan and write queries never see row contents.** The only agent that reads data (the Composer) has **no tools.** The Executor is **plain code, not an LLM.**

## Suggested reading order

README → architecture → agents → prompt-injection-defense → byo-database → adapters → retrieval-verification → memory → tech-stack → roadmap
