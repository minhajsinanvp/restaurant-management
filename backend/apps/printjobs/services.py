"""Enqueue / route / claim / ack print jobs — see docs/v2/types/print-jobs.md."""
from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Iterable
from uuid import UUID

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.text import slugify

from apps.billing.models import Invoice
from apps.catalog.modifier_services import modifier_names
from apps.core.models import Branch, Tenant
from apps.orders.models import KITCHEN_NOTE_MAX, Order, OrderLine
from apps.printjobs.models import BranchPrintSettings, PrintAgent, PrintJob, PrintStation

logger = logging.getLogger(__name__)

# Agent considered live if heartbeat (or station-aware poll) within this window
ONLINE_WINDOW_SECONDS = 45
# A claimed (printing) job is in an agent's hands; give it this long before auto-failing.
PRINTING_GRACE_SECONDS = 120
# Kinds an agent that does not send ``kinds=`` (< 0.4.0) can render. Never add
# ``drawer_kick`` or ``kot_move`` here: those go only to agents that ask for them.
LEGACY_AGENT_KINDS = (
    PrintJob.Kind.BILL,
    PrintJob.Kind.KOT,
    PrintJob.Kind.CREDIT_NOTE,
    PrintJob.Kind.Z_REPORT,
)
# ESC p m t1 t2 pulse (t = ms / 2 on the agent side)
DRAWER_PULSE_ON_MS = 100
DRAWER_PULSE_OFF_MS = 500
# Outbox replays send this so a late cash payment does not pop the drawer open.
OFFLINE_REPLAY_HEADER = "HTTP_X_OFFLINE_REPLAY"
_DRAWER_UUID_NS = uuid.UUID("6f1d7c52-5b0e-4a51-9d0c-2f7b8a3e4d10")
#: The shop's Printers switch (plan-modules.md).
PRINTERS_MODULE = "hardware.print"


class PrintConfigError(ValueError):
    """Invalid station / agent / settings / printer map change (400 ``validation_error``).

    ``field`` names the offending input (``details: {field: [message]}``) when known.
    """

    def __init__(self, message: str, *, field: str | None = None):
        super().__init__(message)
        self.field = field

    @property
    def details(self) -> dict[str, list[str]]:
        return {self.field: [str(self)]} if self.field else {}


class PrintAgentOnline(Exception):
    """Removing a print app that is still running (it would come straight back)."""


class CashDrawerDisabled(Exception):
    """Manual drawer open while the branch has the drawer off (409)."""


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


# --- copies per kind (superadmin, print-jobs.md § Copies) ---------------------

COPY_KINDS = ("bill", "kot", "credit_note", "z_report", "pre_bill")
MAX_COPIES = 3
# Job kind → the copies setting it follows (table-move slips go where KOTs go).
_COPIES_KEY = {
    "bill": "bill",
    "kot": "kot",
    "kot_move": "kot",
    "credit_note": "credit_note",
    "z_report": "z_report",
}


def _stored_copies(tenant: Tenant) -> dict[str, int]:
    raw = getattr(tenant, "print_copies", None)
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key in COPY_KINDS:
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            out[key] = max(1, min(value, MAX_COPIES))
    return out


def pre_bill_copies(tenant: Tenant) -> int:
    """How many identical PRE-BILL slips "Print bill" queues (print-jobs.md § Copies, 2026-11-15):
    superadmin's ``pre_bill`` copies, else 1. Sent as separate jobs, never as ``copies``, so the
    print app prints plain identical slips (``copies`` would add ORIGINAL / DUPLICATE lines)."""
    return _stored_copies(tenant).get("pre_bill", 1)


def print_copies(tenant: Tenant) -> dict[str, Any]:
    """``{ copies: {bill, kot, credit_note, z_report, pre_bill}, custom }`` — 1 for anything never set;
    ``custom`` = superadmin saved them (else KOT copies come from the agent's config)."""
    stored = _stored_copies(tenant)
    return {"copies": {k: stored.get(k, 1) for k in COPY_KINDS}, "custom": bool(stored)}


def set_print_copies(tenant: Tenant, data: dict[str, Any]) -> tuple[dict, dict]:
    """Merge ``{kind: 1..3}`` into ``Tenant.print_copies``. Returns (before, after) resolved
    copies. Saving any kind stores all of them, so the server — not the agent config — decides."""
    if not isinstance(data, dict) or not data:
        raise PrintConfigError(f"Send copies for any of: {', '.join(COPY_KINDS)}.")
    unknown = sorted(set(data) - set(COPY_KINDS))
    if unknown:
        raise PrintConfigError(f"Unknown print kind: {', '.join(unknown)}.")
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_COPIES:
            raise PrintConfigError(f"{key} copies must be a whole number from 1 to {MAX_COPIES}.")
    before = print_copies(tenant)["copies"]
    tenant.print_copies = {**before, **data}
    tenant.save(update_fields=["print_copies"])
    return before, print_copies(tenant)["copies"]


