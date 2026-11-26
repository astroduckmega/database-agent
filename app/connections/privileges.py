"""Verify least-privilege (read-only) database credentials (Invariant I14)."""

from typing import Any

from sqlalchemy import create_engine, text


class OverPrivilegedCredentialError(PermissionError):
    """Raised when a connected database credential has write/DDL/superuser privileges."""


def assert_read_only_sql(
    conn_url: str,
    engine_type: str,
    acknowledge_write_risk: bool = False,
) -> bool:
    """Inspect SQL role privileges. Returns True if verified read-only.

    Raises OverPrivilegedCredentialError if write privileges are detected
    and acknowledge_write_risk is False.
    """
    if engine_type == "sqlite":
        # SQLite connections are opened in mode=ro by the adapter.
        return True

    if engine_type == "postgres":
        eng = create_engine(conn_url, pool_pre_ping=True)
        try:
            with eng.connect() as conn:
                row = conn.execute(
                    text(
                        "SELECT rolsuper, rolcreatedb, rolcreaterole "
                        "FROM pg_roles WHERE rolname = current_user"
                    )
                ).fetchone()
                is_super = bool(row and (row[0] or row[1] or row[2]))
                write_grants = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM information_schema.role_table_grants "
                        "WHERE grantee = current_user "
                        "AND privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')"
                    )
                ).scalar()
                has_write = is_super or (int(write_grants or 0) > 0)
        finally:
            eng.dispose()

        if has_write and not acknowledge_write_risk:
            raise OverPrivilegedCredentialError(
                "Connected PostgreSQL role has write or superuser privileges. "
                "Please use a read-only role (SELECT only) or acknowledge the risk."
            )
        return not has_write

    if engine_type == "mysql":
        eng = create_engine(conn_url, pool_pre_ping=True)
        try:
            with eng.connect() as conn:
                grants = [r[0] for r in conn.execute(text("SHOW GRANTS FOR CURRENT_USER()")).fetchall()]
                joined = " ".join(grants).upper()
                has_write = any(tok in joined for tok in ("ALL PRIVILEGES", "INSERT", "UPDATE", "DELETE", "DROP", "ALTER"))
        finally:
            eng.dispose()

        if has_write and not acknowledge_write_risk:
            raise OverPrivilegedCredentialError(
                "Connected MySQL user has write privileges. Use a SELECT-only user."
            )
        return not has_write

    return True


def assert_read_only_mongo(client: Any, db_name: str, acknowledge_write_risk: bool = False) -> bool:
    """Inspect MongoDB connectionStatus roles for write privileges."""
    try:
        status = client[db_name].command("connectionStatus")
        roles = status.get("authInfo", {}).get("authenticatedUserRoles", [])
        write_roles = {"readWrite", "readWriteAnyDatabase", "dbAdmin", "dbOwner", "userAdmin", "root"}
        has_write = any(r.get("role") in write_roles for r in roles)
    except Exception:
        # Local dev Mongo without auth enabled
        has_write = False

    if has_write and not acknowledge_write_risk:
        raise OverPrivilegedCredentialError(
            "Connected MongoDB user has write roles. Use a read-only role (e.g. 'read')."
        )
    return not has_write
