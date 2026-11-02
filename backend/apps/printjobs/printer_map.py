"""Superadmin printer map: "printer → tick what it prints" (print-jobs.md § Printer map).

Stations stay internal plumbing. Per branch:

* **Bills** (+ cash drawer) = the branch receipt station (``is_receipt``)
* **KOT** = the branch default kitchen (``is_default_kitchen``)
* **KOT: <section>** = any other station (a *KOT section*; categories point at its code)
* **Supplier** = the printer's own supplier station (``is_supplier``): a copy of every KOT of
  the branch. Not exclusive: several printers of a branch may have it (§ Supplier printer).

``printer_map`` reads today's routing as ticks, ``save_printer_map`` writes a whole map back
(one printer per tick per branch) and switches the shop to *managed routing*: jobs nobody is
set to print are not created, and printers with nothing ticked claim nothing.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from apps.audit.services import record_audit
from apps.catalog.selectors import list_categories
from apps.catalog.models import MenuItem
from apps.catalog.services import (
    clear_print_station_codes,
    set_print_station_categories,
    set_print_station_items,
)
from apps.core.models import Branch, Tenant
from apps.printjobs.models import BranchPrintSettings, PrintAgent, PrintJob, PrintStation
from apps.printjobs.printer_health import (
    PAPER_LOW_BILLS_MAX,
    PAPER_LOW_BILLS_MIN,
    AgentExtras,
    clean_roll_length,
    clean_route,
    network_routes,
)
from apps.printjobs.serializers import PrinterMapAgentSerializer
from apps.printjobs.services import (
    DEFAULT_PAPER_MM,
    PrintConfigError,
    _default_branch,
    agent_is_online,
    clean_paper_mm,
    effective_stations,
    print_job_timeout_seconds,
    reported_paper_mm,
)
from apps.tables.models import Table

BILLS = "bills"
KOT = "kot"
SUPPLIER = "supplier"
# Agents below this ignore station routing (they poll without an agent_id).
MIN_ROUTING_VERSION = (0, 4, 0)
# Agents below this ignore the superadmin paper (print-jobs.md § Paper width).
MIN_PAPER_VERSION = (0, 8, 0)
TIMEOUT_MIN, TIMEOUT_MAX = 5, 600
SECTION_NAME_MAX = 64
CODE_MAX = 32


def _is_section(station: PrintStation) -> bool:
    return not station.is_receipt and not station.is_default_kitchen and not station.is_supplier


def _station_roles(station: PrintStation) -> list[str]:
    """Map roles a station stands for: bills / kot (both for a combined station) / supplier /
    its id."""
    if station.is_supplier:
        return [SUPPLIER]
    roles = []
    if station.is_receipt:
        roles.append(BILLS)
    if station.is_default_kitchen:
        roles.append(KOT)
    return roles or [str(station.id)]


def _uuid_str(raw: Any) -> str:
    try:
        return str(uuid.UUID(str(raw)))
    except (TypeError, ValueError, AttributeError):
        return ""


def _version(value: str) -> tuple[int, int, int] | None:
    """'0.6.0' / 'v0.4' / '0.5.0-beta' → (0, 6, 0); unparseable → None."""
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


def supports_routing(agent: PrintAgent) -> bool:
    """Agent ≥ 0.4.0 honours its ticks. A poll with ``agent_id`` (0.4.0+) also proves it
    before the first heartbeat reports a version."""
    version = _version(agent.agent_version)
    return (version is not None and version >= MIN_ROUTING_VERSION) or agent.last_poll_at is not None


def supports_paper(agent: PrintAgent) -> bool:
    """Agent ≥ 0.8.0 takes its paper from the heartbeat response; older apps keep their config."""
    version = _version(agent.agent_version)
    return version is not None and version >= MIN_PAPER_VERSION


@dataclass
class _Row:
    agent: PrintAgent
    mode: str  # set | default | nothing
    branch_id: Any
    roles: list[str] = field(default_factory=list)


class _Shop:
    """Everything the map reads, loaded once (all queries tenant-scoped)."""

    def __init__(self, tenant: Tenant):
        self.tenant = tenant
        self.branches = list(Branch.objects.filter(tenant=tenant).order_by("-is_default", "code"))
        self.branch_by_id = {b.id: b for b in self.branches}
        self.branch_by_code = {b.code: b for b in self.branches}
        default = _default_branch(tenant)
        self.default_branch_id = default.id if default else None
        self.stations = list(
            PrintStation.objects.for_tenant(tenant)
            .prefetch_related("supplier_tables")
            .order_by("sort_order", "name")
        )
        self.station_by_id = {s.id: s for s in self.stations}
        self.settings = {
            row.branch_id: row for row in BranchPrintSettings.objects.for_tenant(tenant)
        }
        # § Supplier printer → Tables: every table (a picked one may be inactive since); a
        # table with no branch counts as the default branch's.
        self.tables = list(Table.objects.for_tenant(tenant).order_by("sort_order", "code"))
        self.table_by_id = {t.id: t for t in self.tables}
        agents = list(PrintAgent.objects.for_tenant(tenant).prefetch_related("stations"))
        self._effective: dict = {}
        now = timezone.now()
        self.online = {a.pk: agent_is_online(a, now=now) for a in agents}
        # Online first, then newest last_seen (never-seen last), then agent_id.
        self.agents = sorted(
            agents,
            key=lambda a: (
                not self.online[a.pk],
                -(a.last_seen.timestamp() if a.last_seen else float("-inf")),
                a.agent_id,
            ),
        )

    def table_branch_id(self, table: Table):
        return table.branch_id or self.default_branch_id

    def supplier_station(self, row: _Row) -> PrintStation | None:
        """The printer's own supplier station in its branch (§ Supplier printer)."""
        return next(
            (s for s in self.effective(row.agent) if s.is_supplier and s.branch_id == row.branch_id),
            None,
        )

    def supplier_picks(self, row: _Row) -> tuple[list[str] | None, bool]:
        """``(supplier_tables, supplier_takeaway)`` for the map: None = all tables."""
        station = self.supplier_station(row) if SUPPLIER in row.roles else None
        if station is None or station.supplier_all_tables:
            return None, True if station is None else station.supplier_takeaway
        picked = {t.pk for t in station.supplier_tables.all()}
        ids = [str(t.id) for t in self.tables if t.id in picked]
        return ids, station.supplier_takeaway

    def sections(self, branch_id) -> list[PrintStation]:
        return [s for s in self.stations if s.branch_id == branch_id and _is_section(s)]

    def universe(self, branch_id) -> list[str]:
        """Every role a printer of ``branch_id`` can hold, in display order."""
        return [BILLS, KOT] + [str(s.id) for s in self.sections(branch_id)]

    def effective(self, agent: PrintAgent) -> list[PrintStation]:
        if agent.pk not in self._effective:
            self._effective[agent.pk] = [
                self.station_by_id[s.id]
                for s in effective_stations(agent)
                if s.id in self.station_by_id
            ]
        return self._effective[agent.pk]

    def printer_branch_id(self, agent: PrintAgent, eff: list[PrintStation]):
        """Branch of its effective stations (first in branch order when they span several),
        else its ``branch_code``, else the default branch."""
        if eff:
            ids = {s.branch_id for s in eff}
            for branch in self.branches:
                if branch.id in ids:
                    return branch.id
        if agent.branch_code and agent.branch_code in self.branch_by_code:
            return self.branch_by_code[agent.branch_code].id
        return self.default_branch_id

    def supplier_choices(self) -> tuple[str, str]:
        """Shop choices for supplier slips (§ Supplier printer → Shop choices): the default
        branch's row (the map saves the same on every branch)."""
        row = self.settings.get(self.default_branch_id)
        if row is None:
            return "new_items", "small"
        return row.supplier_addon, row.supplier_cancel

    def drawer(self, branch_id) -> tuple[bool, int]:
        row = self.settings.get(branch_id)
        if row is None:
            return False, 0
        return bool(row.cash_drawer_enabled), 1 if row.drawer_pin == 1 else 0

    def derive(self) -> list[_Row]:
        """Today's routing as roles, list order. ``set`` printers keep their stations' roles;
        ``default`` (catch-all) printers take what no other printer holds in their branch.
        A role two printers would claim stays with the first in list order, so the result
        is always a valid (exclusive) map."""
        rows: list[_Row] = []
        for agent in self.agents:
            eff = self.effective(agent)
            if agent.prints_nothing:
                mode = "nothing"
            elif eff:
                mode = "set"
            else:
                mode = "default"
            rows.append(_Row(agent, mode, self.printer_branch_id(agent, eff)))
        taken: set = set()
        for row in rows:
            if row.mode != "set":
                continue
            for station in self.effective(row.agent):
                if station.branch_id != row.branch_id:
                    continue
                for role in _station_roles(station):
                    if role == SUPPLIER:
                        # Not exclusive: every supplier printer keeps its own station.
                        if role not in row.roles:
                            row.roles.append(role)
                    elif (row.branch_id, role) not in taken:
                        taken.add((row.branch_id, role))
                        row.roles.append(role)
        for row in rows:
            if row.mode != "default":
                continue
            for role in self.universe(row.branch_id):
                if (row.branch_id, role) not in taken:
                    taken.add((row.branch_id, role))
                    row.roles.append(role)
        return rows

    def section_order(self, roles: list[str]) -> list[str]:
        order = {str(s.id): i for i, s in enumerate(self.stations)}
        return sorted(
            (r for r in roles if r not in (BILLS, KOT, SUPPLIER)), key=lambda r: order.get(r, 0)
        )

    def ticks(self, row: _Row) -> list[str]:
        """Audit form: ["bills", "cash_drawer", "kot", "section:<code>", "supplier",
        "paper:<mm>"] (paper only when superadmin set it)."""
        out = []
        if BILLS in row.roles:
            out.append("bills")
            if self.drawer(row.branch_id)[0]:
                out.append("cash_drawer")
        if KOT in row.roles:
            out.append("kot")
        for sid in self.section_order(row.roles):
            station = self.station_by_id.get(uuid.UUID(sid))
            if station is not None:
                out.append(f"section:{station.code}")
        if SUPPLIER in row.roles:
            picked, takeaway = self.supplier_picks(row)
            if picked is None:
                out.append("supplier")
            else:
                codes = [self.table_by_id[uuid.UUID(t)].code for t in picked]
                out.append("supplier:" + ",".join(codes + (["takeaway"] if takeaway else [])))
        if row.agent.paper_mm:
            out.append(f"paper:{row.agent.paper_mm}")
        return out