def with_copies(tenant: Tenant, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Add ``copies`` to an original slip's payload once superadmin has set copies. Never on
    a DUPLICATE (reprints print once), a PRE-BILL (not a tax document, one slip) or a drawer
    kick."""
    key = _COPIES_KEY.get(kind)
    stored = _stored_copies(tenant)
    if (
        not key
        or key not in stored
        or (payload or {}).get("is_duplicate")
        or (payload or {}).get("reprint_of")
        or (kind == PrintJob.Kind.BILL and _is_pre_bill_payload(payload))
    ):
        return payload
    return {**payload, "copies": stored[key]}


def _as_duplicate(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Demote an unprinted original to DUPLICATE: one slip, no extra copies."""
    out = {k: v for k, v in (payload or {}).items() if k != "copies"}
    out["is_duplicate"] = True
    return out


def enqueue_print_job(
    *,
    tenant: Tenant,
    kind: str,
    payload: dict[str, Any],
    invoice: Invoice | None = None,
    order: Order | None = None,
    client_uuid: UUID | None = None,
    station: PrintStation | None = None,
) -> PrintJob:
    if client_uuid is not None:
        existing = (
            PrintJob.objects.for_tenant(tenant)
            .filter(client_uuid=client_uuid)
            .first()
        )
        if existing:
            return existing
    if kind == PrintJob.Kind.BILL:
        # § 7. Shop logo on bill: {url, width_px} | null (null when off or no logo).
        from apps.printjobs.printer_health import bill_logo_payload

        payload = {**payload, "logo": bill_logo_payload(tenant)}
    return PrintJob.objects.create(
        tenant=tenant,
        kind=kind,
        status=PrintJob.Status.PENDING,
        payload=_jsonable(with_copies(tenant, kind, payload)),
        invoice=invoice,
        order=order,
        client_uuid=client_uuid,
        station=station,
    )


def printers_on(tenant: Tenant) -> bool:
    """The shop's Printers switch (``hardware.print``). Off → no print job of any kind is
    queued (KOT, KOT move, bill, pre-bill, credit note, Z report, drawer kick); bills still
    print from the browser (plan-modules.md § What each switch covers)."""
    return tenant.has_feature(PRINTERS_MODULE)


# --- branch / station resolution --------------------------------------------

def _default_branch(tenant: Tenant) -> Branch | None:
    qs = Branch.objects.filter(tenant=tenant)
    return qs.filter(is_default=True).order_by("created_at").first() or qs.order_by(
        "created_at"
    ).first()


def _branch_id(tenant: Tenant, *, order=None, invoice=None, branch_id=None):
    """Job branch: explicit → order → invoice → the shop's default branch."""
    if branch_id:
        return branch_id
    for obj in (order, invoice):
        bid = getattr(obj, "branch_id", None) if obj is not None else None
        if bid:
            return bid
    default = _default_branch(tenant)
    return default.id if default else None


def branch_stations(tenant: Tenant, branch_id) -> list[PrintStation]:
    if not branch_id:
        return []
    return list(PrintStation.objects.for_tenant(tenant).filter(branch_id=branch_id))


def receipt_station(tenant: Tenant, branch_id) -> PrintStation | None:
    """Bills, credit notes, Z reports, drawer kicks. None = unrouted (catch-all agents)."""
    if not branch_id:
        return None
    return (
        PrintStation.objects.for_tenant(tenant)
        .filter(branch_id=branch_id, is_receipt=True)
        .first()
    )


def branch_routing_managed(tenant: Tenant, branch_id) -> bool:
    """The branch's routing comes from the superadmin printer map (print-jobs.md § Printer map)."""
    if not branch_id:
        return False
    return (
        BranchPrintSettings.objects.for_tenant(tenant)
        .filter(branch_id=branch_id, routing_managed=True)
        .exists()
    )


def shop_routing_managed(tenant: Tenant) -> bool:
    """Any branch managed = the printer map was saved at least once."""
    return BranchPrintSettings.objects.for_tenant(tenant).filter(routing_managed=True).exists()


def station_has_printer(station: PrintStation | None) -> bool:
    """A print app is assigned to ``station`` (``prints_nothing`` apps claim nothing, so they
    do not count)."""
    if station is None:
        return False
    return station.agents.filter(prints_nothing=False).exists()


def _supplier_takes(station: PrintStation, table_ids: set) -> bool:
    """Does a supplier station take an order on ``table_ids`` (empty = no table: takeaway,
    token, Counter)? print-jobs.md § Supplier printer → Tables."""
    if station.supplier_all_tables:
        return True
    if not table_ids:
        return station.supplier_takeaway
    return any(t.pk in table_ids for t in station.supplier_tables.all())


def order_sides(order: Order) -> set:
    """The order's tables (primary + joined by a merge); empty = no table."""
    from apps.tables.services import order_table_ids

    return set(order_table_ids(order))


def supplier_stations(tenant: Tenant, branch_id, *, sides: list[set] | None = None) -> list[PrintStation]:
    """Supplier stations of the branch that have a printer (print-jobs.md § Supplier printer):
    each gets a copy of every KOT / KOT_MOVE of the orders it takes. ``sides`` = table-id sets
    (``order_sides``; a move passes the old side too): a station that takes any of them;
    None = every supplier station."""
    if not branch_id:
        return []
    stations = list(
        PrintStation.objects.for_tenant(tenant)
        .filter(branch_id=branch_id, is_supplier=True, agents__prints_nothing=False)
        .distinct()
        .prefetch_related("supplier_tables")
        .order_by("sort_order", "name")
    )
    if sides is None:
        return stations
    return [s for s in stations if any(_supplier_takes(s, side) for side in sides)]


def managed_skip(tenant: Tenant, branch_id, station: PrintStation | None) -> bool:
    """Managed routing: a slip whose station is null or has no printer is not created, so it
    never piles up as failed (print-jobs.md § Printer map). Unmanaged branches → False."""
    return branch_routing_managed(tenant, branch_id) and not station_has_printer(station)


def bill_printer_available(tenant: Tenant, *, invoice: Invoice) -> bool:
    """``POST …/print/`` (quick-bill.md § Print on request): would a BILL job for this bill
    reach a print app? No when the Printers switch or bill printing is off; managed routing
    → the branch's Bills station has a printer; unmanaged → the shop has at least one print
    app that prints (any can take unrouted or unserved jobs). Never queue a job nobody will
    ever claim."""
    if not printers_on(tenant) or not getattr(tenant, "print_bill_on_close", True):
        return False
    branch_id = _branch_id(tenant, invoice=invoice)
    if branch_routing_managed(tenant, branch_id):
        return station_has_printer(receipt_station(tenant, branch_id))
    return PrintAgent.objects.for_tenant(tenant).filter(prints_nothing=False).exists()


def bill_original_queued(*, tenant_id, invoice_id) -> bool:
    """A pending (not yet timed out: run ``expire_stale_print_jobs`` first) ORIGINAL BILL job
    of this bill — a print app is about to print it. ``POST …/print/`` counts it as issued;
    the browser claim does not (it demotes it, receipt.md)."""
    jobs = PrintJob.objects.filter(
        tenant_id=tenant_id,
        invoice_id=invoice_id,
        kind=PrintJob.Kind.BILL,
        status=PrintJob.Status.PENDING,
    ).only("payload")
    return any(
        _is_original_payload(job.payload) and not _is_pre_bill_payload(job.payload)
        for job in jobs
    )


# --- paper width (superadmin, print-jobs.md § Paper width) ----------------------

# Browser printing when neither a Bills printer nor the shop says otherwise (the old toggle's
# default; also ``Tenant.receipt_paper_mm``'s default).
DEFAULT_PAPER_MM = 80


def clean_paper_mm(value: Any) -> int | None:
    """58 / 80 → that number; anything else (bools, strings, other sizes) → None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value in PrintAgent.PAPER_SIZES else None


def reported_paper_mm(agent: PrintAgent) -> int | None:
    """The paper the print app last said it uses (heartbeat ``meta.paper_mm``, agent ≥ 0.8.0)."""
    meta = agent.meta if isinstance(agent.meta, dict) else {}
    return clean_paper_mm(meta.get("paper_mm"))


def bill_paper_mm(tenant: Tenant, *, invoice: Invoice | None = None, branch_id=None) -> int:
    """Receipt ``paper_mm`` for browser printing: the agent holding the bill's branch receipt
    station → its superadmin ``paper_mm`` (any app version), else its reported paper, else
    the shop's ``receipt_paper_mm`` (superadmin; default 80). One query (two when the invoice
    has no branch)."""
    shop_paper = clean_paper_mm(getattr(tenant, "receipt_paper_mm", None)) or DEFAULT_PAPER_MM
    branch_id = _branch_id(tenant, invoice=invoice, branch_id=branch_id)
    if not branch_id:
        return shop_paper
    agent = (
        PrintAgent.objects.for_tenant(tenant)
        .filter(prints_nothing=False, stations__branch_id=branch_id, stations__is_receipt=True)
        .order_by(F("last_seen").desc(nulls_last=True), "agent_id")
        .only("paper_mm", "meta")
        .first()
    )
    if agent is None:
        return shop_paper
    return clean_paper_mm(agent.paper_mm) or reported_paper_mm(agent) or shop_paper


def _printable_groups(tenant: Tenant, order: Order, groups: list) -> list:
    """Drop KOT / KOT_MOVE station groups nobody prints in a managed branch."""
    if not branch_routing_managed(tenant, _branch_id(tenant, order=order)):
        return groups
    return [g for g in groups if station_has_printer(g[0])]


class _KotRouter:
    """item.print_station → category.print_station → default kitchen → None (per branch).
    Supplier stations are never a target: they get a copy of every line instead
    (``enqueue_kot_jobs``, print-jobs.md § Supplier printer).

    ``printing`` = ids of the stations that have a printer (managed routing; None = don't
    check): a dish whose own section has none goes to the main kitchen when that one has a
    printer, so it is never dropped without a slip (§ Section without a printer)."""

    def __init__(self, stations: list[PrintStation], printing: set | None = None):
        stations = [s for s in stations if not s.is_supplier]
        self.printing = printing
        self.by_code = {s.code: s for s in stations}
        self.default_kitchen = next((s for s in stations if s.is_default_kitchen), None)
        self.active = bool(stations)

    def station_for(self, line: OrderLine) -> PrintStation | None:
        if not self.active:
            return None
        item = getattr(line, "menu_item", None)
        code = ""
        if item is not None:
            code = (getattr(item, "print_station", "") or "").strip()
            if not code:
                category = getattr(item, "category", None)
                code = (getattr(category, "print_station", "") or "").strip()
        found = self.by_code.get(code) if code else None
        main = self.default_kitchen
        if (
            found is not None
            and self.printing is not None
            and found.id not in self.printing
            and main is not None
            and main.id in self.printing
        ):
            return main
        return found or main


def _kot_router(tenant: Tenant, branch_id) -> _KotRouter:
    stations = branch_stations(tenant, branch_id)
    printing = None
    if stations and branch_routing_managed(tenant, branch_id):
        printing = set(
            PrintStation.objects.for_tenant(tenant)
            .filter(branch_id=branch_id, agents__prints_nothing=False)
            .values_list("id", flat=True)
        )
    return _KotRouter(stations, printing)


def kot_gaps(tenant: Tenant) -> list[dict[str, Any]]:
    """Kitchens no printer is set for, in managed branches with KOT printing on (§ Section
    without a printer): ``{"section", "prints_on"}``. ``prints_on`` = the main kitchen's name
    when its printer takes the section's slips, "" when nothing prints them. ``section`` is
    "Main kitchen" when that one has no printer. Sections without a dish are left out."""
    if not printers_on(tenant) or not getattr(tenant, "print_kot_on_send", True):
        return []
    branch_ids = list(
        BranchPrintSettings.objects.for_tenant(tenant)
        .filter(routing_managed=True, branch__is_active=True)
        .order_by("branch__created_at")
        .values_list("branch_id", flat=True)
    )
    if not branch_ids:
        return []
    from apps.catalog.models import Category, MenuItem

    used = set(Category.objects.for_tenant(tenant).values_list("print_station", flat=True)) | set(
        MenuItem.objects.for_tenant(tenant).values_list("print_station", flat=True)
    )
    out: list[dict[str, Any]] = []
    for branch_id in branch_ids:
        router = _kot_router(tenant, branch_id)
        printing = router.printing or set()
        main = router.default_kitchen
        main_prints = main is not None and main.id in printing
        if not main_prints:
            out.append({"section": "Main kitchen", "prints_on": ""})
        for station in sorted(router.by_code.values(), key=lambda s: (s.sort_order, s.name)):
            if station.is_receipt or station.is_default_kitchen or station.id in printing:
                continue
            if station.code in used:
                out.append({"section": station.name, "prints_on": main.name if main_prints else ""})
    return out


def _with_menu(lines: Iterable[OrderLine]) -> dict:
    ids = [line.id for line in lines]
    return {
        line.id: line
        for line in OrderLine.objects.filter(pk__in=ids).select_related("menu_item__category")
    }


def route_kot_lines(
    tenant: Tenant, order: Order, lines: list[OrderLine]
) -> list[tuple[PrintStation | None, list[OrderLine]]]:
    """Group ``lines`` (order kept) by station. No stations → one unrouted group."""
    router = _kot_router(tenant, _branch_id(tenant, order=order))
    if not router.active:
        return [(None, list(lines))]
    fresh = _with_menu(lines)
    groups: dict = {}
    for line in lines:
        station = router.station_for(fresh.get(line.id, line))
        key = station.id if station else None
        groups.setdefault(key, (station, []))[1].append(line)
    return sorted(
        groups.values(),
        key=lambda g: (g[0] is None, g[0].sort_order if g[0] else 0, g[0].name if g[0] else ""),
    )


def enqueue_bill_if_enabled(*, tenant: Tenant, invoice: Invoice) -> PrintJob | None:
    """BILL slip on the receipt station. None when bills are off, or (managed routing) when
    the branch has no Bills printer, or Printers is switched off."""
    if not printers_on(tenant) or not getattr(tenant, "print_bill_on_close", True):
        return None
    branch_id = _branch_id(tenant, invoice=invoice)
    station = receipt_station(tenant, branch_id)
    if managed_skip(tenant, branch_id, station):
        return None
    from apps.billing.receipt import build_receipt

    payload = build_receipt(tenant=tenant, invoice=invoice)
    order = invoice.orders.order_by("-created_at").first()
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.BILL,
        payload=payload,
        invoice=invoice,
        order=order,
        station=station,
    )


def enqueue_pre_bill_if_enabled(
    *, tenant: Tenant, invoice: Invoice, order: Order | None = None
) -> PrintJob | None:
    """PRE-BILL slip of an OPEN bill on the receipt station: quick bill "Print bill · pay
    later" (quick-bill.md). Same gates as ``enqueue_bill_if_enabled``. The payload is
    ``build_receipt`` of the open bill (``document_title`` PRE-BILL, ``is_provisional:
    true``, UPI QR, never the ``OPEN-…`` number on the agent).

    Never the bill's original (receipt.md): the job is linked to the **order only**, not the
    invoice, so ``agent_issued_bill_original`` / ``claim_bill_original_from_agents`` never see
    it and the tax invoice printed at close is still the ORIGINAL. ``_holds_original`` also
    ignores pre-bill payloads, in case one is ever linked to its invoice.

    The payload's ``invoice_id`` names the open bill, so the app's ``printed`` ack can set
    that bill's pre-bill marker (``mark_pre_bill_from_job``) — queueing alone never does."""
    if invoice.status != Invoice.Status.OPEN:
        return None
    if not printers_on(tenant) or not getattr(tenant, "print_bill_on_close", True):
        return None
    branch_id = _branch_id(tenant, order=order, invoice=invoice)
    station = receipt_station(tenant, branch_id)
    if managed_skip(tenant, branch_id, station):
        return None
    from apps.billing.receipt import build_receipt

    payload = build_receipt(tenant=tenant, invoice=invoice)
    payload["invoice_id"] = str(invoice.id)
    if order is None:
        order = invoice.orders.order_by("-created_at").first()
    jobs = [
        # Superadmin's pre-bill copies (§ Copies): that many identical slips, one job each, so
        # every print app version prints them alike. The first job is the one callers report.
        enqueue_print_job(
            tenant=tenant,
            kind=PrintJob.Kind.BILL,
            payload=payload,
            invoice=None,
            order=order,
            station=station,
        )
        for _ in range(pre_bill_copies(tenant))
    ]
    return jobs[0]


def _local_time(tenant: Tenant, dt: datetime | None, fmt: str) -> str:
    if dt is None:
        return ""
    from zoneinfo import ZoneInfo

    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return dt.astimezone(tz).strftime(fmt)


def _qty(value) -> str:
    """'1.000' -> '1', '0.500' -> '0.5' (display only)."""
    d = Decimal(value).normalize()
    return f"{d:f}"


KOT_NEW = "new"
KOT_ADDON = "addon"
KOT_CANCEL = "cancel"
KOT_MAX_MODIFIERS = 12  # print-jobs.md / modifiers.md
KOT_MODIFIER_MAX_LEN = 40
_FIRED = (OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED)


def _kot_note(line: OrderLine) -> str:
    """Line kitchen note for KOT / ADD-ON / CANCEL / move slips, ≤ ``KITCHEN_NOTE_MAX``."""
    return (getattr(line, "kitchen_note", "") or "")[:KITCHEN_NOTE_MAX]


