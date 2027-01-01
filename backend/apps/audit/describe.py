"""Plain audit rows — docs/v2/types/audit.md § Plain rows (2026-10-30).

One registry turns an ``AuditLog`` row into what an owner reads instead of ids and JSON:

* ``kind`` (the tab), ``label`` (the chip), ``who`` + ``text`` (one sentence), ``note`` (second
  line), ``money`` (``{delta, before, after}``), ``details`` (``[{label, value}]``) and
  ``needs_look`` (the reason text, § Needs a look).
* Money inside text is a ``{m:<amount>}`` token that the client formats with the shop's
  ``currency_code``: the server never writes a currency symbol.
* Bill numbers, tables and names come from one bulk lookup per page (``Lookups``), never one
  query per row, and only from the row's own shop.
* An action missing from ``REGISTRY`` falls back to its family's kind (``FAMILY_KINDS``) or
  ``other``, with its code in words. ``apps/audit/tests/test_describe.py`` scans the backend for
  every action it writes and fails on a missing one.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from django.db.models import Exists, OuterRef, Q

from apps.audit.groups import VOID_ACTIONS
from apps.audit.models import AuditLog

logger = logging.getLogger(__name__)

# --- kinds (audit.md § Kinds) -------------------------------------------------------------

MONEY_LOST = "money_lost"
MONEY_IN = "money_in"
CASH_DAY = "cash_day"
MENU = "menu"
STAFF = "staff"
SETTINGS = "settings"
SIGN_IN = "sign_in"
ORDERS = "orders"
OTHER = "other"

#: The tabs, in page order; ``meta.counts`` has one entry per tab plus ``all``.
TAB_KINDS: tuple[str, ...] = (MONEY_LOST, MONEY_IN, CASH_DAY, MENU, STAFF, SETTINGS, SIGN_IN, ORDERS)
KINDS: tuple[str, ...] = (*TAB_KINDS, OTHER)
#: ``?kind=`` values: a kind, or ``voids`` (= ``?group=voids``).
VOIDS = "voids"
KIND_FILTERS: tuple[str, ...] = (*KINDS, VOIDS)
#: "All" leaves these out (order and KOT rows would bury voids and refunds).
HIDDEN_BY_DEFAULT: tuple[str, ...] = (ORDERS,)

#: An action missing from the registry takes the kind of its family (first prefix match).
#: Every registered action under a prefix has that same kind (tested), so ``kind_q`` and
#: ``kind_of`` always agree.
FAMILY_KINDS: tuple[tuple[str, str], ...] = (
    ("cashdesk.", CASH_DAY),
    ("expense.", CASH_DAY),
    ("expense_type.", SETTINGS),
    ("credit_note.", MONEY_IN),
    ("catalog.", MENU),
    ("inventory.", MENU),
    ("staff.", STAFF),
    ("payroll.", STAFF),
    ("biometric.staff_", STAFF),
    ("biometric.device_", SETTINGS),
    ("tenant.", SETTINGS),
    ("tax_profile.", SETTINGS),
    ("print.", SETTINGS),
    ("plan.modules.", SETTINGS),
    ("ops.", SETTINGS),
)

# --- needs a look (audit.md § Needs a look) ------------------------------------------------

LOOK_DRAWER = "Drawer opened, no sale"
LOOK_REFUND = "Refund"
LOOK_AFTER_KOT = "Removed after KOT"
LOOK_PRICE = "Price changed in service"
LOOK_NEW_DEVICE = "New device"
#: A price change "in service": the shop closed a bill this close before or after it.
SERVICE_WINDOW = timedelta(hours=2)
PRICE_ACTIONS: tuple[str, ...] = ("catalog.item.update", "catalog.variant.update")
PRICE_FIELDS: tuple[str, ...] = ("base_price", "price")
NEEDS_LOOK_ACTIONS: tuple[str, ...] = (
    "cash_drawer.open",
    "invoice.refund",
    "order.line.void",
    "invoice.remove_items",
    "order.line.quantity_decrease",
    "order.cancel",
    *PRICE_ACTIONS,
    "auth.login",
)
PENDING = "pending"

# --- words ---------------------------------------------------------------------------------

PAY_METHOD = {"cash": "in cash", "upi": "by UPI", "card": "by card", "none": "as credit only"}
PAY_METHOD_NAME = {"cash": "Cash", "upi": "UPI", "card": "Card", "none": "No money back (credit only)"}
REFUND_REASON = {
    "returned": "Goods returned",
    "wrong_item": "Wrong item served",
    "quality": "Quality complaint",
    "overcharge": "Overcharged",
    "other": "Other",
}
REFUND_MODE = {"full": "Whole bill", "lines": "Some items", "amount": "An amount"}
WASTE_CATEGORY = {
    "expired": "expired",
    "spoiled": "spoiled",
    "prep": "prep waste",
    "plate": "plate waste",
    "other": "other",
}
STOCK_KIND = {
    "receive": "received",
    "adjust": "corrected",
    "sale_deduct": "sold",
    "waste": "wasted",
    "transfer_out": "sent out",
    "transfer_in": "got in",
}
APPROVAL_WORDS = {
    "void_line": "voiding an item",
    "cancel_order": "cancelling an order",
    "discount": "a discount",
    "service_charge_remove": "lowering the service charge",
    "discard_invoice": "discarding a bill",
    "refund": "a refund",
    "reprint": "a reprint",
    "no_charge": "a no-charge bill",
    "price_override": "a price change",
    "cash_variance": "a cash difference",
    "open_drawer": "opening the drawer",
    "remove_bill_items": "removing items from a bill",
}
KITCHEN_STATUS = {
    "pending": "Not sent to the kitchen yet",
    "preparing": "Being cooked",
    "ready": "Ready in the kitchen",
    "served": "Already served",
    "void": "Voided",
}
SURFACE_WORDS = {"pos": "the POS", "admin": "Admin", "kds": "the kitchen screen"}

#: before → after field names in words (details and sentences).
FIELD_WORDS: dict[str, str] = {
    # menu
    "name": "name",
    "base_price": "price",
    "price": "price",
    "packing_charge": "parcel charge",
    "is_active": "in use",
    "is_available": "available",
    "tax_profile_id": "tax rate",
    "category_id": "category",
    "short_code": "quick code",
    "short_name": "short name",
    "cooking_time": "cooking time",
    "cook_minutes": "cook minutes",
    "recipe_share": "recipe share",
    "min_select": "least choices",
    "max_select": "most choices",
    "sort_order": "position",
    "text": "text",
    "category_ids": "categories",
    "group_ids": "add-on groups",
    # stock
    "qty_on_hand": "stock",
    # bill
    "discount_type": "discount type",
    "discount_value": "discount",
    "discount_amount": "discount amount",
    "discount_reason": "discount reason",
    "service_charge_type": "service charge type",
    "service_charge_value": "service charge",
    "service_charge_amount": "service charge amount",
    "total": "bill total",
    "status": "status",
    # staff
    "login_name": "sign-in name",
    "role": "role",
    "full_name": "name",
    "phone": "phone",
    "job_title": "job",
    "work_start": "start time",
    "work_end": "end time",
    "device_user_id": "device ID",
    # shop settings
    "waiters_can_bill": "waiters can bill",
    "packing_charge_enabled": "parcel charge",
    "prices_include_tax": "prices include tax",
    "tokens_enabled": "token numbers",
    "token_max": "highest token",
    "paid_bill_print": "print paid bills",
    "manager_pin_required": "manager PIN",
    "manager_pin_skip": "PIN-free actions",
    "bill_look": "bill look",
    "bill_brand_line": "MeelMate line on bills",
    "bill_upi_qr": "UPI QR on bills",
    "bill_waiter_name": "waiter name on bills",
    "pos_top_sellers": "top sellers on POS",
    "staff_app_attendance": "attendance in staff app",
    "expense_voucher_print": "expense voucher printing",
    "ring_food_on": "food served? ring",
    "ring_food_minutes": "food served? ring (minutes)",
    "ring_table_on": "ask for more / close bill ring",
    "ring_table_minutes": "ask for more / close bill ring (minutes)",
    "ring_parcel_on": "parcel check ring",
    "ring_parcel_minutes": "parcel check ring (minutes)",
    "print_bill_on_close": "print bill on close",
    "print_kot_on_send": "print KOT on send",
    "receipt_paper_mm": "bill paper (mm)",
    "print_job_timeout_seconds": "print wait (seconds)",
    # tax
    "code": "code",
    "rate_percent": "rate (%)",
    "split_halves": "CGST + SGST split",
    "is_default": "default",
    # shop details
    "legal_name": "legal name",
    "gstin": "GSTIN",
    "fssai_license": "FSSAI number",
    "tax_regime": "tax type",
    "state_code": "state code",
    "address_line1": "address",
    "address_line2": "address line 2",
    "city": "city",
    "pincode": "PIN code",
    "phone": "phone",
    "bill_footer": "bill footer",
    "upi_vpa": "UPI ID",
    "upi_payee_name": "UPI name",
    # attendance
    "label": "name",
    "serial_number": "serial number",
    "branch_id": "branch",
    "profile_id": "profile",
    "double_tap_seconds": "double tap (seconds)",
    "max_shift_hours": "longest shift (hours)",
    "late_grace_minutes": "late grace (minutes)",
    "half_day_minutes": "half day (minutes)",
    # print copies
    "bill": "bill copies",
    "kot": "KOT copies",
    "credit_note": "credit note copies",
    "z_report": "day report copies",
}
MONEY_FIELDS = frozenset(
    {"base_price", "price", "packing_charge", "discount_amount", "service_charge_amount", "total"}
)
QTY_FIELDS = frozenset({"qty_on_hand"})
#: Switches stored as "True"/"False" (``_setting_str``) or JSON booleans → "on" / "off".
BOOL_FIELDS = frozenset({
    "waiters_can_bill", "packing_charge_enabled", "prices_include_tax", "tokens_enabled",
    "manager_pin_required", "bill_brand_line", "bill_upi_qr", "bill_waiter_name",
    "pos_top_sellers", "print_bill_on_close", "print_kot_on_send", "split_halves",
    "staff_app_attendance",
    "ring_food_on", "ring_table_on", "ring_parcel_on",
    "expense_voucher_print",
})
VALUE_WORDS = {
    "classic": "Classic",
    "khamang": "Khamang",
    "always": "always",
    "skip_after_pre_bill": "not when a pre-bill was printed",
    "on_request": "only when asked",
    "percent": "percent",
    "fixed": "fixed amount",
    "nc": "free",
    "none": "none",
    "trial": "trial",
    "active": "active",
    "expired": "expired",
    "suspended": "suspended",
    "regular": "regular GST",
    "composition": "composition",
    "unregistered": "no GST",
}
TRUE_WORDS = ("true", "yes", "on", "1")
FALSE_WORDS = ("false", "no", "off", "0")


# --- small helpers ---------------------------------------------------------------------------

def _dec(raw) -> Decimal | None:
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        return Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError):
        return None


def amount(raw) -> str | None:
    """A money amount as a 2-place decimal string ("240.00"), else ``None``."""
    d = _dec(raw)
    return None if d is None else str(d.quantize(Decimal("0.01")))


def m(raw) -> str:
    """Money token for text and details: ``{m:240.00}``."""
    a = amount(raw)
    return f"{{m:{a}}}" if a is not None else str(raw or "")


def qty(raw) -> str:
    """``"1.000"`` → ``"1"``, ``"0.500"`` → ``"0.5"``."""
    d = _dec(raw)
    if d is None:
        return str(raw or "")
    text = format(d.normalize(), "f")
    return text


def money(delta, before=None, after=None) -> dict | None:
    d = amount(delta)
    if d is None:
        return None
    return {"delta": d, "before": amount(before), "after": amount(after)}


def words(code: str) -> str:
    """``invoice.remove_items`` → ``"Invoice remove items"``."""
    text = " ".join(part.replace("_", " ") for part in (code or "").split(".") if part)
    return text[:1].upper() + text[1:] if text else "Activity"


def cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def join_and(parts: Iterable[str]) -> str:
    items = [p for p in parts if p]
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def items_phrase(lines, qty_key: str = "quantity", limit: int = 3) -> str:
    """``[{name, quantity}]`` → ``"1× Tea, 2× Vada and 3 more"``."""
    rows = [ln for ln in (lines or []) if isinstance(ln, dict)]
    parts = [f"{qty(ln.get(qty_key))}× {ln.get('name') or 'item'}" for ln in rows[:limit]]
    if len(rows) > limit:
        return f"{', '.join(parts)} and {len(rows) - limit} more"
    return join_and(parts)


def display_name(user) -> str:
    """The full name when set (staff.md § Staff with no login), else the sign-in name with a
    capital first letter ("shabeer" → "Shabeer"), as on bills."""
    full = (getattr(user, "full_name", "") or "").strip()
    if full:
        return full
    name = (getattr(user, "login_name", "") or getattr(user, "email", "") or "").strip()
    return cap(name)


def _is_uuid(raw) -> bool:
    try:
        UUID(str(raw))
        return True
    except (TypeError, ValueError):
        return False


def _truthy(raw) -> bool | None:
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower() if raw is not None else ""
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    return None


def field_label(name: str) -> str:
    return FIELD_WORDS.get(name, name.replace("_", " "))


def field_value(name: str, value) -> str:
    """A before / after value in words (money as a token, switches as on / off)."""
    if value is None or value == "" or value == []:
        return "blank"
    if name in MONEY_FIELDS:
        return m(value)
    if name in QTY_FIELDS:
        return qty(value)
    flag = _truthy(value) if (isinstance(value, bool) or name.startswith("is_") or name in BOOL_FIELDS) else None
    if flag is not None:
        return "on" if flag else "off"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value) or "blank"
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items())
    text = str(value)
    return VALUE_WORDS.get(text, text)


def _is_id_field(name: str) -> bool:
    return name.endswith("_id") or name.endswith("_ids")


def change_phrase(name: str, before, after) -> str:
    """``"price {m:1200.00} → {m:1280.00}"`` (ids: ``"category changed"``)."""
    label = field_label(name)
    if _is_id_field(name):
        return f"{label} changed"
    return f"{label} {field_value(name, before)} → {field_value(name, after)}"


def change_details(before: dict, after: dict, keys: Iterable[str] | None = None) -> list[dict]:
    out = []
    for key in keys if keys is not None else list(after):
        label = cap(field_label(key))
        if _is_id_field(key):
            out.append({"label": label, "value": "changed"})
        else:
            out.append({
                "label": label,
                "value": f"{field_value(key, before.get(key))} → {field_value(key, after.get(key))}",
            })
    return out


def _changes(p: dict) -> tuple[list[str], dict, dict]:
    """``payload.changed/before/after`` (``audit_request(before=, after=)``)."""
    before = p.get("before") if isinstance(p.get("before"), dict) else {}
    after = p.get("after") if isinstance(p.get("after"), dict) else {}
    changed = p.get("changed")
    if not isinstance(changed, list):
        changed = [k for k in after if before.get(k) != after.get(k)]
    return [str(k) for k in changed], before, after


def _from_to_changes(p: dict) -> tuple[list[str], dict, dict]:
    """``payload.changed = {field: {from, to}}`` (shop details, public page)."""
    raw = p.get("changed") if isinstance(p.get("changed"), dict) else {}
    keys, before, after = [], {}, {}
    for k, v in raw.items():
        if isinstance(v, dict):
            keys.append(str(k))
            before[k], after[k] = v.get("from"), v.get("to")
    return keys, before, after


def _detail(label: str, value) -> dict | None:
    if value is None or value == "":
        return None
    return {"label": label, "value": str(value)}


def _note(*parts) -> str:
    return " · ".join(str(p) for p in parts if p)


# --- bulk lookups ---------------------------------------------------------------------------

@dataclass
class BillRef:
    number: str
    status: str
    provisional: bool


@dataclass
class OrderRef:
    number: str
    place: str
    at_table: bool


def _place(table_id, table_label: str, token_number) -> tuple[str, bool]:
    """Where an order is: "Table T4", "Token 12", or the label the POS shows ("Counter",
    "Takeaway") — ``table_label`` holds those for non-table orders."""
    label = (table_label or "").strip()
    if table_id:
        return (f"Table {label}" if label else "a table"), True
    if token_number:
        return f"Token {token_number}", False
    return (label or "Takeaway"), False


class Lookups:
    """Everything the sentences need for one page of rows, in a fixed number of queries."""

    def __init__(self, rows: list[AuditLog]):
        from apps.core.models import User

        self.rows = rows
        tenant_ids = {r.tenant_id for r in rows if r.tenant_id}
        inv_ids: set[str] = set()
        order_ids: set[str] = set()
        user_ids: set[str] = set()
        variant_ids: set[str] = set()
        item_ids: set[str] = set()
        for r in rows:
            p = payload_of(r)
            otype = (r.object_type or "").lower()
            if otype == "invoice":
                inv_ids.add(r.object_id)
            elif otype == "order":
                order_ids.add(r.object_id)
            elif otype == "user":
                user_ids.add(r.object_id)
            elif otype == "menuitemvariant":
                variant_ids.add(r.object_id)
            elif otype == "menuitem" and r.action == "catalog.item.availability":
                item_ids.add(r.object_id)
            for key in ("invoice_id",):
                if p.get(key):
                    inv_ids.add(str(p[key]))
            for key in ("order_id", "to_order_id"):
                if p.get(key):
                    order_ids.add(str(p[key]))
            for key in ("approved_by", "requested_by", "user_id", "staff_id"):
                if p.get(key):
                    user_ids.add(str(p[key]))
        inv_ids = {i for i in inv_ids if _is_uuid(i)}
        order_ids = {i for i in order_ids if _is_uuid(i)}
        user_ids = {i for i in user_ids if _is_uuid(i)}
        variant_ids = {i for i in variant_ids if _is_uuid(i)}
        item_ids = {i for i in item_ids if _is_uuid(i)}

        # (tenant_id, id) keys: a row only ever reads its own shop's bills / orders / names.
        self.bills: dict[tuple, BillRef] = {}
        self.orders: dict[tuple, OrderRef] = {}
        self.bill_order: dict[tuple, str] = {}
        self.users: dict[str, Any] = {}
        self.variants: dict[tuple, str] = {}
        self.items: dict[tuple, str] = {}
        self.busy: set[str] = set()
        if tenant_ids:
            self._load_bills(tenant_ids, inv_ids, order_ids)
            self._load_menu(tenant_ids, variant_ids, item_ids)
        if user_ids:
            self.users = {str(u.id): u for u in User.objects.filter(pk__in=user_ids)}
        self._load_busy(rows)

    def _load_bills(self, tenant_ids, inv_ids, order_ids) -> None:
        from apps.billing.models import Invoice
        from apps.fiscal.numbering import is_provisional_number
        from apps.orders.models import Order, OrderLine

        if inv_ids:
            for row in Invoice.objects.filter(pk__in=inv_ids, tenant_id__in=tenant_ids).values(
                "id", "tenant_id", "number", "status"
            ):
                self.bills[(row["tenant_id"], str(row["id"]))] = BillRef(
                    number=row["number"],
                    status=row["status"],
                    provisional=is_provisional_number(row["number"]),
                )
        if not (inv_ids or order_ids):
            return
        fields = ("id", "tenant_id", "number", "table_id", "table_label", "token_number", "invoice_id")
        found = (
            Order.objects.filter(tenant_id__in=tenant_ids)
            .filter(Q(pk__in=order_ids) | Q(invoice_id__in=inv_ids))
            .order_by()
            .values(*fields)
        )
        for row in found:
            self._add_order(row["tenant_id"], row)
            if row["invoice_id"]:
                self.bill_order.setdefault((row["tenant_id"], str(row["invoice_id"])), str(row["id"]))
        missing = [i for (t, i) in self.bills if (t, i) not in self.bill_order]
        if missing:
            # Split bills: the order points at one bill; its lines point at each.
            lines = (
                OrderLine.objects.filter(tenant_id__in=tenant_ids, invoice_id__in=missing)
                .order_by()
                .values(
                    "tenant_id", "invoice_id", "order_id", "order__number", "order__table_id",
                    "order__table_label", "order__token_number",
                )
                .distinct()
            )
            for row in lines:
                key = (row["tenant_id"], str(row["invoice_id"]))
                if key in self.bill_order:
                    continue
                self.bill_order[key] = str(row["order_id"])
                self._add_order(row["tenant_id"], {
                    "id": row["order_id"],
                    "number": row["order__number"],
                    "table_id": row["order__table_id"],
                    "table_label": row["order__table_label"],
                    "token_number": row["order__token_number"],
                })

    def _add_order(self, tenant_id, row: dict) -> None:
        place, at_table = _place(row["table_id"], row["table_label"], row["token_number"])
        self.orders[(tenant_id, str(row["id"]))] = OrderRef(
            number=row["number"], place=place, at_table=at_table
        )

    def _load_menu(self, tenant_ids, variant_ids, item_ids) -> None:
        from apps.catalog.models import MenuItem, MenuItemVariant

        if variant_ids:
            for row in MenuItemVariant.objects.filter(
                pk__in=variant_ids, tenant_id__in=tenant_ids
            ).values("id", "tenant_id", "name", "item__name"):
                self.variants[(row["tenant_id"], str(row["id"]))] = (
                    f"{row['item__name']} ({row['name']})"
                )
        if item_ids:
            for row in MenuItem.objects.filter(pk__in=item_ids, tenant_id__in=tenant_ids).values(
                "id", "tenant_id", "name"
            ):
                self.items[(row["tenant_id"], str(row["id"]))] = row["name"]

    def _load_busy(self, rows) -> None:
        ids = [r.id for r in rows if is_price_change(r)]
        if ids:
            self.busy = set(busy_price_rows(AuditLog.objects.filter(pk__in=ids)))

    # -- reads (always within the row's shop) --

    def bill(self, row: AuditLog, invoice_id) -> BillRef | None:
        return self.bills.get((row.tenant_id, str(invoice_id or "")))

    def order(self, row: AuditLog, order_id) -> OrderRef | None:
        return self.orders.get((row.tenant_id, str(order_id or "")))

    def order_of_bill(self, row: AuditLog, invoice_id) -> OrderRef | None:
        oid = self.bill_order.get((row.tenant_id, str(invoice_id or "")))
        return self.order(row, oid) if oid else None

    def user(self, row: AuditLog, user_id):
        user = self.users.get(str(user_id or ""))
        if user is None or row.tenant_id is None or user.tenant_id != row.tenant_id:
            return None
        return user


def busy_price_rows(qs) -> list:
    """Ids of price-change rows with a bill closed in the same shop within 2 h either side
    (§ Needs a look "Price changed in service"). One query."""
    from apps.billing.models import Invoice

    closed_near = Invoice.objects.filter(
        tenant_id=OuterRef("tenant_id"),
        status=Invoice.Status.CLOSED,
        closed_at__gte=OuterRef("created_at") - SERVICE_WINDOW,
        closed_at__lte=OuterRef("created_at") + SERVICE_WINDOW,
    )
    return list(
        qs.order_by().annotate(_busy=Exists(closed_near)).filter(_busy=True).values_list("id", flat=True)
    )


def payload_of(row: AuditLog) -> dict:
    return row.payload if isinstance(row.payload, dict) else {}


def is_price_change(row: AuditLog) -> bool:
    if row.action not in PRICE_ACTIONS:
        return False
    changed = payload_of(row).get("changed")
    return isinstance(changed, list) and any(f in changed for f in PRICE_FIELDS)


# --- sentence context ----------------------------------------------------------------------

@dataclass
class Out:
    text: str
    note: str = ""
    money: dict | None = None
    details: list = field(default_factory=list)
    label: str | None = None


@dataclass
class Ctx:
    row: AuditLog
    p: dict
    look: Lookups

    # people

    def name(self, user_id) -> str:
        user = self.look.user(self.row, user_id)
        return display_name(user) if user is not None else ""

    def approver(self):
        """The manager who OK'd it; none when they did it themselves."""
        aid = str(self.p.get("approved_by") or "")
        if not aid or aid == str(self.row.actor_id or ""):
            return None
        return self.look.user(self.row, aid)

    def okd_note(self) -> str:
        user = self.approver()
        return f"OK'd by {display_name(user)}" if user is not None else ""

    def okd_detail(self) -> dict | None:
        user = self.approver()
        if user is None:
            return None
        return {"label": "OK'd by", "value": f"{display_name(user)} ({user.role})"}

    # bills and orders

    def invoice_id(self) -> str:
        if (self.row.object_type or "").lower() == "invoice":
            return self.row.object_id
        return str(self.p.get("invoice_id") or "")

    def order_id(self) -> str:
        if (self.row.object_type or "") == "Order":
            return self.row.object_id
        return str(self.p.get("order_id") or "")

    def place(self, invoice_id: str = "", order_id: str = "") -> OrderRef | None:
        ref = self.look.order(self.row, order_id) if order_id else None
        if ref is None and invoice_id:
            ref = self.look.order_of_bill(self.row, invoice_id)
        return ref

    def _bill(self, invoice_id: str, number: str) -> tuple[str, bool]:
        """(number or "", is a real closed / issued number)."""
        from apps.fiscal.numbering import is_provisional_number

        bill = self.look.bill(self.row, invoice_id) if invoice_id else None
        if bill is not None:
            return bill.number, not bill.provisional
        return number or "", bool(number) and not is_provisional_number(number)

    def bill_phrase(self, invoice_id: str | None = None, order_id: str | None = None,
                    number: str = "") -> str:
        """Inside a sentence: "bill M-0412", "Table 4's bill", "the Counter bill"."""
        invoice_id = self.invoice_id() if invoice_id is None else invoice_id
        order_id = self.order_id() if order_id is None else order_id
        num, real = self._bill(invoice_id, number or str(self.p.get("number") or ""))
        if real:
            return f"bill {num}"
        ref = self.place(invoice_id, order_id)
        if ref is None:
            return "an open bill"
        return f"{ref.place}'s bill" if ref.at_table else f"the {ref.place} bill"

    def bill_value(self, invoice_id: str | None = None, order_id: str | None = None,
                   number: str = "") -> str:
        """Details value: "Table 4 · open bill", "Bill M-0412 · Table 4"."""
        invoice_id = self.invoice_id() if invoice_id is None else invoice_id
        order_id = self.order_id() if order_id is None else order_id
        num, real = self._bill(invoice_id, number or str(self.p.get("number") or ""))
        ref = self.place(invoice_id, order_id)
        if real:
            return f"Bill {num} · {ref.place}" if ref else f"Bill {num}"
        bill = self.look.bill(self.row, invoice_id) if invoice_id else None
        state = "discarded bill" if bill is not None and bill.status == "void" else "open bill"
        return f"{ref.place} · {state}" if ref else cap(state)

    def bill_detail(self, **kw) -> dict:
        return {"label": "Bill", "value": self.bill_value(**kw)}

    def order_phrase(self, order_id: str | None = None, number: str = "") -> str:
        order_id = self.order_id() if order_id is None else order_id
        ref = self.look.order(self.row, order_id) if order_id else None
        if ref is not None:
            return f"{ref.place}'s order" if ref.at_table else f"the {ref.place} order"
        num = number or str(self.p.get("number") or "")
        return f"order {num}" if num else "an order"

    def order_value(self, order_id: str | None = None, number: str = "") -> str:
        order_id = self.order_id() if order_id is None else order_id
        ref = self.look.order(self.row, order_id) if order_id else None
        if ref is not None:
            return f"{ref.place} · {ref.number}"
        return number or str(self.p.get("number") or "") or "Unknown"