def _map_payload(shop: _Shop) -> dict[str, Any]:
    tenant = shop.tenant
    section_codes = {s.code for s in shop.stations if _is_section(s)}
    categories = list(list_categories(tenant).order_by("sort_order", "name"))
    by_code: dict[str, list[str]] = {}
    for cat in categories:
        by_code.setdefault(cat.print_station or "", []).append(str(cat.id))
    items = _active_items(tenant)
    items_by_code: dict[str, list[str]] = {}
    for item in items:
        items_by_code.setdefault(item.print_station or "", []).append(str(item.id))
    printers = []
    extras = AgentExtras(tenant, shop.agents)
    for row in shop.derive():
        drawer_on, pin = shop.drawer(row.branch_id)
        bills = BILLS in row.roles
        supplier_tables, supplier_takeaway = shop.supplier_picks(row)
        printers.append(
            {
                **PrinterMapAgentSerializer(row.agent).data,
                "branch_id": str(row.branch_id) if row.branch_id else None,
                "mode": row.mode,
                "bills": bills,
                "kot": KOT in row.roles,
                "cash_drawer": bills and drawer_on,
                "drawer_pin": pin,
                "section_ids": shop.section_order(row.roles),
                "supplier": SUPPLIER in row.roles,
                "supplier_tables": supplier_tables,
                "supplier_takeaway": supplier_takeaway,
                "supports_routing": supports_routing(row.agent),
                # § Paper width: superadmin's choice, what the app says it uses, ≥ 0.8.0.
                "paper_mm": clean_paper_mm(row.agent.paper_mm),
                "reported_paper_mm": reported_paper_mm(row.agent),
                "supports_paper": supports_paper(row.agent),
                # § Paper low + printer check / § Printer setup checklist + 1.2.7 extras.
                **extras.switches(row.agent),
                **extras.row(row.agent),
            }
        )
    supplier_addon, supplier_cancel = shop.supplier_choices()
    return {
        "managed": any(row.routing_managed for row in shop.settings.values()),
        "supplier_addon": supplier_addon,
        "supplier_cancel": supplier_cancel,
        "print_job_timeout_seconds": print_job_timeout_seconds(tenant),
        # § Paper width: browser bills when no print app's paper is known for Bills.
        "receipt_paper_mm": receipt_paper_mm(tenant),
        "branches": [
            {"id": str(b.id), "name": b.name, "is_default": b.is_default}
            for b in shop.branches
            if b.is_active
        ],
        "categories": [
            {
                "id": str(c.id),
                "name": c.name,
                "print_station": c.print_station if c.print_station in section_codes else "",
            }
            for c in categories
        ],
        "sections": [
            {
                "id": str(s.id),
                "branch_id": str(s.branch_id),
                "code": s.code,
                "name": s.name,
                "category_ids": by_code.get(s.code, []),
                "item_ids": items_by_code.get(s.code, []),
            }
            for s in shop.stations
            if _is_section(s)
        ],
        # § KOT sections → single items: what a section can pick.
        "items": [
            {
                "id": str(i.id),
                "name": i.name,
                "category_id": str(i.category_id) if i.category_id else None,
                "print_station": i.print_station if i.print_station in section_codes else "",
            }
            for i in items
        ],
        # § Supplier printer → Tables: what a supplier printer can pick.
        "tables": [
            {
                "id": str(t.id),
                "branch_id": str(shop.table_branch_id(t)) if shop.table_branch_id(t) else None,
                "name": t.display_name,
            }
            for t in shop.tables
            if t.is_active
        ],
        "printers": printers,
    }