#: ``station_name`` of supplier slips (printed big at the top, print-jobs.md § Supplier printer).
SUPPLIER_NAME = "Supplier"
SUPPLIER_ADDON_NAME = "Supplier - new items"
SUPPLIER_FULL_NAME = "Supplier - full order"
#: Shop choices (§ Supplier printer → Shop choices).
SUPPLIER_FULL_ORDER = "full_order"
SUPPLIER_NEW_MARK = " (NEW)"


def _move_line(line: OrderLine) -> dict:
    """One line of a KOT / KOT_MOVE payload."""
    return {
        "name": line.name_snapshot,
        "quantity": _qty(line.quantity),
        "seat": getattr(line, "seat", "") or "",
        # ≤ 80 (kitchen-notes.md); agents < 0.5.0 print the first 40.
        "kitchen_note": _kot_note(line),
        # Option names (≤12 × 40 chars); agent ≥ 0.5.0 prints "  + Name".
        "modifiers": modifier_names(
            getattr(line, "modifiers", None),
            max_items=KOT_MAX_MODIFIERS,
            max_len=KOT_MODIFIER_MAX_LEN,
        ),
    }


def _kot_line(line: OrderLine, *, cancelled: bool) -> dict:
    return {**_move_line(line), "cancelled": cancelled}


#: ``supplier_cancel``: cancels print in the kitchens only.
SUPPLIER_CANCEL_NONE = "none"


def supplier_choices(tenant: Tenant, branch_id) -> tuple[str, str]:
    """``(supplier_addon, supplier_cancel)`` of the branch (§ Supplier printer → Shop choices)."""
    row = (
        BranchPrintSettings.objects.for_tenant(tenant)
        .filter(branch_id=branch_id)
        .only("supplier_addon", "supplier_cancel")
        .first()
        if branch_id
        else None
    )
    if row is None:
        return "new_items", "small"
    return row.supplier_addon, row.supplier_cancel


def _full_order_rows(order: Order, lines: list[OrderLine], *, cancelled: bool) -> list[dict]:
    """A ``full_order`` supplier slip: every line of the order still fired, in send order.
    Add-on: this send's lines last, marked `` (NEW)``. Cancel: this cancel's lines crossed
    (``cancelled``) right after what is left of them (a part removal). [] when a cancel leaves
    nothing (the caller prints the small cancel slip)."""
    ids = {line.id for line in lines}
    fired = order.lines.filter(status__in=_FIRED).order_by("created_at", "id")
    if cancelled:
        kept = list(fired)
        if not kept:
            return []
        rows = [(line, False) for line in kept] + [(line, True) for line in lines]
        rows.sort(key=lambda r: (r[0].created_at, str(r[0].id), r[1]))
        return [_kot_line(line, cancelled=crossed) for line, crossed in rows]
    kept = {line.id: line.kept_quantity for line in lines if getattr(line, "kept_quantity", None)}
    out = []
    for line in fired:
        if line.id in kept:  # "+" on a sent dish: the plates sent before, then (NEW)
            line.quantity = kept[line.id]
        elif line.id in ids:
            continue
        out.append(_kot_line(line, cancelled=False))
    for line in lines:
        row = _kot_line(line, cancelled=False)
        row["name"] = f"{row['name']}{SUPPLIER_NEW_MARK}"
        out.append(row)
    return out


def token_payload(order: Order | None) -> dict:
    """``token_number`` / ``token_label`` for KOT-family, move and bill payloads
    (takeaway-tokens.md): set only while the order is takeaway (no table); an order shifted
    onto a table prints no token. Agent ≥ 0.5.0 prints ``TOKEN 23`` in double size.
    ``parcel_name`` / ``parcel_phone`` (§ Parcel contact): the order's customer, whatever its
    table ("" when none); print app 1.2.9 prints them under the token."""
    from apps.orders.contact import contact_payload

    contact = contact_payload(order)
    if order is None or not order.shows_token:
        return {"token_number": None, "token_label": "", **contact}
    return {"token_number": int(order.token_number), "token_label": order.token_label, **contact}


def _next_kot_seq(station_prior) -> int:
    """Reprinted copies do not use up a number: the kitchen never looks for a missing KOT."""
    return station_prior.exclude(payload__has_key="reprint_of").count() + 1


def enqueue_kot_jobs(
    *,
    tenant: Tenant,
    order: Order,
    lines: list[OrderLine],
    kot_type: str | None = None,
    reason: str = "",
) -> list[PrintJob]:
    """One KOT job per station with only that station's lines (print-jobs.md § KOT).

    ``kot_type`` None = auto, per station: ``addon`` when that station already received a
    non-cancel KOT for this order or holds earlier fired lines of it, else ``new``.
    ``cancel`` prints voided fired lines struck with a negative qty. A shop without
    stations gets exactly one unrouted job (the pre-station behaviour). Managed routing
    drops the groups of stations no printer is set for. Then each supplier printer of the
    branch gets one slip with every line (§ Supplier printer). Nothing while Printers is off.
    """
    if not printers_on(tenant) or not getattr(tenant, "print_kot_on_send", True):
        return []
    if not lines:
        return []
    groups = _printable_groups(tenant, order, route_kot_lines(tenant, order, lines))
    suppliers = supplier_stations(
        tenant, _branch_id(tenant, order=order), sides=[order_sides(order)]
    )
    if not groups and not suppliers:
        return []
    prior = PrintJob.objects.for_tenant(tenant).filter(order=order, kind=PrintJob.Kind.KOT)
    fired_keys: set | None = None
    other_fired: list[OrderLine] = []
    if kot_type is None:
        ids = [line.id for line in lines]
        other_fired = list(order.lines.exclude(id__in=ids).filter(status__in=_FIRED))
        if other_fired:
            router = _kot_router(tenant, _branch_id(tenant, order=order))
            fresh = _with_menu(other_fired)
            fired_keys = set()
            for line in other_fired:
                st = router.station_for(fresh.get(line.id, line))
                fired_keys.add(st.id if st else None)
        else:
            fired_keys = set()

    cancelled = kot_type == KOT_CANCEL
    now = timezone.now()
    base = {
        "order_number": order.number,
        "table_label": order.table_label or "Takeaway",
        **token_payload(order),
        "sent_at": now,
        "sent_at_local": _local_time(tenant, now, "%I:%M %p"),
        "reason": (reason or "")[:120] if cancelled else "",
    }
    jobs: list[PrintJob] = []
    for station, group in groups:
        key = station.id if station else None
        station_prior = prior.filter(station=station) if station else prior.filter(
            station__isnull=True
        )
        this_type = kot_type
        if this_type is None:
            fired_before = key in (fired_keys or set()) or any(
                (job.payload or {}).get("kot_type") != KOT_CANCEL
                for job in station_prior.only("payload")
            )
            this_type = KOT_ADDON if fired_before else KOT_NEW
        payload = {
            **base,
            "kot_type": this_type,
            "is_addon": this_type == KOT_ADDON,
            "kot_seq": _next_kot_seq(station_prior),
            "station_code": station.code if station else "",
            "station_name": station.name if station else "",
            "lines": [_kot_line(line, cancelled=cancelled) for line in group],
        }
        jobs.append(
            enqueue_print_job(
                tenant=tenant,
                kind=PrintJob.Kind.KOT,
                payload=payload,
                order=order,
                station=station,
            )
        )
    # Supplier printers: every line of this send on one slip each (§ Supplier printer); the
    # shop may want the full order again on add-ons / cancels (§ Shop choices).
    addon_choice, cancel_choice = (
        supplier_choices(tenant, suppliers[0].branch_id) if suppliers else ("", "")
    )
    if cancelled and cancel_choice == SUPPLIER_CANCEL_NONE:
        # Only what no kitchen printed, so a cancel always reaches someone.
        told = {line.id for _station, group in groups for line in group}
        lines = [line for line in lines if line.id not in told]
        if not lines:
            suppliers = []
    for station in suppliers:
        station_prior = prior.filter(station=station)
        this_type = kot_type
        if this_type is None:
            fired_before = bool(other_fired) or any(
                (job.payload or {}).get("kot_type") != KOT_CANCEL
                for job in station_prior.only("payload")
            )
            this_type = KOT_ADDON if fired_before else KOT_NEW
        full_rows: list[dict] = []
        if (this_type == KOT_ADDON and addon_choice == SUPPLIER_FULL_ORDER) or (
            cancelled and cancel_choice == SUPPLIER_FULL_ORDER
        ):
            full_rows = _full_order_rows(order, lines, cancelled=cancelled)
        if full_rows:
            payload = {
                **base,
                # "new": no ADD-ON / CANCEL banner; the crossed rows say what came off.
                "kot_type": KOT_NEW,
                "is_addon": False,
                "kot_seq": _next_kot_seq(station_prior),
                "station_code": station.code,
                "station_name": SUPPLIER_FULL_NAME,
                "supplier": True,
                "full_order": True,
                "lines": full_rows,
            }
        else:
            payload = {
                **base,
                "kot_type": this_type,
                "is_addon": this_type == KOT_ADDON,
                "kot_seq": _next_kot_seq(station_prior),
                "station_code": station.code,
                "station_name": SUPPLIER_ADDON_NAME if this_type == KOT_ADDON else SUPPLIER_NAME,
                "supplier": True,
                "lines": [_kot_line(line, cancelled=cancelled) for line in lines],
            }
        jobs.append(
            enqueue_print_job(
                tenant=tenant,
                kind=PrintJob.Kind.KOT,
                payload=payload,
                order=order,
                station=station,
            )
        )
    return jobs


def enqueue_kot_if_enabled(
    *,
    tenant: Tenant,
    order: Order,
    lines: list[OrderLine],
    kot_type: str | None = None,
    reason: str = "",
) -> PrintJob | None:
    """KOT slip(s), split per station. Returns the first job (back-compat); see
    ``enqueue_kot_jobs`` for all of them."""
    jobs = enqueue_kot_jobs(
        tenant=tenant, order=order, lines=lines, kot_type=kot_type, reason=reason
    )
    return jobs[0] if jobs else None


def enqueue_cancel_kot_if_fired(
    *, tenant: Tenant, order: Order, lines: list[OrderLine], was_status: dict | None = None,
    reason: str = "",
) -> PrintJob | None:
    """CANCEL KOT for lines the kitchen already received (``was_status``: id -> old status)."""
    was_status = was_status or {}
    fired = [ln for ln in lines if was_status.get(ln.id, ln.status) in _FIRED]
    if not fired:
        return None
    return enqueue_kot_if_enabled(
        tenant=tenant, order=order, lines=fired, kot_type=KOT_CANCEL, reason=reason
    )


#: Fired lines the kitchen still has to deliver — a table move slip lists only these.
_TO_DELIVER = (OrderLine.Status.PREPARING, OrderLine.Status.READY)


