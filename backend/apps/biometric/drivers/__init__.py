"""Device drivers by code — docs/v2/types/biometric.md § Design."""
from __future__ import annotations

from types import ModuleType

from . import zk_adms

DRIVERS: dict[str, ModuleType] = {zk_adms.CODE: zk_adms}


def get_driver(code: str) -> ModuleType:
    try:
        return DRIVERS[code]
    except KeyError:
        raise ValueError(f"Unknown device driver '{code}'") from None
