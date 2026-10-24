"""Effective device settings: driver defaults ← profile (global) ← device overrides."""
from __future__ import annotations

import copy

from apps.biometric.drivers import get_driver
from apps.biometric.models import AttendanceDevice, DeviceProfile

DEFAULT_PROFILE_CODES = {"zk_adms": "essl-zk-push"}


def merge_settings(base: dict, override: dict | None) -> dict:
    """Nested dicts merge by key; a ``None`` value removes the key. Base key order is kept."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if value is None:
            out.pop(key, None)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge_settings(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def effective_settings(device: AttendanceDevice) -> dict:
    driver = get_driver(device.profile.driver)
    return merge_settings(merge_settings(driver.DEFAULTS, device.profile.settings), device.overrides)


def default_profile(driver: str = "zk_adms") -> DeviceProfile:
    profile = DeviceProfile.objects.filter(driver=driver, is_default=True).first()
    if profile is None:
        profile, _ = DeviceProfile.objects.get_or_create(
            code=DEFAULT_PROFILE_CODES.get(driver, driver),
            defaults={"name": DeviceProfile.Driver(driver).label, "driver": driver},
        )
    return profile