def enqueue_kot_move_jobs(
    *,
    tenant: Tenant,
    order: Order,
    lines: list[OrderLine],
    from_table: str,
    to_table: str,
    order_number: str | None = None,
    to_order_number: str | None = None,
    from_table_ids: Iterable | None = None,
) -> list[PrintJob]:
    """Table move slip(s): one ``kot_move`` job per station that holds a moved line still
    to deliver (``preparing`` / ``ready``), same routing as KOTs (table-moves.md § Printing).
    Supplier printers that take the new side or the old one (``from_table_ids``: the tables
    the lines left, [] = takeaway) get every moved line (§ Supplier printer).

    ``order`` = the order the lines now belong to (routing branch + job link).
    ``order_number`` = the ticket the kitchen is cooking from (defaults to ``order``'s).
    Nothing when ``print_kot_on_send`` is off, no line is still to deliver, or the label
    did not change, or Printers is off. Never a ``kot`` job: agents < 0.5.0 would print it
    as a NEW KOT.
    """
    if not printers_on(tenant) or not getattr(tenant, "print_kot_on_send", True):
        return []
    from_table = (from_table or "").strip() or "Takeaway"
    to_table = (to_table or "").strip() or "Takeaway"
    if from_table == to_table:
        return []
    lines = [line for line in lines if line.status in _TO_DELIVER]
    if not lines:
        return []
    now = timezone.now()
    number = order_number or order.number
    groups = _printable_groups(tenant, order, route_kot_lines(tenant, order, lines))
    # Supplier printers get every moved line on one slip (§ Supplier printer).
    sides = [order_sides(order)]
    if from_table_ids is not None:
        sides.append(set(from_table_ids))
    groups += [
        (station, lines, True)
        for station in supplier_stations(tenant, _branch_id(tenant, order=order), sides=sides)
    ]
    jobs: list[PrintJob] = []
    for station, group, *supplier in groups:
        payload = {
            "order_number": number,
            "from_table": from_table,
            "to_table": to_table,
            # The order the lines are on now: no token once it sits at a table.
            **token_payload(order),
            "sent_at": now,
            "sent_at_local": _local_time(tenant, now, "%I:%M %p"),
            "station_code": station.code if station else "",
            "station_name": station.name if station else "",
            "lines": [_move_line(line) for line in group],
        }
        if supplier:
            payload["station_name"] = SUPPLIER_NAME
            payload["supplier"] = True
        if to_order_number and to_order_number != number:
            payload["to_order_number"] = to_order_number
        jobs.append(
            enqueue_print_job(
                tenant=tenant,
                kind=PrintJob.Kind.KOT_MOVE,
                payload=payload,
                order=order,
                station=station,
            )
        )
    return jobs


def enqueue_credit_note_if_enabled(*, tenant: Tenant, note) -> PrintJob | None:
    """Credit note slip on the bill printer (same switches as bills)."""
    if not printers_on(tenant) or not getattr(tenant, "print_bill_on_close", True):
        return None
    branch_id = _branch_id(tenant, invoice=note.invoice)
    station = receipt_station(tenant, branch_id)
    if managed_skip(tenant, branch_id, station):
        return None
    from apps.fiscal.receipt import build_credit_note_receipt

    payload = build_credit_note_receipt(note)
    payload.setdefault("timezone", tenant.timezone or "Asia/Kolkata")
    payload.setdefault(
        "issued_at_local", _local_time(tenant, note.issued_at, "%d-%m-%Y %I:%M %p")
    )
    payload.setdefault("shop_name", tenant.name)
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.CREDIT_NOTE,
        payload=payload,
        invoice=note.invoice,
        station=station,
    )


def enqueue_z_report_if_enabled(*, tenant: Tenant, z_report) -> PrintJob | None:
    """Z report slip at day close (payload = the immutable ``ZReport.snapshot``)."""
    if not printers_on(tenant) or not getattr(tenant, "print_bill_on_close", True):
        return None
    branch_id = _branch_id(tenant, branch_id=getattr(z_report, "branch_id", None))
    station = receipt_station(tenant, branch_id)
    if managed_skip(tenant, branch_id, station):
        return None
    payload = dict(z_report.snapshot or {})
    session = payload.get("session") or {}
    close = payload.get("close") or {}
    fmt = "%d-%m-%Y %I:%M %p"

    def _loc(iso):
        if not iso:
            return ""
        return _local_time(tenant, datetime.fromisoformat(str(iso)), fmt)

    # Printer-ready local times (agent need not ship tz data).
    payload["local_times"] = {
        "opened_at": _loc(session.get("opened_at")),
        "period_end": _loc(session.get("period_end")),
        "closed_at": _loc(close.get("closed_at")),
        "generated_at": _loc(payload.get("generated_at")),
    }
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.Z_REPORT,
        payload=z_paper_payload(payload),
        station=station,
    )


def z_paper_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """The Z slip as print apps up to 1.2.7 can print it (expenses.md § Day close effect).

    Those apps know nothing of expenses: cash expenses are folded into the pay-out lines they
    already print (``cash.pay_outs`` + one ``cash_movements`` pay-out row per cash expense),
    so the paper adds up on every version. The stored snapshot is never changed."""
    cash = payload.get("cash")
    if not isinstance(cash, dict):
        return payload
    try:
        expenses_cash = Decimal(str(cash.get("expenses_cash") or "0"))
        pay_outs = Decimal(str(cash.get("pay_outs") or "0"))
    except Exception:  # noqa: BLE001 - a malformed snapshot prints as it is
        return payload
    if expenses_cash <= 0:
        return payload
    rows = [
        {
            "kind": "pay_out",
            "amount": row.get("amount"),
            "reason": f"Expense {row.get('number', '')} {row.get('type', '')}".strip(),
            "by": row.get("by", ""),
            "at": row.get("at", ""),
        }
        for row in (payload.get("expense_rows") or [])
        if isinstance(row, dict) and row.get("method") == "cash"
    ]
    return {
        **payload,
        "cash": {
            **cash,
            "pay_outs": str((pay_outs + expenses_cash).quantize(Decimal("0.01"))),
            "pay_outs_include_expenses": True,
        },
        "cash_movements": [*(payload.get("cash_movements") or []), *rows],
    }


# --- expense voucher (expenses.md § Voucher slip) -----------------------------------

#: First print app that renders ``expense_voucher`` (lists it in ``kinds=``).
EXPENSE_VOUCHER_AGENT_VERSION = (1, 2, 8)
VOUCHER_QUEUED = "queued"
VOUCHER_BROWSER = "browser"
VOUCHER_OFF = "off"
VOUCHER_PRINTERS_OFF = "printers_off"
VOUCHER_NO_PRINTER = "no_bill_printer"
VOUCHER_APP_TOO_OLD = "print_app_too_old"


def agent_version_tuple(value: str) -> tuple[int, int, int] | None:
    """'1.2.8' / 'v1.2' / '1.2.8-beta' → (1, 2, 8); unparseable → None."""
    parts: list[int] = []
    for chunk in (value or "").strip().lstrip("vV").split(".")[:3]:
        digits = ""
        for ch in chunk:
            if not ch.isdigit():
                break
            digits += ch
        if not digits:
            break
        parts.append(int(digits))
    if not parts:
        return None
    return tuple((parts + [0, 0, 0])[:3])  # type: ignore[return-value]


def bill_printer_agents(tenant: Tenant, branch_id) -> list[PrintAgent]:
    """The print apps that would take a job routed to the branch's Bills station (same rules
    as ``agent_routing_q``): the apps serving that station, else (no station, or nobody serves
    it, unmanaged) the catch-all apps with no station of their own."""
    station = receipt_station(tenant, branch_id)
    agents = list(
        PrintAgent.objects.for_tenant(tenant).filter(prints_nothing=False).prefetch_related("stations")
    )
    if station is not None:
        serving = [a for a in agents if any(s.id == station.id for s in effective_stations(a))]
        if serving:
            return serving
    if branch_routing_managed(tenant, branch_id):
        return []
    return [a for a in agents if not effective_stations(a)]


def expense_voucher_route(tenant: Tenant, branch_id) -> tuple[str, str | None]:
    """``(status, reason)`` for a voucher slip on the branch's bill printer, switch aside:
    ``queued`` / None when a print app ≥ 1.2.8 takes the branch's bills, else ``browser`` with
    ``printers_off`` | ``no_bill_printer`` | ``print_app_too_old``."""
    if not printers_on(tenant):
        return VOUCHER_BROWSER, VOUCHER_PRINTERS_OFF
    agents = bill_printer_agents(tenant, branch_id)
    if not agents:
        return VOUCHER_BROWSER, VOUCHER_NO_PRINTER
    if not any(
        (v := agent_version_tuple(a.agent_version)) is not None and v >= EXPENSE_VOUCHER_AGENT_VERSION
        for a in agents
    ):
        return VOUCHER_BROWSER, VOUCHER_APP_TOO_OLD
    return VOUCHER_QUEUED, None


def enqueue_expense_voucher(
    *, tenant: Tenant, branch_id, payload: dict[str, Any], client_uuid: UUID | None = None
) -> tuple[PrintJob | None, str, str | None]:
    """Queue the voucher slip when a print app can print it: ``(job, status, reason)``."""
    status, reason = expense_voucher_route(tenant, branch_id)
    if status != VOUCHER_QUEUED:
        return None, status, reason
    job = enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.EXPENSE_VOUCHER,
        payload=payload,
        client_uuid=client_uuid,
        station=receipt_station(tenant, branch_id),
    )
    return job, VOUCHER_QUEUED, None


# --- sales statement on the bill printer (reporting.md § Print on bill printer) -------

#: First print app that renders ``sales_statement`` (lists it in ``kinds=``).
SALES_STATEMENT_AGENT_VERSION = (1, 3, 0)


def bill_slip_route(tenant: Tenant, branch_id, min_version: tuple[int, int, int]) -> tuple[str, str | None]:
    """``(status, reason)`` for a slip only newer print apps know, on the branch's bill printer:
    ``queued`` / None, else ``browser`` with ``printers_off`` | ``no_bill_printer`` |
    ``print_app_too_old``."""
    if not printers_on(tenant):
        return VOUCHER_BROWSER, VOUCHER_PRINTERS_OFF
    agents = bill_printer_agents(tenant, branch_id)
    if not agents:
        return VOUCHER_BROWSER, VOUCHER_NO_PRINTER
    if not any(
        (v := agent_version_tuple(a.agent_version)) is not None and v >= min_version for a in agents
    ):
        return VOUCHER_BROWSER, VOUCHER_APP_TOO_OLD
    return VOUCHER_QUEUED, None


def enqueue_sales_statement(
    *, tenant: Tenant, branch_id, payload: dict[str, Any]
) -> tuple[PrintJob | None, str, str | None]:
    """Queue the printed sales statement when a print app >= 1.3.0 takes the branch's bills."""
    status, reason = bill_slip_route(tenant, branch_id, SALES_STATEMENT_AGENT_VERSION)
    if status != VOUCHER_QUEUED:
        return None, status, reason
    job = enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.SALES_STATEMENT,
        payload=payload,
        station=receipt_station(tenant, branch_id),
    )
    return job, VOUCHER_QUEUED, None


# --- cash drawer --------------------------------------------------------------

def branch_print_settings(tenant: Tenant, branch_id) -> BranchPrintSettings:
    """Saved row or an unsaved default (drawer off)."""
    row = None
    if branch_id:
        row = (
            BranchPrintSettings.objects.for_tenant(tenant).filter(branch_id=branch_id).first()
        )
    return row or BranchPrintSettings(tenant=tenant, branch_id=branch_id)


def _staff_name(user) -> str:
    return (getattr(user, "login_name", "") or "")[:64] if user is not None else ""


