"""Superadmin: full demo — months of made-up shop activity on a trial shop, and its clear
(ops-admin.md § Full demo).

Load demo fills the setup (``demo_seed.seed_kerala_cafe(all_modules=True)``: menu, add-ons,
kitchen notes, tables, stock, supplier, staff) and, on a **trial** shop, the activity every
screen reads: closed bills with payments, orders with kitchen times, voids and cancelled
orders, credit notes, one cash day per day with its Z report, stock deliveries / sales / waste
/ counts / transfers, purchase orders, reservations, clock-ins, the audit log, and a few live
tickets now (tables in use, kitchen board, an unpaid counter bill). Module switches are not
touched: an off module's page shows its rows once the module is switched on.

Every activity row gets an id inside ``DEMO_ID_MIN``–``DEMO_ID_MAX`` (it starts with
``d3e0d3e0-d3e0``), so Clear demo deletes exactly those rows, plus the shop's own rows that
hang off them with PROTECT (a Z report made on the demo's open till, a credit note on a demo
bill). Bills the presenter makes by hand keep normal ids and stay.

Rows are written with ``bulk_create`` (seconds for 90 days on the small server) and priced
with the same pure ``pricing.price_bill`` as real bills, so reports add up like real ones.
"""
from __future__ import annotations

import random
import uuid
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.db import models, transaction
from django.db.models import F, Max, ProtectedError, Sum
from django.utils import timezone

from apps.core.models import Branch, DemoActivity, StaffShift, Tenant, User

DEMO_DAYS = 90

_PREFIX = 0xD3E0D3E0D3E0 << 80
_TAIL = (1 << 80) - 1
DEMO_ID_MIN = uuid.UUID(int=_PREFIX)
DEMO_ID_MAX = uuid.UUID(int=_PREFIX | _TAIL)

BLOCK_NOT_TRIAL = "shop_not_trial"
BLOCK_LOADED = "demo_loaded"
BLOCK_MESSAGES = {
    BLOCK_NOT_TRIAL: (
        "Demo bills, orders and reports go only on a trial shop: a live shop's bills are GST "
        "records. The menu, tables, stock and staff were loaded."
    ),
    BLOCK_LOADED: "Demo activity is already loaded. Clear demo first to load it again.",
}

LOAD_ACTION = "tenant.demo.load"
CLEAR_ACTION = "tenant.demo.clear"

TWO = Decimal("0.01")
THREE = Decimal("0.001")
ZERO = Decimal("0")


def new_demo_id() -> uuid.UUID:
    return uuid.UUID(int=_PREFIX | (uuid.uuid4().int & _TAIL))


def is_demo_id(value) -> bool:
    try:
        return DEMO_ID_MIN <= uuid.UUID(str(value)) <= DEMO_ID_MAX
    except (TypeError, ValueError):
        return False


def _money(value) -> Decimal:
    return Decimal(value).quantize(TWO, rounding=ROUND_HALF_UP)


def _qty(value) -> Decimal:
    return Decimal(value).quantize(THREE, rounding=ROUND_HALF_UP)


def _for_unit(unit: str, qty: Decimal) -> Decimal:
    """Whole pieces; kg / L to 0.1 (what a person writes down), never below one step."""
    step = Decimal("1") if (unit or "").lower() in ("pcs", "pc", "nos", "no") else Decimal("0.1")
    return max(step, (qty / step).to_integral_value(rounding=ROUND_HALF_UP) * step).quantize(THREE)


@contextmanager
def _given_times(model_list):
    """``bulk_create`` stamps ``auto_now`` / ``auto_now_add`` fields with now; demo rows carry
    their own (a bill of 40 days ago). Sync workers run one request per process."""
    fields = [
        f
        for m in model_list
        for f in m._meta.concrete_fields
        if getattr(f, "auto_now", False) or getattr(f, "auto_now_add", False)
    ]
    saved = [(f, f.auto_now, f.auto_now_add) for f in fields]
    for f in fields:
        f.auto_now = False
        f.auto_now_add = False
    try:
        yield
    finally:
        for f, auto_now, auto_now_add in saved:
            f.auto_now = auto_now
            f.auto_now_add = auto_now_add


# --- what the shop looks like ------------------------------------------------------------

# Bills per hour of the day (relative): breakfast, lunch, tea time, dinner.
_HOUR_WEIGHTS = {
    7: 0.6, 8: 1.4, 9: 1.3, 10: 0.7, 11: 0.5, 12: 1.2, 13: 1.8, 14: 1.0,
    15: 0.5, 16: 0.9, 17: 1.0, 18: 0.7, 19: 1.0, 20: 1.5, 21: 1.0,
}
# Mon..Sun
_WEEKDAY_FACTOR = (0.85, 0.9, 0.95, 1.0, 1.1, 1.3, 1.35)
_BILLS_PER_DAY = 24


def _category_weight(category: str, hour: int) -> float:
    if category == "breakfast":
        return 4.0 if hour < 11 else 0.3
    if category == "rice-meals":
        return 3.0 if 12 <= hour <= 14 else (1.5 if hour >= 19 else 0.2)
    if category == "mains":
        return 2.5 if (12 <= hour <= 14 or hour >= 19) else 0.5
    if category == "starters":
        return 3.0 if 15 <= hour <= 18 else 0.8
    if category == "beverages":
        return 1.8
    return 1.0


GUESTS = (
    "Anil Kumar", "Fathima Beevi", "Joseph Thomas", "Lakshmi Nair", "Rahul Menon",
    "Shabna Rasheed", "Vinod Pillai", "Aisha Muhammed", "George Mathew", "Divya Varma",
    "Suresh Babu", "Neethu Joseph", "Arjun Das", "Mariyam Koya", "Hari Krishnan",
)
RESERVATION_NOTES = (
    "", "", "", "Birthday - cake at 8.30", "Window side please", "Baby chair needed",
    "Office team lunch", "Anniversary dinner",
)
VOID_REASONS = ("Guest changed mind", "Wrong item punched", "Item finished", "Ordered twice")
CANCEL_REASONS = ("Guest left", "Order punched by mistake")
PAY_OUTS = (
    ("Milk - Milma", 300, 650), ("Vegetables - market", 400, 900), ("Gas cylinder", 900, 1100),
    ("Staff tea and snacks", 80, 200), ("Newspaper", 30, 60), ("Banana leaves", 100, 200),
)
WASTE = (
    ("spoiled", "Kept out overnight"), ("expired", "Past use-by date"),
    ("prep", "Trimming and cleaning"), ("plate", "Returned from table"),
)
CREDIT_REASONS = (("quality", "Curry too salty"), ("wrong_item", "Served beef instead of chicken"),
                  ("returned", "Parcel returned"), ("overcharge", "Billed twice"))


@dataclass
class _Dish:
    item: object
    variant: object
    category: str
    cook: int
    weight: float


@dataclass
class _Bill:
    """One made-up sale, before numbering."""

    kind: str  # dine | counter | takeaway
    order_at: datetime
    closed_at: datetime | None
    table: object
    taker: object
    cashier: object
    order: object = None
    invoice: object = None
    order_lines: list = field(default_factory=list)
    invoice_lines: list = field(default_factory=list)
    payments: list = field(default_factory=list)


