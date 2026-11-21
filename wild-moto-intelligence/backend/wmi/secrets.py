"""Secure local credential storage.

Uses the operating system's credential store through :mod:`keyring`
(Windows Credential Manager on Windows, Keychain on macOS, Secret Service on
Linux). Secrets are never written to the database, config files or logs.

If no secure backend is available (e.g. a headless Linux container), storing a
secret raises :class:`SecretStoreUnavailable` rather than silently falling back
to plain text. Environment variables (``WMI_SECRET_<NAME>``) are honoured as a
read-only override for automated environments.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

SERVICE_NAME = "WildMotoIntelligence"


class SecretStoreUnavailable(RuntimeError):
    pass


def _keyring():
    try:
        import keyring
        from keyring.backends import fail

        backend = keyring.get_keyring()
        if isinstance(backend, fail.Keyring):
            return None
        # The "null"/chainer backends with no viable children behave like fail.
        if backend.priority <= 0:  # type: ignore[attr-defined]
            return None
        return keyring
    except Exception:  # pragma: no cover - environment specific
        return None


def backend_name() -> str:
    kr = _keyring()
    if kr is None:
        return "unavailable"
    return type(kr.get_keyring()).__name__


def _env_name(name: str) -> str:
    return "WMI_SECRET_" + "".join(c if c.isalnum() else "_" for c in name).upper()


def get_secret(name: str) -> str | None:
    env = os.environ.get(_env_name(name))
    if env:
        return env
    kr = _keyring()
    if kr is None:
        return None
    try:
        return kr.get_password(SERVICE_NAME, name)
    except Exception as exc:  # pragma: no cover
        log.warning("Could not read secret %s from keyring: %s", name, type(exc).__name__)
        return None


def set_secret(name: str, value: str) -> None:
    kr = _keyring()
    if kr is None:
        raise SecretStoreUnavailable(
            "No secure credential store is available on this system. "
            f"Set the environment variable {_env_name(name)} instead."
        )
    kr.set_password(SERVICE_NAME, name, value)


def delete_secret(name: str) -> None:
    kr = _keyring()
    if kr is None:
        return
    try:
        kr.delete_password(SERVICE_NAME, name)
    except Exception:
        pass


def has_secret(name: str) -> bool:
    return bool(get_secret(name))