def enqueue_drawer_kick(
    *,
    tenant: Tenant,
    branch_id=None,
    reason: str,
    note: str = "",
    by: str = "",
    invoice: Invoice | None = None,
    amount: Decimal | None = None,
    client_uuid: UUID | None = None,
) -> PrintJob | None:
    """ESC p pulse on the branch receipt printer. None when Printers or the branch drawer is
    off, or (managed routing) when no printer holds the branch's Bills."""
    if not printers_on(tenant):
        return None
    branch_id = _branch_id(tenant, invoice=invoice, branch_id=branch_id)
    settings = branch_print_settings(tenant, branch_id)
    if not settings.cash_drawer_enabled:
        return None
    station = receipt_station(tenant, branch_id)
    if settings.routing_managed and not station_has_printer(station):
        return None
    now = timezone.now()
    payload = {
        "reason": reason,
        "pin": 1 if settings.drawer_pin == 1 else 0,
        "pulse_on_ms": DRAWER_PULSE_ON_MS,
        "pulse_off_ms": DRAWER_PULSE_OFF_MS,
        "invoice_number": invoice.number if invoice is not None else "",
        "amount": str(amount) if amount is not None else "",
        "note": (note or "")[:120],
        "by": by,
        "at_local": _local_time(tenant, now, "%I:%M %p"),
    }
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.DRAWER_KICK,
        payload=payload,
        invoice=invoice,
        client_uuid=client_uuid,
        station=station,
    )


def enqueue_drawer_kick_for_payment(*, request, invoice: Invoice, payment) -> PrintJob | None:
    """Auto kick after a *live* cash payment (not an idempotent or outbox replay)."""
    if payment is None or getattr(payment, "replayed", False):
        return None
    if (payment.method or "").lower() != "cash":
        return None
    if str(request.META.get(OFFLINE_REPLAY_HEADER, "")).strip().lower() in ("1", "true", "yes"):
        return None
    tenant = getattr(request, "tenant", None) or invoice.tenant
    return enqueue_drawer_kick(
        tenant=tenant,
        reason="cash_payment",
        by=_staff_name(getattr(request, "user", None)),
        invoice=invoice,
        amount=payment.amount,
        client_uuid=uuid.uuid5(_DRAWER_UUID_NS, f"payment:{payment.id}"),
    )


def open_cash_drawer(*, tenant: Tenant, branch_id=None, reason: str, user=None) -> PrintJob:
    """Manual "no sale" open. Caller checks manager approval and writes the audit row."""
    branch_id = _branch_id(tenant, branch_id=branch_id)
    if not branch_print_settings(tenant, branch_id).cash_drawer_enabled:
        raise CashDrawerDisabled("The cash drawer is turned off for this branch.")
    job = enqueue_drawer_kick(
        tenant=tenant,
        branch_id=branch_id,
        reason="no_sale",
        note=reason,
        by=_staff_name(user),
    )
    if job is None:  # managed routing: the drawer's Bills printer was removed
        raise CashDrawerDisabled("No printer is set up for the cash drawer in this branch.")
    return job


# --- receipt original (billing.controls) ---------------------------------------

def _is_original_payload(payload) -> bool:
    return not bool((payload or {}).get("is_duplicate"))


def _is_pre_bill_payload(payload) -> bool:
    """A PRE-BILL of an open bill (``build_receipt``: ``is_provisional`` while open). Not a
    tax document, so it is never the bill's original (quick-bill.md, receipt.md)."""
    return bool((payload or {}).get("is_provisional"))


def _holds_original(job: PrintJob) -> bool:
    """An agent printed, holds, or may have printed the clean original of this bill.
    A pre-bill slip never counts, whatever its status."""
    if _is_pre_bill_payload(job.payload):
        return False
    if job.status == PrintJob.Status.PRINTED:
        return True
    if not _is_original_payload(job.payload):
        return False
    if job.status == PrintJob.Status.PRINTING:
        return True
    # Claimed, then timed out without an ack: the slip may have printed.
    return job.status == PrintJob.Status.FAILED and job.claimed_at is not None


def agent_issued_bill_original(*, tenant_id, invoice_id) -> bool:
    """Read-only. pending / unclaimed failed jobs do not count (receipt.md)."""
    jobs = PrintJob.objects.filter(
        tenant_id=tenant_id, invoice_id=invoice_id, kind=PrintJob.Kind.BILL
    ).only("status", "payload", "claimed_at")
    return any(_holds_original(job) for job in jobs)


def claim_bill_original_from_agents(*, tenant_id, invoice_id) -> bool:
    """
    Call inside the transaction that holds the invoice row lock (web original claim).
    Locks the bill's BILL jobs (an agent poll claiming one either finished first and we
    see ``printing``, or skips the locked row). ``False`` → an agent holds/printed the
    original. ``True`` → none does; unprinted original jobs are rewritten to
    ``is_duplicate: true`` so a late agent print or a staff retry prints DUPLICATE.
    """
    jobs = list(
        PrintJob.objects.select_for_update()
        .filter(tenant_id=tenant_id, invoice_id=invoice_id, kind=PrintJob.Kind.BILL)
        .order_by("created_at")
    )
    if any(_holds_original(job) for job in jobs):
        return False
    for job in jobs:
        if _is_original_payload(job.payload) and not _is_pre_bill_payload(job.payload):
            job.payload = _as_duplicate(job.payload)
            job.save(update_fields=["payload", "updated_at"])
    return True


# --- ack / heartbeat ------------------------------------------------------------

@transaction.atomic
def ack_print_job(
    *,
    tenant: Tenant,
    job: PrintJob,
    status: str,
    error_message: str = "",
    device_label: str = "",
    paper_used_mm: int | None = None,
    route: str | None = None,
) -> PrintJob:
    """``paper_used_mm`` (agent 1.2.6) feeds the printer's roll counter on the first
    ``printed`` ack; ``route: backup`` (1.2.7) adds " (WiFi backup)" to ``device_label``; a
    first ``failed`` ack of a bill / credit note may queue a backup printer copy."""
    from apps.printjobs.printer_health import (
        feed_paper_counter,
        queue_backup_copy,
        with_route_suffix,
    )

    if job.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    # The backup copy is queued in the same transaction that marks the job failed, so the POS
    # never reads "failed" without its ``backup_job`` when a copy is due.
    with transaction.atomic():
        return _ack_print_job(
            tenant=tenant, job=job, status=status, error_message=error_message,
            device_label=device_label, paper_used_mm=paper_used_mm, route=route,
            feed_paper_counter=feed_paper_counter, queue_backup_copy=queue_backup_copy,
            with_route_suffix=with_route_suffix,
        )


def _ack_print_job(
    *, tenant, job, status, error_message, device_label, paper_used_mm, route,
    feed_paper_counter, queue_backup_copy, with_route_suffix,
) -> PrintJob:
    if status not in (
        PrintJob.Status.PRINTED,
        PrintJob.Status.FAILED,
        PrintJob.Status.CANCELLED,
        PrintJob.Status.PRINTING,
    ):
        raise ValueError("Invalid ack status")
    if job.status == PrintJob.Status.PRINTED and status != PrintJob.Status.PRINTED:
        # Printed is final (CAT 8): a late or repeated "printing" / "failed" / "cancelled"
        # arriving after "printed" must not turn a printed slip back into "not printed"
        # (that is what made people tap Retry and print the KOT twice). No-op, not an error,
        # so the print app does not keep resending it.
        return job
    newly_printed = status == PrintJob.Status.PRINTED and job.status != PrintJob.Status.PRINTED
    newly_failed = status == PrintJob.Status.FAILED and job.status != PrintJob.Status.FAILED
    job.status = status
    if error_message:
        job.error_message = error_message[:512]
    if device_label:
        job.device_label = device_label[:128]
    if status == PrintJob.Status.PRINTED and route == "backup":
        job.device_label = with_route_suffix(job.device_label, route)
    if newly_printed and paper_used_mm:
        job.paper_used_mm = int(paper_used_mm)
    if status == PrintJob.Status.PRINTED:
        job.printed_at = timezone.now()
    if status == PrintJob.Status.PRINTING and job.claimed_at is None:
        job.claimed_at = timezone.now()
    if status == PrintJob.Status.FAILED:
        job.claimed_at = None  # the agent says it did not print → claim released
    job.save(
        update_fields=[
            "status",
            "error_message",
            "device_label",
            "printed_at",
            "claimed_at",
            "paper_used_mm",
            "updated_at",
        ]
    )
    if newly_printed:
        mark_pre_bill_from_job(tenant=tenant, job=job)
        logo = job.payload.get("logo") if isinstance(job.payload, dict) else None
        if job.kind == PrintJob.Kind.BILL and isinstance(logo, dict) and logo.get("url"):
            from apps.printjobs.printer_health import forget_setup_ticks

            forget_setup_ticks(tenant.id)  # "Logo on bills" setup tick
        if job.paper_used_mm:
            feed_paper_counter(tenant=tenant, job=job, paper_used_mm=job.paper_used_mm)
    if newly_failed:
        queue_backup_copy(tenant=tenant, job=job)
    return job


def _pre_bill_invoice_id(job: PrintJob) -> str:
    """The open bill a pre-bill job is of (payload ``invoice_id``), "" for any other job."""
    if job.kind != PrintJob.Kind.BILL or not _is_pre_bill_payload(job.payload):
        return ""
    return str((job.payload or {}).get("invoice_id") or "")


def mark_pre_bill_from_job(*, tenant: Tenant, job: PrintJob) -> bool:
    """The print app printed a pre-bill: set its bill's pre-bill marker with the total the
    slip showed (quick-bill.md § Printing when a bill is paid). A bill closed or voided
    meanwhile is left alone (``mark_pre_bill_printed`` only touches open bills)."""
    from apps.billing.services import mark_pre_bill_printed

    invoice_id = _pre_bill_invoice_id(job)
    if not invoice_id:
        return False
    invoice = Invoice.objects.for_tenant(tenant).filter(pk=invoice_id).first()
    if invoice is None:
        return False
    try:
        shown = Decimal(str(job.payload.get("total")))
    except (ArithmeticError, ValueError, TypeError):
        shown = None
    return mark_pre_bill_printed(tenant=tenant, invoice=invoice, total=shown)


def pre_bill_on_its_way(*, tenant: Tenant, invoice: Invoice) -> bool:
    """A pre-bill slip of this bill is queued or printing (not timed out): the guest is about
    to hold it, so it counts as printed for the discard PIN (quick-bill.md)."""
    expire_stale_print_jobs(tenant=tenant)
    return (
        PrintJob.objects.for_tenant(tenant)
        .filter(
            kind=PrintJob.Kind.BILL,
            status__in=(PrintJob.Status.PENDING, PrintJob.Status.PRINTING),
            payload__invoice_id=str(invoice.id),
        )
        .exists()
    )


def _clean_codes(values) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        code = slugify(str(raw or ""))[:32]
        if code and code not in out:
            out.append(code)
    return out[:20]


PRINTER_ONLINE = "online"
PRINTER_OFFLINE = "offline"
PRINTER_UNKNOWN = "unknown"
PRINTER_STATUSES = (PRINTER_ONLINE, PRINTER_OFFLINE, PRINTER_UNKNOWN)
PRINTER_ERROR_MAX = 200


