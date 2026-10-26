"""Device drivers by code — docs/v2/types/biometric.md § Design.

A driver is a module exposing ``CODE``, ``DEFAULTS`` (base settings layer),
``validate_settings(obj) -> list[str]`` (profile settings / device overrides) and its protocol
functions (``handshake``, ``parse_attlog``, ``render_command`` … for ``zk_adms``).
"""
from __future__ import annotations

from types import ModuleType

from . import zk_adms

DRIVERS: dict[str, ModuleType] = {zk_adms.CODE: zk_adms}


def get_driver(code: str) -> ModuleType:
    try:
        return DRIVERS[code]
    except KeyError:
        raise ValueError(f"Unknown device driver '{code}'") from None


def validate_settings(code: str, obj) -> list[str]:
    """Errors for a settings / overrides object of driver ``code`` (empty list = valid)."""
    return get_driver(code).validate_settings(obj)
