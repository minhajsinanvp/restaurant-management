"""Plan module catalog, presets, and dependency cascade.

See docs/v2/types/plan-modules.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

DEFAULT_TRIAL_DAYS = 14
MIN_TRIAL_DAYS = 1
MAX_TRIAL_DAYS = 365

PRESET_SMALL = "small"
PRESET_COUNTER = "counter"
PRESET_BIG = "big"
PRESET_CUSTOM = "custom"
VALID_PRESETS = (PRESET_SMALL, PRESET_COUNTER, PRESET_BIG)


GROUP_APP = "app"  # surfaces, hardware and server behaviour
GROUP_PAGE = "page"  # one shop Admin page each (plan-modules.md § Admin page modules)


@dataclass(frozen=True)
class ModuleDef:
    key: str
    label: str
    depends_on: tuple[str, ...] = ()
    required_in_small: bool = False
    group: str = GROUP_APP


MODULES: tuple[ModuleDef, ...] = (
    ModuleDef(
        key="billing.pos",
        label="Billing / POS",
        required_in_small=True,
    ),
    # Kitchen screen only — KOT tickets and their print jobs are part of billing.pos.
    ModuleDef(
        key="orders.kds",
        label="Kitchen screen (KDS)",
        depends_on=("billing.pos",),
    ),
    ModuleDef(
        key="tables.floor",
        label="Tables / floor",
        depends_on=("billing.pos",),
    ),
    ModuleDef(
        key="inventory.stock",
        label="Stock / inventory",
    ),
    ModuleDef(
        key="hardware.print",
        label="Printers (KOT & bill)",
        depends_on=("billing.pos",),
    ),
    ModuleDef(
        key="tenant.branches",
        label="Multi-branch",
    ),
    ModuleDef(
        key="hr.biometric",
        label="Biometric HR",
    ),
    # Admin pages that were always on until 2026-10-19; superadmin switches them per shop.
    ModuleDef(
        key="tables.reservations",
        label="Reservations",
        depends_on=("tables.floor",),
        group=GROUP_PAGE,
    ),
    ModuleDef(
        key="staff.shifts",
        label="Staff shifts",
        group=GROUP_PAGE,
    ),
    ModuleDef(
        key="billing.bills",
        label="Bills & refunds",
        depends_on=("billing.pos",),
        group=GROUP_PAGE,
    ),
    ModuleDef(
        key="billing.day_close",
        label="Day close (X/Z, cash count)",
        depends_on=("billing.pos",),
        group=GROUP_PAGE,
    ),
    ModuleDef(
        key="reports.audit",
        label="Audit log",
        group=GROUP_PAGE,
    ),
    ModuleDef(
        key="settings.shop_profile",
        label="Shop profile (GSTIN, bill header, bill settings)",
        group=GROUP_PAGE,
    ),
    ModuleDef(
        key="settings.tax",
        label="Tax rates",
        group=GROUP_PAGE,
    ),
)

#: The page modules every shop had before they became switchable (migration core 0024).
PAGE_MODULE_KEYS: tuple[str, ...] = tuple(m.key for m in MODULES if m.group == GROUP_PAGE)

MODULE_BY_KEY: dict[str, ModuleDef] = {m.key: m for m in MODULES}
ALL_MODULE_KEYS: tuple[str, ...] = tuple(m.key for m in MODULES)

PRESETS: dict[str, frozenset[str]] = {
    # Dashboard, menu, staff and reports are always on (plan-modules.md § Presets).
    PRESET_SMALL: frozenset({"billing.pos", "orders.kds", "tables.floor", "hardware.print"}),
    # Takeaway counter: billing + printers, and the admin pages counter shops always had.
    PRESET_COUNTER: frozenset(
        {
            "billing.pos",
            "hardware.print",
            "staff.shifts",
            "billing.bills",
            "billing.day_close",
            "reports.audit",
            "settings.shop_profile",
            "settings.tax",
        }
    ),
    PRESET_BIG: frozenset(ALL_MODULE_KEYS),
}

SMALL_REQUIRED: frozenset[str] = frozenset(
    m.key for m in MODULES if m.required_in_small
)


def catalog_payload() -> list[dict]:
    return [
        {
            "key": m.key,
            "label": m.label,
            "depends_on": list(m.depends_on),
            "required_in_small": m.required_in_small,
            "group": m.group,
        }
        for m in MODULES
    ]


def presets_payload() -> dict[str, list[str]]:
    return {code: sorted(keys) for code, keys in PRESETS.items()}


def dependents_map() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {k: [] for k in ALL_MODULE_KEYS}
    for m in MODULES:
        for parent in m.depends_on:
            out.setdefault(parent, []).append(m.key)
    return out


def resolve_features(
    enabled: Iterable[str],
    *,
    ensure_parents: bool = True,
    drop_orphans: bool = True,
) -> set[str]:
    """Normalize a feature set with dependency cascade."""
    selected = {k for k in enabled if k in MODULE_BY_KEY}
    if ensure_parents:
        changed = True
        while changed:
            changed = False
            for key in list(selected):
                for parent in MODULE_BY_KEY[key].depends_on:
                    if parent not in selected:
                        selected.add(parent)
                        changed = True
    if drop_orphans:
        deps = dependents_map()
        changed = True
        while changed:
            changed = False
            for parent, children in deps.items():
                if parent in selected:
                    continue
                for child in children:
                    if child in selected:
                        selected.discard(child)
                        changed = True
    return selected


def apply_toggle(current: Iterable[str], key: str, enabled: bool) -> set[str]:
    """Toggle one module with cascade (disable dependents / enable parents)."""
    if key not in MODULE_BY_KEY:
        raise ValueError(f"Unknown module '{key}'")
    selected = set(current) & set(ALL_MODULE_KEYS)
    if enabled:
        selected.add(key)
        return resolve_features(selected, ensure_parents=True, drop_orphans=False)
    selected.discard(key)
    deps = dependents_map()
    stack = list(deps.get(key, []))
    while stack:
        child = stack.pop()
        if child in selected:
            selected.discard(child)
            stack.extend(deps.get(child, []))
    return selected


def features_for_preset(preset: str) -> set[str]:
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset '{preset}'")
    return set(PRESETS[preset])


def infer_preset(enabled: Iterable[str]) -> str:
    keys = frozenset(k for k in enabled if k in MODULE_BY_KEY)
    for code in VALID_PRESETS:
        if keys == PRESETS[code]:
            return code
    return PRESET_CUSTOM


def parse_trial_days(raw) -> int:
    if raw is None or raw == "":
        return DEFAULT_TRIAL_DAYS
    try:
        days = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("trial_days must be an integer") from exc
    if days < MIN_TRIAL_DAYS or days > MAX_TRIAL_DAYS:
        raise ValueError(
            f"trial_days must be between {MIN_TRIAL_DAYS} and {MAX_TRIAL_DAYS}"
        )
    return days


def parse_features_payload(
    data: dict,
    *,
    default_preset: str = PRESET_SMALL,
    base_features: Iterable[str] | None = None,
) -> tuple[str, set[str]]:
    """Read preset + features from an ops request body."""
    preset_raw = (data.get("preset") or default_preset or PRESET_SMALL)
    if isinstance(preset_raw, str):
        preset_raw = preset_raw.strip().lower()
    else:
        preset_raw = default_preset

    if preset_raw not in VALID_PRESETS and preset_raw != PRESET_CUSTOM:
        raise ValueError("preset must be 'small', 'counter', 'big', or 'custom'")

    if "features" in data and data["features"] is not None:
        raw_list = data["features"]
        if not isinstance(raw_list, (list, tuple)):
            raise ValueError("features must be a list of module keys")
        unknown = [k for k in raw_list if k not in MODULE_BY_KEY]
        if unknown:
            raise ValueError(f"Unknown modules: {', '.join(sorted(map(str, unknown)))}")
        selected = resolve_features(raw_list)
        return infer_preset(selected), selected

    if "enabled" in data and data["enabled"] is not None:
        enabled_map = data["enabled"]
        if not isinstance(enabled_map, dict):
            raise ValueError("enabled must be an object of key -> bool")
        if base_features is not None:
            base = set(base_features) & set(ALL_MODULE_KEYS)
        elif preset_raw in PRESETS:
            base = features_for_preset(preset_raw)
        else:
            base = set()
        for key, on in enabled_map.items():
            if key not in MODULE_BY_KEY:
                raise ValueError(f"Unknown module '{key}'")
            base = apply_toggle(base, key, bool(on))
        return infer_preset(base), base

    if preset_raw in PRESETS:
        selected = features_for_preset(preset_raw)
        return preset_raw, selected

    raise ValueError("custom preset requires features or enabled")