def normalize_printer_status(value: Any) -> str:
    """Heartbeat ``printer_status`` → online | offline | unknown (print-jobs.md § Printer status).

    Never rejects: blank / missing → ``online`` (agents < 0.6.0 never check the printer);
    any value outside the three → ``unknown``. Case-insensitive, trimmed.
    """
    if value is None:
        return PRINTER_ONLINE
    if not isinstance(value, str):
        return PRINTER_UNKNOWN
    value = value.strip().lower()
    if not value:
        return PRINTER_ONLINE
    return value if value in PRINTER_STATUSES else PRINTER_UNKNOWN


def agent_printer_error(agent: PrintAgent) -> str:
    """``meta.printer_error`` (≤ 200 chars) while the printer is offline, else ""."""
    if agent.printer_status != PRINTER_OFFLINE:
        return ""
    meta = agent.meta if isinstance(agent.meta, dict) else {}
    return str(meta.get("printer_error") or "")[:PRINTER_ERROR_MAX]


def printers_module_on_for_new_agent(*, tenant: Tenant, agent_id: str) -> bool:
    """A print app registering a new ``agent_id`` means the shop prints: switch the Printers
    module on so Admin → Printer is there to manage it (plan-modules.md § Auto-on).

    Only on a *new* agent row — once superadmin switches the module off, the shop's existing
    print apps never switch it back on. Audited ``plan.modules.auto_enable``.
    """
    from apps.audit.services import record_audit
    from apps.core.services import enable_tenant_feature

    if not enable_tenant_feature(tenant, PRINTERS_MODULE):
        return False
    record_audit(
        action="plan.modules.auto_enable",
        tenant=tenant,
        object_type="tenant",
        object_id=str(tenant.id),
        payload={"module": PRINTERS_MODULE, "agent_id": agent_id, "reason": "print_agent_registered"},
    )
    return True


def upsert_agent_heartbeat(
    *,
    tenant: Tenant,
    agent_id: str,
    device_label: str = "",
    transport: str = "",
    os_name: str = "",
    agent_version: str = "",
    printer_status: Any = PRINTER_ONLINE,
    meta: dict[str, Any] | None = None,
    stations: list[str] | None = None,
    branch_code: str | None = None,
) -> PrintAgent:
    agent_id = (agent_id or "").strip().lower()
    if not agent_id:
        raise ValueError("agent_id required")
    now = timezone.now()
    defaults: dict[str, Any] = {
        "device_label": (device_label or "")[:128],
        "transport": (transport or "")[:32],
        "os_name": (os_name or "")[:32],
        "agent_version": (agent_version or "")[:32],
        "printer_status": normalize_printer_status(printer_status),
        "meta": meta or {},
        "last_seen": now,
    }
    if stations is not None:
        defaults["declared_stations"] = _clean_codes(stations)
    if branch_code is not None:
        defaults["branch_code"] = slugify(branch_code)[:64]
    # One read of the row, then an UPDATE of only what changed (+ last_seen / updated_at):
    # call audit 2026-12-12 (print-jobs.md § Lighter heartbeat). Fields Superadmin sets
    # between beats (ticks, buzzer, roll) are never written back from a stale copy.
    agent = PrintAgent.objects.filter(tenant=tenant, agent_id=agent_id).first()
    created = False
    if agent is None:
        try:
            with transaction.atomic():
                agent = PrintAgent.objects.create(
                    tenant=tenant,
                    agent_id=agent_id,
                    **defaults,
                    # A new print app in a managed shop prints nothing until superadmin ticks.
                    prints_nothing=shop_routing_managed(tenant),
                )
            created = True
        except IntegrityError:  # the same app's other request registered it first
            agent = PrintAgent.objects.get(tenant=tenant, agent_id=agent_id)
    # § Paper low: the sensor before this heartbeat (out → ok/near_end = auto new roll).
    before_meta = None if created else agent.meta
    before_sensor = before_meta.get("paper_sensor") if isinstance(before_meta, dict) else None
    if not created:
        changed = [name for name, value in defaults.items() if getattr(agent, name) != value]
        for name in changed:
            setattr(agent, name, defaults[name])
        agent.save(update_fields=sorted({*changed, "last_seen", "updated_at"}))
    if created:
        printers_module_on_for_new_agent(tenant=tenant, agent_id=agent_id)
    from apps.printjobs.printer_health import sensor_changed

    sensor_changed(tenant=tenant, agent=agent, before=before_sensor)
    # Expire backlog while agent is alive so offline gaps don't dump later.
    expire_stale_print_jobs_now_and_then(tenant=tenant)
    return agent


def agent_is_online(agent: PrintAgent, *, now=None) -> bool:
    now = now or timezone.now()
    seen = [t for t in (agent.last_seen, agent.last_poll_at) if t]
    if not seen:
        return False
    return (now - max(seen)).total_seconds() <= ONLINE_WINDOW_SECONDS


def agents_summary(tenant: Tenant) -> dict[str, Any]:
    """Superadmin shop list: how many print apps, how many running, how many of those
    cannot reach their printer, and when any was last heard from (print-jobs.md § Ops)."""
    now = timezone.now()
    total = online = printer_issues = 0
    last_seen = None
    for agent in PrintAgent.objects.for_tenant(tenant).only(
        "last_seen", "last_poll_at", "printer_status"
    ):
        total += 1
        seen = max((t for t in (agent.last_seen, agent.last_poll_at) if t), default=None)
        if seen and (last_seen is None or seen > last_seen):
            last_seen = seen
        if agent_is_online(agent, now=now):
            online += 1
            if agent.printer_status != PRINTER_ONLINE:
                printer_issues += 1
    return {
        "total": total,
        "online": online,
        "printer_issues": printer_issues,
        "last_seen": last_seen.isoformat() if last_seen else None,
    }


def print_job_timeout_seconds(tenant: Tenant) -> int:
    raw = int(getattr(tenant, "print_job_timeout_seconds", None) or 5)
    return max(5, min(raw, 600))


def timeout_reason(tenant: Tenant, *, now=None) -> str:
    """Why no print app took a job in time, by the POS printer pill's rule (print-jobs.md
    § Timeout): "no print app" (none set up), "print app offline" (none of the apps that
    print is running), "printer offline[: <error>]" (a running app cannot reach its
    printer), else "" (the apps look fine; they just did not answer)."""
    now = now or timezone.now()
    agents = list(
        PrintAgent.objects.for_tenant(tenant)
        .filter(prints_nothing=False)
        .only("last_seen", "last_poll_at", "printer_status", "meta")
    )
    if not agents:
        return "no print app"
    live = [a for a in agents if agent_is_online(a, now=now)]
    if not live:
        return "print app offline"
    down = [a for a in live if a.printer_status == PRINTER_OFFLINE]
    if down:
        error = agent_printer_error(down[0])
        return f"printer offline: {error}" if error else "printer offline"
    return ""


#: Hot reads (POS "printed?" check every 1.5 s, heartbeat every 10 s) sweep at most this often
#: per shop (print-jobs.md § Timeout). Shop timeouts are >= 5 s, so a slip turns "not printed"
#: at most this much later. Money paths (claim, pre-bill check, print on request) always sweep.
SWEEP_EVERY_SECONDS = 2


def expire_stale_print_jobs_now_and_then(*, tenant: Tenant) -> int:
    """``expire_stale_print_jobs`` unless this shop was swept in the last
    ``SWEEP_EVERY_SECONDS`` (one Redis add). The cache down → sweep as before."""
    try:
        if not cache.add(f"mm:pj:sweep:{tenant.id}", 1, SWEEP_EVERY_SECONDS):
            return 0
    except Exception:  # the cache must never stop a timeout
        pass
    return expire_stale_print_jobs(tenant=tenant)


def expire_stale_print_jobs(*, tenant: Tenant) -> int:
    """
    Auto-fail pending jobs past the shop timeout so a returning agent only sees fresh
    work (not a backlog dump). Claimed (printing) jobs get ``PRINTING_GRACE_SECONDS``
    from the claim; unclaimed legacy printing rows keep the queued_at rule. A timed-out
    job's message ends with ``timeout_reason`` in brackets when it is known.
    """
    seconds = print_job_timeout_seconds(tenant)
    now = timezone.now()
    cutoff = now - timedelta(seconds=seconds)
    grace = max(seconds, PRINTING_GRACE_SECONDS)
    base = PrintJob.objects.for_tenant(tenant)
    stale = base.filter(
        Q(status=PrintJob.Status.PENDING, queued_at__lt=cutoff)
        | Q(status=PrintJob.Status.PRINTING, claimed_at__isnull=True, queued_at__lt=cutoff)
    )
    with transaction.atomic():
        # Failed + backup copy in one transaction (§ 4. Backup printer).
        return _expire_stale(tenant=tenant, base=base, stale=stale, now=now, seconds=seconds, grace=grace)


def _expire_stale(*, tenant, base, stale, now, seconds, grace) -> int:
    waiting = 0
    backup_ids: list = []
    if stale.exists():
        # § 4. Backup printer: bills / credit notes no app took get one copy on the backup.
        backup_ids = list(
            stale.filter(
                kind__in=(PrintJob.Kind.BILL, PrintJob.Kind.CREDIT_NOTE), backup_of__isnull=True
            ).values_list("id", flat=True)
        )
        reason = timeout_reason(tenant, now=now)
        message = f"Timed out after {seconds}s waiting for printer"
        waiting = stale.update(
            status=PrintJob.Status.FAILED,
            error_message=(f"{message} ({reason})" if reason else message)[:512],
            updated_at=now,
        )
    stuck = base.filter(
        status=PrintJob.Status.PRINTING,
        claimed_at__lt=now - timedelta(seconds=grace),
    ).update(
        status=PrintJob.Status.FAILED,
        error_message=f"No reply from print agent {grace}s after it took the job"[:512],
        updated_at=now,
    )
    if backup_ids:
        from apps.printjobs.printer_health import queue_backup_copy

        for job in base.filter(pk__in=backup_ids, status=PrintJob.Status.FAILED):
            queue_backup_copy(tenant=tenant, job=job)
    return waiting + stuck


# --- agent poll: routing + claim ----------------------------------------------

def touch_agent_poll(
    *,
    tenant: Tenant,
    agent_id: str,
    stations: list[str] | None = None,
    branch_code: str | None = None,
) -> PrintAgent:
    """Station-aware poll (agent >= 0.4.0): record ``last_poll_at`` + declared routing."""
    agent_id = slugify(agent_id or "")[:64]
    if not agent_id:
        raise ValueError("agent_id required")
    created = False
    agent = PrintAgent.objects.filter(tenant=tenant, agent_id=agent_id).first()
    if agent is None:
        try:
            with transaction.atomic():
                agent, created = PrintAgent.objects.get_or_create(
                    tenant=tenant,
                    agent_id=agent_id,
                    # New print app in a managed shop: prints nothing until superadmin ticks.
                    defaults={"prints_nothing": shop_routing_managed(tenant)},
                )
        except IntegrityError:  # first poll racing the first heartbeat
            agent = PrintAgent.objects.get(tenant=tenant, agent_id=agent_id)
    if created:
        printers_module_on_for_new_agent(tenant=tenant, agent_id=agent_id)
    agent.last_poll_at = timezone.now()
    fields = ["last_poll_at", "updated_at"]
    if stations is not None:
        agent.declared_stations = _clean_codes(stations)
        fields.append("declared_stations")
    if branch_code is not None:
        agent.branch_code = slugify(branch_code)[:64]
        fields.append("branch_code")
    agent.save(update_fields=fields)
    return agent


