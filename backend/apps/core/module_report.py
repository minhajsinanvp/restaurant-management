"""Shop-by-shop report for moving live shops to presets (plan-modules.md § Moving live shops
to presets, slice 5). Used by ``manage.py modules_preset_report``.

Read-only and tenant-scoped: every query here filters on one shop. Other apps' models are
imported inside the functions (same pattern as ``module_checks``): these are counts, not
coupling. Each check is one cheap query (a second only when the first finds nothing).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import timedelta

from django.db.models import Max, Q
from django.utils import timezone

from apps.core.models import Tenant, User
from apps.core.module_checks import active_branch_count
from apps.core.plan_modules import (
    ALL_MODULE_KEYS,
    CORE_KEYS,
    MODULE_BY_KEY,
    PRESET_COUNTER,
    PRESET_EVERYTHING,
    PRESET_LABELS,
    PRESET_RESTAURANT,
    PRESETS,
    VALID_PRESETS,
    describe_preset,
    ordered,
)

#: "Recently" for the in-use checks.
WINDOW_DAYS = 14
#: Equal-size presets that both fit: Restaurant first (same rule as ``describe_preset``).
_TIE_ORDER: tuple[str, ...] = (PRESET_RESTAURANT, PRESET_COUNTER)
#: Shown in the Recommended line for a shop that only moves to Everything because of a
#: few switches (plan slice 5: "flag shops that jump to Everything because of one module").
JUMP_FEW = 2


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def label(key: str) -> str:
    return MODULE_BY_KEY[key].label


def labels(keys: Iterable[str]) -> list[str]:
    return [label(k) for k in ordered(keys)]


# --- preset choice (pure) -------------------------------------------------------------


def _tie_rank(code: str) -> int:
    return _TIE_ORDER.index(code) if code in _TIE_ORDER else len(_TIE_ORDER)


def proposed_preset(current: Iterable[str], prefer: Iterable[str] = ()) -> dict:
    """The smallest preset that keeps every switch in ``current`` (Everything always fits).

    Two presets of the same size that both fit (Counter shop and Restaurant): the one that
    turns on more of ``prefer`` (switches in use but off today) wins, then Restaurant.

    ``{preset, keep, gains, also_fits, closest}``: ``keep`` = the set is exactly that preset;
    ``gains`` = switches that would turn on; ``also_fits`` = other presets of the same size
    that fit too; ``closest`` (only when the move is to Everything) = the smaller preset
    that leaves out the fewest current switches, ``{preset, outside}``.
    """
    keys = frozenset(k for k in current if k in MODULE_BY_KEY)
    wanted = frozenset(prefer)
    fitting = [code for code in VALID_PRESETS if PRESETS[code] >= keys]
    size = min(len(PRESETS[code]) for code in fitting)
    tied = sorted(
        (c for c in fitting if len(PRESETS[c]) == size),
        key=lambda c: (-len(PRESETS[c] & wanted), _tie_rank(c)),
    )
    code = tied[0]
    closest = None
    if code == PRESET_EVERYTHING and keys != PRESETS[PRESET_EVERYTHING]:
        smaller = [c for c in VALID_PRESETS if c != PRESET_EVERYTHING]
        best = min(
            smaller,
            key=lambda c: (len(keys - PRESETS[c]), -len(PRESETS[c]), _tie_rank(c)),
        )
        closest = {"preset": best, "outside": ordered(keys - PRESETS[best])}
    return {
        "preset": code,
        "keep": PRESETS[code] == keys,
        "gains": ordered(PRESETS[code] - keys),
        "also_fits": [
            {"preset": c, "gains": ordered(PRESETS[c] - keys)} for c in tied[1:]
        ],
        "closest": closest,
    }


# --- behaviour flags: gained switches that change what happens, not just screens --------


def _recipe_items(t: Tenant) -> int:
    from apps.production.models import ProductionRecipeLine

    return (
        ProductionRecipeLine.objects.for_tenant(t)
        .filter(menu_item__is_active=True)
        .values("menu_item_id")
        .distinct()
        .count()
    )


def _flag_stock(t: Tenant) -> tuple[int, str]:
    n = _recipe_items(t)
    if n:
        return n, (
            f"stock levels and profit per item show; {n} menu "
            f"{_plural(n, 'item has a recipe', 'items have recipes')}. Bills do not move stock. "
            "Count stock first."
        )
    return 0, "stock levels show; bills do not move stock (no recipes yet)."


def _flag_biometric(t: Tenant) -> tuple[int, str]:
    from apps.biometric.models import AttendanceDevice

    n = (
        AttendanceDevice.objects.filter(tenant=t)
        .exclude(status=AttendanceDevice.Status.DISABLED)
        .count()
    )
    if n:
        return n, (
            f"machine punches are accepted; {n} {_plural(n, 'machine', 'machines')} linked."
        )
    return 0, "machine punches are accepted (no machine linked yet)."


def _flag_branches(t: Tenant) -> tuple[int, str]:
    n = active_branch_count(t)
    return n, (
        f"branch limit lifted, the shop can add more branches ({n} active "
        f"{_plural(n, 'branch', 'branches')} now)."
    )


def _regime_label(t: Tenant) -> str:
    return str(Tenant.TaxRegime(t.tax_regime).label).split(" (")[0]


def _flag_tax(t: Tenant) -> tuple[int, str]:
    gstin = "GSTIN set" if (t.gstin or "").strip() else "no GSTIN"
    if t.tax_regime in Tenant.NO_TAX_REGIMES:
        return 0, f"Tax page comes back; bills stay without GST ({_regime_label(t)})."
    return 1, f"new bills charge GST ({_regime_label(t)}, {gstin})."


def _flag_print(t: Tenant) -> tuple[int, str]:
    from apps.printjobs.models import PrintAgent

    n = PrintAgent.objects.for_tenant(t).count()
    if n:
        return n, (
            f"print jobs are queued again (KOT, bills, day report); {n} print "
            f"{_plural(n, 'app', 'apps')} set up."
        )
    return 0, (
        "print jobs are queued again (KOT, bills, day report); no print app is set up, "
        "so they wait and then fail."
    )


#: key → check, in catalog order.
FLAG_CHECKS: dict[str, Callable[[Tenant], tuple[int, str]]] = {
    "settings.tax": _flag_tax,
    "hardware.print": _flag_print,
    "inventory.stock": _flag_stock,
    "hr.biometric": _flag_biometric,
    "tenant.branches": _flag_branches,
}


# --- in use but switched off today (the risk after server gating) -----------------------


def _days(n: int) -> str:
    return f"in the last {n} days"


def _in_use_print(t: Tenant, since) -> tuple[int, str] | None:
    from apps.printjobs.models import PrintAgent, PrintJob

    n = (
        PrintAgent.objects.for_tenant(t)
        .filter(Q(last_seen__gte=since) | Q(last_poll_at__gte=since))
        .count()
    )
    if n:
        return n, f"{n} print {_plural(n, 'app', 'apps')} seen {_days(WINDOW_DAYS)}"
    n = PrintJob.objects.for_tenant(t).filter(created_at__gte=since).count()
    if n:
        return n, f"{n} print {_plural(n, 'job', 'jobs')} {_days(WINDOW_DAYS)}"
    return None


def _in_use_tables(t: Tenant, since) -> tuple[int, str] | None:
    from apps.orders.models import Order
    from apps.tables.models import Table

    n = (
        Order.objects.for_tenant(t)
        .filter(table__isnull=False, created_at__gte=since)
        .count()
    )
    if n:
        return n, f"{n} {_plural(n, 'order', 'orders')} on a table {_days(WINDOW_DAYS)}"
    n = Table.objects.for_tenant(t).filter(is_active=True).count()
    if n:
        return n, f"{n} {_plural(n, 'table', 'tables')} set up"
    return None


def _in_use_kds(t: Tenant, since) -> tuple[int, str] | None:
    from apps.orders.models import OrderLine

    n = User.objects.filter(tenant=t, role=User.Role.KITCHEN, is_active=True).count()
    if n:
        return n, f"{n} kitchen {_plural(n, 'login', 'logins')}"
    n = OrderLine.objects.for_tenant(t).filter(ready_at__gte=since).count()
    if n:
        return n, f"{n} {_plural(n, 'dish', 'dishes')} marked ready {_days(WINDOW_DAYS)}"
    return None


def _in_use_day_close(t: Tenant, since) -> tuple[int, str] | None:
    from apps.cashdesk.models import CashSession

    n = CashSession.objects.for_tenant(t).filter(opened_at__gte=since).count()
    if n:
        return n, f"{n} till {_plural(n, 'session', 'sessions')} {_days(WINDOW_DAYS)}"
    return None


def _in_use_stock(t: Tenant, since) -> tuple[int, str] | None:
    from apps.inventory.models import StockMovement

    n = StockMovement.objects.for_tenant(t).filter(created_at__gte=since).count()
    if n:
        return n, f"{n} stock {_plural(n, 'movement', 'movements')} {_days(WINDOW_DAYS)}"
    return None


def _in_use_shifts(t: Tenant, since) -> tuple[int, str] | None:
    from apps.core.models import StaffShift

    n = StaffShift.objects.for_tenant(t).filter(clocked_in_at__gte=since).count()
    if n:
        return n, f"{n} {_plural(n, 'shift', 'shifts')} {_days(WINDOW_DAYS)}"
    return None


def _in_use_biometric(t: Tenant, since) -> tuple[int, str] | None:
    # While the switch is off the server refuses the punches, but the machine still calls
    # in (``last_seen_at``); ``last_punch_at`` covers punches taken before it went off.
    from apps.biometric.models import AttendanceDevice

    n = (
        AttendanceDevice.objects.filter(tenant=t, status=AttendanceDevice.Status.ACTIVE)
        .filter(Q(last_seen_at__gte=since) | Q(last_punch_at__gte=since))
        .count()
    )
    if n:
        return n, (
            f"{n} attendance {_plural(n, 'machine', 'machines')} sent punches "
            f"{_days(WINDOW_DAYS)}"
        )
    return None


def _in_use_bills(t: Tenant, since) -> tuple[int, str] | None:
    from apps.fiscal.models import CreditNote

    n = CreditNote.objects.for_tenant(t).filter(created_at__gte=since).count()
    if n:
        return n, f"{n} credit {_plural(n, 'note', 'notes')} {_days(WINDOW_DAYS)}"
    return None


def _in_use_reservations(t: Tenant, since) -> tuple[int, str] | None:
    from apps.tables.models import Reservation

    n = (
        Reservation.objects.for_tenant(t)
        .filter(status=Reservation.Status.BOOKED, starts_at__gte=timezone.now())
        .count()
    )
    if n:
        return n, f"{n} upcoming {_plural(n, 'reservation', 'reservations')}"
    return None


def _in_use_tax(t: Tenant, since) -> tuple[int, str] | None:
    from apps.billing.models import Invoice

    n = (
        Invoice.objects.for_tenant(t)
        .filter(status=Invoice.Status.CLOSED, closed_at__gte=since, tax_amount__gt=0)
        .count()
    )
    if n:
        return n, f"{n} {_plural(n, 'bill', 'bills')} with GST {_days(WINDOW_DAYS)}"
    return None


def _in_use_branches(t: Tenant, since) -> tuple[int, str] | None:
    n = active_branch_count(t)
    if n > 1:
        return n, f"{n} active branches"
    return None


#: key → check (runs only while that switch is off).
IN_USE_CHECKS: dict[str, Callable[[Tenant, object], tuple[int, str] | None]] = {
    "billing.bills": _in_use_bills,
    "settings.tax": _in_use_tax,
    "tables.floor": _in_use_tables,
    "tables.reservations": _in_use_reservations,
    "orders.kds": _in_use_kds,
    "hardware.print": _in_use_print,
    "billing.day_close": _in_use_day_close,
    "inventory.stock": _in_use_stock,
    "staff.shifts": _in_use_shifts,
    "hr.biometric": _in_use_biometric,
    "tenant.branches": _in_use_branches,
}


# --- one shop ---------------------------------------------------------------------------


def _current_keys(t: Tenant) -> list[str]:
    from apps.core.models import PlanFeature

    if not t.plan_id:
        return []
    return ordered(
        PlanFeature.objects.filter(
            plan_id=t.plan_id, enabled=True, feature_key__in=ALL_MODULE_KEYS
        ).values_list("feature_key", flat=True)
    )


def _last_bill_at(t: Tenant):
    from apps.billing.models import Invoice

    return (
        Invoice.objects.for_tenant(t)
        .filter(status=Invoice.Status.CLOSED)
        .aggregate(last=Max("closed_at"))["last"]
    )


def _plan_notes(t: Tenant) -> list[str]:
    if not t.plan_id:
        return ["No plan: the shop has no switches on. Applying gives it its own plan."]
    code = t.plan.code
    if code == f"shop_{t.slug}"[:64]:
        return []
    others = Tenant.objects.filter(plan_id=t.plan_id).exclude(id=t.id).count()
    shared = f" with {others} other {_plural(others, 'shop', 'shops')}" if others else ""
    return [f"Uses plan '{code}'{shared}. Applying gives this shop its own plan."]


def _recommended(row: dict) -> str:
    slug, code = row["slug"], row["proposed"]
    if row["keep"]:
        text = f"keep as is ({PRESET_LABELS[code]})"
    else:
        gains = ", ".join(labels(row["gains"]))
        text = f"move to {code} (+{len(row['gains'])}: {gains})"
        closest = row["closest"]
        if closest and len(closest["outside"]) <= JUMP_FEW:
            outside = ", ".join(labels(closest["outside"]))
            text += (
                f" — Everything only because of {outside} (the other choice: "
                f"{closest['preset']}, which turns {outside} off)"
            )
        if row["flags"]:
            text += " — check flags"
    still_off = [r["key"] for r in row["in_use_off"] if not r["on_after_move"]]
    if still_off:
        adds = " ".join(f"--add {slug}={k}" for k in still_off)
        text += f"; in use but stays off: {', '.join(labels(still_off))} (turn on with {adds})"
    return text


def shop_report(t: Tenant, *, now=None) -> dict:
    """Everything the report prints for one shop. Reads only."""
    now = now or timezone.now()
    since = now - timedelta(days=WINDOW_DAYS)
    current = _current_keys(t)
    current_set = set(current)
    describe = describe_preset(current)
    last_bill = _last_bill_at(t)

    in_use_off = []
    for key in ALL_MODULE_KEYS:
        check = IN_USE_CHECKS.get(key)
        if key in current_set or check is None:
            continue
        hit = check(t, since)
        if hit:
            count, message = hit
            in_use_off.append({"key": key, "label": label(key), "count": count, "message": message})

    proposal = proposed_preset(current, prefer=[r["key"] for r in in_use_off])
    proposed_set = PRESETS[proposal["preset"]]
    for item in in_use_off:
        item["on_after_move"] = item["key"] in proposed_set

    flags = []
    for key in ordered(proposal["gains"]):
        check = FLAG_CHECKS.get(key)
        if check:
            count, message = check(t)
            flags.append({"key": key, "label": label(key), "count": count, "message": message})

    row = {
        "slug": t.slug,
        "name": t.name,
        "status": t.status,
        "status_label": str(Tenant.Status(t.status).label),
        "plan": t.plan.code if t.plan_id else None,
        "notes": _plan_notes(t),
        "last_bill_at": last_bill.isoformat() if last_bill else None,
        "days_since_last_bill": (now - last_bill).days if last_bill else None,
        "current": current,
        "current_labels": labels(current),
        "current_count": len(current),
        "total": len(ALL_MODULE_KEYS),
        "current_label": describe["label"],
        "core_off": ordered(CORE_KEYS - current_set),
        "describe": describe,
        "proposed": proposal["preset"],
        "proposed_label": PRESET_LABELS[proposal["preset"]],
        "keep": proposal["keep"],
        "gains": proposal["gains"],
        "gains_labels": labels(proposal["gains"]),
        "also_fits": proposal["also_fits"],
        "closest": proposal["closest"],
        "flags": flags,
        "in_use_off": in_use_off,
        "set_arg": None if proposal["keep"] else f"{t.slug}={proposal['preset']}",
    }
    row["recommended"] = _recommended(row)
    return row


def shop_tenants(slug: str | None = None):
    """Every shop tenant (the platform tenant left out), by slug."""
    from apps.core.services import PLATFORM_SLUGS

    qs = Tenant.objects.exclude(slug__in=PLATFORM_SLUGS).select_related("plan").order_by("slug")
    if slug:
        qs = qs.filter(slug=slug)
    return qs


def build_report(slug: str | None = None, *, now=None) -> dict:
    """``{generated_at, window_days, shops[], summary}``. Reads only."""
    now = now or timezone.now()
    shops = [shop_report(t, now=now) for t in shop_tenants(slug)]
    by_preset: dict[str, list[str]] = {}
    for row in shops:
        if not row["keep"]:
            by_preset.setdefault(row["proposed"], []).append(row["slug"])
    set_args = [row["set_arg"] for row in shops if row["set_arg"]]
    summary = {
        "shops": len(shops),
        "keep": [r["slug"] for r in shops if r["keep"]],
        "move": {code: by_preset[code] for code in VALID_PRESETS if code in by_preset},
        "with_flags": [r["slug"] for r in shops if r["flags"]],
        "with_in_use_off": [r["slug"] for r in shops if r["in_use_off"]],
        "set_args": set_args,
        "apply_command": (
            "python manage.py modules_apply_presets "
            + " ".join(f"--set {a}" for a in set_args)
            if set_args
            else ""
        ),
    }
    return {
        "generated_at": now.isoformat(),
        "window_days": WINDOW_DAYS,
        "shops": shops,
        "summary": summary,
    }


# --- plain text -------------------------------------------------------------------------

_W = 100
_COL = 18


def _wrap(head: str, text: str) -> list[str]:
    import textwrap

    first = f"  {head:<{_COL - 2}}"
    lines = textwrap.wrap(
        text, width=_W, initial_indent=first, subsequent_indent=" " * _COL
    ) or [first.rstrip()]
    return lines


def _last_bill_text(days: int | None) -> str:
    if days is None:
        return "no bills yet"
    if days == 0:
        return "last bill today"
    return f"last bill {days} {_plural(days, 'day', 'days')} ago"


def render_text(report: dict) -> str:
    out: list[str] = []
    for row in report["shops"]:
        out.append("=" * _W)
        out.append(f"{row['slug']}  |  {row['name']}")
        out += _wrap("Status", f"{row['status_label']}, {_last_bill_text(row['days_since_last_bill'])}")
        now_text = f"{row['current_label']} ({row['current_count']} of {row['total']})"
        if row["core_off"]:
            now_text += f"; core switches OFF: {', '.join(labels(row['core_off']))}"
        out += _wrap("Now", now_text)
        out += _wrap("", ", ".join(row["current_labels"]) or "(nothing on)")
        if row["keep"]:
            out += _wrap("Proposed", f"{row['proposed_label']} (no change)")
        else:
            n = len(PRESETS[row["proposed"]])
            out += _wrap("Proposed", f"{row['proposed_label']} ({n} of {row['total']})")
            out += _wrap("Gains", ", ".join(row["gains_labels"]))
        for alt in row["also_fits"]:
            out += _wrap(
                "Also fits",
                f"{PRESET_LABELS[alt['preset']]} (+{len(alt['gains'])}: "
                f"{', '.join(labels(alt['gains']))})",
            )
        c = row["closest"]
        if c and len(c["outside"]) <= JUMP_FEW:
            out += _wrap(
                "Why Everything",
                f"{PRESET_LABELS[c['preset']]} keeps all but "
                f"{', '.join(labels(c['outside']))}",
            )
        for i, flag in enumerate(row["flags"]):
            out += _wrap("Flags" if i == 0 else "", f"! {flag['label']}: {flag['message']}")
        for i, item in enumerate(row["in_use_off"]):
            after = "turned on by the move" if item["on_after_move"] else "STAYS OFF"
            out += _wrap(
                "In use, off" if i == 0 else "",
                f"! {item['label']} is off but {item['message']} ({after})",
            )
        for i, note in enumerate(row["notes"]):
            out += _wrap("Note" if i == 0 else "", note)
        out += _wrap("Recommended", row["recommended"])
    s = report["summary"]
    out.append("=" * _W)
    out.append(
        f"SUMMARY  {s['shops']} {_plural(s['shops'], 'shop', 'shops')} "
        f"(in-use window: last {report['window_days']} days)"
    )

    def names(slugs: list[str]) -> str:
        return f"{len(slugs)}" + (f": {', '.join(slugs)}" if slugs else "")

    out += _wrap("Keep as is", names(s["keep"]))
    for code, slugs in s["move"].items():
        out += _wrap(f"To {PRESET_LABELS[code]}", names(slugs))
    out += _wrap("Check flags", names(s["with_flags"]))
    out += _wrap("In use, off", names(s["with_in_use_off"]))
    if s["apply_command"]:
        out.append("")
        out.append("To apply every proposal (prints before -> after only; add --yes to save):")
        out.append(f"  {s['apply_command']}")
    else:
        out.append("")
        out.append("Nothing to apply: every shop already matches a preset.")
    return "\n".join(out) + "\n"