Builder = Callable[[Ctx], Out]


@dataclass(frozen=True)
class Spec:
    kind: str
    label: str
    build: Builder


REGISTRY: dict[str, Spec] = {}


def _reg(actions: str | tuple[str, ...], kind: str, label: str):
    def deco(fn: Builder) -> Builder:
        for action in (actions,) if isinstance(actions, str) else actions:
            REGISTRY[action] = Spec(kind=kind, label=label, build=fn)
        return fn
    return deco


def _reason_details(c: Ctx, reason: str = "") -> list:
    return [d for d in (_detail("Reason", reason), c.okd_detail()) if d]


# --- money lost ----------------------------------------------------------------------------

@_reg("invoice.remove_items", MONEY_LOST, "Item removed")
def _remove_items(c: Ctx) -> Out:
    p = c.p
    lines = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict)]
    text = f"removed {items_phrase(lines, 'quantity_removed')} from {c.bill_phrase()}"
    reason = str(p.get("reason") or "")
    fired = [ln for ln in lines if ln.get("was_status") and ln.get("was_status") != PENDING]
    details = [
        _detail("Bill total", f"{m(p.get('total_before'))} → {m(p.get('total_after'))}")
        if p.get("total_before") is not None else None,
        _detail("Reason", reason),
        {"label": "Kitchen",
         "value": "Already sent to the kitchen" if fired else "Not sent to the kitchen yet"},
        c.okd_detail(),
        c.bill_detail(),
    ]
    for ln in lines:
        before, removed = _dec(ln.get("quantity_before")), _dec(ln.get("quantity_removed"))
        if before is not None and removed is not None and removed < before:
            details.append(_detail(
                ln.get("name") or "Item", f"{qty(before)} → {qty(before - removed)}"
            ))
    # What the bill really lost (tax included): total after − before; the items' own value
    # (removed_value) only when the totals are missing.
    removed_value = _dec(p.get("removed_value"))
    t_before, t_after = _dec(p.get("total_before")), _dec(p.get("total_after"))
    delta = t_after - t_before if t_before is not None and t_after is not None else (
        -removed_value if removed_value is not None else None
    )
    return Out(
        text=text,
        note=_note(reason, c.okd_note()),
        money=money(delta, p.get("total_before"), p.get("total_after"))
        if delta is not None else None,
        details=[d for d in details if d],
    )