def effective_stations(agent: PrintAgent) -> list[PrintStation]:
    """Admin-assigned stations if any, else the codes the agent declares. ``[]`` for a
    ``prints_nothing`` agent (print-jobs.md § Printer map)."""
    if agent.prints_nothing:
        return []
    assigned = list(agent.stations.all())
    if assigned:
        return assigned
    codes = _clean_codes(agent.declared_stations)
    if not codes:
        return []
    qs = PrintStation.objects.filter(tenant_id=agent.tenant_id, code__in=codes)
    if agent.branch_code:
        qs = qs.filter(branch__code=agent.branch_code)
    return list(qs)


PRINTS_EVERYTHING_LABEL = "Everything (not set up yet)"


def agent_prints_labels(
    agent: PrintAgent,
    *,
    stations: list[PrintStation] | None = None,
    drawer_branches: set | None = None,
) -> list[str]:
    """What a printer prints, in the words Superadmin and Admin → Printer show (web
    ``agentPrintsLabels``): ``["Bills", "Cash drawer", "KOT", "KOT: Bar"]``; ``[]`` = nothing;
    ``["Everything (not set up yet)"]`` for a catch-all printer. Sent with every heartbeat so
    the print app shows it read-only (print-agent.md § Several printers)."""
    if agent.prints_nothing:
        return []
    # ``stations`` / ``drawer_branches`` already loaded by the caller (heartbeat) → no query.
    stations = effective_stations(agent) if stations is None else stations
    if not stations:
        return [PRINTS_EVERYTHING_LABEL]
    if drawer_branches is None:
        drawer_branches = set(
            BranchPrintSettings.objects.filter(
                tenant_id=agent.tenant_id, cash_drawer_enabled=True
            ).values_list("branch_id", flat=True)
        )
    bills = drawer = kot = supplier = False
    sections: list[str] = []
    for station in stations:
        if station.is_supplier:
            supplier = True
            continue
        if station.is_receipt:
            bills = True
            drawer = drawer or station.branch_id in drawer_branches
        if station.is_default_kitchen:
            kot = True
        if not station.is_receipt and not station.is_default_kitchen:
            label = f"KOT: {station.name}"
            if label not in sections:
                sections.append(label)
    return [
        *(["Bills"] if bills else []),
        *(["Cash drawer"] if drawer else []),
        *(["KOT"] if kot else []),
        *sections,
        *(["Supplier"] if supplier else []),
    ]


def _served_station_ids(tenant: Tenant, *, exclude_pk=None) -> set:
    cutoff = timezone.now() - timedelta(seconds=ONLINE_WINDOW_SECONDS)
    live = (
        PrintAgent.objects.for_tenant(tenant)
        .filter(last_poll_at__gte=cutoff)
        .prefetch_related("stations")
    )
    if exclude_pk is not None:
        live = live.exclude(pk=exclude_pk)
    served: set = set()
    for agent in live:
        served |= {s.id for s in effective_stations(agent)}
    return served


def agent_routing_q(tenant: Tenant, agent: PrintAgent | None) -> Q:
    """Which jobs this agent may take (print-jobs.md § Routing (poll)). A ``prints_nothing``
    agent takes none."""
    # A job with ``for_agent`` (backup printer copy, § 4) goes to that one app only.
    own = Q(for_agent=agent.agent_id) if agent is not None else Q(pk__in=[])
    if agent is not None and agent.prints_nothing:
        return own
    mine = {s.id for s in effective_stations(agent)} if agent is not None else set()
    if mine:
        return (Q(station_id__in=mine) & Q(for_agent="")) | own
    served = _served_station_ids(tenant, exclude_pk=agent.pk if agent is not None else None)
    if not served:
        return Q(for_agent="") | own
    return ((Q(station__isnull=True) | ~Q(station_id__in=served)) & Q(for_agent="")) | own


@transaction.atomic
def claim_agent_jobs(
    *,
    tenant: Tenant,
    agent: PrintAgent | None = None,
    kinds: Iterable[str] | None = None,
    limit: int = 10,
) -> list[PrintJob]:
    """
    Expire stale jobs, then claim (pending → printing) and return still-eligible jobs
    routed to ``agent`` (None = legacy catch-all), oldest first. ``FOR UPDATE SKIP
    LOCKED`` so two agents (or a web original claim) never get the same row.
    """
    expire_stale_print_jobs(tenant=tenant)
    now = timezone.now()
    cutoff = now - timedelta(seconds=print_job_timeout_seconds(tenant))
    allowed = [k for k in (kinds or []) if k in PrintJob.Kind.values] or list(
        LEGACY_AGENT_KINDS
    )
    ids = list(
        PrintJob.objects.for_tenant(tenant)
        .filter(status=PrintJob.Status.PENDING, queued_at__gte=cutoff, kind__in=allowed)
        .filter(agent_routing_q(tenant, agent))
        .order_by("queued_at")
        .select_for_update(skip_locked=True)
        .values_list("id", flat=True)[: max(1, limit)]
    )
    if not ids:
        return []
    PrintJob.objects.filter(pk__in=ids).update(
        status=PrintJob.Status.PRINTING,
        claimed_at=now,
        claimed_by=agent.agent_id if agent is not None else "",
        updated_at=now,
    )
    return list(PrintJob.objects.filter(pk__in=ids).select_related("station").order_by("queued_at"))


def list_agent_pending_jobs(*, tenant: Tenant, limit: int = 10) -> list[PrintJob]:
    """Legacy catch-all poll (no agent identity) — claims what it returns."""
    return claim_agent_jobs(tenant=tenant, limit=limit)


# --- poll shortcut: "nothing waiting" without the database ----------------------
# Print apps ask every second (agent >= 1.2.2) and nearly every answer is "nothing", yet a
# full poll costs ~10 queries (3 writes) on a 1-CPU server. A per-shop stamp in the shared
# cache (Redis in production) changes whenever a job becomes pending (post_save signal in
# apps.printjobs.signals, again on commit). A full poll that leaves the shop with no pending
# job at all marks it idle at the stamp it read first; while the stamp still matches, a
# known app gets [] without touching the database. Routing and printer-map changes cannot
# matter then: there is nothing to route. Each app still runs a full poll at least every
# POLL_RECHECK_SECONDS, so last_poll_at (online state, served stations within
# ONLINE_WINDOW_SECONDS) stays fresh. print-jobs.md § Poll shortcut.
POLL_RECHECK_SECONDS = 15
_POLL_STAMP_TTL = 24 * 3600


def _poll_stamp_key(tenant_id) -> str:
    return f"mm:pj:stamp:{tenant_id}"


def _poll_idle_key(tenant_id) -> str:
    return f"mm:pj:idle:{tenant_id}"


def _poll_agent_key(tenant_id, agent_id: str) -> str:
    return f"mm:pj:polled:{tenant_id}:{agent_id}"


def bump_poll_stamp(tenant_id) -> None:
    """A job became pending: the next poll of every app in the shop is a full one."""
    key = _poll_stamp_key(tenant_id)

    def _bump() -> None:
        try:
            cache.set(key, uuid.uuid4().hex, _POLL_STAMP_TTL)
        except Exception:  # the cache must never stop a print job
            logger.warning("print poll stamp not changed for tenant %s", tenant_id, exc_info=True)

    _bump()
    # Again once the row is visible to other connections: a poll that ran between the first
    # bump and the commit could not see the job and may have marked the shop idle.
    transaction.on_commit(_bump)


def poll_stamp(tenant_id) -> str | None:
    """The shop's current stamp (created when missing); None when the cache is down."""
    key = _poll_stamp_key(tenant_id)
    try:
        stamp = cache.get(key)
        if stamp is None:
            cache.add(key, uuid.uuid4().hex, _POLL_STAMP_TTL)
            stamp = cache.get(key)
        return stamp
    except Exception:
        return None


def poll_nothing_waiting(*, tenant_id, agent_id: str) -> bool:
    """True = answer this app's pending poll with [] and skip the database: the shop was
    idle at the current stamp and this app ran a full poll in the last
    POLL_RECHECK_SECONDS. ``agent_id`` is the slugified id (as stored by touch_agent_poll)."""
    if not agent_id:
        return False
    stamp_key, idle_key = _poll_stamp_key(tenant_id), _poll_idle_key(tenant_id)
    agent_key = _poll_agent_key(tenant_id, agent_id)
    try:
        got = cache.get_many([stamp_key, idle_key, agent_key])
    except Exception:
        return False
    stamp = got.get(stamp_key)
    return stamp is not None and got.get(idle_key) == stamp and agent_key in got


AGENT_AUTH_TTL = 600  # 10 min; every full agent poll (≥ every 15 s) writes it again


def _agent_auth_key(slug: str) -> str:
    return f"mm:pj:agauth:{slug}"


def agent_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def remember_agent_auth(*, tenant: Tenant, token: str) -> None:
    """After a full agent poll passed the token + shop-status checks: remember a hash of the
    token for the shop's slug, so its idle polls skip the shop lookup (print-jobs.md § Idle
    answer before the shop lookup). Never the raw token."""
    if not token:
        return
    try:
        cache.set(
            _agent_auth_key(tenant.slug),
            {"t": str(tenant.id), "h": agent_token_hash(token)},
            AGENT_AUTH_TTL,
        )
    except Exception:  # the cache must never stop a poll
        return


def forget_agent_auth(slug: str) -> None:
    """The shop changed (token, status, plan…): its next poll runs the full checks."""
    if not slug:
        return
    try:
        cache.delete(_agent_auth_key(slug))
    except Exception:
        logger.warning("print agent auth not cleared for shop %s", slug, exc_info=True)


def idle_poll_tenant_id(*, slug: str, token: str, agent_id: str) -> str | None:
    """The shop id when this poll may be answered ``[]`` with no database: the token is the
    one a full poll last accepted for ``slug`` and the shop is idle for this app. None → run
    the normal path. Any cache trouble → None."""
    if not (slug and token and agent_id):
        return None
    try:
        known = cache.get(_agent_auth_key(slug))
    except Exception:
        return None
    if not isinstance(known, dict) or not known.get("t") or not known.get("h"):
        return None
    if not hmac.compare_digest(str(known["h"]), agent_token_hash(token)):
        return None
    tenant_id = str(known["t"])
    if not poll_nothing_waiting(tenant_id=tenant_id, agent_id=agent_id):
        return None
    return tenant_id


def poll_done(*, tenant: Tenant, agent_id: str, stamp: str | None, claimed: int) -> None:
    """After a full pending poll by ``agent_id``: remember it for POLL_RECHECK_SECONDS and
    mark the shop idle at ``stamp`` (read before the poll) when no job is pending in it."""
    if not agent_id:
        return
    idle = (
        stamp is not None
        and not claimed
        and not PrintJob.objects.for_tenant(tenant).filter(status=PrintJob.Status.PENDING).exists()
    )
    try:
        cache.set(_poll_agent_key(tenant.id, agent_id), 1, POLL_RECHECK_SECONDS)
        if idle:
            cache.set(_poll_idle_key(tenant.id), stamp, _POLL_STAMP_TTL)
        else:
            cache.delete(_poll_idle_key(tenant.id))
    except Exception:
        return