def _active_items(tenant: Tenant) -> list[MenuItem]:
    """Active menu items, menu order (category, then item), lean rows for the map."""
    return list(
        MenuItem.objects.for_tenant(tenant)
        .filter(is_active=True)
        .only("id", "name", "category_id", "print_station", "sort_order")
        .order_by("category__sort_order", "category__name", "sort_order", "name")
    )


def receipt_paper_mm(tenant: Tenant) -> int:
    """Shop fallback paper for browser bills (``Tenant.receipt_paper_mm``; 80 if unset)."""
    return clean_paper_mm(getattr(tenant, "receipt_paper_mm", None)) or DEFAULT_PAPER_MM


def printer_map(tenant: Tenant) -> dict[str, Any]:
    """``GET /ops/tenants/<id>/printer-map/``. Always a map ``save_printer_map`` accepts as is."""
    return _map_payload(_Shop(tenant))


# --- save (PUT) ------------------------------------------------------------------------


@dataclass
class _Want:
    index: int
    agent: PrintAgent
    branch_id: Any
    bills: bool
    kot: bool
    cash_drawer: bool
    drawer_pin: int | None
    sections: list[PrintStation]
    # § Paper width: absent from the row = unchanged; else 58 | 80 | None (the app's config).
    set_paper: bool = False
    paper_mm: int | None = None
    # § Supplier printer: a copy of every KOT of its branch (not exclusive).
    supplier: bool = False
    # § Supplier printer → Tables: absent = unchanged; None = all tables.
    set_supplier_tables: bool = False
    supplier_tables: list[Table] | None = None
    supplier_takeaway: bool | None = None
    # § Paper low / 1.2.7 switches: only the keys the row sends (missing = unchanged).
    switches: dict = field(default_factory=dict)


