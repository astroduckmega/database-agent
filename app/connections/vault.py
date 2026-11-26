"""Credential encryption vault using Fernet (Invariant I1).

Credentials are encrypted at rest and decrypted ONLY inside the Executor.
"""

import json
import os
from typing import Any

from cryptography.fernet import Fernet

from app.config import get_settings


class Vault:
    """Encrypts and decrypts connection secrets."""

    def __init__(self, key: str | None = None) -> None:
        raw_key = (key or get_settings().fernet_key or os.environ.get("FERNET_KEY", "")).strip()
        if not raw_key:
            # Ephemeral key for local dev/testing if none configured
            raw_key = Fernet.generate_key().decode("utf-8")
        self._fernet = Fernet(raw_key.encode("utf-8"))

    def encrypt_secret(self, payload: dict[str, Any]) -> str:
        """Encrypt a JSON-serializable credential dict."""
        data = json.dumps(payload).encode("utf-8")
        return self._fernet.encrypt(data).decode("utf-8")

    def decrypt_secret(self, token: str) -> dict[str, Any]:
        """Decrypt a credential token back into a dict (Executor use only)."""
        raw = self._fernet.decrypt(token.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))


_DEFAULT_VAULT: Vault | None = None


def get_vault() -> Vault:
    """Return process-wide Vault instance."""
    global _DEFAULT_VAULT
    if _DEFAULT_VAULT is None:
        _DEFAULT_VAULT = Vault()
    return _DEFAULT_VAULT