@_reg("order.line.void", MONEY_LOST, "Item voided")
def _line_void(c: Ctx) -> Out:
    p = c.p
    reason = str(p.get("reason") or "")
    status = str(p.get("was_status") or "")
    kitchen = ""
    if status:
        kitchen = "Not sent to the kitchen yet" if status == PENDING else "Already sent to the kitchen"
    details = [
        _detail("Item", f"{qty(p.get('quantity'))}× {p.get('name') or 'item'}"),
        _detail("Reason", reason),
        _detail("Kitchen", kitchen),
        c.okd_detail(),
        {"label": "Order", "value": c.order_value()},
    ]
    return Out(
        text=f"voided {qty(p.get('quantity'))}× {p.get('name') or 'an item'} on {c.order_phrase()}",
        note=_note(reason, c.okd_note()),
        details=[d for d in details if d],
    )


@_reg("order.cancel", MONEY_LOST, "Order cancelled")
def _order_cancel(c: Ctx) -> Out:
    p = c.p
    lines = p.get("lines") or []
    reason = str(p.get("reason") or "")
    fired = any(isinstance(ln, dict) and ln.get("status") not in (None, "", PENDING) for ln in lines)
    text = f"cancelled {c.order_phrase()}"
    if lines:
        text += f" ({items_phrase(lines)})"
    details = [
        _detail("Items", items_phrase(lines, limit=20)),
        _detail("Reason", reason),
        {"label": "Kitchen",
         "value": "Already sent to the kitchen" if fired else "Not sent to the kitchen yet"}
        if lines else None,
        c.okd_detail(),
        {"label": "Order", "value": c.order_value()},
    ]
    return Out(text=text, note=_note(reason, c.okd_note()), details=[d for d in details if d])


@_reg("order.line.quantity_decrease", MONEY_LOST, "Item reduced")
def _qty_decrease(c: Ctx) -> Out:
    p = c.p
    reason = str(p.get("reason") or "")
    name = p.get("name") or "an item"
    details = [
        _detail("Quantity", f"{qty(p.get('before_quantity'))} → {qty(p.get('after_quantity'))}"),
        _detail("Reason", reason),
        {"label": "Kitchen", "value": "Already sent to the kitchen"},
        c.okd_detail(),
        {"label": "Order", "value": c.order_value()},
    ]
    return Out(
        text=(f"cut {name} from {qty(p.get('before_quantity'))} to {qty(p.get('after_quantity'))} "
              f"on {c.order_phrase()}"),
        note=_note(reason, c.okd_note()),
        details=[d for d in details if d],
    )


@_reg("invoice.refund", MONEY_LOST, "Refund")
def _refund(c: Ctx) -> Out:
    p = c.p
    inv = str(p.get("invoice_id") or "")
    method = str(p.get("refund_method") or "")
    reason = REFUND_REASON.get(str(p.get("reason_code") or ""), words(str(p.get("reason_code") or "")))
    reason_note = str(p.get("reason_note") or "")
    total = _dec(p.get("total"))
    bill = c.bill_phrase(invoice_id=inv, order_id="", number=str(p.get("invoice_number") or ""))
    text = f"refunded {m(total)} on {bill}" if total is not None else f"refunded {bill}"
    if method in PAY_METHOD:
        text += f" {PAY_METHOD[method]}"
    details = [
        _detail("Refund", m(total)) if total is not None else None,
        _detail("How", PAY_METHOD_NAME.get(method, method)),
        _detail("Reason", _note(reason, reason_note)),
        _detail("What", REFUND_MODE.get(str(p.get("mode") or ""), "")),
        {"label": "Stock", "value": "Put back in stock"} if p.get("restock") else None,
        _detail("Credit note", p.get("credit_note")),
        c.okd_detail(),
        c.bill_detail(invoice_id=inv, order_id="", number=str(p.get("invoice_number") or "")),
    ]
    return Out(
        text=text,
        note=_note(reason_note or reason, c.okd_note()),
        money=money(-total) if total is not None else None,
        details=[d for d in details if d],
    )


