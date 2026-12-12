"""Plan module catalog, presets, and dependency cascade.

See docs/v2/types/plan-modules.md (redesigned 2026-10-29: 20 switches in 5 areas, a core
set = the Basic preset, presets basic / counter / restaurant / everything).

Pure Python on purpose (no Django imports): migrations keep their own frozen copies, and
models / services / selectors import from here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

DEFAULT_TRIAL_DAYS = 14
MIN_TRIAL_DAYS = 1
MAX_TRIAL_DAYS = 365

# --- Areas -----------------------------------------------------------------------------

AREA_CORE = "core"
AREA_RESTAURANT = "restaurant"
AREA_STOCK = "stock"
AREA_TEAM = "team"
AREA_BUSINESS = "business"

#: Display order and labels of the area cards (plan-modules.md § Ops API).
AREAS: tuple[tuple[str, str], ...] = (
    (AREA_CORE, "Core: basic shop"),
    (AREA_RESTAURANT, "Restaurant"),
    (AREA_STOCK, "Stock"),
    (AREA_TEAM, "Team"),
    (AREA_BUSINESS, "Business"),
)


@dataclass(frozen=True)
class ModuleDef:
    key: str
    label: str
    area: str
    #: In the Basic preset; turning it off needs ``confirm_core_off``.
    core: bool = False
    depends_on: tuple[str, ...] = ()
    #: What disappears for the shop when the switch is off (popup lines).
    affects: tuple[str, ...] = ()
    #: Shown when the switch turns off (never blocking). "" = nothing to say.
    note: str = ""


MODULES: tuple[ModuleDef, ...] = (
    # --- Core: basic shop ------------------------------------------------------------
    ModuleDef(
        key="catalog.menu",
        label="Menu",
        area=AREA_CORE,
        core=True,
        affects=(
            "Admin › Menu (items, categories, sizes, add-ons, kitchen notes)",
            "POS menu grid",
        ),
        note="Menu items are kept, only hidden.",
    ),
    ModuleDef(
        key="billing.pos",
        label="POS billing",
        area=AREA_CORE,
        core=True,
        depends_on=("catalog.menu",),
        affects=(
            "POS app (login, Billing, Open orders, ticket, takeaway, KOT, pay, discounts, "
            "unpaid bills, receipt)",
            'Dashboard "Open POS"',
        ),
    ),
    ModuleDef(
        key="billing.bills",
        label="Bills and refunds",
        area=AREA_CORE,
        core=True,
        depends_on=("billing.pos",),
        affects=("POS › Bills", "Admin › Bills and refunds", "Credit-note pages"),
    ),
    ModuleDef(
        key="reports.sales",
        label="Reports",
        area=AREA_CORE,
        core=True,
        depends_on=("billing.pos",),
        affects=("Admin › Reports", 'Dashboard "Full reports"'),
    ),
    ModuleDef(
        key="core.staff",
        label="Staff",
        area=AREA_CORE,
        core=True,
        affects=("Admin › Staff",),
        note="Existing staff logins keep working.",
    ),
    ModuleDef(
        key="settings.shop_profile",
        label="Shop profile",
        area=AREA_CORE,
        core=True,
        affects=("Admin › Shop profile",),
        note=(
            "The owner can't change GSTIN, bill header, tokens, parcel charge, UPI QR "
            "or bill footer."
        ),
    ),
    ModuleDef(
        key="settings.tax",
        label="Tax (GST)",
        area=AREA_CORE,
        core=True,
        affects=("Admin › Tax", "GST on bills"),
        note="New bills print as Bill of supply with no GST.",
    ),
    # --- Restaurant ------------------------------------------------------------------
    ModuleDef(
        key="tables.floor",
        label="Tables",
        area=AREA_RESTAURANT,
        depends_on=("billing.pos",),
        affects=(
            "Admin › Tables",
            "POS Floor, table chips, All tables",
            "Ticket Move / merge, Bill seat, Bill some items",
            'Dashboard "Occupied tables"',
        ),
    ),
    ModuleDef(
        key="tables.reservations",
        label="Reservations",
        area=AREA_RESTAURANT,
        depends_on=("tables.floor",),
        affects=("Admin › Reservations", "POS floor \"Today's bookings\""),
    ),
    # Kitchen screen only — KOT tickets and their print jobs are part of billing.pos.
    ModuleDef(
        key="orders.kds",
        label="Kitchen screen",
        area=AREA_RESTAURANT,
        depends_on=("billing.pos",),
        affects=("KDS app", "Dashboard KDS button", "Kitchen role in Staff"),
        note="KOT still prints if Printers is on.",
    ),
    ModuleDef(
        key="hardware.print",
        label="Printers",
        area=AREA_RESTAURANT,
        depends_on=("billing.pos",),
        affects=("Admin › Printer", "POS printer pill", "KOT-on-send setting"),
        note="Bills still print from the browser.",
    ),
    ModuleDef(
        key="billing.day_close",
        label="Day close",
        area=AREA_RESTAURANT,
        depends_on=("billing.pos",),
        affects=("POS › Day", "Admin › Day close"),
    ),
    # --- Stock -----------------------------------------------------------------------
    ModuleDef(
        key="inventory.stock",
        label="Stock",
        area=AREA_STOCK,
        depends_on=("catalog.menu",),
        affects=(
            "Admin › Stock (stock, adjust, history)",
            "Low-stock banner and tiles",
            "Reports › Profit per item",
            "Menu › recipe share",
        ),
    ),
    ModuleDef(
        key="inventory.purchasing",
        label="Purchasing",
        area=AREA_STOCK,
        depends_on=("inventory.stock",),
        affects=("Admin › Suppliers, Purchase orders, Receive stock",),
    ),
    ModuleDef(
        key="inventory.waste",
        label="Waste",
        area=AREA_STOCK,
        depends_on=("inventory.stock",),
        affects=("Admin › Waste",),
    ),
    ModuleDef(
        key="inventory.transfers",
        label="Transfers",
        area=AREA_STOCK,
        depends_on=("inventory.stock", "tenant.branches"),
        affects=("Admin › Transfers",),
    ),
    # Production vs Sales (production-vs-sales.md, 2026-12-12): off for every shop until
    # superadmin turns it on; only the Everything preset has it.
    ModuleDef(
        key="inventory.production",
        label="Production vs Sales",
        area=AREA_STOCK,
        depends_on=("inventory.stock",),
        affects=("Admin › Production (recipes, usable %, costs)",),
        note="Recipes are kept, only hidden.",
    ),
    # --- Team ------------------------------------------------------------------------
    ModuleDef(
        key="staff.shifts",
        label="Shifts",
        area=AREA_TEAM,
        depends_on=("core.staff",),
        affects=(
            "Admin › Shifts",
            "POS Clock in / out",
            "Reports shifts panel",
            'Dashboard "Shifts open"',
        ),
    ),
    ModuleDef(
        key="hr.biometric",
        label="Attendance machine",
        area=AREA_TEAM,
        depends_on=("core.staff",),
        affects=("Admin › Attendance",),
    ),
    # Payroll (payroll.md, 2026-11-15): off for every shop until superadmin turns it on;
    # only the Everything preset has it (like expenses.book).
    ModuleDef(
        key="hr.payroll",
        label="Payroll",
        area=AREA_TEAM,
        depends_on=("core.staff",),
        affects=("Admin › Payroll",),
        note="Pay rates, bonus / cut and locked months are kept, only hidden.",
    ),
    # --- Business --------------------------------------------------------------------
    ModuleDef(
        key="tenant.branches",
        label="Branches",
        area=AREA_BUSINESS,
        affects=("Admin › Branches", "POS branch picker", "Reports branch selector"),
    ),
    ModuleDef(
        key="reports.audit",
        label="Audit log",
        area=AREA_BUSINESS,
        affects=("Admin › Audit log",),
        note="The log is still written, only hidden.",
    ),
    # Expenses book (expenses.md, 2026-11-15): off for every shop until superadmin turns it on;
    # only the Everything preset has it.
    ModuleDef(
        key="expenses.book",
        label="Expenses",
        area=AREA_BUSINESS,
        depends_on=("billing.pos",),
        affects=(
            "Admin › Expenses (expense and salary vouchers, report, salary sheet)",
            "POS expense entry",
            "Expenses lines in Day close and the day report",
        ),
        note="Expense entries are kept, only hidden.",
    ),
)

MODULE_BY_KEY: dict[str, ModuleDef] = {m.key: m for m in MODULES}
ALL_MODULE_KEYS: tuple[str, ...] = tuple(m.key for m in MODULES)
CORE_KEYS: frozenset[str] = frozenset(m.key for m in MODULES if m.core)
_ORDER: dict[str, int] = {k: i for i, k in enumerate(ALL_MODULE_KEYS)}

#: Notes shown when a switch turns **on** (plan-modules.md § Stop-first checks, Notes).
ON_NOTES: dict[str, str] = {
    "inventory.stock": "Count stock first: levels were not updated while Stock was off.",
}

# --- Presets ---------------------------------------------------------------------------

PRESET_BASIC = "basic"
PRESET_COUNTER = "counter"
PRESET_RESTAURANT = "restaurant"
PRESET_EVERYTHING = "everything"
PRESET_CUSTOM = "custom"
#: Table order: ties in ``describe_preset`` go to the earlier one.
VALID_PRESETS: tuple[str, ...] = (
    PRESET_BASIC,
    PRESET_COUNTER,
    PRESET_RESTAURANT,
    PRESET_EVERYTHING,
)
DEFAULT_PRESET = PRESET_BASIC
#: Old codes still accepted on input (before 2026-10-29).
PRESET_ALIASES: dict[str, str] = {"small": PRESET_RESTAURANT, "big": PRESET_EVERYTHING}

PRESETS: dict[str, frozenset[str]] = {
    PRESET_BASIC: CORE_KEYS,
    PRESET_COUNTER: CORE_KEYS
    | {"hardware.print", "billing.day_close", "staff.shifts", "reports.audit"},
    PRESET_RESTAURANT: CORE_KEYS
    | {"tables.floor", "orders.kds", "hardware.print", "billing.day_close"},
    PRESET_EVERYTHING: frozenset(ALL_MODULE_KEYS),
}

PRESET_LABELS: dict[str, str] = {
    PRESET_BASIC: "Basic",
    PRESET_COUNTER: "Counter shop",
    PRESET_RESTAURANT: "Restaurant",
    PRESET_EVERYTHING: "Everything",
}


def ordered(keys: Iterable[str]) -> list[str]:
    """Catalog keys of ``keys`` in catalog order (unknown keys dropped)."""
    return sorted((k for k in set(keys) if k in _ORDER), key=_ORDER.__getitem__)


def catalog_payload() -> list[dict]:
    return [
        {
            "key": m.key,
            "label": m.label,
            "area": m.area,
            "core": m.core,
            "depends_on": list(m.depends_on),
            "affects": list(m.affects),
            "note": m.note,
        }
        for m in MODULES
    ]


def areas_payload() -> list[dict]:
    return [{"key": key, "label": label} for key, label in AREAS]


def presets_payload() -> dict[str, list[str]]:
    return {code: ordered(PRESETS[code]) for code in VALID_PRESETS}


def dependents_map() -> dict[str, list[str]]:
    """Parent → direct children. A child with two parents (Transfers needs Stock and
    Branches) is listed under both."""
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
    """Normalize a feature set with dependency cascade (parents in, orphans out)."""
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


def diff_features(before: Iterable[str], after: Iterable[str]) -> dict[str, list[str]]:
    """``turn_on`` / ``turn_off`` (catalog keys, catalog order) and ``core_off`` (the core
    switches among ``turn_off``)."""
    b = set(before) & set(ALL_MODULE_KEYS)
    a = set(after) & set(ALL_MODULE_KEYS)
    turn_off = ordered(b - a)
    return {
        "turn_on": ordered(a - b),
        "turn_off": turn_off,
        "core_off": [k for k in turn_off if k in CORE_KEYS],
    }


def normalize_preset(raw) -> str:
    """Lower-cased preset code with old aliases mapped (``small`` → ``restaurant``).

    Raises ``ValueError`` for an unknown code. ``custom`` is returned as is.
    """
    code = str(raw or "").strip().lower()
    code = PRESET_ALIASES.get(code, code)
    if code not in VALID_PRESETS and code != PRESET_CUSTOM:
        raise ValueError(
            "preset must be 'basic', 'counter', 'restaurant', 'everything', or 'custom'"
        )
    return code


def features_for_preset(preset: str) -> set[str]:
    code = PRESET_ALIASES.get(preset, preset)
    if code not in PRESETS:
        raise ValueError(f"Unknown preset '{preset}'")
    return set(PRESETS[code])


#: At most this many switches off from Everything reads "Everything except X".
EVERYTHING_EXCEPT_MAX = 2
#: Equal-size presets that both fit: Restaurant names the shop better than Counter.
_TIE_PREFERENCE: tuple[str, ...] = (PRESET_RESTAURANT, PRESET_COUNTER)


def _join_labels(keys: Iterable[str]) -> str:
    names = [MODULE_BY_KEY[k].label for k in ordered(keys)]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def describe_preset(enabled: Iterable[str]) -> dict:
    """``{preset, base, extras, missing, label}`` for a feature set (plan-modules.md § Presets).

    1. Exact preset → that preset.
    2. 1–2 switches off from Everything → "Everything except X" (``missing``).
    3. Else ``base`` = the largest preset fully inside the set (Restaurant beats Counter on a
       tie), ``extras`` = the rest; ``None`` / "Custom" when none fits, e.g. a core switch is off.
    """
    keys = frozenset(k for k in enabled if k in MODULE_BY_KEY)
    for code in VALID_PRESETS:
        if PRESETS[code] == keys:
            return {"preset": code, "base": code, "extras": [], "missing": [],
                    "label": PRESET_LABELS[code]}
    missing = ordered(PRESETS[PRESET_EVERYTHING] - keys)
    if len(missing) <= EVERYTHING_EXCEPT_MAX:
        return {
            "preset": PRESET_CUSTOM,
            "base": PRESET_EVERYTHING,
            "extras": [],
            "missing": missing,
            "label": f"{PRESET_LABELS[PRESET_EVERYTHING]} except {_join_labels(missing)}",
        }

    def rank(code: str) -> tuple[int, int]:
        tie = len(_TIE_PREFERENCE) - _TIE_PREFERENCE.index(code) if code in _TIE_PREFERENCE else 0
        return (len(PRESETS[code]), tie)

    fitting = [code for code in VALID_PRESETS if PRESETS[code] <= keys]
    if not fitting:
        return {"preset": PRESET_CUSTOM, "base": None, "extras": [], "missing": [],
                "label": "Custom"}
    base = max(fitting, key=rank)
    extras = ordered(keys - PRESETS[base])
    n = len(extras)
    return {
        "preset": PRESET_CUSTOM,
        "base": base,
        "extras": extras,
        "missing": [],
        "label": f"{PRESET_LABELS[base]} + {n} extra{'' if n == 1 else 's'}",
    }


def infer_preset(enabled: Iterable[str]) -> str:
    """The exact preset code, or ``custom``."""
    return describe_preset(enabled)["preset"]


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
    default_preset: str = DEFAULT_PRESET,
    base_features: Iterable[str] | None = None,
) -> tuple[str, set[str]]:
    """Read preset + features from an ops request body.

    ``features[]`` = the full set; ``enabled{key: bool}`` = toggles on top of
    ``base_features`` (else the preset's set); else the ``preset``'s set.
    """
    preset_raw = data.get("preset") or default_preset or DEFAULT_PRESET
    if not isinstance(preset_raw, str):
        preset_raw = default_preset or DEFAULT_PRESET
    preset = normalize_preset(preset_raw)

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
        elif preset in PRESETS:
            base = features_for_preset(preset)
        else:
            base = set()
        for key, on in enabled_map.items():
            if key not in MODULE_BY_KEY:
                raise ValueError(f"Unknown module '{key}'")
            base = apply_toggle(base, key, bool(on))
        return infer_preset(base), base

    if preset in PRESETS:
        return preset, features_for_preset(preset)

    raise ValueError("custom preset requires features or enabled")