@transaction.atomic
def retry_print_jobs(*, tenant: Tenant, job_ids: list[UUID] | None = None) -> list[PrintJob]:
    """
    Re-queue failed jobs for another attempt (fresh queued_at, claim cleared).
    If job_ids is None, retry all failed for the tenant (capped). A bill original that
    an agent took and never answered for may have printed → retried as DUPLICATE.
    """
    qs = PrintJob.objects.for_tenant(tenant).filter(status=PrintJob.Status.FAILED)
    if job_ids is not None:
        qs = qs.filter(pk__in=job_ids)
    else:
        qs = qs.filter(
            pk__in=list(qs.order_by("-queued_at").values_list("id", flat=True)[:100])
        )
    now = timezone.now()
    updated: list[PrintJob] = []
    for job in qs.select_for_update().order_by("queued_at"):
        if (
            job.kind == PrintJob.Kind.BILL
            and job.claimed_at is not None
            and _is_original_payload(job.payload)
            and not _is_pre_bill_payload(job.payload)  # a pre-bill reprints as a pre-bill
        ):
            job.payload = _as_duplicate(job.payload)
        elif job.kind in KITCHEN_SLIPS and job.claimed_at is not None:
            # An app took this slip and never answered, so it may have printed.
            job.payload = _as_reprint(job.payload)
        job.status = PrintJob.Status.PENDING
        job.error_message = ""
        job.device_label = ""
        job.printed_at = None
        job.queued_at = now
        job.claimed_at = None
        job.claimed_by = ""
        job.save(
            update_fields=[
                "payload",
                "status",
                "error_message",
                "device_label",
                "printed_at",
                "queued_at",
                "claimed_at",
                "claimed_by",
                "updated_at",
            ]
        )
        updated.append(job)
    return updated


#: Slips the kitchen works from.
KITCHEN_SLIPS = (PrintJob.Kind.KOT, PrintJob.Kind.KOT_MOVE)
REPRINT_MARK = "REPRINT"
REPRINT_REASON = "REPRINT - do not cook twice"


def _as_reprint(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Kitchen slip that may already be in the kitchen: REPRINT after the section name (big,
    at the top) and in the reason line at the bottom. Both are fields every print app already
    prints, so no new print app is needed."""
    out = dict(payload or {})
    if out.get("is_reprint"):
        return out
    out["is_reprint"] = True
    out["station_name"] = f"{out.get('station_name') or 'Kitchen'} - {REPRINT_MARK}"
    reason = str(out.get("reason") or "").strip()
    out["reason"] = f"{reason} ({REPRINT_REASON})" if reason else REPRINT_REASON
    return out


def reprint_kitchen_slip(
    *, tenant: Tenant, job: PrintJob, client_uuid: UUID | None = None
) -> PrintJob:
    """One more copy of a kitchen slip that says "Printed" (print-jobs.md § Reprint): over
    Wi-Fi that only means the printer took the data, the paper may have been out. The first
    slip stays as it was."""
    if job.tenant_id != tenant.id:
        raise ValueError("Print job tenant mismatch")
    if job.kind not in KITCHEN_SLIPS:
        raise ValueError("Only kitchen slips can be reprinted here")
    if job.status != PrintJob.Status.PRINTED:
        raise ValueError("This slip has not printed yet")
    if not printers_on(tenant):
        raise ValueError("Printers are switched off")
    return enqueue_print_job(
        tenant=tenant,
        kind=job.kind,
        # ``reprint_of``: one copy whatever the shop's KOT copies, and no KOT number used up.
        payload={
            **_as_reprint({k: v for k, v in (job.payload or {}).items() if k != "copies"}),
            "reprint_of": str(job.id),
        },
        order=job.order,
        station=job.station,
        client_uuid=client_uuid,
    )


#: A failed kitchen slip shouts on the POS for this long (§ Failed slip alert).
FAILED_SLIP_ALERT_MINUTES = 60


#: A print app silent for longer than this is a retired one: nobody waits for its slips.
PRINT_APP_IN_USE_DAYS = 7


def failed_kitchen_slips(tenant: Tenant, *, branch_id=None, limit: int = 10) -> list[PrintJob]:
    """Kitchen slips that did not print in the last hour, newest first; with ``branch_id`` only
    that branch's. [] in a shop that prints nothing (no print app, or none heard from for a
    week): it works from the kitchen screen, and every send would raise the alert."""
    if not printers_on(tenant):
        return []
    cutoff = timezone.now() - timedelta(days=PRINT_APP_IN_USE_DAYS)
    if not (
        PrintAgent.objects.for_tenant(tenant)
        .filter(Q(last_seen__gte=cutoff) | Q(last_poll_at__gte=cutoff), prints_nothing=False)
        .exists()
    ):
        return []
    since = timezone.now() - timedelta(minutes=FAILED_SLIP_ALERT_MINUTES)
    jobs = PrintJob.objects.for_tenant(tenant).filter(
        status=PrintJob.Status.FAILED, kind__in=KITCHEN_SLIPS, queued_at__gte=since
    )
    if branch_id:
        jobs = jobs.filter(Q(order__branch_id=branch_id) | Q(order__branch__isnull=True))
    return list(jobs.select_related("station").order_by("-queued_at")[:limit])


# --- admin: stations / agents / settings -------------------------------------

def _resolve_branch(tenant: Tenant, branch_id=None) -> Branch:
    if branch_id:
        branch = Branch.objects.filter(tenant=tenant, pk=branch_id).first()
        if branch is None:
            raise PrintConfigError("Branch not found.")
        return branch
    from apps.core.branch_services import ensure_default_branch

    return ensure_default_branch(tenant=tenant)


def _clear_flag(station: PrintStation, flag: str) -> None:
    PrintStation.objects.filter(
        tenant_id=station.tenant_id, branch_id=station.branch_id, **{flag: True}
    ).exclude(pk=station.pk).update(**{flag: False}, updated_at=timezone.now())


@transaction.atomic
def create_station(
    *,
    tenant: Tenant,
    name: str,
    code: str = "",
    branch_id=None,
    is_default_kitchen: bool = False,
    is_receipt: bool = False,
    sort_order: int = 0,
) -> PrintStation:
    name = (name or "").strip()[:64]
    if not name:
        raise PrintConfigError("Station name is required.")
    branch = _resolve_branch(tenant, branch_id)
    code = slugify(code or name)[:32] or "station"
    if PrintStation.objects.for_tenant(tenant).filter(branch=branch, code=code).exists():
        raise PrintConfigError(f"A station with code '{code}' already exists in this branch.")
    station = PrintStation(
        tenant=tenant,
        branch=branch,
        code=code,
        name=name,
        sort_order=max(0, int(sort_order or 0)),
    )
    station.save()
    if is_default_kitchen:
        _clear_flag(station, "is_default_kitchen")
        station.is_default_kitchen = True
    if is_receipt:
        _clear_flag(station, "is_receipt")
        station.is_receipt = True
    if is_default_kitchen or is_receipt:
        station.save(update_fields=["is_default_kitchen", "is_receipt", "updated_at"])
    return station


@transaction.atomic
def update_station(
    *,
    tenant: Tenant,
    station: PrintStation,
    name: str | None = None,
    is_default_kitchen: bool | None = None,
    is_receipt: bool | None = None,
    sort_order: int | None = None,
) -> PrintStation:
    if station.tenant_id != tenant.id:
        raise PrintConfigError("Station belongs to another shop.")
    fields = ["updated_at"]
    if name is not None:
        name = name.strip()[:64]
        if not name:
            raise PrintConfigError("Station name is required.")
        station.name = name
        fields.append("name")
    if sort_order is not None:
        station.sort_order = max(0, int(sort_order))
        fields.append("sort_order")
    for flag, value in (("is_default_kitchen", is_default_kitchen), ("is_receipt", is_receipt)):
        if value is None:
            continue
        if value:
            _clear_flag(station, flag)
        setattr(station, flag, bool(value))
        fields.append(flag)
    station.save(update_fields=fields)
    return station


def delete_station(*, tenant: Tenant, station: PrintStation) -> None:
    if station.tenant_id != tenant.id:
        raise PrintConfigError("Station belongs to another shop.")
    station.delete()  # queued jobs → station NULL (catch-all); agent links dropped


def delete_agent(*, tenant: Tenant, agent: PrintAgent) -> None:
    """Forget an old print app (print-jobs.md § API). Its jobs keep ``claimed_by`` (a plain
    string); station links go with the row. Refused while it is online: a running app would
    re-register on its next heartbeat."""
    if agent.tenant_id != tenant.id:
        raise PrintConfigError("Agent belongs to another shop.")
    if agent_is_online(agent):
        raise PrintAgentOnline(agent.agent_id)
    agent.delete()


@transaction.atomic
def set_agent_stations(*, tenant: Tenant, agent: PrintAgent, station_ids: list) -> PrintAgent:
    if agent.tenant_id != tenant.id:
        raise PrintConfigError("Agent belongs to another shop.")
    wanted = {str(s) for s in station_ids or []}
    stations = list(PrintStation.objects.for_tenant(tenant).filter(pk__in=wanted))
    if len(stations) != len(wanted):
        raise PrintConfigError("Unknown station for this shop.")
    agent.stations.set(stations)
    return agent


def branch_settings_rows(tenant: Tenant) -> list[dict[str, Any]]:
    saved = {
        row.branch_id: row for row in BranchPrintSettings.objects.for_tenant(tenant)
    }
    rows = []
    for branch in Branch.objects.filter(tenant=tenant, is_active=True).order_by(
        "-is_default", "code"
    ):
        row = saved.get(branch.id)
        rows.append(
            {
                "branch_id": str(branch.id),
                "branch_name": branch.name,
                "branch_code": branch.code,
                "is_default": branch.is_default,
                "cash_drawer_enabled": bool(row and row.cash_drawer_enabled),
                "drawer_pin": row.drawer_pin if row else 0,
                "routing_managed": bool(row and row.routing_managed),
            }
        )
    return rows


@transaction.atomic
def update_branch_print_settings(
    *,
    tenant: Tenant,
    branch_id=None,
    cash_drawer_enabled: bool | None = None,
    drawer_pin: int | None = None,
) -> tuple[BranchPrintSettings, dict, dict]:
    """Returns (row, before, after) for the audit diff."""
    branch = _resolve_branch(tenant, branch_id)
    row, _ = BranchPrintSettings.objects.select_for_update().get_or_create(
        tenant=tenant, branch=branch
    )
    before = {"cash_drawer_enabled": str(row.cash_drawer_enabled), "drawer_pin": str(row.drawer_pin)}
    if cash_drawer_enabled is not None:
        row.cash_drawer_enabled = bool(cash_drawer_enabled)
    if drawer_pin is not None:
        if drawer_pin not in (0, 1):
            raise PrintConfigError("drawer_pin must be 0 (pin 2) or 1 (pin 5).")
        row.drawer_pin = drawer_pin
    row.save()
    after = {"cash_drawer_enabled": str(row.cash_drawer_enabled), "drawer_pin": str(row.drawer_pin)}
    return row, before, after