@_reg("invoice.pricing", MONEY_LOST, "Discount")
def _pricing(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    bill = c.bill_phrase()
    label = None
    d_type = str(after.get("discount_type", before.get("discount_type", "")) or "")
    discount_keys = {"discount_type", "discount_value", "discount_amount"}
    if discount_keys & set(keys):
        if d_type in ("", "none"):
            text = f"removed the discount on {bill}"
        elif d_type == "percent":
            text = f"gave {qty(after.get('discount_value'))}% off on {bill}"
        else:
            text = f"gave {m(after.get('discount_value'))} off on {bill}"
    elif "discount_reason" in keys:
        text = f"changed the discount reason on {bill}"
    elif {"service_charge_type", "service_charge_value", "service_charge_amount"} & set(keys):
        label = "Service charge"
        sc_type = str(after.get("service_charge_type", "") or "")
        text = (f"removed the service charge on {bill}" if sc_type == "none"
                else f"changed the service charge on {bill}")
    else:
        text = f"changed the price on {bill}"
    reason = str(after.get("discount_reason") or before.get("discount_reason") or "")
    shown = [k for k in keys if k not in ("discount_reason",)]
    details = change_details(before, after, shown)
    details += [d for d in (_detail("Reason", reason), c.okd_detail(), c.bill_detail()) if d]
    out_money = None
    if "total" in keys and _dec(before.get("total")) is not None and _dec(after.get("total")) is not None:
        out_money = money(_dec(after["total"]) - _dec(before["total"]), before["total"], after["total"])
    return Out(text=text, note=_note(reason, c.okd_note()), money=out_money, details=details,
               label=label)


@_reg("order.line.discount", MONEY_LOST, "Item discount")
def _line_discount(c: Ctx) -> Out:
    p = c.p
    before = p.get("before") if isinstance(p.get("before"), dict) else {}
    after = p.get("after") if isinstance(p.get("after"), dict) else {}
    item = f"{qty(p.get('quantity'))}× {p.get('name') or 'item'}"
    kind = str(after.get("type") or "none")
    where = c.bill_phrase() if c.p.get("invoice_id") else c.order_phrase()
    label = None
    if kind == "nc":
        text, label = f"made {item} free on {where}", "Free item"
    elif kind == "percent":
        text = f"gave {qty(after.get('value'))}% off {item} on {where}"
    elif kind == "fixed":
        text = f"gave {m(after.get('value'))} off {item} on {where}"
    else:
        text = f"removed the discount on {item} on {where}"
    reason = str(p.get("reason") or "")
    b_amt, a_amt = _dec(before.get("amount")) or Decimal("0"), _dec(after.get("amount")) or Decimal("0")
    details = [
        _detail("Discount", f"{m(b_amt)} → {m(a_amt)}"),
        _detail("Reason", reason),
        c.okd_detail(),
        c.bill_detail() if c.p.get("invoice_id") else {"label": "Order", "value": c.order_value()},
    ]
    return Out(
        text=text,
        note=_note(reason, c.okd_note()),
        money=money(-(a_amt - b_amt)) if a_amt != b_amt else None,
        details=[d for d in details if d],
        label=label,
    )


@_reg("invoice.no_charge", MONEY_LOST, "No charge")
def _no_charge(c: Ctx) -> Out:
    p = c.p
    reason = str(p.get("reason") or "")
    gross = _dec(p.get("gross"))
    details = [
        _detail("Items", items_phrase(p.get("lines"), limit=20)),
        _detail("Bill was", m(gross)) if gross is not None else None,
        _detail("Reason", reason),
        c.okd_detail(),
        c.bill_detail(),
    ]
    return Out(
        text=f"made {c.bill_phrase()} free (no charge)",
        note=_note(reason, c.okd_note()),
        money=money(-gross) if gross else None,
        details=[d for d in details if d],
    )


@_reg("stock.waste", MONEY_LOST, "Waste")
def _waste(c: Ctx) -> Out:
    p = c.p
    category = WASTE_CATEGORY.get(str(p.get("category") or ""), str(p.get("category") or ""))
    notes = str(p.get("notes") or "")
    text = f"wrote off {qty(p.get('qty'))} of {p.get('name') or 'a stock item'} as waste"
    if category:
        text += f" ({category})"
    details = [_detail("Quantity", qty(p.get("qty"))), _detail("Why", cap(category)), _detail("Note", notes)]
    return Out(text=text, note=notes, details=[d for d in details if d])


# --- money in ------------------------------------------------------------------------------

@_reg("invoice.payment", MONEY_IN, "Bill paid")
def _payment(c: Ctx) -> Out:
    p = c.p
    method = str(p.get("method") or "")
    paid = _dec(p.get("amount"))
    tip = _dec(p.get("tip_amount"))
    text = f"took {m(paid)} {PAY_METHOD.get(method, 'by ' + method)} for {c.bill_phrase()}"
    details = [
        _detail("Paid", m(paid)) if paid is not None else None,
        _detail("How", PAY_METHOD_NAME.get(method, method)),
        _detail("Tip", m(tip)) if tip else None,
        _detail("Reference", p.get("reference")),
        c.bill_detail(),
    ]
    return Out(
        text=text,
        note=f"Tip {m(tip)}" if tip else "",
        money=money(paid) if paid is not None else None,
        details=[d for d in details if d],
    )


@_reg("invoice.close", MONEY_IN, "Bill closed")
def _close(c: Ctx) -> Out:
    p = c.p
    discount = _dec(p.get("discount_amount"))
    details = [
        _detail("Bill total", m(p.get("total"))) if p.get("total") is not None else None,
        _detail("Tax", m(p.get("tax_amount"))) if p.get("tax_amount") is not None else None,
        _detail("Discount", m(discount)) if discount else None,
        c.bill_detail(),
    ]
    text = f"closed {c.bill_phrase()}"
    if p.get("total") is not None:
        text += f" for {m(p.get('total'))}"
    return Out(text=text, note=f"Discount {m(discount)}" if discount else "",
               details=[d for d in details if d])


@_reg("invoice.add_items", MONEY_IN, "Items added")
def _add_items(c: Ctx) -> Out:
    p = c.p
    count = len(p.get("line_ids") or [])
    before, after = _dec(p.get("total_before")), _dec(p.get("total_after"))
    details = [
        _detail("Bill total", f"{m(before)} → {m(after)}") if before is not None else None,
        c.bill_detail(),
    ]
    return Out(
        text=f"added {plural(count, 'item')} to {c.bill_phrase()}",
        money=money(after - before, before, after) if before is not None and after is not None else None,
        details=[d for d in details if d],
    )


@_reg("invoice.reprint", MONEY_IN, "Bill reprinted")
def _reprint(c: Ctx) -> Out:
    n = c.p.get("reprint_count")
    details = [_detail("Copy", n), c.okd_detail(), c.bill_detail()]
    return Out(text=f"reprinted {c.bill_phrase()}", note=_note(f"Copy {n}" if n else "", c.okd_note()),
               details=[d for d in details if d])


@_reg("invoice.receipt_original", MONEY_IN, "Bill printed")
def _receipt_original(c: Ctx) -> Out:
    return Out(text=f"printed the original of {c.bill_phrase()}", details=[c.bill_detail()])


@_reg("invoice.discard", MONEY_IN, "Bill discarded")
def _discard(c: Ctx) -> Out:
    p = c.p
    ref = c.place(c.invoice_id(), "")
    where = f" for {ref.place}" if ref else ""
    reason = str(p.get("reason") or "")
    details = [
        _detail("Bill total", m(p.get("total"))) if p.get("total") is not None else None,
        _detail("Reason", reason),
        {"label": "Printed", "value": "Yes, the guest had it" if p.get("printed") else "No"},
        c.okd_detail(),
        c.bill_detail(),
    ]
    return Out(text=f"discarded the open bill{where}; its items went back to the order",
               note=_note(reason, c.okd_note()), details=[d for d in details if d])


@_reg("invoice.renumbered", MONEY_IN, "Bill renumbered")
def _renumbered(c: Ctx) -> Out:
    p = c.p
    return Out(
        text=(f"Bill {p.get('old_number') or ''} got the number {p.get('new_number') or ''} when it closed"
              .replace("  ", " ")),
        details=[d for d in (_detail("Old number", p.get("old_number")),
                             _detail("New number", p.get("new_number"))) if d],
    )


@_reg("credit_note.reprint", MONEY_IN, "Credit note reprinted")
def _cn_reprint(c: Ctx) -> Out:
    p = c.p
    details = [_detail("Credit note", p.get("number")), _detail("Copy", p.get("reprint_count")),
               c.okd_detail()]
    return Out(text=f"reprinted credit note {p.get('number') or ''}".strip(), note=c.okd_note(),
               details=[d for d in details if d])


# --- cash and day ----------------------------------------------------------------------------

@_reg("cash_drawer.open", CASH_DAY, "Drawer opened")
def _drawer(c: Ctx) -> Out:
    reason = str(c.p.get("reason") or "")
    return Out(text="opened the cash drawer without a sale", note=_note(reason, c.okd_note()),
               details=_reason_details(c, reason))


@_reg("cashdesk.session.open", CASH_DAY, "Day opened")
def _day_open(c: Ctx) -> Out:
    p = c.p
    details = [_detail("Float", m(p.get("opening_float"))), _detail("Business date", p.get("business_date")),
               _detail("Branch", p.get("branch"))]
    return Out(text=f"opened the day with {m(p.get('opening_float'))} float",
               details=[d for d in details if d])


def _expense_what(c: Ctx) -> str:
    kind = str(c.p.get("type") or "an expense")
    return kind


@_reg("expense.create", CASH_DAY, "Expense paid")
def _expense_create(c: Ctx) -> Out:
    """expenses.md: one expense / salary voucher booked."""
    p = c.p
    amt = _dec(p.get("amount"))
    number = str(p.get("number") or "")
    method = str(p.get("method") or "").upper()
    paid_to = str(p.get("paid_to") or "")
    if p.get("is_salary"):
        who = c.name(p.get("staff_id")) or "a staff member"
        text = f"paid salary {m(amt)} to {who}"
    else:
        text = f"paid {m(amt)} for {_expense_what(c)}" + (f" to {paid_to}" if paid_to else "")
    note = " · ".join(x for x in (number, method) if x)
    details = [
        _detail("Voucher", number),
        _detail("Type", p.get("type")),
        _detail("Paid by", method),
        _detail("Paid to", paid_to),
        _detail("Salary month", p.get("salary_month")),
        _detail("Day close", "taken from the till" if p.get("in_till") else ""),
    ]
    return Out(text=text, note=note, money=money(-amt) if amt is not None else None,
               details=[d for d in details if d])


@_reg("expense.cancel", CASH_DAY, "Expense cancelled")
def _expense_cancel(c: Ctx) -> Out:
    p = c.p
    amt = _dec(p.get("amount"))
    number = str(p.get("number") or "")
    reason = str(p.get("reason") or "")
    what = "salary" if p.get("is_salary") else _expense_what(c)
    text = f"cancelled expense {number} ({m(amt)}, {what})".replace(" ()", "")
    details = [_detail("Voucher", number), _detail("Type", p.get("type")),
               _detail("Paid by", str(p.get("method") or "").upper()), _detail("Reason", reason),
               _detail("Day close", "cash back in the till" if p.get("till_status") == "open" else "")]
    return Out(text=text, note=reason, money=money(amt) if amt is not None else None,
               details=[d for d in details if d])


@_reg("expense_type.create", SETTINGS, "Expense type")
def _expense_type_create(c: Ctx) -> Out:
    name = str(c.p.get("name") or "a type")
    ml = str(c.p.get("name_ml") or "")
    return Out(text=f"added expense type {name}" + (f" ({ml})" if ml else ""))


@_reg("expense_type.update", SETTINGS, "Expense type")
def _expense_type_update(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    name = str(before.get("name") or c.p.get("name") or "an expense type")
    if keys == ["is_active"]:
        return Out(text=f"{'showed' if after.get('is_active') else 'hid'} expense type {name}")
    shown = []
    for k in keys:
        if k == "name":
            shown.append(f"name {before.get(k)} → {after.get(k)}")
        elif k == "name_ml":
            shown.append(f"second name → {after.get(k) or 'none'}")
        elif k == "is_active":
            shown.append("shown" if after.get(k) else "hidden")
        elif k == "sort_order":
            shown.append("order changed")
    return Out(text=f"changed expense type {name}" + (f": {', '.join(shown)}" if shown else ""))


@_reg("cashdesk.session.close", CASH_DAY, "Day closed")
def _day_close(c: Ctx) -> Out:
    p = c.p
    variance = _dec(p.get("variance"))
    if variance is None or variance == 0:
        cash_note = "Cash matched" if variance is not None else ""
    elif variance < 0:
        cash_note = f"Cash short by {m(-variance)}"
    else:
        cash_note = f"Cash over by {m(variance)}"
    forced = bool(p.get("force_closed"))
    text = "closed the day"
    if p.get("z_number"):
        text += f" (day report {p.get('z_number')})"
    details = [
        _detail("Expected cash", m(p.get("expected_cash"))) if p.get("expected_cash") is not None else None,
        _detail("Counted cash", m(p.get("counted_cash"))) if p.get("counted_cash") is not None else None,
        _detail("Difference", m(variance)) if variance is not None else None,
        _detail("Closed with open bills", p.get("force_close_reason") or "Yes") if forced else None,
        _detail("Business date", p.get("business_date")),
        c.okd_detail(),
    ]
    return Out(
        text=text,
        note=_note(cash_note, "closed with open bills" if forced else "", c.okd_note()),
        money=money(variance, p.get("expected_cash"), p.get("counted_cash")) if variance else None,
        details=[d for d in details if d],
    )


@_reg("cashdesk.pay_in", CASH_DAY, "Cash in")
def _pay_in(c: Ctx) -> Out:
    reason = str(c.p.get("reason") or "")
    return Out(text=f"put {m(c.p.get('amount'))} into the till", note=reason,
               money=money(c.p.get("amount")), details=[d for d in (_detail("Reason", reason),) if d])


@_reg("cashdesk.pay_out", CASH_DAY, "Cash out")
def _pay_out(c: Ctx) -> Out:
    reason = str(c.p.get("reason") or "")
    amt = _dec(c.p.get("amount"))
    return Out(text=f"took {m(amt)} out of the till", note=reason,
               money=money(-amt) if amt is not None else None,
               details=[d for d in (_detail("Reason", reason),) if d])


# --- menu and stock --------------------------------------------------------------------------

def _menu_change(c: Ctx, name: str, noun: str = "") -> Out:
    keys, before, after = _changes(c.p)
    price = [k for k in keys if k in PRICE_FIELDS]
    label = "Price changed" if price else None
    if keys == price and len(price) == 1:
        k = price[0]
        text = f"changed the price of {name} from {m(before.get(k))} to {m(after.get(k))}"
    elif len(keys) == 1 and keys[0] in ("is_active", "is_available") and _truthy(after.get(keys[0])) is not None:
        on = _truthy(after.get(keys[0]))
        if keys[0] == "is_available":
            text = f"marked {name} as {'available' if on else 'not available'}"
        else:
            text = f"{'brought back' if on else 'took off'} {name}"
    elif keys:
        shown = [change_phrase(k, before.get(k), after.get(k)) for k in keys[:2]]
        more = f" and {len(keys) - 2} more" if len(keys) > 2 else ""
        text = f"changed {noun}{name}: {', '.join(shown)}{more}"
    else:
        text = f"changed {noun}{name}"
    return Out(text=text, details=change_details(before, after, keys), label=label)


@_reg("catalog.item.update", MENU, "Menu changed")
def _item_update(c: Ctx) -> Out:
    name = str(c.p.get("name") or "")
    _, before, _ = _changes(c.p)
    return _menu_change(c, name or str(before.get("name") or "an item"))


@_reg("catalog.variant.update", MENU, "Menu changed")
def _variant_update(c: Ctx) -> Out:
    name = c.look.variants.get((c.row.tenant_id, c.row.object_id), "")
    if not name:
        _, before, after = _changes(c.p)
        name = str(after.get("name") or before.get("name") or "a size")
    return _menu_change(c, name)


@_reg("catalog.item.availability", MENU, "Availability")
def _availability(c: Ctx) -> Out:
    p = c.p
    on = bool(p.get("is_available"))
    state = "available" if on else "not available"
    n = int(p.get("updated") or 0)
    scope = str(p.get("scope") or "")
    single = c.look.items.get((c.row.tenant_id, c.row.object_id), "") if c.row.object_id else ""
    if single:
        text = f"marked {single} as {state}"
    elif scope == "all":
        text = f"marked the whole menu as {state} ({plural(n, 'item')})"
    elif scope == "category":
        text = f"marked a category as {state} ({plural(n, 'item')})"
    else:
        text = f"marked {plural(n, 'item')} as {state}"
    return Out(text=text, details=[{"label": "Items changed", "value": str(n)}])


@_reg("catalog.item.promote", MENU, "Promoted")
def _promote(c: Ctx) -> Out:
    return Out(text=f"promoted {_promo_name(c)} for waiters until the day ends")


@_reg("catalog.item.promote_stop", MENU, "Promote stopped")
def _promote_stop(c: Ctx) -> Out:
    return Out(text=f"stopped promoting {_promo_name(c)}")


@_reg("catalog.item.promote_end", MENU, "Promote ended")
def _promote_end(c: Ctx) -> Out:
    names = [str(n) for n in (c.p.get("names") or []) if n]
    shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return Out(text=f"Promote ended at day end: {shown or 'items'}",
               details=[{"label": "Items", "value": str(len(names))}])


def _promo_name(c: Ctx) -> str:
    return (str(c.p.get("name") or "")
            or c.look.items.get((c.row.tenant_id, c.row.object_id), "")
            or "an item")


@_reg("catalog.cook_times_import", MENU, "Cook times")
def _cook_times(c: Ctx) -> Out:
    p = c.p
    n = int(p.get("updated") or 0)
    details = [_detail("File", p.get("file")), _detail("Rows", p.get("rows")),
               _detail("Changed", n), _detail("Unchanged", p.get("unchanged"))]
    return Out(text=f"loaded cook times from a sheet: {plural(n, 'item')} changed",
               details=[d for d in details if d is not None])


@_reg("catalog.modifier.group.create", MENU, "Add-on group added")
def _mod_group_create(c: Ctx) -> Out:
    p = c.p
    verb = "brought back" if p.get("reactivated") else "added"
    opts = [o for o in (p.get("options") or []) if isinstance(o, dict)]
    details = [
        _detail("Choices", f"{p.get('min_select', 0)} to {p.get('max_select', 1)}"),
        _detail("Options", ", ".join(f"{o.get('name')} {m(o.get('price'))}" for o in opts)),
    ]
    return Out(text=f"{verb} the add-on group {p.get('name') or ''}".strip(),
               details=[d for d in details if d])


@_reg(("catalog.modifier.group.update", "catalog.modifier.option.update",
       "catalog.kitchen_note.update"), MENU, "Menu changed")
def _mod_update(c: Ctx) -> Out:
    noun = {
        "catalog.modifier.group.update": ("the add-on group ", "Add-on group changed"),
        "catalog.modifier.option.update": ("the add-on ", "Add-on changed"),
        "catalog.kitchen_note.update": ("the kitchen note ", "Kitchen note changed"),
    }[c.row.action]
    name = str(c.p.get("name") or c.p.get("text") or "")
    out = _menu_change(c, name, noun=noun[0])
    out.label = out.label or noun[1]
    return out


@_reg("catalog.modifier.option.create", MENU, "Add-on added")
def _mod_option_create(c: Ctx) -> Out:
    p = c.p
    verb = "brought back" if p.get("reactivated") else "added"
    return Out(
        text=f"{verb} the add-on {p.get('name') or ''} ({m(p.get('price'))}) to {p.get('group_name') or 'a group'}",
        details=[d for d in (_detail("Price", m(p.get("price"))), _detail("Group", p.get("group_name"))) if d],
    )


@_reg("catalog.modifier.item_groups", MENU, "Add-ons changed")
def _item_groups(c: Ctx) -> Out:
    _, before, after = _changes(c.p)
    b = [x for x in str(before.get("group_ids") or "").split(",") if x]
    a = [x for x in str(after.get("group_ids") or "").split(",") if x]
    return Out(
        text=f"changed the add-on groups on {c.p.get('name') or 'an item'}",
        details=[{"label": "Add-on groups", "value": f"{len(b)} → {len(a)}"}],
    )


@_reg("catalog.kitchen_note.create", MENU, "Kitchen note added")
def _note_create(c: Ctx) -> Out:
    verb = "brought back" if c.p.get("reactivated") else "added"
    return Out(text=f"{verb} the kitchen note “{c.p.get('text') or ''}”")


@_reg("stock.adjust", MENU, "Stock changed")
def _stock_adjust(c: Ctx) -> Out:
    p = c.p
    _, before, after = _changes(p)
    name = p.get("name") or "a stock item"
    kind = str(p.get("kind") or "")
    delta = _dec(p.get("qty_delta"))
    reason = str(p.get("reason") or "")
    b, a = qty(before.get("qty_on_hand")), qty(after.get("qty_on_hand"))
    if kind == "receive" and delta is not None:
        text = f"received {qty(abs(delta))} of {name}"
    else:
        text = f"{STOCK_KIND.get(kind, 'changed')} the stock of {name}"
        if before.get("qty_on_hand") is not None or after.get("qty_on_hand") is not None:
            text += f" from {b} to {a}"
    details = [_detail("Stock", f"{b} → {a}"), _detail("Reason", reason)]
    return Out(text=text, note=reason, details=[d for d in details if d])


@_reg("inventory.low_stock.digest", MENU, "Low stock")
def _low_stock(c: Ctx) -> Out:
    p = c.p
    n = int(p.get("count") or 0)
    names = [str(x) for x in (p.get("sample_names") or [])][:5]
    return Out(text=f"{plural(n, 'stock item')} running low", note=", ".join(names),
               details=[d for d in (_detail("Items", ", ".join(names)),) if d])


def _recipe_rows(raw) -> list[dict]:
    return [ln for ln in raw if isinstance(ln, dict)] if isinstance(raw, list) else []


def _recipe_line(ln: dict) -> str:
    """``{name, qty, unit}`` → ``"Rice 0.2 kg"``."""
    return f"{ln.get('name') or 'an ingredient'} {qty(ln.get('qty'))} {ln.get('unit') or ''}".strip()


def _recipe_list(lines: list[dict]) -> str:
    return ", ".join(_recipe_line(ln) for ln in lines)


@_reg("inventory.recipe.save", MENU, "Recipe changed")
def _recipe_save(c: Ctx) -> Out:
    p = c.p
    dish = p.get("name") or "a dish"
    added, removed = _recipe_rows(p.get("added")), _recipe_rows(p.get("removed"))
    updated, lines = _recipe_rows(p.get("updated")), _recipe_rows(p.get("lines"))
    changed = ", ".join(
        f"{u.get('name') or 'an ingredient'} {qty(u.get('before'))} → {qty(u.get('after'))} {u.get('unit') or ''}".strip()
        for u in updated
    )
    details = [
        _detail("Added", _recipe_list(added)),
        _detail("Changed", changed),
        _detail("Removed", _recipe_list(removed)),
        _detail("Recipe now", _recipe_list(lines)),
    ]
    if added and not removed and not updated and len(added) == len(lines):
        return Out(text=f"set the recipe of {dish}", note=_recipe_list(lines),
                   details=[d for d in details[3:] if d])
    parts = [
        f"added {_recipe_list(added)}" if added else "",
        f"changed {changed}" if changed else "",
        f"removed {', '.join(str(r.get('name') or 'an ingredient') for r in removed)}" if removed else "",
    ]
    return Out(text=f"changed the recipe of {dish}", note=_note(*parts),
               details=[d for d in details if d])


@_reg("inventory.recipe.delete", MENU, "Recipe removed")
def _recipe_delete(c: Ctx) -> Out:
    lines = _recipe_rows(c.p.get("lines"))
    return Out(
        text=f"removed the recipe of {c.p.get('name') or 'a dish'}",
        note=_recipe_list(lines),
        details=[d for d in (_detail("Ingredients", _recipe_list(lines)),) if d],
    )


def _prod_line(ln: dict) -> str:
    """``{size, name, min, qty, max, unit}`` → ``"Full: Rice 0.19–0.23 kg"``."""
    lo, mid, hi = qty(ln.get("min")), qty(ln.get("qty")), qty(ln.get("max"))
    amount = mid if lo == mid == hi else f"{lo}–{hi} (normal {mid})"
    size = f"{ln.get('size')}: " if ln.get("size") else ""
    return f"{size}{ln.get('name') or 'an ingredient'} {amount} {ln.get('unit') or ''}".strip()


def _prod_list(lines: list[dict]) -> str:
    return ", ".join(_prod_line(ln) for ln in lines)


@_reg("production.recipe.save", MENU, "Recipe changed")
def _production_recipe_save(c: Ctx) -> Out:
    p = c.p
    dish = p.get("name") or "a dish"
    before, after = _recipe_rows(p.get("before")), _recipe_rows(p.get("after"))
    mode = {"pot": "Pot dish", "piece": "One by one"}.get(str(p.get("make_mode") or ""), "")
    details = [
        _detail("Before", _prod_list(before)),
        _detail("Recipe now", _prod_list(after)),
        _detail("Made as", mode),
        _detail("Other cost per plate", str(p.get("extra_cost_per_sale") or "")),
    ]
    verb = "set" if not before else "changed"
    return Out(text=f"{verb} the recipe of {dish}", note=_prod_list(after),
               details=[d for d in details if d])


@_reg("production.recipe.delete", MENU, "Recipe removed")
def _production_recipe_delete(c: Ctx) -> Out:
    lines = _recipe_rows(c.p.get("lines"))
    return Out(
        text=f"removed the recipe of {c.p.get('name') or 'a dish'}",
        note=_prod_list(lines),
        details=[d for d in (_detail("Ingredients", _prod_list(lines)),) if d],
    )


# --- staff -----------------------------------------------------------------------------------

def _staff_name(c: Ctx) -> str:
    return (
        str(c.p.get("full_name") or "").strip()
        or cap(str(c.p.get("login_name") or ""))
        or c.name(c.row.object_id)
        or "a staff member"
    )


@_reg("staff.salary_set", STAFF, "Salary set")
def _salary_set(c: Ctx) -> Out:
    """expenses.md: the owner sets a staff member's monthly salary (salary sheet)."""
    who = cap(str(c.p.get("staff_name") or "")) or c.name(c.p.get("staff_id")) or "a staff member"
    before, after = c.p.get("before"), c.p.get("after")
    if after is None:
        text = f"cleared {who}'s monthly salary"
    else:
        text = f"set {who}'s monthly salary to {m(after)}"
    details = [_detail("Before", m(before) if before is not None else "not set"),
               _detail("After", m(after) if after is not None else "not set")]
    return Out(text=text, details=[d for d in details if d])


# --- payroll (payroll.md) ---------------------------------------------------------------------

_PAY_UNIT = {"monthly": "month", "daily": "day", "hourly": "hour"}


def _payroll_who(c: Ctx) -> str:
    return str(c.p.get("staff_name") or "").strip() or c.name(c.p.get("staff")) or "a staff member"


def _month_words(raw) -> str:
    try:
        y, mth = str(raw).split("-")
        return date(int(y), int(mth), 1).strftime("%b %Y")
    except (TypeError, ValueError):
        return str(raw or "")


def _rate_words(p: dict) -> str:
    unit = _PAY_UNIT.get(str(p.get("pay_type") or ""), "")
    return f"{m(p.get('amount'))} / {unit}" if unit else m(p.get("amount"))


@_reg("payroll.rate.set", STAFF, "Pay set")
def _payroll_rate_set(c: Ctx) -> Out:
    p = c.p
    before = p.get("before") if isinstance(p.get("before"), dict) else None
    details = [
        _detail("Pay", _rate_words(p)),
        _detail("From", p.get("effective_from")),
        _detail("Before", _rate_words(before) if before else "not set"),
    ]
    return Out(text=f"set {_payroll_who(c)}'s pay to {_rate_words(p)} from {p.get('effective_from') or '?'}",
               details=[d for d in details if d])


@_reg("payroll.rate.delete", STAFF, "Pay removed")
def _payroll_rate_delete(c: Ctx) -> Out:
    p = c.p
    return Out(text=f"removed {_payroll_who(c)}'s pay {_rate_words(p)} from {p.get('effective_from') or '?'}")


@_reg("payroll.adjustment.add", STAFF, "Bonus / cut")
def _payroll_adj_add(c: Ctx) -> Out:
    p = c.p
    amt = _dec(p.get("amount"))
    word = "a cut of" if p.get("kind") == "deduction" else "a bonus of"
    details = [_detail("Month", _month_words(p.get("month"))), _detail("Reason", p.get("note"))]
    return Out(text=f"gave {_payroll_who(c)} {word} {m(amt)} for {_month_words(p.get('month'))}",
               note=str(p.get("note") or ""), details=[d for d in details if d])


@_reg("payroll.adjustment.delete", STAFF, "Bonus / cut removed")
def _payroll_adj_delete(c: Ctx) -> Out:
    p = c.p
    word = "cut" if p.get("kind") == "deduction" else "bonus"
    return Out(text=f"removed {_payroll_who(c)}'s {word} of {m(_dec(p.get('amount')))} "
                    f"for {_month_words(p.get('month'))}",
               note=str(p.get("note") or ""))


@_reg("payroll.month.lock", STAFF, "Month locked")
def _payroll_lock(c: Ctx) -> Out:
    p = c.p
    totals = p.get("totals") if isinstance(p.get("totals"), dict) else {}
    details = [_detail("Earned", m(totals.get("earned")) if totals.get("earned") else ""),
               _detail("Paid", m(totals.get("paid")) if totals.get("paid") else ""),
               _detail("To pay", m(totals.get("to_pay")) if totals.get("to_pay") else "")]
    return Out(text=f"locked the salary sheet for {_month_words(p.get('month'))}",
               details=[d for d in details if d])


@_reg("payroll.month.unlock", STAFF, "Month unlocked")
def _payroll_unlock(c: Ctx) -> Out:
    p = c.p
    reason = str(p.get("reason") or "")
    return Out(text=f"unlocked the salary sheet for {_month_words(p.get('month'))}", note=reason,
               details=[d for d in (_detail("Reason", reason),) if d])


@_reg("staff.create", STAFF, "Staff added")
def _staff_create(c: Ctx) -> Out:
    role = str(c.p.get("role") or "")
    job = str(c.p.get("job_title") or "")
    if c.p.get("can_sign_in") is False:
        # staff.md § Staff with no login
        return Out(text=f"added {_staff_name(c)} (no login)" + (f" as {job}" if job else ""),
                   details=[d for d in (_detail("Job", job), _detail("Login", "none")) if d])
    return Out(text=f"added {_staff_name(c)} as {role or 'staff'}",
               details=[d for d in (_detail("Role", role), _detail("Job", job)) if d])


@_reg("staff.sign_in.update", STAFF, "Login changed")
def _staff_sign_in(c: Ctx) -> Out:
    """staff.md § Staff with no login: give / remove a login."""
    who = c.name(c.row.object_id) or _staff_name(c)
    if c.p.get("can_sign_in"):
        role = str(c.p.get("role") or "")
        user = str(c.p.get("username") or "")
        return Out(text=f"gave {who} a login" + (f" as {role}" if role else ""),
                   details=[d for d in (_detail("Sign-in name", user), _detail("Role", role)) if d])
    return Out(text=f"removed {who}'s login (signed out everywhere)")


@_reg("staff.activate", STAFF, "Staff turned on")
def _staff_on(c: Ctx) -> Out:
    return Out(text=f"turned on {_staff_name(c)}'s login")


@_reg("staff.deactivate", STAFF, "Staff turned off")
def _staff_off(c: Ctx) -> Out:
    return Out(text=f"turned off {_staff_name(c)}'s login (signed out everywhere)")


@_reg("staff.password_reset", STAFF, "Password set")
def _staff_password(c: Ctx) -> Out:
    return Out(text=f"set a new password for {_staff_name(c)}")


@_reg("staff.update", STAFF, "Staff changed")
def _staff_update(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    name = cap(str(before.get("login_name") or c.p.get("login_name") or "")) or "a staff member"
    shown = [change_phrase(k, before.get(k), after.get(k)) for k in keys]
    return Out(text=f"changed {name}: {', '.join(shown)}" if shown else f"changed {name}",
               details=change_details(before, after, keys))


@_reg("staff.devices.revoked", STAFF, "Signed out everywhere")
def _staff_devices(c: Ctx) -> Out:
    n = int(c.p.get("revoked") or 0)
    who = c.name(c.row.object_id) or "a staff member"
    return Out(text=f"signed {who} out on every device ({plural(n, 'device')})")


@_reg("auth.logout_all", STAFF, "Signed out everywhere")
def _logout_all(c: Ctx) -> Out:
    n = int(c.p.get("revoked") or 0)
    return Out(text=f"signed out on every device ({plural(n, 'device')})")


@_reg("auth.device.revoked", STAFF, "Device signed out")
def _device_revoked(c: Ctx) -> Out:
    device = str(c.p.get("device_label") or "a device")
    target = str(c.p.get("user_id") or "")
    if target and target != str(c.row.actor_id or ""):
        who = c.name(target) or "a staff member"
        return Out(text=f"signed {who} out on {device}", details=[{"label": "Device", "value": device}])
    return Out(text=f"signed out on {device}", details=[{"label": "Device", "value": device}])


@_reg("manager_pin.set", STAFF, "PIN set")
def _pin_set(c: Ctx) -> Out:
    return Out(text="set a new manager PIN")


@_reg("manager_approval.issued", STAFF, "PIN OK")
def _approval(c: Ctx) -> Out:
    p = c.p
    what = APPROVAL_WORDS.get(str(p.get("approved_action") or ""), words(str(p.get("approved_action") or "")).lower())
    asked = str(p.get("requested_by") or "")
    for_whom = "" if not asked or asked == str(c.row.actor_id or "") else (c.name(asked) or "")
    text = f"OK'd {what} with the manager PIN" + (f" for {for_whom}" if for_whom else "")
    limit = ""
    if p.get("amount"):
        limit = f"{qty(p['amount'])}%" if p.get("amount_unit") == "percent" else m(p["amount"])
    details = [_detail("For", for_whom), _detail("Up to", limit)]
    return Out(text=text, note=f"Up to {limit}" if limit else "", details=[d for d in details if d])


def _target(c: Ctx) -> str:
    return c.name(c.row.object_id) or "a staff member"


@_reg("biometric.staff_consent", STAFF, "Fingerprint consent")
def _consent(c: Ctx) -> Out:
    given = str(c.p.get("consent") or "") == "given"
    return Out(text=(f"recorded {_target(c)}'s consent for the attendance device" if given
                     else f"recorded that {_target(c)} withdrew consent for the attendance device"))


@_reg("biometric.staff_device_id", STAFF, "Device ID")
def _device_id(c: Ctx) -> Out:
    _, before, after = _changes(c.p)
    return Out(text=f"set {_target(c)}'s attendance device ID to {after.get('device_user_id') or 'blank'}",
               details=change_details(before, after, ["device_user_id"]))


@_reg("biometric.staff_hours", STAFF, "Work hours")
def _staff_hours(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    b = f"{before.get('work_start') or '-'}–{before.get('work_end') or '-'}"
    a = f"{after.get('work_start') or '-'}–{after.get('work_end') or '-'}"
    if not after.get("work_start") and not after.get("work_end"):
        text = f"set {_target(c)} back to the shop's work hours"
    else:
        text = f"changed {_target(c)}'s work hours from {b} to {a}"
    return Out(text=text, details=change_details(before, after, keys))


# --- attendance fixes and requests (staff-shifts.md § Staff app attendance) ----------------


def _shift_span(p: dict) -> str:
    """``31 Oct 09:00–18:00`` / ``31 Oct 09:00–still in`` from the payload's date / in / out."""
    day = str(p.get("date") or "")
    try:
        parsed = date.fromisoformat(day)
        day = f"{parsed.day} {parsed:%b}"
    except ValueError:
        pass
    return f"{day} {p.get('in') or '?'}–{p.get('out') or 'still in'}".strip()


def _fix_details(c: Ctx, *extra) -> list:
    return [d for d in (*extra, _detail("Reason", c.p.get("reason"))) if d]


@_reg("staff.shift_add", STAFF, "Attendance added")
def _shift_add(c: Ctx) -> Out:
    return Out(text=f"added attendance for {_target(c)}: {_shift_span(c.p)}", details=_fix_details(c))


@_reg("staff.shift_edit", STAFF, "Attendance changed")
def _shift_edit(c: Ctx) -> Out:
    before, after = c.p.get("before") or {}, c.p.get("after") or {}
    return Out(
        text=f"changed {_target(c)}'s attendance: {_shift_span(before)} → {_shift_span(after)}",
        details=_fix_details(c, _detail("Was", _shift_span(before)), _detail("Now", _shift_span(after))),
    )


@_reg("staff.shift_remove", STAFF, "Attendance removed")
def _shift_remove(c: Ctx) -> Out:
    return Out(text=f"removed {_target(c)}'s attendance {_shift_span(c.p)}", details=_fix_details(c))


@_reg("staff.shift_restore", STAFF, "Attendance put back")
def _shift_restore(c: Ctx) -> Out:
    return Out(
        text=f"put back {_target(c)}'s attendance {_shift_span(c.p)}",
        details=[d for d in (_detail("Was removed for", c.p.get("removed_reason")),) if d],
    )


def _request_words(p: dict) -> str:
    return "add" if p.get("kind") == "add" else "remove"


@_reg("staff.attendance_request", STAFF, "Attendance request")
def _att_request(c: Ctx) -> Out:
    return Out(text=f"asked to {_request_words(c.p)} attendance {_shift_span(c.p)}", details=_fix_details(c))


@_reg("staff.attendance_request_cancel", STAFF, "Attendance request")
def _att_request_cancel(c: Ctx) -> Out:
    return Out(text=f"cancelled their request to {_request_words(c.p)} attendance {_shift_span(c.p)}")


@_reg("staff.attendance_request_approve", STAFF, "Attendance request")
def _att_request_approve(c: Ctx) -> Out:
    return Out(
        text=f"approved {_target(c)}'s request to {_request_words(c.p)} attendance {_shift_span(c.p)}",
        details=_fix_details(c, _detail("Note", c.p.get("note"))),
    )


@_reg("staff.attendance_request_reject", STAFF, "Attendance request")
def _att_request_reject(c: Ctx) -> Out:
    return Out(
        text=f"turned down {_target(c)}'s request to {_request_words(c.p)} attendance {_shift_span(c.p)}",
        details=_fix_details(c, _detail("Note", c.p.get("note"))),
    )


# --- settings --------------------------------------------------------------------------------

def _settings_text(keys, before, after, what: str = "settings") -> str:
    if len(keys) == 1:
        k = keys[0]
        flag = _truthy(after.get(k))
        if flag is not None and (isinstance(after.get(k), bool) or field_value(k, after.get(k)) in ("on", "off")):
            return f"turned {'on' if flag else 'off'} {field_label(k)}"
        if _is_id_field(k):
            return f"changed the {field_label(k)}"
        # "changed print paid bills: not when a pre-bill was printed → always" reads better
        # than "from … to …" when the values are phrases.
        return f"changed {field_label(k)}: {field_value(k, before.get(k))} → {field_value(k, after.get(k))}"
    if keys:
        return f"changed {what}: {join_and(field_label(k) for k in keys[:4])}" + (
            f" and {len(keys) - 4} more" if len(keys) > 4 else ""
        )
    return f"changed {what}"


@_reg("tenant.settings.update", SETTINGS, "Settings")
def _tenant_settings(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    return Out(text=_settings_text(keys, before, after), details=change_details(before, after, keys))


@_reg("tenant.legal_profile.update", SETTINGS, "Shop details")
def _legal(c: Ctx) -> Out:
    keys, before, after = _from_to_changes(c.p)
    return Out(text=_settings_text(keys, before, after, "the shop details"),
               details=change_details(before, after, keys))


@_reg("tenant.public_page.update", SETTINGS, "Public page")
def _public_page(c: Ctx) -> Out:
    keys, before, after = _from_to_changes(c.p)
    if not keys and isinstance(c.p.get("changed"), (list, dict)):
        keys = [str(k) for k in c.p["changed"]]
    return Out(text=f"changed the public page: {join_and(field_label(k) for k in keys)}" if keys
               else "changed the public page",
               details=change_details(before, after, keys) if before or after else [])


@_reg("tenant.status.update", SETTINGS, "Shop status")
def _status(c: Ctx) -> Out:
    b, a = field_value("status", c.p.get("before")), field_value("status", c.p.get("after"))
    # Made active (ops-admin.md § Yearly plan): the trial date it lost, the first due date.
    paid = str(c.p.get("paid_until") or "")[:10]
    details = [{"label": "Status", "value": f"{b} → {a}"}]
    details += [d for d in (_detail("Next payment", paid),
                            _detail("Trial end removed", str(c.p.get("trial_ends_at") or "")[:10])) if d]
    return Out(text=f"changed the shop status from {b} to {a}",
               note=f"Next payment {paid}" if paid else "", details=details)


@_reg("tenant.subscription.update", SETTINGS, "Next payment")
def _paid_until(c: Ctx) -> Out:
    after = str(c.p.get("after") or "")[:10]
    return Out(text=f"set the next yearly payment date to {after}",
               details=[d for d in (_detail("Was", str(c.p.get("before") or "")[:10]),
                                    _detail("Now", after)) if d])


@_reg("tenant.subscription.renew", SETTINGS, "Year paid")
def _paid_renew(c: Ctx) -> Out:
    after = str(c.p.get("after") or "")[:10]
    return Out(text="marked one more year paid", note=f"Next payment {after}",
               details=[d for d in (_detail("Was due", str(c.p.get("before") or "")[:10]),
                                    _detail("Next payment", after)) if d])


@_reg("tenant.trial.update", SETTINGS, "Trial changed")
def _trial(c: Ctx) -> Out:
    p = c.p
    ends = str(p.get("after") or "")[:10]
    return Out(text=f"set the free trial to {plural(int(p.get('trial_days') or 0), 'day')}",
               note=f"Ends {ends}" if ends else "",
               details=[d for d in (_detail("Ends", ends), _detail("Ended before", str(p.get("before") or "")[:10])) if d])


@_reg("tenant.trial_expired", SETTINGS, "Trial ended")
def _trial_expired(c: Ctx) -> Out:
    return Out(text="The free trial ended; the shop is now expired")


@_reg("tenant.delete", SETTINGS, "Shop deleted")
def _shop_delete(c: Ctx) -> Out:
    p = c.p
    deleted = p.get("deleted") if isinstance(p.get("deleted"), dict) else {}
    total = sum(int(v) for v in deleted.values() if isinstance(v, int))
    details = [_detail("Shop", p.get("name")), _detail("Shop code", p.get("slug")),
               _detail("Owner login", p.get("owner_username")), _detail("Rows deleted", total)]
    return Out(text=f"deleted the shop {p.get('name') or ''} ({p.get('slug') or ''})".replace(" ()", ""),
               details=[d for d in details if d])


@_reg("tenant.reset", SETTINGS, "Shop reset")
def _shop_reset(c: Ctx) -> Out:
    p = c.p
    staff = int(p.get("staff_removed") or 0)
    note = f"{plural(staff, 'staff login')} removed" if p.get("remove_staff") else "Staff logins kept"
    deleted = p.get("deleted") if isinstance(p.get("deleted"), dict) else {}
    total = sum(int(v) for v in deleted.values() if isinstance(v, int))
    details = [{"label": "Rows deleted", "value": str(total)}, {"label": "Staff", "value": note}]
    log_rows = deleted.get("audit.AuditLog")
    if isinstance(log_rows, int) and log_rows:
        details.insert(1, {"label": "Log rows deleted", "value": str(log_rows)})
    return Out(text="reset the shop for go-live: test bills, orders and activity deleted, bill numbers start at 1",
               note=note, details=details)


@_reg("tenant.reset.log_cleared", SETTINGS, "Old log cleared")
def _reset_log_cleared(c: Ctx) -> Out:
    n = c.p.get("deleted")
    n = n if isinstance(n, int) else 0
    return Out(text=f"cleared {plural(n, 'log row')} left from before the go-live reset")


def _demo_bills(p: dict) -> int:
    summary = p.get("summary") if isinstance(p.get("summary"), dict) else {}
    n = summary.get("bills")
    return n if isinstance(n, int) else 0


@_reg("tenant.demo.load", SETTINGS, "Demo loaded")
def _demo_load(c: Ctx) -> Out:
    days = c.p.get("days")
    days = days if isinstance(days, int) else 0
    return Out(text=f"loaded demo data: {plural(_demo_bills(c.p), 'bill')} over {plural(days, 'day')}",
               note="Made-up data for a client demo")


@_reg("tenant.demo.clear", SETTINGS, "Demo cleared")
def _demo_clear(c: Ctx) -> Out:
    return Out(text=f"cleared the demo data: {plural(_demo_bills(c.p), 'demo bill')} deleted",
               note="The shop's own bills were kept")


@_reg("tenant.data.clear", SETTINGS, "Data cleared")
def _data_clear(c: Ctx) -> Out:
    modules = [str(x) for x in (c.p.get("modules") or [])]
    return Out(text=f"cleared shop data: {join_and(words(x).lower() for x in modules)}" if modules
               else "cleared shop data", note="Can be brought back once")


@_reg("tenant.data.restore", SETTINGS, "Data restored")
def _data_restore(c: Ctx) -> Out:
    modules = [str(x) for x in (c.p.get("modules") or [])]
    return Out(text=f"brought back cleared data: {join_and(words(x).lower() for x in modules)}" if modules
               else "brought back cleared data")


@_reg("tax_profile.create", SETTINGS, "Tax rate added")
def _tax_create(c: Ctx) -> Out:
    p = c.p
    return Out(text=f"added the tax rate {p.get('name') or p.get('code') or ''} ({qty(p.get('rate_percent'))}%)",
               details=[d for d in (_detail("Code", p.get("code")),
                                    _detail("Rate (%)", qty(p.get("rate_percent")))) if d])


@_reg("tax_profile.update", SETTINGS, "Tax rate changed")
def _tax_update(c: Ctx) -> Out:
    out = _menu_change(c, str(c.p.get("code") or ""), noun="the tax rate ")
    out.label = None
    return out


@_reg("tax_profile.set_default", SETTINGS, "Default tax rate")
def _tax_default(c: Ctx) -> Out:
    return Out(text=f"made {c.p.get('code') or 'a tax rate'} the default tax rate")


@_reg("print.agent.delete", SETTINGS, "Print app removed")
def _agent_delete(c: Ctx) -> Out:
    p = c.p
    return Out(text=f"removed the print app on {p.get('device_label') or 'a computer'}",
               details=[d for d in (_detail("Version", p.get("agent_version")),
                                    _detail("Last seen", p.get("last_seen"))) if d])


@_reg("print.agent.log_request", SETTINGS, "Print app log asked for")
def _agent_log_request(c: Ctx) -> Out:
    return Out(text=f"asked the print app {c.p.get('agent_id') or ''} for its log".replace("  ", " "))


@_reg("print.agent.log_read", SETTINGS, "Print app log read")
def _agent_log_read(c: Ctx) -> Out:
    return Out(text=f"read the log of the print app {c.p.get('agent_id') or ''}".strip())


_ROLL_SOURCE = {
    "agent": "from the print app",
    "staff": "from the POS",
    "superadmin": "by MeelMate support",
    "sensor": "(printer's paper sensor)",
}


@_reg("print.agent.new_roll", SETTINGS, "New paper roll")
def _agent_new_roll(c: Ctx) -> Out:
    src = _ROLL_SOURCE.get(str(c.p.get("source") or ""), "")
    return Out(text=" ".join(x for x in ("marked a new paper roll on", c.p.get("agent_id") or "the printer", src) if x))


@_reg("print.agent.reprint_last", SETTINGS, "Last slip printed again")
def _agent_reprint_last(c: Ctx) -> Out:
    return Out(text=f"printed the last slip again on {c.p.get('agent_id') or 'the printer'}")


@_reg("print.kitchen_slip.reprint", SETTINGS, "Kitchen slip printed again")
def _kitchen_slip_reprint(c: Ctx) -> Out:
    order, station = c.p.get("order_number"), c.p.get("station")
    return Out(text=" ".join(x for x in (
        "printed a kitchen slip again", f"for {order}" if order else "", f"({station})" if station else "",
    ) if x))


@_reg("print.job.backup", SETTINGS, "Sent to backup printer")
def _job_backup(c: Ctx) -> Out:
    p = c.p
    return Out(text=f"sent a slip to the backup printer {p.get('to_agent') or ''}".strip(),
               details=[d for d in (_detail("From", p.get("from_agent")),
                                    _detail("To", p.get("to_agent"))) if d])


@_reg("print.bill_logo.update", SETTINGS, "Bill logo")
def _bill_logo(c: Ctx) -> Out:
    p = c.p
    if p.get("logo") == "uploaded":
        return Out(text="uploaded a logo for the bill",
                   details=[d for d in (_detail("Width (px)", p.get("width_px")),) if d])
    if p.get("logo") == "removed":
        return Out(text="removed the bill logo")
    if "bill_logo_enabled" in p:
        return Out(text="turned the bill logo on" if p.get("bill_logo_enabled") else "turned the bill logo off")
    return Out(text="changed the bill logo")


@_reg("print.copies.update", SETTINGS, "Print copies")
def _copies(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    return Out(text=_settings_text(keys, before, after, "print copies"),
               details=change_details(before, after, keys))


_SUPPLIER_ADDON = {"new_items": "New items only", "full_order": "Full order again"}
_SUPPLIER_CANCEL = {
    "small": "Small cancel slip",
    "full_order": "Full order, item crossed",
    "none": "No slip",
}


@_reg("print.map.update", SETTINGS, "Printer setup")
def _print_map(c: Ctx) -> Out:
    p = c.p
    details = []
    if "receipt_paper_mm_before" in p:
        details.append({"label": "Bill paper (mm)",
                        "value": f"{p.get('receipt_paper_mm_before')} → {p.get('receipt_paper_mm')}"})
    for key in ("print_bill_on_close", "print_kot_on_send"):
        if key in p:
            details.append({"label": cap(field_label(key)), "value": field_value(key, p[key])})
    if "print_job_timeout_seconds" in p:
        details.append({"label": "Print wait (seconds)", "value": str(p["print_job_timeout_seconds"])})
    # Supplier printer → Shop choices (print-jobs.md).
    for key, label, choices in (
        ("supplier_addon", "Supplier slip when items are added", _SUPPLIER_ADDON),
        ("supplier_cancel", "Supplier slip when an item is cancelled", _SUPPLIER_CANCEL),
    ):
        if f"{key}_before" in p:
            before, after = p.get(f"{key}_before"), p.get(key)
            details.append({"label": label,
                            "value": f"{choices.get(before, before)} → {choices.get(after, after)}"})
    return Out(text="changed the print settings" if p.get("settings_only") else "changed which printer prints what",
               details=details)


@_reg("print.section.create", SETTINGS, "KOT section added")
def _section_create(c: Ctx) -> Out:
    return Out(text=f"added the KOT section {c.p.get('name') or c.p.get('code') or ''}".strip())


@_reg("print.section.update", SETTINGS, "KOT section changed")
def _section_update(c: Ctx) -> Out:
    _, before, after = _changes(c.p)
    name = after.get("name") or before.get("name") or c.p.get("code") or ""
    details = []
    if before.get("name") != after.get("name"):
        details.append({"label": "Name", "value": f"{before.get('name')} → {after.get('name')}"})
    if before.get("category_ids") != after.get("category_ids"):
        details.append({"label": "Categories", "value": "changed"})
    if before.get("item_ids", []) != after.get("item_ids", []):
        details.append({"label": "Single items", "value": "changed"})
    return Out(text=f"changed the KOT section {name}".strip(), details=details)


@_reg("print.section.delete", SETTINGS, "KOT section removed")
def _section_delete(c: Ctx) -> Out:
    return Out(text=f"removed the KOT section {c.p.get('name') or c.p.get('code') or ''}".strip())


def _module_names(keys) -> str:
    from apps.core.plan_modules import MODULE_BY_KEY

    return join_and(MODULE_BY_KEY[k].label if k in MODULE_BY_KEY else words(k) for k in keys or [])


@_reg("plan.modules.update", SETTINGS, "Modules")
def _modules(c: Ctx) -> Out:
    p = c.p
    on, off = p.get("turn_on") or [], p.get("turn_off") or []
    parts = []
    if on:
        parts.append(f"turned on {_module_names(on)}")
    if off:
        parts.append(f"turned off {_module_names(off)}")
    details = [_detail("Turned on", _module_names(on)), _detail("Turned off", _module_names(off)),
               _detail("Preset", words(str(p.get("preset") or ""))) if p.get("preset") else None,
               _detail("Reason", p.get("reason"))]
    return Out(text=" and ".join(parts) or "changed the modules", details=[d for d in details if d])


@_reg("plan.modules.auto_enable", SETTINGS, "Module turned on")
def _modules_auto(c: Ctx) -> Out:
    return Out(text=f"{_module_names([c.p.get('module')]) or 'A module'} turned on because a print app connected")


def _device_name(p: dict) -> str:
    label, serial = str(p.get("label") or ""), str(p.get("serial_number") or "")
    if label and serial:
        return f"{label} ({serial})"
    return label or serial or "an attendance device"


@_reg("biometric.device_add", SETTINGS, "Device added")
def _bio_add(c: Ctx) -> Out:
    return Out(text=f"added the attendance device {_device_name(c.p)}")


@_reg("biometric.device_remove", SETTINGS, "Device removed")
def _bio_remove(c: Ctx) -> Out:
    return Out(text=f"removed the attendance device {_device_name(c.p)}")


@_reg(("biometric.device_update", "ops.biometric.device_update"), SETTINGS, "Device changed")
def _bio_update(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    return Out(text=f"changed the attendance device {_device_name(c.p)}".replace(" an attendance device", ""),
               details=change_details(before, after, keys))


@_reg(("biometric.device_command", "ops.biometric.device_command"), SETTINGS, "Device command")
def _bio_command(c: Ctx) -> Out:
    return Out(text=f"sent “{words(str(c.p.get('kind') or 'command')).lower()}” to the attendance device "
                    f"{_device_name(c.p)}".rstrip())


@_reg("biometric.settings_update", SETTINGS, "Attendance settings")
def _bio_settings(c: Ctx) -> Out:
    keys, before, after = _changes(c.p)
    return Out(text=_settings_text(keys, before, after, "attendance settings"),
               details=change_details(before, after, keys))


@_reg("ops.biometric.device_claim", SETTINGS, "Device claimed")
def _ops_claim(c: Ctx) -> Out:
    return Out(text=f"gave the attendance device {_device_name(c.p)} to this shop")


@_reg("ops.biometric.device_release", SETTINGS, "Device released")
def _ops_release(c: Ctx) -> Out:
    return Out(text=f"took the attendance device {_device_name(c.p)} off this shop")


@_reg("ops.biometric.device_delete", SETTINGS, "Device deleted")
def _ops_delete(c: Ctx) -> Out:
    return Out(text=f"deleted the unclaimed attendance device {_device_name(c.p)}")


@_reg(("ops.biometric.profile_create", "ops.biometric.profile_update", "ops.biometric.profile_delete"),
      SETTINGS, "Device profile")
def _ops_profile(c: Ctx) -> Out:
    verb = {"create": "added", "update": "changed", "delete": "deleted"}[c.row.action.rsplit("_", 1)[1]]
    keys, before, after = _changes(c.p)
    return Out(text=f"{verb} the attendance device profile {c.p.get('code') or ''}".strip(),
               details=change_details(before, after, keys) if keys else [])


# --- sign-ins --------------------------------------------------------------------------------

@_reg("auth.login", SIGN_IN, "Signed in")
def _login(c: Ctx) -> Out:
    device = str(c.p.get("device") or "a device")
    new = c.p.get("new_device") is True
    details = [{"label": "Device", "value": device}]
    if new:
        details.append({"label": "New device", "value": "Yes, first sign-in from this device"})
    return Out(text=f"signed in on {device}", note="New device" if new else "", details=details)


@_reg("auth.logout", SIGN_IN, "Signed out")
def _logout(c: Ctx) -> Out:
    device = str(c.p.get("device") or "")
    return Out(text=f"signed out on {device}" if device else "signed out",
               details=[{"label": "Device", "value": device}] if device else [])


@_reg("auth.handoff.redeemed", SIGN_IN, "Signed in")
def _handoff(c: Ctx) -> Out:
    surface = str(c.p.get("surface") or "")
    return Out(text=f"opened {SURFACE_WORDS.get(surface, surface or 'MeelMate')} with a sign-in link")


# --- orders and KOT --------------------------------------------------------------------------

def _payload_place(p: dict) -> str:
    table = str(p.get("table") or "").strip()
    return f"Table {table}" if table else ""


@_reg("order.create", ORDERS, "Order started")
def _order_create(c: Ctx) -> Out:
    p = c.p
    ref = c.look.order(c.row, c.row.object_id)
    place = _payload_place(p) or (ref.place if ref else "")
    if p.get("quick_bill"):
        text = "started a counter sale"
    elif p.get("table"):
        text = f"started an order for {place}"
    elif p.get("parcel"):
        text = "started a parcel order" + (f" ({place})" if place and place != "Takeaway" else "")
    else:
        text = "started a takeaway order" + (f" ({place})" if place and place != "Takeaway" else "")
    details = [_detail("Order", p.get("number")), _detail("Where", place),
               {"label": "Parcel", "value": "Yes"} if p.get("parcel") else None]
    return Out(text=text, details=[d for d in details if d])


@_reg("order.kot", ORDERS, "KOT sent")
def _kot(c: Ctx) -> Out:
    p = c.p
    lines = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict)]
    ref = c.look.order(c.row, p.get("order_id"))
    place = _payload_place(p) or (ref.place if ref else "") or str(p.get("number") or "")
    # The food itself ("sent 2× Parippu vada to the kitchen"); the chip says when it's an add-on.
    what = items_phrase(lines) or "items"
    text = f"sent {what} to the kitchen" + (f" for {place}" if place else "")
    details = [_detail("Items", items_phrase(lines, limit=30)), _detail("Order", p.get("number"))]
    return Out(text=text, details=[d for d in details if d],
               label="Add-on KOT" if p.get("add_on") else None)


def _table_word(label, table_id) -> str:
    label = str(label or "").strip() or "Takeaway"
    return f"Table {label}" if table_id else label


@_reg("order.move_table", ORDERS, "Table moved")
def _move_table(c: Ctx) -> Out:
    p = c.p
    a = _table_word(p.get("from_table"), p.get("from_table_id"))
    b = _table_word(p.get("to_table"), p.get("to_table_id"))
    return Out(text=f"moved order {p.get('number') or ''} from {a} to {b}".replace("order  ", "the order "),
               details=[{"label": "From", "value": a}, {"label": "To", "value": b}])


@_reg("order.merge", ORDERS, "Tables merged")
def _merge(c: Ctx) -> Out:
    p = c.p
    sources = [s for s in (p.get("sources") or []) if isinstance(s, dict)]
    names = join_and(str(s.get("table_label") or s.get("number") or "") for s in sources)
    into = str(p.get("table_label") or p.get("number") or "")
    return Out(text=f"merged {names or 'orders'} into {into}".strip(),
               details=[{"label": "Into", "value": into}] + [
                   {"label": str(s.get("table_label") or s.get("number") or "Order"),
                    "value": plural(int(s.get("lines") or 0), "item")} for s in sources])


@_reg("order.move_lines", ORDERS, "Items moved")
def _move_lines(c: Ctx) -> Out:
    p = c.p
    a, b = str(p.get("from_table") or p.get("from") or ""), str(p.get("to_table") or p.get("to") or "")
    lines = p.get("lines") or []
    text = f"moved {items_phrase(lines)} from {a} to {b}"
    if p.get("new_order"):
        text += " (new order)"
    return Out(text=text, details=[d for d in (_detail("Items", items_phrase(lines, limit=30)),
                                               _detail("From order", p.get("from")),
                                               _detail("To order", p.get("to"))) if d])


@_reg("order.parcel", ORDERS, "Parcel")
def _parcel(c: Ctx) -> Out:
    p = c.p
    on = bool(p.get("after"))
    where = c.order_phrase()
    text = f"made {where} a parcel" if on else f"made {where} eat-in (not a parcel)"
    if p.get("via") == "move_table":
        text += " when it moved to a table"
    details = [{"label": "Parcel", "value": f"{'yes' if p.get('before') else 'no'} → {'yes' if on else 'no'}"}]
    if p.get("invoice_id"):
        details.append(c.bill_detail(invoice_id=str(p["invoice_id"])))
    return Out(text=text, details=details)


@_reg("order.contact.update", ORDERS, "Parcel customer")
def _contact_update(c: Ctx) -> Out:
    # takeaway-tokens.md § Parcel contact: the payload never holds the name or phone.
    p = c.p
    where = c.order_phrase()
    has_name, has_phone = bool(p.get("has_name")), bool(p.get("has_phone"))
    if not (has_name or has_phone):
        return Out(text=f"cleared the customer's name and phone on {where}", details=[])
    parts = [w for w, on in (("name", has_name), ("phone", has_phone)) if on]
    return Out(text=f"saved the customer's {' and '.join(parts)} on {where}", details=[])


@_reg("order.drop_empty", ORDERS, "Empty order removed")
def _drop_empty(c: Ctx) -> Out:
    p = c.p
    where = str(p.get("table_label") or "")
    text = f"removed the empty order {p.get('number') or ''}".rstrip()
    if where:
        text += f" ({where})"
    note = "Token number given back" if p.get("token_returned") else ""
    return Out(text=text, note=note,
               details=[d for d in (_detail("Items", items_phrase(p.get("removed_lines"))),) if d])


@_reg("order.line.recall", ORDERS, "Kitchen undo")
def _recall(c: Ctx) -> Out:
    p = c.p
    a = KITCHEN_STATUS.get(str(p.get("from") or ""), str(p.get("from") or "")).lower()
    b = KITCHEN_STATUS.get(str(p.get("to") or ""), str(p.get("to") or "")).lower()
    return Out(text=f"moved {p.get('name') or 'an item'} back in the kitchen ({a} → {b})",
               details=[{"label": "Order", "value": c.order_value()}])


# --- public API ------------------------------------------------------------------------------

def family_kind(action: str) -> str:
    for prefix, kind in FAMILY_KINDS:
        if action.startswith(prefix):
            return kind
    return OTHER


def kind_of(action: str) -> str:
    spec = REGISTRY.get(action)
    return spec.kind if spec else family_kind(action)


def _known_q() -> Q:
    q = Q(action__in=list(REGISTRY))
    for prefix, _ in FAMILY_KINDS:
        q |= Q(action__startswith=prefix)
    return q


def kind_q(kind: str) -> Q:
    """Rows of one ``?kind=`` (a kind, or ``voids``) as a filter; agrees with ``kind_of``."""
    if kind == VOIDS:
        return Q(action__in=VOID_ACTIONS)
    if kind == OTHER:
        return ~_known_q()
    q = Q(action__in=[a for a, s in REGISTRY.items() if s.kind == kind])
    for prefix, k in FAMILY_KINDS:
        if k == kind:
            q |= Q(action__startswith=prefix)
    return q


def default_q() -> Q:
    """"All": every kind except ``HIDDEN_BY_DEFAULT``."""
    q = Q()
    for kind in HIDDEN_BY_DEFAULT:
        q &= ~kind_q(kind)
    return q


def kind_counts(action_counts: Iterable[tuple[str, int]]) -> dict[str, int]:
    """``meta.counts`` from ``(action, n)`` pairs: ``all`` + one per tab (``other`` rows count
    in ``all`` only)."""
    counts = {"all": 0, **{k: 0 for k in TAB_KINDS}}
    for action, n in action_counts:
        kind = kind_of(action)
        if kind in counts:
            counts[kind] += n
        if kind not in HIDDEN_BY_DEFAULT:
            counts["all"] += n
    return counts


def needs_look_reason(row: AuditLog, busy: set | frozenset = frozenset()) -> str:
    """§ Needs a look. ``busy``: ids of price rows with a bill closed nearby
    (``busy_price_rows``)."""
    a, p = row.action, payload_of(row)
    if a == "cash_drawer.open":
        return LOOK_DRAWER
    if a == "invoice.refund":
        return LOOK_REFUND
    if a == "order.line.void":
        status = str(p.get("was_status") or "")
        return LOOK_AFTER_KOT if status and status != PENDING else ""
    if a == "invoice.remove_items":
        lines = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict)]
        fired = any(ln.get("was_status") and ln.get("was_status") != PENDING for ln in lines)
        return LOOK_AFTER_KOT if fired else ""
    if a == "order.line.quantity_decrease":
        return LOOK_AFTER_KOT
    if a == "order.cancel":
        return LOOK_AFTER_KOT if p.get("approved_by") else ""
    if is_price_change(row):
        return LOOK_PRICE if row.id in busy else ""
    if a == "auth.login":
        return LOOK_NEW_DEVICE if p.get("new_device") is True else ""
    return ""


def needs_look_candidates_q() -> Q:
    """A SQL pre-filter for § Needs a look (``needs_look_reason`` has the final word)."""
    from apps.orders.models import OrderLine

    fired = [s for s in OrderLine.Status.values if s != PENDING]
    fired_lines = Q()
    for status in fired:
        fired_lines |= Q(payload__lines__contains=[{"was_status": status}])
    return (
        Q(action__in=("cash_drawer.open", "invoice.refund", "order.line.quantity_decrease"))
        | (Q(action="order.line.void") & Q(payload__was_status__in=fired))
        | (Q(action="invoice.remove_items") & fired_lines)
        | (Q(action="order.cancel") & Q(payload__has_key="approved_by") & ~Q(payload__approved_by=""))
        | (Q(action__in=PRICE_ACTIONS)
           & (Q(payload__changed__contains=["base_price"]) | Q(payload__changed__contains=["price"])))
        | (Q(action="auth.login") & Q(payload__new_device=True))
    )


def who_of(row: AuditLog) -> str:
    """The person's name; a MeelMate staff member (not of this shop) → "MeelMate"."""
    actor = row.actor
    if actor is None:
        return ""
    if row.tenant_id is None or actor.tenant_id != row.tenant_id:
        return "MeelMate"
    return display_name(actor)


def _fallback(c: Ctx) -> Out:
    return Out(text=words(c.row.action).lower(), label=words(c.row.action))


def describe(row: AuditLog, look: Lookups) -> dict:
    """The plain fields of one row (audit.md § Plain rows)."""
    spec = REGISTRY.get(row.action)
    who = who_of(row)
    ctx = Ctx(row=row, p=payload_of(row), look=look)
    try:
        out = spec.build(ctx) if spec else _fallback(ctx)
    except Exception:  # an odd old payload must never break the log page
        logger.warning("audit describe failed for %s %s", row.action, row.id, exc_info=True)
        out = _fallback(ctx)
    text = out.text.strip()
    if not who:
        text = cap(text)
    return {
        "kind": spec.kind if spec else family_kind(row.action),
        "label": out.label or (spec.label if spec else words(row.action)),
        "who": who,
        "text": text,
        "note": out.note or "",
        "money": out.money,
        "details": [d for d in out.details if d],
        "needs_look": needs_look_reason(row, look.busy),
    }


def describe_rows(rows: list[AuditLog]) -> tuple[list[dict], Lookups]:
    look = Lookups(rows)
    return [describe(r, look) for r in rows], look