class _Builder:
    """Builds every demo row in memory (``rows``), then ``save`` writes them in FK order."""

    def __init__(self, tenant: Tenant, *, days: int, now: datetime, seed: int | None):
        from apps.core.branch_services import ensure_default_branch
        from apps.core.business_day import day_end_hour

        self.tenant = tenant
        self.days = days
        self.now = now
        self.tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
        self.local_now = now.astimezone(self.tz)
        self.cutoff = day_end_hour(tenant)
        self.today = (self.local_now - timedelta(hours=self.cutoff)).date()
        self.rng = random.Random(seed if seed is not None else tenant.pk.int)
        self.branch = ensure_default_branch(tenant=tenant)
        self.rows: dict[type, list] = defaultdict(list)
        self.audit: list = []
        self.bills: list[_Bill] = []
        self.sequences: list[dict] = []
        self.counts: Counter = Counter()
        self.weeks = Decimal(max(days, 7)) / 7

    # --- small helpers -----------------------------------------------------------------

    def at(self, day: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
        return datetime.combine(day, time(hour, minute, second), tzinfo=self.tz)

    def add(self, obj, when: datetime):
        obj.pk = new_demo_id()
        if hasattr(obj, "created_at"):
            obj.created_at = when
        if hasattr(obj, "updated_at"):
            obj.updated_at = when
        self.rows[type(obj)].append(obj)
        return obj

    def log(self, action: str, when: datetime, actor, object_type: str, object_id, payload: dict):
        from apps.audit.models import AuditLog

        row = AuditLog(
            id=new_demo_id(),
            tenant=self.tenant,
            actor=actor,
            action=action,
            object_type=object_type,
            object_id=str(object_id),
            payload=payload,
        )
        row.created_at = when
        self.audit.append(row)

    def pick(self, weighted: list[tuple[object, float]]):
        total = sum(w for _, w in weighted)
        r = self.rng.uniform(0, total)
        for value, w in weighted:
            r -= w
            if r <= 0:
                return value
        return weighted[-1][0]

    # --- shop data ---------------------------------------------------------------------

    def load_shop(self) -> None:
        from apps.catalog.models import MenuItem, MenuItemVariant
        from apps.core.tax_services import resolve_tax_rate, shop_tax_rate
        from apps.inventory.models import StockItem, Supplier
        from apps.production.models import ProductionRecipeLine
        from apps.tables.models import Table

        t = self.tenant
        users = {u.login_name: u for u in User.objects.filter(tenant=t, is_active=True)}
        self.owner = (
            User.objects.filter(tenant=t, role=User.Role.OWNER, is_active=True)
            .order_by("date_joined")
            .first()
        )
        self.cashier = users.get("cashier") or self.owner
        self.waiter = users.get("waiter") or self.cashier
        self.kitchen = users.get("kitchen")
        if self.owner is None:
            self.owner = self.cashier

        shop_rate = shop_tax_rate(t)
        items = list(
            MenuItem.objects.for_tenant(t)
            .filter(is_active=True, is_available=True)
            .select_related("category", "tax_profile")
        )
        variants = defaultdict(list)
        for v in MenuItemVariant.objects.for_tenant(t).filter(is_active=True).order_by("sort_order", "price"):
            variants[v.item_id].append(v)
        self.tax_rates = {}
        self.dishes: list[_Dish] = []
        for item in items:
            self.tax_rates[item.id] = resolve_tax_rate(tenant=t, menu_item=item, shop_rate=shop_rate)
            cat = item.category.slug if item.category_id else ""
            cook = int(item.cook_minutes or 0) or (3 if cat == "beverages" else 10)
            price = Decimal(item.base_price or 0)
            base_w = 1 / max(float(price), 20.0) ** 0.5
            sizes = variants.get(item.id) or [None]
            for i, v in enumerate(sizes):
                w = base_w * (1.0 if i == 0 else 0.5)
                self.dishes.append(_Dish(item=item, variant=v, category=cat, cook=cook, weight=w))

        self.tables = list(Table.objects.for_tenant(t).filter(is_active=True).order_by("sort_order", "code"))
        self.stock = list(
            StockItem.objects.for_tenant(t).filter(is_active=True, branch=self.branch).order_by("name")
        )
        stock_ids = {s.id for s in self.stock}
        self.recipes = defaultdict(list)
        # Base Production recipe (normal amounts): what the demo kitchen used for its sales.
        for rc in ProductionRecipeLine.objects.for_tenant(t).filter(
            stock_item_id__in=stock_ids, variant__isnull=True
        ):
            self.recipes[rc.menu_item_id].append((rc.stock_item_id, Decimal(rc.qty_normal)))
        self.supplier = Supplier.objects.for_tenant(t).filter(is_active=True).order_by("created_at").first()

        from apps.billing.legal import SNAPSHOT_KEYS, tax_context
        from apps.billing.services import new_invoice

        probe = new_invoice(tenant=t, branch=self.branch)
        self.tax_ctx = tax_context(probe)
        supplier = self.tax_ctx["supplier"]
        self.snapshot = {k: supplier.get(k) for k in SNAPSHOT_KEYS}
        self.state = supplier.get("state_code") or ""

    # --- bills -------------------------------------------------------------------------

    def _bill_count(self, day: date) -> int:
        age = (self.today - day).days
        trend = 0.8 + 0.3 * (1 - age / max(self.days, 1))
        noise = self.rng.uniform(0.85, 1.15)
        return max(4, round(_BILLS_PER_DAY * _WEEKDAY_FACTOR[day.weekday()] * trend * noise))

    def _dish_for(self, hour: int) -> _Dish:
        return self.pick([(d, d.weight * _category_weight(d.category, hour)) for d in self.dishes])

    def _kind(self) -> str:
        if self.tables:
            return self.pick([("dine", 0.45), ("counter", 0.35), ("takeaway", 0.2)])
        return self.pick([("counter", 0.65), ("takeaway", 0.35)])

    def build_history(self) -> None:
        start = self.today - timedelta(days=self.days - 1)
        # A dine-in bill closes up to ~an hour after its order; the live tickets cover that hour.
        latest = self.now - timedelta(minutes=75)
        for offset in range(self.days):
            day = start + timedelta(days=offset)
            n = self._bill_count(day)
            hours = list(_HOUR_WEIGHTS.items())
            for _ in range(n):
                hour = self.pick(hours)
                order_at = self.at(day, hour, self.rng.randrange(60), self.rng.randrange(60))
                if order_at > latest:
                    continue
                self._make_bill(order_at)
        self.bills.sort(key=lambda b: b.closed_at)

    def _make_bill(self, order_at: datetime, *, kind: str | None = None, live: str = "") -> _Bill:
        """One sale. ``live``: "" = closed in the past; "kitchen" = paid, still cooking;
        "table_<status>" = open table ticket; "unpaid" = counter bill printed, not paid."""
        from apps.orders.models import Order, OrderLine

        rng = self.rng
        kind = kind or self._kind()
        table = rng.choice(self.tables) if kind == "dine" else None
        taker = (self.waiter if rng.random() < 0.75 else self.owner) if kind == "dine" else self.cashier
        cashier = self.cashier if rng.random() < 0.85 else self.owner
        n_lines = self.pick([(1, 0.25), (2, 0.35), (3, 0.22), (4, 0.12), (5, 0.06)])
        if kind == "dine":
            n_lines = min(5, n_lines + 1)
        hour = order_at.astimezone(self.tz).hour
        chosen: dict = {}
        for _ in range(n_lines):
            dish = self._dish_for(hour)
            key = (dish.item.id, getattr(dish.variant, "id", None))
            qty = self.pick([(1, 0.72), (2, 0.22), (3, 0.06)])
            if key in chosen:
                chosen[key] = (dish, chosen[key][1] + qty)
            else:
                chosen[key] = (dish, qty)

        sent_at = order_at + timedelta(seconds=rng.randrange(30, 120))
        lines = []
        ready_max = sent_at
        for dish, qty in chosen.values():
            ready_at = sent_at + timedelta(minutes=dish.cook * rng.uniform(0.7, 1.4))
            ready_max = max(ready_max, ready_at)
            lines.append((dish, qty, ready_at))

        if live in ("", "kitchen", "unpaid"):
            if kind == "dine":
                closed_at = ready_max + timedelta(minutes=rng.uniform(15, 35))
            else:
                closed_at = order_at + timedelta(seconds=rng.randrange(40, 150))
        else:
            closed_at = None
        if live == "unpaid":
            closed_at = None

        bill = _Bill(kind=kind, order_at=order_at, closed_at=closed_at, table=table, taker=taker, cashier=cashier)
        last_touch = closed_at or self.now
        order = Order(
            tenant=self.tenant,
            branch=self.branch,
            number="",
            status=Order.Status.BILLED,
            table=table,
            table_label=table.code if table else ("Counter" if kind == "counter" else "Takeaway"),
            is_parcel=kind == "takeaway",
            is_quick_bill=kind == "counter",
            taken_by=taker,
        )
        self.add(order, order_at)
        order.updated_at = last_touch
        bill.order = order

        for dish, qty, ready_at in lines:
            status = OrderLine.Status.SERVED
            line_ready = ready_at
            if live == "kitchen" or live == "table_in_kitchen":
                status, line_ready = OrderLine.Status.PREPARING, None
            elif live == "table_ready":
                status = OrderLine.Status.READY
                line_ready = min(ready_at, self.now - timedelta(minutes=1))
            ol = OrderLine(
                tenant=self.tenant,
                order=order,
                menu_item=dish.item,
                variant=dish.variant,
                name_snapshot=(
                    f"{dish.item.name} ({dish.variant.name})" if dish.variant else dish.item.name
                ),
                quantity=Decimal(qty),
                unit_price=Decimal(dish.variant.price if dish.variant else dish.item.base_price),
                status=status,
                sent_at=sent_at,
                ready_at=line_ready,
            )
            self.add(ol, order_at)
            ol.updated_at = min(last_touch, line_ready or last_touch)
            bill.order_lines.append(ol)

        if live in ("table_in_kitchen", "table_ready"):
            order.status = (
                Order.Status.IN_KITCHEN if live == "table_in_kitchen" else Order.Status.READY
            )
            self.bills.append(bill)
            return bill

        self._invoice(bill, open_bill=live in ("table_served", "unpaid"))
        if live == "kitchen":
            for ol in bill.order_lines:
                ol.updated_at = sent_at
        if live in ("table_served", "unpaid"):
            order.status = Order.Status.SERVED
        self.bills.append(bill)
        return bill

    def _invoice(self, bill: _Bill, *, open_bill: bool) -> None:
        from apps.billing.models import Invoice, Payment
        from apps.billing.services import new_invoice, new_invoice_line

        rng = self.rng
        t = self.tenant
        when = bill.closed_at or (self.now - timedelta(minutes=rng.randrange(4, 9)))
        inv = new_invoice(
            tenant=t,
            branch=self.branch,
            packing_applied=bill.order.is_parcel and bool(t.packing_charge_enabled),
            taken_by=bill.taker,
        )
        self.add(inv, when - timedelta(seconds=30))
        inv.updated_at = when
        for ol in bill.order_lines:
            line = new_invoice_line(
                tenant=t,
                invoice=inv,
                menu_item=ol.menu_item,
                tax_rate=self.tax_rates[ol.menu_item_id],
                quantity=ol.quantity,
                variant=ol.variant,
                unit_price=ol.unit_price,
                order_line_id=ol.pk,
            )
            self.add(line, inv.created_at)
            line.updated_at = when
            bill.invoice_lines.append(line)
            ol.invoice = inv
        bill.order.invoice = inv
        bill.invoice = inv

        before = self._price(inv, bill.invoice_lines)
        if not open_bill and inv.subtotal >= Decimal("150") and rng.random() < 0.04:
            inv.discount_type = Invoice.ChargeType.PERCENT
            inv.discount_value = Decimal("10")
            inv.discount_reason = "Regular customer"
            self._price(inv, bill.invoice_lines)
            fields = ("discount_type", "discount_value", "discount_amount", "discount_reason")
            after = {
                "discount_type": "percent",
                "discount_value": "10.00",
                "discount_amount": str(inv.discount_amount),
                "discount_reason": inv.discount_reason,
                "total": str(inv.total),
            }
            prior = {"discount_type": "none", "discount_value": "0.00", "discount_amount": "0.00",
                     "discount_reason": "", "total": str(before)}
            changed = [*fields, "total"]
            self.log("invoice.pricing", when - timedelta(seconds=20), bill.cashier, "Invoice", inv.pk, {
                "number": "", "changed": changed,
                "before": {f: prior[f] for f in changed}, "after": {f: after[f] for f in changed},
                "approved_by": "",
            })

        if open_bill:
            inv.status = Invoice.Status.OPEN
            inv.pre_bill_printed_at = when
            inv.pre_bill_total = inv.total
            inv.pay_later = bill.kind != "dine"
            from apps.fiscal.numbering import PROVISIONAL_PREFIX

            # ``provisional_number`` takes the id's first 12 hex, the same on every demo row.
            inv.number = f"{PROVISIONAL_PREFIX}{inv.pk.hex[-12:].upper()}"
            return

        inv.status = Invoice.Status.CLOSED
        inv.closed_at = bill.closed_at
        inv.supplier_snapshot = dict(self.snapshot)
        inv.place_of_supply_state = self.state

        total = inv.total
        method = self.pick([("cash", 0.45), ("upi", 0.45), ("card", 0.10)])
        parts: list[tuple[str, Decimal]] = []
        if total >= Decimal("300") and rng.random() < 0.03:
            cash_part = _money((total / 2 // 100) * 100) or _money(total / 2)
            parts = [("cash", cash_part), ("upi", total - cash_part)]
        else:
            parts = [(method, total)]
        paid_at = bill.closed_at - timedelta(seconds=5)
        for m, amount in parts:
            tendered = change = ZERO
            reference = ""
            if m == "cash":
                step = self.pick([(Decimal("10"), 0.3), (Decimal("50"), 0.3), (Decimal("100"), 0.3), (Decimal("500"), 0.1)])
                tendered = _money((amount / step).to_integral_value(rounding=ROUND_CEILING) * step)
                change = tendered - amount
            elif m == "upi":
                reference = f"{rng.randrange(10**11, 10**12)}"
            else:
                reference = f"XX{rng.randrange(1000, 9999)}"
            p = Payment(
                tenant=t,
                invoice=inv,
                method=m,
                amount=amount,
                tendered_amount=tendered,
                change_amount=change,
                reference=reference,
                received_by=bill.cashier,
            )
            self.add(p, paid_at)
            p.recorded_at = paid_at
            bill.payments.append(p)

    def _price(self, inv, lines) -> Decimal:
        """``legal.apply_tax`` on unsaved rows: the same pure pricing, no DB. Returns the
        total."""
        from apps.billing.pricing import price_bill
        from apps.billing.tax_engine import money

        ctx = self.tax_ctx
        priced = price_bill(
            lines=lines,
            discount_type=inv.discount_type,
            discount_value=inv.discount_value or ZERO,
            service_charge_type=inv.service_charge_type,
            service_charge_value=inv.service_charge_value or ZERO,
            packing_applied=inv.packing_applied,
            prices_include_tax=inv.prices_include_tax,
            inter_state=ctx["inter_state"],
            collect_tax=not ctx["no_tax"],
            gst=ctx["gst"],
        )
        for ln, pl in zip(lines, priced.lines):
            lt = pl.tax
            ln.line_subtotal = pl.line_subtotal
            ln.discount_amount = pl.discount_amount
            ln.packing_amount = pl.packing_amount
            ln.taxable_value = lt.taxable_value
            ln.cgst_rate, ln.sgst_rate, ln.igst_rate = lt.cgst_rate, lt.sgst_rate, lt.igst_rate
            ln.cgst_amount, ln.sgst_amount, ln.igst_amount = lt.cgst_amount, lt.sgst_amount, lt.igst_amount
            ln.line_tax = money(lt.tax)
            ln.line_total = money(lt.total)
        b = priced.bill
        inv.subtotal = b.subtotal
        inv.line_discount_amount = priced.line_discount_amount
        inv.no_charge_amount = priced.no_charge_amount
        inv.discount_amount = b.discount_amount
        inv.service_charge_amount = b.service_charge_amount
        inv.packing_charge_amount = b.packing_charge_amount
        inv.tax_amount = b.tax_amount
        inv.round_off = b.round_off
        inv.total = b.total
        inv.document_type = self.tax_ctx["document_type"]
        return inv.total

    def build_live(self) -> None:
        """A few tickets happening now: tables in use, the kitchen board, an unpaid bill."""
        now = self.now
        free = [tb for tb in self.tables if tb.status == tb.Status.FREE]
        self.occupied = []
        for (status, minutes) in (("table_in_kitchen", 7), ("table_ready", 18), ("table_served", 42)):
            if not free:
                break
            table = free.pop(len(free) // 2)
            bill = self._make_bill(now - timedelta(minutes=minutes), kind="dine", live=status)
            bill.order.table = table
            bill.order.table_label = table.code
            self.occupied.append(table)
        for minutes in (4, 9):
            self._make_bill(now - timedelta(minutes=minutes), kind="takeaway", live="kitchen")
        self._make_bill(now - timedelta(minutes=12), kind="counter", live="unpaid")

    def add_voids(self) -> None:
        """A void line on a few orders and a few cancelled orders (voids report, audit)."""
        from apps.orders.models import Order, OrderLine

        rng = self.rng
        closed = [b for b in self.bills if b.closed_at and b.invoice is not None]
        for bill in rng.sample(closed, k=min(len(closed), max(1, len(closed) * 25 // 1000))):
            dish = self._dish_for(bill.order_at.astimezone(self.tz).hour)
            was = self.pick([("pending", 0.6), ("preparing", 0.4)])
            when = bill.order_at + timedelta(minutes=rng.uniform(1, 6))
            ol = OrderLine(
                tenant=self.tenant,
                order=bill.order,
                menu_item=dish.item,
                variant=dish.variant,
                name_snapshot=f"{dish.item.name} ({dish.variant.name})" if dish.variant else dish.item.name,
                quantity=Decimal(1),
                unit_price=Decimal(dish.variant.price if dish.variant else dish.item.base_price),
                status=OrderLine.Status.VOID,
                void_reason=rng.choice(VOID_REASONS),
                sent_at=bill.order_lines[0].sent_at if was == "preparing" else None,
            )
            self.add(ol, bill.order_at)
            ol.updated_at = when
            self.log("order.line.void", when, bill.taker, "OrderLine", ol.pk, {
                "order_id": str(bill.order.pk), "name": ol.name_snapshot, "quantity": "1.000",
                "reason": ol.void_reason, "seat": "", "was_status": was,
                "approved_by": str(self.owner.pk) if was == "preparing" and self.owner else "",
            })
        days = sorted({b.order_at.astimezone(self.tz).date() for b in closed})
        for day in rng.sample(days, k=min(len(days), max(1, len(days) // 12))):
            order_at = self.at(day, rng.choice((9, 13, 20)), rng.randrange(60))
            if order_at > self.now:
                continue
            dish = self._dish_for(order_at.hour)
            order = Order(
                tenant=self.tenant, branch=self.branch, number="", status=Order.Status.CANCELLED,
                table_label="Takeaway", is_parcel=True, taken_by=self.cashier,
            )
            self.add(order, order_at)
            when = order_at + timedelta(minutes=rng.uniform(2, 8))
            order.updated_at = when
            ol = OrderLine(
                tenant=self.tenant, order=order, menu_item=dish.item, variant=dish.variant,
                name_snapshot=dish.item.name, quantity=Decimal(1),
                unit_price=Decimal(dish.variant.price if dish.variant else dish.item.base_price),
                status=OrderLine.Status.VOID, void_reason="Order cancelled",
            )
            self.add(ol, order_at)
            ol.updated_at = when
            self.cancelled = getattr(self, "cancelled", []) + [order]
            self.log("order.cancel", when, self.cashier, "Order", order.pk, {
                "number": "", "reason": rng.choice(CANCEL_REASONS), "approved_by": "",
                "lines": [{"name": ol.name_snapshot, "quantity": "1.000", "status": "pending"}],
            })

    # --- numbers -----------------------------------------------------------------------

    def number_everything(self) -> None:
        """Order numbers, takeaway tokens, bill numbers (gapless, in time order)."""
        from apps.billing.services import financial_year_label
        from apps.fiscal.numbering import format_number, invoice_doc_kind
        from apps.orders.models import Order, TokenSequence

        t = self.tenant
        orders = sorted(self.rows[Order], key=lambda o: o.created_at)
        last = Order.objects.for_tenant(t).aggregate(n=Max("number"))["n"] or ""
        try:
            seq = int(last.split("-", 1)[1]) if last.startswith("ORD-") else Order.objects.for_tenant(t).count()
        except ValueError:
            seq = Order.objects.for_tenant(t).count()
        for o in orders:
            seq += 1
            o.number = f"ORD-{seq:04d}"
        for row in self.audit:
            if row.action == "order.cancel":
                row.payload["number"] = next(o.number for o in orders if str(o.pk) == row.object_id)

        if t.tokens_enabled:
            existing = {
                s.business_date: s
                for s in TokenSequence.objects.select_for_update().filter(tenant=t, branch=self.branch)
            }
            per_day: dict[date, int] = {}
            for o in orders:
                if o.table_id is not None or o.status == Order.Status.CANCELLED:
                    continue
                day = (o.created_at.astimezone(self.tz) - timedelta(hours=self.cutoff)).date()
                start = existing[day].last_value if day in existing else 0
                value = per_day.get(day, start) + 1
                if t.token_max and value > t.token_max:
                    value = 1
                per_day[day] = value
                o.token_number = value
                o.token_business_date = day
            for day, value in per_day.items():
                if day in existing:
                    existing[day].last_value = value
                    existing[day].save(update_fields=["last_value", "updated_at"])
                else:
                    self.add(
                        TokenSequence(tenant=t, branch=self.branch, business_date=day, last_value=value),
                        self.at(day, 7),
                    )

        closed = [b.invoice for b in self.bills if b.invoice is not None and b.invoice.closed_at]
        closed.sort(key=lambda i: i.closed_at)
        by_key: dict[tuple, list] = defaultdict(list)
        for inv in closed:
            fy = financial_year_label(on=inv.closed_at.astimezone(self.tz).date())
            by_key[(invoice_doc_kind(inv), fy)].append(inv)
        for (kind, fy), invs in by_key.items():
            start = self._reserve(kind, fy, len(invs))
            for i, inv in enumerate(invs):
                inv.number = format_number(doc_kind=kind, series="", financial_year=fy, value=start + i)
                inv.series = ""
                inv.financial_year = fy
        numbers = {str(i.pk): i.number for i in closed}
        for row in self.audit:
            if row.action == "invoice.pricing":
                row.payload["number"] = numbers.get(row.object_id, "")

    def _reserve(self, doc_kind: str, fy: str, n: int) -> int:
        from apps.fiscal.numbering import _locked_sequence

        seq = _locked_sequence(
            tenant=self.tenant, branch=None, doc_kind=doc_kind, series="", financial_year=fy
        )
        start = seq.next_value
        seq.next_value = start + n
        seq.save(update_fields=["next_value", "updated_at"])
        self.sequences.append({"id": str(seq.pk), "from": start, "to": start + n})
        return start

    def add_bill_audit(self) -> None:
        for b in self.bills:
            inv = b.invoice
            if inv is None or not inv.closed_at:
                continue
            for p in b.payments:
                self.log("invoice.payment", p.recorded_at, b.cashier, "Payment", p.pk, {
                    "invoice_id": str(inv.pk), "number": inv.number, "method": p.method,
                    "amount": str(p.amount), "tip_amount": "0.00", "reference": p.reference,
                })
            self.log("invoice.close", inv.closed_at, b.cashier, "Invoice", inv.pk, {
                "number": inv.number, "total": str(inv.total), "tax_amount": str(inv.tax_amount),
                "discount_amount": str(inv.discount_amount),
            })

    # --- credit notes ------------------------------------------------------------------

    def add_credit_notes(self) -> None:
        from apps.billing.services import financial_year_label
        from apps.fiscal.models import CreditNote, CreditNoteLine, DocKind
        from apps.fiscal.numbering import format_number

        rng = self.rng
        pool = [
            b for b in self.bills
            if b.invoice is not None and b.invoice.closed_at
            and b.invoice.closed_at < self.now - timedelta(days=1) and b.payments
        ]
        picks = sorted(rng.sample(pool, k=min(len(pool), max(1, self.days // 15))), key=lambda b: b.invoice.closed_at)
        if not picks:
            return
        notes = []
        for b in picks:
            inv = b.invoice
            reason, note = rng.choice(CREDIT_REASONS)
            issued = inv.closed_at + timedelta(minutes=rng.uniform(10, 90))
            refund = b.payments[0].method
            cn = CreditNote(
                tenant=self.tenant, invoice=inv, branch=self.branch, number="", series="",
                financial_year=financial_year_label(on=issued.astimezone(self.tz).date()),
                mode=CreditNote.Mode.FULL, reason_code=reason, reason_note=note,
                refund_method=refund, restock=False, currency_code=inv.currency_code,
                taxable_total=_money(sum((ln.taxable_value for ln in b.invoice_lines), ZERO)),
                cgst_total=_money(sum((ln.cgst_amount for ln in b.invoice_lines), ZERO)),
                sgst_total=_money(sum((ln.sgst_amount for ln in b.invoice_lines), ZERO)),
                igst_total=_money(sum((ln.igst_amount for ln in b.invoice_lines), ZERO)),
                tax_total=inv.tax_amount, round_off=inv.round_off, total=inv.total,
                original_invoice_number=inv.number, original_invoice_date=inv.closed_at,
                supplier_snapshot=dict(inv.supplier_snapshot), buyer_snapshot={},
                created_by=self.owner, approved_by=self.owner, issued_at=issued,
            )
            self.add(cn, issued)
            for ln in b.invoice_lines:
                self.add(CreditNoteLine(
                    tenant=self.tenant, credit_note=cn, invoice_line=ln,
                    name_snapshot=ln.name_snapshot, hsn_sac_code=ln.hsn_sac_code,
                    quantity=ln.quantity, unit_price=ln.unit_price, taxable_value=ln.taxable_value,
                    cgst_rate=ln.cgst_rate, sgst_rate=ln.sgst_rate, igst_rate=ln.igst_rate,
                    cgst_amount=ln.cgst_amount, sgst_amount=ln.sgst_amount, igst_amount=ln.igst_amount,
                    line_total=ln.line_total, modifiers=list(ln.modifiers or []),
                ), issued)
            notes.append(cn)
        by_fy: dict[str, list] = defaultdict(list)
        for cn in notes:
            by_fy[cn.financial_year].append(cn)
        for fy, cns in by_fy.items():
            start = self._reserve(DocKind.CREDIT_NOTE, fy, len(cns))
            for i, cn in enumerate(cns):
                cn.number = format_number(doc_kind=DocKind.CREDIT_NOTE, series="", financial_year=fy, value=start + i)
                self.log("invoice.refund", cn.issued_at, self.owner, "CreditNote", cn.pk, {
                    "credit_note": cn.number, "invoice_id": str(cn.invoice_id),
                    "invoice_number": cn.original_invoice_number, "mode": cn.mode,
                    "total": str(cn.total), "refund_method": cn.refund_method,
                    "reason_code": cn.reason_code, "reason_note": cn.reason_note, "restock": False,
                })

    # --- cash days ---------------------------------------------------------------------

    def add_cash_days(self) -> None:
        from apps.cashdesk.models import CashMovement, CashSession

        rng = self.rng
        t = self.tenant
        has_open = CashSession.objects.for_tenant(t).filter(branch=self.branch, status=CashSession.Status.OPEN).exists()
        taken = set(
            CashSession.objects.for_tenant(t).filter(branch=self.branch).values_list("business_date", flat=True)
        )
        start = self.today - timedelta(days=self.days - 1)
        self.sessions = []
        for offset in range(self.days):
            day = start + timedelta(days=offset)
            opened = self.at(day, 6, 45)
            if day in taken or opened > self.now:
                continue
            is_today = day == self.today
            if is_today and has_open:
                continue
            s = CashSession(
                tenant=t, branch=self.branch, terminal_label="Counter 1", business_date=day,
                status=CashSession.Status.OPEN if is_today else CashSession.Status.CLOSED,
                currency_code=t.currency_code or "INR", opened_by=self.cashier, opened_at=opened,
                opening_float=Decimal("2000.00"),
            )
            if not is_today:
                s.closed_at = self.at(day, 22, 35)
                s.closed_by = self.owner
            self.add(s, opened)
            s.updated_at = s.closed_at or opened
            self.sessions.append(s)
            if rng.random() < 0.75:
                reason, low, high = rng.choice(PAY_OUTS)
                when = self.at(day, rng.choice((9, 11, 15)), rng.randrange(60))
                if when <= self.now:
                    self.add(CashMovement(
                        tenant=t, session=s, kind=CashMovement.Kind.PAY_OUT,
                        amount=Decimal(rng.randrange(low, high + 1)), reason=reason, created_by=self.cashier,
                    ), when)
            if rng.random() < 0.1:
                when = self.at(day, 12, rng.randrange(60))
                if when <= self.now:
                    self.add(CashMovement(
                        tenant=t, session=s, kind=CashMovement.Kind.PAY_IN, amount=Decimal("1000.00"),
                        reason="Change from bank", created_by=self.owner,
                    ), when)

    def close_cash_days(self) -> None:
        """After the bills are saved: each past day's Z report, built by the real report code."""
        from apps.cashdesk.models import CashSession, ZReport
        from apps.cashdesk.services import build_report, expected_cash

        rng = self.rng
        last = ZReport.objects.filter(tenant=self.tenant, branch=self.branch).aggregate(m=Max("number"))["m"] or 0
        reports = []
        closed = [s for s in self.sessions if s.status == CashSession.Status.CLOSED]
        for s in closed:
            s.tenant = self.tenant
            s.branch = self.branch
            expected = Decimal(expected_cash(s, end=s.closed_at)["expected_cash"])
            variance = self.pick([(ZERO, 0.7), (Decimal("-20.00"), 0.1), (Decimal("10.00"), 0.1), (Decimal("-50.00"), 0.1)])
            s.expected_cash = expected
            s.counted_cash = expected + variance
            s.variance = variance
            snap = build_report(s, kind="z", end=s.closed_at)
            snap["generated_at"] = s.closed_at.isoformat()
            snap["open_bills"], snap["open_bills_count"], snap["open_orders_count"] = [], 0, 0
            last += 1
            snap["close"] = {
                "closed_at": s.closed_at.isoformat(), "closed_by": self.owner.login_name,
                "counted_cash": str(s.counted_cash), "denominations": {},
                "expected_cash": str(expected), "variance": str(variance), "variance_approved_by": "",
                "force_closed": False, "force_close_reason": "", "force_approved_by": "", "notes": "",
            }
            snap["number"] = last
            z = ZReport(tenant=self.tenant, session=s, branch=self.branch, number=last,
                        business_date=s.business_date, snapshot=snap, created_by=self.owner)
            z.pk = new_demo_id()
            z.created_at = z.updated_at = s.closed_at
            reports.append(z)
            self.log("cashdesk.session.close", s.closed_at, self.owner, "CashSession", s.pk, {
                "z_number": last, "business_date": s.business_date.isoformat(),
                "expected_cash": str(expected), "counted_cash": str(s.counted_cash),
                "variance": str(variance), "force_closed": False, "force_close_reason": "",
            })
        with _given_times([ZReport, CashSession]):
            CashSession.objects.bulk_update(closed, ["expected_cash", "counted_cash", "variance"], batch_size=500)
            ZReport.objects.bulk_create(reports, batch_size=500)
        self.counts["z_reports"] = len(reports)

    # --- stock ---------------------------------------------------------------------------

    def add_stock(self) -> None:
        """Deliveries (purchase orders + goods received), sales, waste, counts and transfers,
        as one running balance per stock item so every ``qty_after`` adds up."""
        from apps.inventory.models import (
            PurchaseOrder, PurchaseOrderLine, StockItem, StockMovement, StockReceive,
            StockReceiveLine, StockTransfer, StockTransferLine,
        )

        if not self.stock:
            return
        rng = self.rng
        t = self.tenant
        by_id = {s.id: s for s in self.stock}
        events: dict = defaultdict(list)  # stock id → [(at, delta, kind, extra)]
        for b in self.bills:
            if b.invoice is None or not b.invoice.closed_at:
                continue
            for ol in b.order_lines:
                for stock_id, per in self.recipes.get(ol.menu_item_id, ()):
                    size = f"/{ol.variant.name}" if ol.variant else ""
                    events[stock_id].append((b.invoice.closed_at, -_qty(per * ol.quantity), "sale",
                                             f"sale:{ol.menu_item.slug}{size}×{ol.quantity}"))
        start = self.today - timedelta(days=self.days - 1)
        used = [sid for sid in by_id if events.get(sid)]
        for offset in range(2, self.days, 4):
            day = start + timedelta(days=offset)
            if not used or self.at(day, 21) > self.now:
                continue
            sid = rng.choice(used)
            week = sum((-e[1] for e in events[sid] if e[2] == "sale"), ZERO) / self.weeks
            qty = _for_unit(by_id[sid].unit, week * Decimal(str(rng.uniform(0.02, 0.05))))
            cat, why = rng.choice(WASTE)
            events[sid].append((self.at(day, 21, rng.randrange(60)), -qty, "waste", (cat, why)))

        # Transfers to a second outlet (Transfers page): a demo branch with its own items.
        if self.days >= 21 and used:
            outlet = Branch(tenant=t, code="kakkanad", name="Kakkanad outlet",
                            address="Infopark Road, Kakkanad", is_default=False,
                            is_active=t.has_feature("tenant.branches"))
            if not Branch.objects.filter(tenant=t, code=outlet.code).exists():
                self.add(outlet, self.at(start, 8))
                twins = {}
                for sid in used[:3]:
                    src = by_id[sid]
                    twins[sid] = self.add(StockItem(
                        tenant=t, branch=outlet, name=src.name, sku=src.sku, unit=src.unit,
                        qty_on_hand=ZERO, reorder_level=src.reorder_level, cost_per_unit=src.cost_per_unit,
                        currency_code=src.currency_code,
                    ), self.at(start, 8))
                twin_qty = defaultdict(lambda: ZERO)
                for offset in range(10, self.days, 21):
                    when = self.at(start + timedelta(days=offset), 16, 30)
                    if when > self.now:
                        break
                    tr = self.add(StockTransfer(tenant=t, from_branch=self.branch, to_branch=outlet,
                                                number="", notes="Weekend stock for outlet",
                                                transferred_at=when, created_by=self.owner), when)
                    self.transfers = getattr(self, "transfers", []) + [tr]
                    for sid, twin in twins.items():
                        week = sum((-e[1] for e in events[sid] if e[2] == "sale"), ZERO) / self.weeks
                        qty = _for_unit(by_id[sid].unit, week * Decimal(str(rng.uniform(0.1, 0.2))))
                        twin_qty[sid] += qty
                        line = StockTransferLine(tenant=t, transfer=tr, from_stock_item_id=sid,
                                                 to_stock_item=twin, qty=qty)
                        events[sid].append((when, -qty, "transfer_out", line))
                        tin = StockMovement(tenant=t, stock_item=twin, kind=StockMovement.Kind.TRANSFER_IN,
                                            qty_delta=qty, qty_after=twin_qty[sid],
                                            reason=f"Transfer from {self.branch.name}"[:255])
                        line.in_movement = self.add(tin, when)
                        self.add(line, when)
                for sid, twin in twins.items():
                    twin.qty_on_hand = twin_qty[sid]

        # Weekly deliveries sized on the next week's use; two items end low (low-stock list).
        low = set(rng.sample(used, k=min(2, len(used))))
        deliveries = [start + timedelta(days=d) for d in range(0, self.days, 7)]
        moves: list = []
        receive_lines: dict[date, list] = defaultdict(list)
        final_qty = {}
        for sid, item in by_id.items():
            evs = sorted(events.get(sid, []), key=lambda e: e[0])
            if not evs:
                continue
            qty = Decimal(item.qty_on_hand or 0)
            i = 0
            for n, day in enumerate(deliveries):
                when = self.at(day, 6 if n == 0 else 9)
                while i < len(evs) and evs[i][0] < when:
                    qty = self._move(item, evs[i], qty, moves)
                    i += 1
                horizon = when + timedelta(days=7)
                need = sum((-e[1] for e in evs[i:] if e[0] < horizon), ZERO)
                last = n == len(deliveries) - 1
                target = need * Decimal("1.2") + item.reorder_level
                if last and sid in low:
                    target = need + item.reorder_level * Decimal("0.4")
                if n == 0:
                    delta = _qty(target - qty)
                    if delta:
                        qty += delta
                        moves.append(self._stock_move(item, when, delta, qty, "adjust", "Opening stock count"))
                    continue
                order_qty = (target - qty).to_integral_value(rounding=ROUND_CEILING)
                if order_qty > 0 and when <= self.now:
                    qty += order_qty
                    mv = self._stock_move(item, when, order_qty, qty, "receive", "Weekly delivery")
                    moves.append(mv)
                    receive_lines[day].append((item, order_qty, mv))
            while i < len(evs):
                qty = self._move(item, evs[i], qty, moves)
                i += 1
            final_qty[sid] = qty

        # Two stock counts with a small difference.
        for day_back in (40, 12):
            when = self.local_now - timedelta(days=day_back)
            if day_back >= self.days or not used:
                continue
            sid = rng.choice(used)
            prev = [m for m in moves if m.stock_item_id == sid and m.created_at <= when]
            if not prev:
                continue
            diff = -_for_unit(by_id[sid].unit, prev[-1].qty_after * Decimal("0.02"))
            later = [m for m in moves if m.stock_item_id == sid and m.created_at > when]
            if any(m.qty_after + diff < 0 for m in later) or prev[-1].qty_after + diff < 0:
                continue
            moves.append(self._stock_move(by_id[sid], when, diff, prev[-1].qty_after + diff, "adjust",
                                          "Stock count difference"))
            for m in later:
                m.qty_after += diff
            final_qty[sid] += diff

        for m in moves:
            self.add(m, m.created_at)
            if m.kind == StockMovement.Kind.WASTE:
                self.log("stock.waste", m.created_at, self.kitchen or self.owner, "StockItem", m.stock_item_id, {
                    "name": by_id[m.stock_item_id].name, "qty": str(-m.qty_delta),
                    "category": m.waste_category, "notes": m.reason, "movement_id": str(m.pk),
                })
        for line in self.rows[StockTransferLine]:
            line.out_movement = line._out
        self.final_qty = final_qty

        # Purchase orders: one received per delivery, one on its way, one draft.
        if self.supplier is None:
            return
        for day, lines in sorted(receive_lines.items()):
            when = self.at(day, 9)
            po = self.add(PurchaseOrder(tenant=t, branch=self.branch, supplier=self.supplier, number="",
                                        status=PurchaseOrder.Status.RECEIVED, expected_at=day,
                                        ordered_at=when - timedelta(days=2), created_by=self.owner),
                          when - timedelta(days=2))
            po.updated_at = when
            rcv = self.add(StockReceive(tenant=t, branch=self.branch, number="", supplier=self.supplier,
                                        supplier_name=self.supplier.name, purchase_order=po,
                                        reference=f"KM/{day:%y%m%d}", received_at=when, created_by=self.owner), when)
            for item, qty, mv in lines:
                self.add(PurchaseOrderLine(tenant=t, purchase_order=po, stock_item=item, qty_ordered=qty,
                                           qty_received=qty, unit_cost=item.cost_per_unit), po.created_at)
                self.add(StockReceiveLine(tenant=t, receive=rcv, stock_item=item, qty=qty,
                                          unit_cost=item.cost_per_unit, movement=mv), when)
        for status, days_ahead in ((PurchaseOrder.Status.ORDERED, 1), (PurchaseOrder.Status.DRAFT, 3)):
            when = self.now - timedelta(hours=3)
            po = self.add(PurchaseOrder(tenant=t, branch=self.branch, supplier=self.supplier, number="",
                                        status=status, expected_at=self.today + timedelta(days=days_ahead),
                                        ordered_at=when if status == PurchaseOrder.Status.ORDERED else None,
                                        notes="Running low" if status == PurchaseOrder.Status.ORDERED else "",
                                        created_by=self.owner), when)
            for sid in (low or set(used[:2])):
                item = by_id[sid]
                self.add(PurchaseOrderLine(tenant=t, purchase_order=po, stock_item=item,
                                           qty_ordered=_qty(item.reorder_level * 3 or 5), unit_cost=item.cost_per_unit), when)

    def _stock_move(self, item, when, delta, after, kind, reason, waste_category=""):
        from apps.inventory.models import StockMovement

        m = StockMovement(tenant=self.tenant, stock_item=item, kind=kind, qty_delta=_qty(delta),
                          qty_after=_qty(after), reason=reason[:255], waste_category=waste_category)
        m.created_at = when
        return m

    def _move(self, item, ev, qty, moves):
        when, delta, kind, extra = ev
        qty = qty + delta
        if kind == "sale":
            # Sales no longer take stock out (production-vs-sales.md): the demo books what the
            # kitchen used as a count adjustment instead.
            moves.append(self._stock_move(item, when, delta, qty, "adjust", f"kitchen use · {extra}"))
        elif kind == "waste":
            moves.append(self._stock_move(item, when, delta, qty, "waste", extra[1], waste_category=extra[0]))
        elif kind == "transfer_out":
            mv = self._stock_move(item, when, delta, qty, "transfer_out", "Transfer to Kakkanad outlet")
            extra._out = mv
            moves.append(mv)
        return qty

    # --- reservations, clock-ins ---------------------------------------------------------

    def add_reservations(self) -> None:
        from apps.tables.models import Reservation

        rng = self.rng
        start = self.today - timedelta(days=self.days - 1)
        for offset in range(self.days + 7):
            day = start + timedelta(days=offset)
            future = day >= self.today
            n = rng.choice((0, 0, 1, 2)) if not future else rng.choice((1, 2))
            if day.weekday() >= 5:
                n += 1
            for _ in range(n):
                when = self.at(day, rng.choice((13, 20, 20, 21)), rng.choice((0, 15, 30)))
                upcoming = when > self.now
                status = Reservation.Status.BOOKED if upcoming else self.pick([
                    (Reservation.Status.SEATED, 0.75), (Reservation.Status.NO_SHOW, 0.1),
                    (Reservation.Status.CANCELLED, 0.15)])
                table = rng.choice(self.tables) if self.tables else None
                self.add(Reservation(tenant=self.tenant, branch=self.branch, table=table,
                                     guest_name=rng.choice(GUESTS), party_size=rng.choice((2, 2, 3, 4, 4, 6)),
                                     starts_at=when, notes=rng.choice(RESERVATION_NOTES), status=status),
                         min(when - timedelta(days=rng.randrange(0, 3), hours=rng.randrange(1, 6)), self.now))

    def add_shifts(self) -> None:
        from apps.biometric.models import StaffWorkHours

        rng = self.rng
        plan = []  # (user, start, end, weekly off, source)
        for user, hours, off, source in (
            (self.cashier, (7, 0, 16, 0), 1, StaffShift.Source.MANUAL),
            (self.waiter, (12, 0, 22, 0), 2, StaffShift.Source.BIOMETRIC),
            (self.kitchen, (6, 30, 15, 30), 0, StaffShift.Source.BIOMETRIC),
        ):
            if user is None or user.role == User.Role.OWNER or any(p[0] == user for p in plan):
                continue
            plan.append((user, hours, off, source))
            if not StaffWorkHours.objects.filter(user=user).exists():
                self.add(StaffWorkHours(tenant=self.tenant, user=user, work_start=time(hours[0], hours[1]),
                                        work_end=time(hours[2], hours[3])), self.at(self.today - timedelta(days=self.days), 9))
        start = self.today - timedelta(days=self.days - 1)
        for offset in range(self.days):
            day = start + timedelta(days=offset)
            for user, (h1, m1, h2, m2), off, source in plan:
                if day.weekday() == off:
                    continue
                late = rng.random() < 0.12
                cin = self.at(day, h1, m1) + timedelta(minutes=rng.uniform(12, 35) if late else rng.uniform(-12, 4))
                cout = self.at(day, h2, m2) + timedelta(minutes=rng.uniform(-5, 25))
                if cin > self.now:
                    continue
                shift = StaffShift(tenant=self.tenant, user=user, branch=self.branch, clocked_in_at=cin,
                                   clocked_out_at=cout if cout <= self.now else None, source=source)
                self.add(shift, cin)
                shift.updated_at = shift.clocked_out_at or cin

    # --- save ----------------------------------------------------------------------------

    def save(self) -> None:
        from apps.audit.models import AuditLog
        from apps.billing.models import Invoice, InvoiceLine, Payment
        from apps.biometric.models import StaffWorkHours
        from apps.cashdesk.models import CashMovement, CashSession
        from apps.fiscal.models import CreditNote, CreditNoteLine
        from apps.inventory.models import (
            PurchaseOrder, PurchaseOrderLine, StockItem, StockMovement, StockReceive,
            StockReceiveLine, StockTransfer, StockTransferLine,
        )
        from apps.orders.models import Order, OrderLine, TokenSequence
        from apps.tables.models import Reservation, Table

        t = self.tenant
        for prefix, model in (("PO", PurchaseOrder), ("RCV", StockReceive), ("XFR", StockTransfer)):
            rows = sorted(self.rows.get(model, []), key=lambda r: r.created_at)
            last = model.objects.for_tenant(t).aggregate(n=Max("number"))["n"] or ""
            try:
                seq = int(last.split("-", 1)[1]) if last.startswith(f"{prefix}-") else model.objects.for_tenant(t).count()
            except ValueError:
                seq = model.objects.for_tenant(t).count()
            for r in rows:
                seq += 1
                r.number = f"{prefix}-{seq:04d}"

        order = [
            Branch, StockItem, TokenSequence, Invoice, Order, OrderLine, InvoiceLine, Payment,
            CreditNote, CreditNoteLine, CashSession, CashMovement, StockMovement, PurchaseOrder,
            PurchaseOrderLine, StockReceive, StockReceiveLine, StockTransfer, StockTransferLine,
            Reservation, StaffWorkHours, StaffShift,
        ]
        unknown = set(self.rows) - set(order)
        if unknown:
            raise RuntimeError(f"demo rows without a save slot: {unknown}")
        with _given_times([*order, AuditLog]):
            for model in order:
                rows = self.rows.get(model) or []
                if rows:
                    model.objects.bulk_create(rows, batch_size=500)
                    self.counts[model._meta.label] = len(rows)
        for sid, qty in getattr(self, "final_qty", {}).items():
            StockItem.objects.filter(pk=sid).update(qty_on_hand=_qty(qty))
        if getattr(self, "occupied", None):
            Table.objects.filter(pk__in=[tb.pk for tb in self.occupied]).update(status=Table.Status.OCCUPIED)

    def save_audit(self) -> None:
        from apps.audit.models import AuditLog

        with _given_times([AuditLog]):
            AuditLog.objects.bulk_create(self.audit, batch_size=1000)
        self.counts["audit.AuditLog"] += len(self.audit)


# --- public API ----------------------------------------------------------------------------


def current_demo(tenant: Tenant) -> DemoActivity | None:
    return DemoActivity.objects.for_tenant(tenant).filter(cleared_at__isnull=True).first()


def demo_blocker(tenant: Tenant) -> str | None:
    """Why demo activity can't be loaded on this shop now, or None."""
    if tenant.status != Tenant.Status.TRIAL:
        return BLOCK_NOT_TRIAL
    if current_demo(tenant) is not None:
        return BLOCK_LOADED
    return None


SUMMARY_KEYS = (
    ("bills", "billing.Invoice"),
    ("orders", "orders.Order"),
    ("credit_notes", "fiscal.CreditNote"),
    ("cash_days", "cashdesk.CashSession"),
    ("stock_moves", "inventory.StockMovement"),
    ("purchase_orders", "inventory.PurchaseOrder"),
    ("reservations", "tables.Reservation"),
    ("clock_ins", "core.StaffShift"),
    ("audit_rows", "audit.AuditLog"),
)


def demo_payload(record: DemoActivity | None) -> dict | None:
    if record is None:
        return None
    counts = record.counts or {}
    return {
        "id": str(record.id),
        "loaded_at": record.created_at.isoformat(),
        "loaded_by": record.loaded_by.login_name if record.loaded_by else "",
        "days": record.days,
        "summary": {key: int(counts.get(label, 0)) for key, label in SUMMARY_KEYS},
    }


def demo_status(tenant: Tenant) -> dict:
    return {"demo": demo_payload(current_demo(tenant)), "blocked": demo_blocker(tenant)}


def load_demo_activity(
    tenant: Tenant,
    *,
    actor: User | None,
    days: int = DEMO_DAYS,
    now: datetime | None = None,
    seed: int | None = None,
    request_id: str = "",
) -> DemoActivity:
    """Write the demo activity (the setup must already be loaded). Raises ``ValueError`` with
    a ``BLOCK_*`` code when ``demo_blocker`` says no. Audited ``tenant.demo.load``."""
    from apps.audit.services import record_audit

    now = now or timezone.now()
    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        blocker = demo_blocker(tenant)
        if blocker:
            raise ValueError(blocker)
        b = _Builder(tenant, days=days, now=now, seed=seed)
        b.load_shop()
        if not b.dishes:
            raise ValueError("The shop has no menu items to bill.")
        b.build_history()
        b.build_live()
        b.add_voids()
        b.number_everything()
        b.add_bill_audit()
        b.add_credit_notes()
        b.add_cash_days()
        b.add_stock()
        b.add_reservations()
        b.add_shifts()
        b.save()
        b.save_audit()
        b.audit = []
        b.close_cash_days()
        b.save_audit()
        record = DemoActivity.objects.create(
            tenant=tenant, days=days, counts=dict(b.counts), sequences=b.sequences, loaded_by=actor,
        )
        record_audit(
            action=LOAD_ACTION, tenant=tenant, actor=actor, object_type="Tenant",
            object_id=str(tenant.pk), request_id=request_id,
            payload={"days": days, "summary": demo_payload(record)["summary"]},
        )
    return record


def _demo_filter(model) -> models.Q:
    """Demo rows of ``model``, and the shop's own rows that point at a demo row with PROTECT
    (they would block the delete: a Z report on the demo's open till, a credit note on a demo
    bill). Branch links are left out: a real bill in the demo outlet is never deleted."""
    q = models.Q(pk__range=(DEMO_ID_MIN, DEMO_ID_MAX))
    for f in model._meta.concrete_fields:
        if (
            isinstance(f, models.ForeignKey)
            and f.remote_field.on_delete is models.PROTECT
            and f.related_model is not Branch
            and isinstance(f.related_model._meta.pk, models.UUIDField)
        ):
            q |= models.Q(**{f"{f.attname}__gte": DEMO_ID_MIN, f"{f.attname}__lte": DEMO_ID_MAX})
    return q


def clear_demo_activity(tenant: Tenant, *, actor: User | None, request_id: str = "") -> dict:
    """Delete every demo row of the shop (and own rows hanging off them with PROTECT), put the
    bill / credit-note counters back when nothing was numbered after the demo, take the demo's
    stock movements off ``qty_on_hand`` and free tables with no open ticket left. The setup
    (menu, tables, stock, staff) is not touched here. Audited ``tenant.demo.clear``."""
    from apps.audit.models import AuditLog
    from apps.audit.services import record_audit
    from apps.core.shop_delete import delete_order
    from apps.fiscal.models import DocumentSequence
    from apps.inventory.models import StockItem, StockMovement
    from apps.orders.models import Order, OrderTable
    from apps.tables.models import Table

    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        deleted: Counter = Counter()

        deltas = (
            StockMovement._base_manager.filter(tenant=tenant, pk__range=(DEMO_ID_MIN, DEMO_ID_MAX))
            .exclude(stock_item_id__gte=DEMO_ID_MIN, stock_item_id__lte=DEMO_ID_MAX)
            .values("stock_item_id")
            .annotate(d=Sum("qty_delta"))
        )
        for row in deltas:
            StockItem._base_manager.filter(pk=row["stock_item_id"]).update(qty_on_hand=F("qty_on_hand") - row["d"])

        for model, fk in delete_order():
            if model is Branch or not isinstance(model._meta.pk, models.UUIDField):
                continue
            qs = model._base_manager.filter(**{fk: tenant}).filter(_demo_filter(model))
            _, per_model = qs.delete()
            deleted.update({label: n for label, n in per_model.items() if n})
        _, per_model = AuditLog.objects.filter(tenant=tenant, pk__range=(DEMO_ID_MIN, DEMO_ID_MAX)).delete()
        deleted.update({label: n for label, n in per_model.items() if n})

        for branch in Branch.objects.filter(tenant=tenant, pk__range=(DEMO_ID_MIN, DEMO_ID_MAX)):
            try:
                with transaction.atomic():
                    branch.delete()
                deleted["core.Branch"] += 1
            except ProtectedError:
                Branch.objects.filter(pk=branch.pk).update(is_active=False)

        records = list(DemoActivity.objects.for_tenant(tenant).filter(cleared_at__isnull=True))
        rewound = 0
        for record in records:
            for s in record.sequences or []:
                rewound += DocumentSequence.objects.filter(
                    tenant=tenant, pk=s["id"], next_value=s["to"]
                ).update(next_value=s["from"])

        busy = set(
            Order.objects.for_tenant(tenant).filter(status__in=Order.ACTIVE_STATUSES)
            .exclude(table_id=None).values_list("table_id", flat=True)
        ) | set(
            OrderTable.objects.filter(tenant=tenant, order__status__in=Order.ACTIVE_STATUSES)
            .values_list("table_id", flat=True)
        )
        freed = (
            Table.objects.for_tenant(tenant).filter(status=Table.Status.OCCUPIED)
            .exclude(pk__in=busy).update(status=Table.Status.FREE)
        )
        now = timezone.now()
        for record in records:
            record.cleared_at = now
            record.cleared_by = actor
            record.clear_counts = dict(deleted)
            record.save(update_fields=["cleared_at", "cleared_by", "clear_counts", "updated_at"])
        summary = {key: int(deleted.get(label, 0)) for key, label in SUMMARY_KEYS}
        if records or deleted:
            record_audit(
                action=CLEAR_ACTION, tenant=tenant, actor=actor, object_type="Tenant",
                object_id=str(tenant.pk), request_id=request_id,
                payload={"summary": summary, "numbers_rewound": rewound, "tables_freed": freed},
            )
    return {"summary": summary, "numbers_rewound": rewound, "tables_freed": freed}
