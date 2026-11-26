# Bring-Your-Own-Database

Users connect databases they own. That means the system is making outbound connections to arbitrary hosts with user-supplied credentials, which adds its own risks on top of prompt injection.

## Connection flow

1. User submits connection details (type, host, port, database, username, password or URI).
2. **Network checks** (see below) run before any connection attempt.
3. Connect over **TLS** (reject plaintext where the engine supports TLS).
4. **Verify the credential is read-only** (see below). Warn or refuse if it is not.
5. Introspect the schema (SQL reflection, or Mongo sampling).
6. Show the user the discovered tables and collections and let them **choose what the agent may access** (the allowlist).
7. Store the connection record, encrypted.

## Credential storage

- Encrypt at rest with a key held outside the app database (KMS, or Fernet with a key from a secret manager).
- Credentials are decrypted **only inside the Executor**, per query, and never enter any prompt, log or trace.
- Scrub secrets from LangSmith or Langfuse traces and from error messages.
- Let users delete a connection, which must destroy the credential and all derived memory.

## Network safety (SSRF)

Because the host is user-supplied:

- Resolve the hostname and **block private, loopback and link-local ranges** (`10/8`, `172.16/12`, `192.168/16`, `127/8`, `169.254.0.0/16` including the cloud metadata address, and IPv6 equivalents), unless you intentionally run in a trusted network.
- Re-check after DNS resolution to defeat rebinding, and pin the resolved IP for the connection.
- Allow only expected ports and the supported protocols.
- Set connect and read timeouts, and a cap on concurrent connections per tenant.
- Prefer an egress proxy with an allowlist or denylist policy.

## Verify least privilege

On connect, inspect the role's privileges via the catalog:

- SQL: check grants for `INSERT`, `UPDATE`, `DELETE`, `DDL`, superuser flags.
- Mongo: check `connectionStatus` and role list for write roles.

If the credential has write access, **refuse by default** (or require the user to acknowledge and still run the Executor in a read-only transaction). Recommend a read-only role and show a ready-made snippet:

```sql
CREATE ROLE ai_reader LOGIN PASSWORD '...';
GRANT CONNECT ON DATABASE mydb TO ai_reader;
GRANT USAGE ON SCHEMA public TO ai_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ai_reader;
ALTER ROLE ai_reader SET statement_timeout = '15s';
```

## Tenant isolation

- Every request carries `tenant_id` from the authenticated session, never from the question text.
- A connection can be used only by its owner (or explicitly shared users).
- Agent memory, schema cache, embeddings and example stores are **namespaced per `connection_id`**. Nothing crosses tenants.
- Vector store queries always filter on `tenant_id` and `connection_id`.

## Per-connection allowlist

The user decides which tables, collections and columns the agent can see. Enforce it in three places: schema retrieval (the agent only sees allowed objects), the Validator (rejects anything else), and the DB role itself where possible.

## Data handling

- Row data is processed transiently. Do not persist results beyond the request unless the user asks (for example a saved report).
- Do not use customer data to train or fine-tune anything.
- Mask PII by default in answers, with an explicit user setting to show it.
- State clearly to users what is sent to the LLM provider (schema, question, result samples) so they can decide whether that is acceptable. Free API tiers may allow the provider to use submitted content to improve its products, so use a tier or provider with no-training terms before real users connect real databases.

## Operational limits

- Per-tenant query rate limits and concurrency caps.
- Per-connection timeouts and row and byte caps.
- Connection pooling with small pools, closed after idle time.
- Health check and a clear error when a user's database is unreachable or credentials expire.

## Schema drift

Store `schema_hash` per connection. When it changes, invalidate the cached schema, the embeddings, and any stored example queries that reference removed objects.