def _clean_timeout(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise PrintConfigError(
            "print_job_timeout_seconds must be a whole number of seconds.",
            field="print_job_timeout_seconds",
        )
    return max(TIMEOUT_MIN, min(value, TIMEOUT_MAX))


def _clean_choice(data: dict, key: str, choices) -> str | None:
    """A shop choice for supplier slips; missing = None (unchanged)."""
    if key not in data:
        return None
    value = data[key]
    allowed = [c[0] for c in choices]
    if value not in allowed:
        raise PrintConfigError(f"{key} must be one of: {', '.join(allowed)}.", field=key)
    return value


def _clean_receipt_paper(value: Any) -> int:
    paper = clean_paper_mm(value)
    if paper is None:
        raise PrintConfigError("Paper must be 58 or 80 mm", field="receipt_paper_mm")
    return paper


def _save_shop_settings(
    tenant: Tenant, *, timeout: int | None, receipt_paper: int | None, actor, request_id: str
) -> dict[str, Any]:
    """PUT without ``printers`` (a shop with no print app): only the shop-level settings;
    routing, printers and the print switches are not touched."""
    with transaction.atomic():
        Tenant.objects.select_for_update().filter(pk=tenant.pk).first()
        fields = []
        payload: dict[str, Any] = {"settings_only": True}
        if timeout is not None:
            tenant.print_job_timeout_seconds = timeout
            fields.append("print_job_timeout_seconds")
            payload["print_job_timeout_seconds"] = print_job_timeout_seconds(tenant)
        if receipt_paper is not None:
            payload["receipt_paper_mm_before"] = receipt_paper_mm(tenant)
            tenant.receipt_paper_mm = receipt_paper
            fields.append("receipt_paper_mm")
            payload["receipt_paper_mm"] = receipt_paper
        tenant.save(update_fields=fields)
        record_audit(
            action="print.map.update",
            tenant=tenant,
            actor=actor,
            object_type="tenant",
            object_id=str(tenant.id),
            request_id=request_id or "",
            payload=payload,
        )
        return _map_payload(_Shop(tenant))


def _validate(shop: _Shop, items: list) -> list[_Want]:
    agents = {str(a.pk): a for a in shop.agents}
    current = {row.agent.pk: row.branch_id for row in shop.derive()}
    wants: list[_Want] = []
    seen: set = set()
    for i, item in enumerate(items):
        def f(name: str, i=i) -> str:
            return f"printers[{i}].{name}"

        if not isinstance(item, dict):
            raise PrintConfigError("Each printer must be an object.", field=f"printers[{i}]")
        agent = agents.get(_uuid_str(item.get("id")))
        if agent is None:
            raise PrintConfigError("Unknown printer for this shop.", field=f("id"))
        if agent.pk in seen:
            raise PrintConfigError(f"Printer {agent.agent_id} is listed twice.", field=f("id"))
        seen.add(agent.pk)
        raw_branch = item.get("branch_id")
        if raw_branch in (None, ""):
            branch_id = current.get(agent.pk) or shop.default_branch_id
        else:
            pk = _uuid_str(raw_branch)
            branch = shop.branch_by_id.get(uuid.UUID(pk)) if pk else None
            if branch is None:
                raise PrintConfigError("Branch not found.", field=f("branch_id"))
            branch_id = branch.id
        ticks: dict[str, bool] = {}
        for key in ("bills", "kot", "cash_drawer", SUPPLIER):
            value = item.get(key, False)
            if not isinstance(value, bool):
                raise PrintConfigError(f"{key} must be true or false.", field=f(key))
            ticks[key] = value
        if ticks["cash_drawer"] and not ticks["bills"]:
            raise PrintConfigError(
                "Cash drawer needs Bills on the same printer.", field=f("cash_drawer")
            )
        pin = item.get("drawer_pin")
        if pin is not None and (isinstance(pin, bool) or pin not in (0, 1)):
            raise PrintConfigError("drawer_pin must be 0 (pin 2) or 1 (pin 5).", field=f("drawer_pin"))
        raw_sections = item.get("section_ids")
        if raw_sections is None:
            raw_sections = []
        if not isinstance(raw_sections, list):
            raise PrintConfigError("section_ids must be a list.", field=f("section_ids"))
        in_branch = {str(s.id): s for s in shop.sections(branch_id)}
        sections: list[PrintStation] = []
        for raw in raw_sections:
            station = in_branch.get(_uuid_str(raw))
            if station is None:
                branch = shop.branch_by_id.get(branch_id)
                where = f" of {branch.name}" if branch else ""
                raise PrintConfigError(f"Not a KOT section{where}.", field=f("section_ids"))
            if station not in sections:
                sections.append(station)
        set_paper = "paper_mm" in item
        paper = item.get("paper_mm")
        if set_paper and paper is not None and clean_paper_mm(paper) is None:
            raise PrintConfigError("Paper must be 58 or 80 mm", field=f("paper_mm"))
        want = _Want(
            i, agent, branch_id, ticks["bills"], ticks["kot"], ticks["cash_drawer"], pin,
            sections, set_paper, paper, ticks[SUPPLIER],
        )
        if want.supplier:
            _validate_supplier_tables(shop, item, want, f)
        want.switches = _validate_switches(shop, agent, item, f)
        wants.append(want)

    # One printer per tick per branch.
    holders: dict[tuple, list[_Want]] = {}
    for want in wants:
        roles = ([BILLS] if want.bills else []) + ([KOT] if want.kot else [])
        roles += [str(s.id) for s in want.sections]
        for role in roles:
            holders.setdefault((want.branch_id, role), []).append(want)
    for (branch_id, role), held in holders.items():
        if len(held) < 2:
            continue
        if role == BILLS:
            label, key = "Bills", "bills"
        elif role == KOT:
            label, key = "KOT", "kot"
        else:
            label, key = f"KOT: {shop.station_by_id[uuid.UUID(role)].name}", "section_ids"
        branch = shop.branch_by_id.get(branch_id)
        names = ", ".join(w.agent.agent_id for w in held)
        raise PrintConfigError(
            f"{label} can print on only one printer in {branch.name if branch else 'this shop'}. "
            f"Untick it on one of: {names}.",
            field=f"printers[{held[1].index}].{key}",
        )
    return wants


_BOOL_SWITCHES = (
    "paper_low_enabled",
    "backup_route_enabled",
    "self_check_enabled",
    "kot_buzzer",
    "reprint_last_enabled",
)


def _validate_switches(shop: _Shop, agent: PrintAgent, item: dict, f) -> dict:
    """Per-printer paper-low + 1.2.7 switches of a map row (print-jobs.md § Paper low,
    § Printer setup checklist). Missing keys stay as they are."""
    out: dict[str, Any] = {}
    for key in _BOOL_SWITCHES:
        if key in item:
            if not isinstance(item[key], bool):
                raise PrintConfigError(f"{key} must be true or false.", field=f(key))
            out[key] = item[key]
    if "roll_length_m" in item:
        try:
            out["roll_length_m"] = clean_roll_length(item["roll_length_m"])
        except ValueError:
            raise PrintConfigError(
                "Roll length must be 5 to 300 metres (empty = default).", field=f("roll_length_m")
            )
    if "paper_low_bills" in item:
        bills = item["paper_low_bills"]
        if (
            isinstance(bills, bool)
            or not isinstance(bills, int)
            or not PAPER_LOW_BILLS_MIN <= bills <= PAPER_LOW_BILLS_MAX
        ):
            raise PrintConfigError(
                f"Warn at must be {PAPER_LOW_BILLS_MIN} to {PAPER_LOW_BILLS_MAX} bills.",
                field=f("paper_low_bills"),
            )
        out["paper_low_bills"] = bills
    if "backup_route" in item:
        try:
            route = clean_route(item["backup_route"])
        except ValueError as exc:
            raise PrintConfigError(str(exc), field=f("backup_route"))
        saved = agent.backup_route if isinstance(agent.backup_route, dict) else None
        if route is not None and route != saved and route not in network_routes(agent):
            raise PrintConfigError(
                "Pick a WiFi / network route the printer check found on this printer.",
                field=f("backup_route"),
            )
        out["backup_route"] = route
    enabled = out.get("backup_route_enabled", agent.backup_route_enabled)
    route_after = out["backup_route"] if "backup_route" in out else agent.backup_route
    if enabled and not route_after:
        raise PrintConfigError(
            "Pick the WiFi route before turning on WiFi backup.", field=f("backup_route")
        )
    if "backup_printer_id" in item:
        raw = item["backup_printer_id"]
        if raw in (None, ""):
            out["backup_printer_id"] = None
        else:
            other = next((a for a in shop.agents if str(a.pk) == _uuid_str(raw)), None)
            if other is None:
                raise PrintConfigError(
                    "Backup printer must be another printer of this shop.",
                    field=f("backup_printer_id"),
                )
            if other.pk == agent.pk:
                raise PrintConfigError(
                    "A printer can't be its own backup.", field=f("backup_printer_id")
                )
            out["backup_printer_id"] = other.pk
    return out


def _switch_audit(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _validate_supplier_tables(shop: _Shop, item: dict, want: _Want, f) -> None:
    """``supplier_tables`` / ``supplier_takeaway`` of a supplier printer (§ Supplier printer →
    Tables). Missing = unchanged."""
    takeaway = item.get("supplier_takeaway")
    if "supplier_takeaway" in item:
        if not isinstance(takeaway, bool):
            raise PrintConfigError(
                "supplier_takeaway must be true or false.", field=f("supplier_takeaway")
            )
        want.supplier_takeaway = takeaway
    if "supplier_tables" not in item:
        return
    raw = item.get("supplier_tables")
    want.set_supplier_tables = True
    if raw is None:
        return
    if not isinstance(raw, list):
        raise PrintConfigError(
            "supplier_tables must be a list or null.", field=f("supplier_tables")
        )
    tables: list[Table] = []
    for value in raw:
        pk = _uuid_str(value)
        table = shop.table_by_id.get(uuid.UUID(pk)) if pk else None
        if table is None or shop.table_branch_id(table) != want.branch_id:
            branch = shop.branch_by_id.get(want.branch_id)
            raise PrintConfigError(
                f"Not a table of {branch.name if branch else 'this branch'}.",
                field=f("supplier_tables"),
            )
        if table not in tables:
            tables.append(table)
    if not tables and takeaway is False:
        raise PrintConfigError(
            "Pick at least one table or Takeaway & counter.", field=f("supplier_tables")
        )
    want.supplier_tables = tables


def _free_code(tenant: Tenant, base: str, *, taken: set[str] | None = None) -> str:
    """``base``, else ``base-2``, ``base-3`` … not used by ``taken`` (default: any station of
    the shop, every branch — a code shared with another branch's role station would route
    that branch's KOT lines to it)."""
    if taken is None:
        taken = set(PrintStation.objects.for_tenant(tenant).values_list("code", flat=True))
    base = (base or "station")[:CODE_MAX]
    code, n = base, 2
    while code in taken:
        suffix = f"-{n}"
        code = f"{base[: CODE_MAX - len(suffix)]}{suffix}"
        n += 1
    return code


def _split_combined(tenant: Tenant) -> list[str]:
    """Step 1: a station that is both receipt and default kitchen keeps ``is_receipt``; a new
    Kitchen station takes ``is_default_kitchen`` and its printer links."""
    split = []
    for station in PrintStation.objects.for_tenant(tenant).filter(
        is_receipt=True, is_default_kitchen=True
    ):
        station.is_default_kitchen = False
        station.save(update_fields=["is_default_kitchen", "updated_at"])
        kitchen = PrintStation.objects.create(
            tenant=tenant,
            branch_id=station.branch_id,
            code=_free_code(tenant, "kitchen"),
            name="Kitchen",
            is_default_kitchen=True,
            sort_order=station.sort_order,
        )
        kitchen.agents.set(list(station.agents.all()))
        split.append(station.code)
    return split


def _supplier_name(taken: set[str]) -> str:
    """Station name: Supplier, else Supplier 2, Supplier 3 … per branch (the POS KOT strip
    shows it)."""
    name, n = "Supplier", 2
    while name in taken:
        name = f"Supplier {n}"
        n += 1
    return name


def _supplier_stations(tenant: Tenant, wants: list[_Want]) -> tuple[dict, list[str]]:
    """Step 2b (§ Supplier printer): each printer with Supplier keeps its own supplier station
    in its branch, else gets a new one. Returns ``{agent pk: station}`` and the new codes."""
    existing = list(
        PrintStation.objects.for_tenant(tenant)
        .filter(is_supplier=True)
        .prefetch_related("agents")
        .order_by("sort_order", "name", "created_at")
    )
    mine: dict = {}
    for want in wants:
        if not want.supplier:
            continue
        kept = {s.pk for s in mine.values()}
        for station in existing:
            if station.pk in kept or station.branch_id != want.branch_id:
                continue
            if any(a.pk == want.agent.pk for a in station.agents.all()):
                mine[want.agent.pk] = station
                break
    created = []
    for want in wants:
        if not want.supplier or want.agent.pk in mine:
            continue
        names = {s.name for s in mine.values() if s.branch_id == want.branch_id}
        station = PrintStation.objects.create(
            tenant=tenant, branch_id=want.branch_id, code=_free_code(tenant, "supplier"),
            name=_supplier_name(names), is_supplier=True,
        )
        mine[want.agent.pk] = station
        created.append(station.code)
    return mine, created


def _apply_supplier_tables(station: PrintStation, want: _Want) -> None:
    """Save a supplier printer's table picks (§ Supplier printer → Tables)."""
    fields = []
    if want.set_supplier_tables:
        all_tables = want.supplier_tables is None
        if station.supplier_all_tables != all_tables:
            station.supplier_all_tables = all_tables
            fields.append("supplier_all_tables")
        station.supplier_tables.set(want.supplier_tables or [])
    if want.supplier_takeaway is not None and station.supplier_takeaway != want.supplier_takeaway:
        station.supplier_takeaway = want.supplier_takeaway
        fields.append("supplier_takeaway")
    if not station.supplier_all_tables and not station.supplier_takeaway and not (
        station.supplier_tables.exists()
    ):
        raise PrintConfigError(
            "Pick at least one table or Takeaway & counter.",
            field=f"printers[{want.index}].supplier_tables",
        )
    if fields:
        station.save(update_fields=[*fields, "updated_at"])


def _drop_unused_suppliers(tenant: Tenant, keep: list[PrintStation]) -> list[str]:
    """Supplier stations no printer keeps: their waiting slips are cancelled (nobody would
    print them) and the stations deleted. Returns their codes."""
    gone = PrintStation.objects.for_tenant(tenant).filter(is_supplier=True).exclude(
        pk__in=[s.pk for s in keep]
    )
    codes = sorted(gone.values_list("code", flat=True))
    if codes:
        PrintJob.objects.for_tenant(tenant).filter(
            station__in=gone, status=PrintJob.Status.PENDING
        ).update(
            status=PrintJob.Status.CANCELLED,
            error_message="Supplier printer removed.",
            updated_at=timezone.now(),
        )
        gone.delete()
    return codes


def _role_station(tenant: Tenant, branch_id, flag: str) -> PrintStation | None:
    return PrintStation.objects.for_tenant(tenant).filter(branch_id=branch_id, **{flag: True}).first()


def save_printer_map(
    tenant: Tenant, data: Any, *, actor=None, request_id: str = ""
) -> dict[str, Any]:
    """``PUT /ops/tenants/<id>/printer-map/`` — the **whole** map, in one transaction
    (print-jobs.md § Printer map). Raises ``PrintConfigError`` (400) before writing anything.
    Returns the new map.

    Without ``printers`` but with ``receipt_paper_mm`` / ``print_job_timeout_seconds`` it
    saves only those shop settings (§ Paper width: a shop with no print app)."""
    from apps.core.branch_services import ensure_default_branch

    settings_keys = ("receipt_paper_mm", "print_job_timeout_seconds")
    settings_only = (
        isinstance(data, dict)
        and "printers" not in data
        and any(key in data for key in settings_keys)
    )
    if not settings_only and (not isinstance(data, dict) or not isinstance(data.get("printers"), list)):
        raise PrintConfigError("printers must be a list.", field="printers")
    timeout = None
    if "print_job_timeout_seconds" in data:
        timeout = _clean_timeout(data["print_job_timeout_seconds"])
    receipt_paper = None
    if "receipt_paper_mm" in data:
        receipt_paper = _clean_receipt_paper(data["receipt_paper_mm"])
    supplier_addon = _clean_choice(data, "supplier_addon", BranchPrintSettings.SUPPLIER_ADDON_CHOICES)
    supplier_cancel = _clean_choice(
        data, "supplier_cancel", BranchPrintSettings.SUPPLIER_CANCEL_CHOICES
    )
    if settings_only:
        return _save_shop_settings(
            tenant, timeout=timeout, receipt_paper=receipt_paper, actor=actor,
            request_id=request_id,
        )

    with transaction.atomic():
        # One map save per shop at a time.
        Tenant.objects.select_for_update().filter(pk=tenant.pk).first()
        ensure_default_branch(tenant=tenant)
        shop = _Shop(tenant)
        before = {row.agent.agent_id: shop.ticks(row) for row in shop.derive()}
        receipt_paper_before = receipt_paper_mm(tenant)
        addon_before, cancel_before = shop.supplier_choices()
        wants = _validate(shop, data["printers"])

        split = _split_combined(tenant)

        # Step 2: create Bills / Kitchen on demand.
        created = []
        receipt: dict = {}
        kitchen: dict = {}
        for branch in shop.branches:
            mine = [w for w in wants if w.branch_id == branch.id]
            receipt[branch.id] = _role_station(tenant, branch.id, "is_receipt")
            kitchen[branch.id] = _role_station(tenant, branch.id, "is_default_kitchen")
            if receipt[branch.id] is None and any(w.bills for w in mine):
                receipt[branch.id] = PrintStation.objects.create(
                    tenant=tenant, branch=branch, code=_free_code(tenant, "bills"),
                    name="Bills", is_receipt=True,
                )
                created.append(receipt[branch.id].code)
            if kitchen[branch.id] is None and any(w.kot for w in mine):
                kitchen[branch.id] = PrintStation.objects.create(
                    tenant=tenant, branch=branch, code=_free_code(tenant, "kitchen"),
                    name="Kitchen", is_default_kitchen=True,
                )
                created.append(kitchen[branch.id].code)
        supplier_for, new_suppliers = _supplier_stations(tenant, wants)
        created += new_suppliers
        for want in wants:
            if want.supplier:
                _apply_supplier_tables(supplier_for[want.agent.pk], want)

        # Categories / items pointing at a Bills or Kitchen code (a split combined station,
        # a receipt station, a new on-demand code) go back to "": the map shows them as KOT,
        # so that is where they print from now on. A code that is also a section somewhere stays.
        stations = list(PrintStation.objects.for_tenant(tenant))
        role_codes = {s.code for s in stations if not _is_section(s)}
        section_codes = {s.code for s in stations if _is_section(s)}
        cleared_codes = sorted(role_codes - section_codes)
        cleared = clear_print_station_codes(tenant=tenant, codes=cleared_codes, items=True)

        # Step 3: assign. Unlisted printers print nothing.
        listed = {w.agent.pk: w for w in wants}
        switch_changes: dict[str, dict] = {}
        for agent in shop.agents:
            want = listed.get(agent.pk)
            targets: list[PrintStation] = []
            if want is not None:
                if want.bills:
                    targets.append(receipt[want.branch_id])
                if want.kot:
                    targets.append(kitchen[want.branch_id])
                targets += want.sections
                if want.supplier:
                    targets.append(supplier_for[agent.pk])
            agent.stations.set(targets)
            changed = []
            nothing = not targets
            if agent.prints_nothing != nothing:
                agent.prints_nothing = nothing
                changed.append("prints_nothing")
            # Paper (§ Paper width): only when the row sends it; the app picks it up on its
            # next heartbeat.
            if want is not None and want.set_paper and agent.paper_mm != want.paper_mm:
                agent.paper_mm = want.paper_mm
                changed.append("paper_mm")
            for key, value in (want.switches if want is not None else {}).items():
                before_value = getattr(agent, key)
                if before_value != value:
                    switch_changes.setdefault(agent.agent_id, {})[key] = [
                        _switch_audit(before_value), _switch_audit(value)
                    ]
                    setattr(agent, key, value)
                    changed.append(key)
            if changed:
                agent.save(update_fields=[*changed, "updated_at"])
        removed = _drop_unused_suppliers(tenant, list(supplier_for.values()))

        # Step 4: branch settings (row created if missing).
        for branch in shop.branches:
            row, _ = BranchPrintSettings.objects.select_for_update().get_or_create(
                tenant=tenant, branch=branch
            )
            bills = next((w for w in wants if w.branch_id == branch.id and w.bills), None)
            row.routing_managed = True
            row.cash_drawer_enabled = bool(bills and bills.cash_drawer)
            if bills is not None and bills.drawer_pin is not None:
                row.drawer_pin = bills.drawer_pin
            # One choice per shop: every branch gets the same (§ Supplier printer).
            if supplier_addon is not None:
                row.supplier_addon = supplier_addon
            elif branch.id != shop.default_branch_id:
                row.supplier_addon = addon_before
            if supplier_cancel is not None:
                row.supplier_cancel = supplier_cancel
            elif branch.id != shop.default_branch_id:
                row.supplier_cancel = cancel_before
            row.save()

        # Step 5: shop switches follow the ticks (POS print pill / KOT strip stay right).
        tenant.print_bill_on_close = any(w.bills for w in wants)
        tenant.print_kot_on_send = any(w.kot or w.sections or w.supplier for w in wants)
        fields = ["print_bill_on_close", "print_kot_on_send"]
        if timeout is not None:
            tenant.print_job_timeout_seconds = timeout
            fields.append("print_job_timeout_seconds")
        if receipt_paper is not None:
            tenant.receipt_paper_mm = receipt_paper
            fields.append("receipt_paper_mm")
        tenant.save(update_fields=fields)

        after_shop = _Shop(tenant)
        after = {row.agent.agent_id: after_shop.ticks(row) for row in after_shop.derive()}
        payload: dict[str, Any] = {
            "before": before,
            "after": after,
            "print_bill_on_close": tenant.print_bill_on_close,
            "print_kot_on_send": tenant.print_kot_on_send,
            "print_job_timeout_seconds": print_job_timeout_seconds(tenant),
            "receipt_paper_mm": receipt_paper_mm(tenant),
        }
        if receipt_paper_mm(tenant) != receipt_paper_before:
            payload["receipt_paper_mm_before"] = receipt_paper_before
        if split:
            payload["split"] = split
        if created:
            payload["created"] = created
        if removed:
            payload["removed"] = removed
        addon_after, cancel_after = after_shop.supplier_choices()
        if addon_after != addon_before:
            payload["supplier_addon_before"] = addon_before
            payload["supplier_addon"] = addon_after
        if cancel_after != cancel_before:
            payload["supplier_cancel_before"] = cancel_before
            payload["supplier_cancel"] = cancel_after
        if cleared["categories"] or cleared["items"]:
            payload["cleared_codes"] = cleared_codes
        if switch_changes:
            # {agent_id: {field: [before, after]}} — paper low + 1.2.7 switches.
            payload["printer_settings"] = switch_changes
        record_audit(
            action="print.map.update",
            tenant=tenant,
            actor=actor,
            object_type="tenant",
            object_id=str(tenant.id),
            request_id=request_id or "",
            payload=payload,
        )
        return _map_payload(after_shop)


# --- KOT sections ----------------------------------------------------------------------


def get_section(tenant: Tenant, section_id) -> PrintStation | None:
    """A KOT section of the shop (neither receipt nor default kitchen), else None (404)."""
    return (
        PrintStation.objects.for_tenant(tenant)
        .filter(pk=section_id, is_receipt=False, is_default_kitchen=False, is_supplier=False)
        .first()
    )


def _section_payload(tenant: Tenant, station: PrintStation) -> dict[str, Any]:
    ids = [
        str(pk)
        for pk in list_categories(tenant)
        .filter(print_station=station.code)
        .order_by("sort_order", "name")
        .values_list("pk", flat=True)
    ]
    item_ids = [str(i.id) for i in _active_items(tenant) if i.print_station == station.code]
    return {
        "id": str(station.id),
        "branch_id": str(station.branch_id),
        "code": station.code,
        "name": station.name,
        "category_ids": ids,
        "item_ids": item_ids,
    }


def _clean_section_name(tenant: Tenant, raw: Any, branch_id, *, exclude_pk=None) -> str:
    name = raw.strip() if isinstance(raw, str) else ""
    if not name or len(name) > SECTION_NAME_MAX:
        raise PrintConfigError(
            f"Section name must be 1–{SECTION_NAME_MAX} characters.", field="name"
        )
    clash = PrintStation.objects.for_tenant(tenant).filter(
        branch_id=branch_id, is_receipt=False, is_default_kitchen=False, is_supplier=False,
        name__iexact=name,
    )
    if exclude_pk is not None:
        clash = clash.exclude(pk=exclude_pk)
    if clash.exists():
        raise PrintConfigError(f"There is already a KOT section called {name}.", field="name")
    return name


def _clean_category_ids(data: dict, key: str = "category_ids") -> list[str] | None:
    if key not in data:
        return None
    raw = data.get(key)
    if not isinstance(raw, list):
        raise PrintConfigError(f"{key} must be a list.", field=key)
    what = "category" if key == "category_ids" else "menu item"
    out = []
    for value in raw:
        pk = _uuid_str(value)
        if not pk:
            raise PrintConfigError(f"Unknown {what} for this shop.", field=key)
        if pk not in out:
            out.append(pk)
    return out


def _set_categories(tenant: Tenant, code: str, ids: list[str]) -> None:
    try:
        set_print_station_categories(tenant=tenant, code=code, category_ids=ids)
    except ValueError as exc:
        raise PrintConfigError(str(exc), field="category_ids") from exc


def _set_items(tenant: Tenant, code: str, ids: list[str]) -> None:
    try:
        set_print_station_items(tenant=tenant, code=code, item_ids=ids)
    except ValueError as exc:
        raise PrintConfigError(str(exc), field="item_ids") from exc


def _section_code(tenant: Tenant, branch_id, name: str) -> str:
    """Slug of the name, unique in the branch and never the code of a Bills / Kitchen /
    Supplier station in any branch (codes are shared by every branch's menu routing)."""
    stations = PrintStation.objects.for_tenant(tenant)
    taken = set(stations.filter(branch_id=branch_id).values_list("code", flat=True))
    taken |= set(
        stations.filter(Q(is_receipt=True) | Q(is_default_kitchen=True) | Q(is_supplier=True))
        .values_list("code", flat=True)
    )
    return _free_code(tenant, slugify(name)[:CODE_MAX] or "section", taken=taken)


def _audit_section(action, tenant, actor, request_id, station_id, payload):
    record_audit(
        action=action,
        tenant=tenant,
        actor=actor,
        object_type="PrintStation",
        object_id=str(station_id),
        request_id=request_id or "",
        payload=payload,
    )


@transaction.atomic
def create_kot_section(
    tenant: Tenant, data: Any, *, actor=None, request_id: str = ""
) -> dict[str, Any]:
    """``POST /ops/tenants/<id>/kot-sections/`` ``{ name, branch_id?, category_ids? }``."""
    from apps.core.branch_services import ensure_default_branch

    if not isinstance(data, dict):
        raise PrintConfigError("Send { name, branch_id?, category_ids?, item_ids? }.", field="name")
    raw_branch = data.get("branch_id")
    if raw_branch in (None, ""):
        branch = ensure_default_branch(tenant=tenant)
    else:
        pk = _uuid_str(raw_branch)
        branch = Branch.objects.filter(tenant=tenant, pk=pk).first() if pk else None
        if branch is None:
            raise PrintConfigError("Branch not found.", field="branch_id")
    name = _clean_section_name(tenant, data.get("name"), branch.id)
    ids = _clean_category_ids(data)
    item_ids = _clean_category_ids(data, "item_ids")
    station = PrintStation.objects.create(
        tenant=tenant, branch=branch, code=_section_code(tenant, branch.id, name), name=name
    )
    if ids is not None:
        _set_categories(tenant, station.code, ids)
    if item_ids is not None:
        _set_items(tenant, station.code, item_ids)
    out = _section_payload(tenant, station)
    _audit_section(
        "print.section.create", tenant, actor, request_id, station.id,
        {"code": station.code, "name": name, "branch_id": str(branch.id),
         "category_ids": out["category_ids"], "item_ids": out["item_ids"]},
    )
    return out


@transaction.atomic
def update_kot_section(
    tenant: Tenant, station: PrintStation, data: Any, *, actor=None, request_id: str = ""
) -> dict[str, Any]:
    """``PATCH …/kot-sections/<id>/`` ``{ name?, category_ids?, item_ids? }`` — code / branch
    immutable; ``category_ids`` / ``item_ids`` replace the set."""
    if station.tenant_id != tenant.id:
        raise PrintConfigError("Section belongs to another shop.")
    if not isinstance(data, dict):
        data = {}
    for immutable in ("code", "branch_id"):
        if immutable in data:
            raise PrintConfigError(
                "Cannot be changed; delete the section and add it again.", field=immutable
            )
    if not any(key in data for key in ("name", "category_ids", "item_ids")):
        raise PrintConfigError("Send name, category_ids and/or item_ids.", field="name")
    before = _section_payload(tenant, station)
    if "name" in data:
        station.name = _clean_section_name(
            tenant, data.get("name"), station.branch_id, exclude_pk=station.pk
        )
        station.save(update_fields=["name", "updated_at"])
    ids = _clean_category_ids(data)
    item_ids = _clean_category_ids(data, "item_ids")
    if ids is not None:
        _set_categories(tenant, station.code, ids)
    if item_ids is not None:
        _set_items(tenant, station.code, item_ids)
    after = _section_payload(tenant, station)
    keep = ("name", "category_ids", "item_ids")
    _audit_section(
        "print.section.update", tenant, actor, request_id, station.id,
        {
            "code": station.code,
            "before": {k: before[k] for k in keep},
            "after": {k: after[k] for k in keep},
        },
    )
    return after


@transaction.atomic
def delete_kot_section(
    tenant: Tenant, station: PrintStation, *, actor=None, request_id: str = ""
) -> None:
    """``DELETE …/kot-sections/<id>/``: queued jobs → unrouted, links dropped. In a managed
    branch a printer left with no station prints nothing; categories with the code go back
    to "" unless another branch still has a section with that code."""
    if station.tenant_id != tenant.id:
        raise PrintConfigError("Section belongs to another shop.")
    snapshot = _section_payload(tenant, station)
    agents = list(station.agents.all())
    code, branch_id = station.code, station.branch_id
    station.delete()
    managed = BranchPrintSettings.objects.for_tenant(tenant).filter(
        branch_id=branch_id, routing_managed=True
    ).exists()
    if managed:
        for agent in agents:
            if not agent.prints_nothing and not agent.stations.exists():
                agent.prints_nothing = True
                agent.save(update_fields=["prints_nothing", "updated_at"])
    still_used = PrintStation.objects.for_tenant(tenant).filter(
        code=code, is_receipt=False, is_default_kitchen=False, is_supplier=False
    ).exists()
    if not still_used:
        clear_print_station_codes(tenant=tenant, codes=[code], items=True)
    _audit_section(
        "print.section.delete", tenant, actor, request_id, snapshot["id"],
        {
            "code": code,
            "name": snapshot["name"],
            "branch_id": snapshot["branch_id"],
            "category_ids": snapshot["category_ids"],
            "item_ids": snapshot["item_ids"],
            "agents": sorted(a.agent_id for a in agents),
        },
    )
