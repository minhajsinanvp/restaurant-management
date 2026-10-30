"""Admin → Orders → All orders: ``GET /api/v1/reporting/orders/`` (reporting.md § Orders
history). One card per order of the period with what happened to it, counts and a summary."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.billing.models import Invoice
from apps.billing.services import close_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.core.branch_services import create_branch, ensure_default_branch
from apps.core.models import Tenant, User
from apps.orders.models import Order, OrderLine
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    void_order_line,
)
from apps.orders.tests.test_quick_remove import QuickRemoveFixture
from apps.reporting.orders_history import build_orders_history
from apps.tables.services import create_table

D = Decimal
URL = "/api/v1/reporting/orders/"
SPLIT = [{"method": "cash", "amount": "40.00"}, {"method": "upi", "reference": "UTR1"}]


def when(raw: str | None) -> datetime | None:
    return None if raw is None else datetime.fromisoformat(raw)


class OrdersHistoryFixture(QuickRemoveFixture):
    def get(self, query: str = "", *, user=None, expect=200):
        res = self.client_for(user or self.owner).get(f"{URL}{query}")
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def rows(self, query: str = "") -> dict:
        return {row["id"]: row for row in self.get(query).data["data"]}

    def ticket(self, *items, label="T1", **kwargs) -> Order:
        """A ticket (no floor table, not a parcel) with one line per ``(item, qty)``."""
        kwargs.setdefault("is_parcel", False)
        order = create_order(tenant=self.tenant, table_label=label, **kwargs)
        for item, qty in items or ((self.tea, 1),):
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=D(qty))
        return order

    def paid_order(self, *items, **kwargs) -> tuple[Order, Invoice]:
        order = self.ticket(*items, **kwargs)
        order = create_invoice_from_order(tenant=self.tenant, order=order)
        inv = Invoice.objects.get(pk=order.invoice_id)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        return order, inv

    def shop_today(self):
        return timezone.now().astimezone(ZoneInfo(self.tenant.timezone or "Asia/Kolkata")).date()


class OrdersHistoryStatesTests(OrdersHistoryFixture, TestCase):
    slug = "ohstate"

    def test_each_state_and_what_is_left_out(self):
        self.set_flags(manager_pin_required=False)
        # Open: 2 tea on a ticket taken by the waiter, nothing billed (24 + 5 % = 25.20 → 25.00).
        open_order = self.ticket((self.tea, 2), label="T4", taken_by=self.waiter)
        # Unpaid: counter "Print bill · pay later", pre-bill printed (3 tea + 1 puff = 67.00).
        unpaid_id, unpaid_inv = self.printed_bill()
        # Paid: counter quick sale paid cash (67.00).
        paid = self.sale("pay").data["data"]
        # Cancelled after the kitchen had it: 2 tea + 1 puff sent, then cancelled.
        gone = self.ticket((self.tea, 2), (self.puff, 1), label="T6")
        send_to_kitchen(tenant=self.tenant, order=gone)
        cancel_order(tenant=self.tenant, order=gone, reason="Walked out")
        # Left out: an empty ticket and a merged one.
        create_order(tenant=self.tenant, table_label="T7")
        merged = self.ticket(label="T8")
        Order.objects.filter(pk=merged.pk).update(status=Order.Status.MERGED)

        res = self.get()
        meta = res.data["meta"]
        self.assertEqual(
            meta["counts"], {"all": 4, "open": 1, "unpaid": 1, "paid": 1, "cancelled": 1}
        )
        self.assertEqual((meta["count"], meta["limit"], meta["offset"]), (4, 60, 0))
        self.assertEqual((meta["date_from"], meta["date_to"]), (str(self.shop_today()),) * 2)
        rows = {row["id"]: row for row in res.data["data"]}
        self.assertNotIn(str(merged.id), rows)
        # Newest first.
        self.assertEqual(
            [row["id"] for row in res.data["data"]],
            [str(gone.id), paid["order"]["id"], unpaid_id, str(open_order.id)],
        )

        row = rows[str(open_order.id)]
        self.assertEqual(
            (row["state"], row["status"], row["table_label"], row["total"], row["amount_due"]),
            ("open", "open", "T4", "25.00", "25.00"),
        )
        self.assertEqual(row["taken_by"]["username"], "qbwait")
        self.assertEqual(
            row["items"], [{"name": "QB Tea", "quantity": "2.000", "modifiers": []}]
        )
        self.assertEqual((row["quantity"], row["items_more"]), ("2.000", 0))
        self.assertIsNone(row["bill"])
        self.assertIsNone(row["bill_printed_at"])
        self.assertIsNone(row["paid_at"])
        self.assertEqual(
            (row["payments"], row["sent_to_kitchen"], row["currency_code"]), ([], False, "INR")
        )

        row = rows[unpaid_id]
        unpaid_inv.refresh_from_db()
        self.assertEqual(
            (row["state"], row["total"], row["amount_due"], row["is_quick_bill"]),
            ("unpaid", "67.00", "67.00", True),
        )
        self.assertEqual(when(row["bill_printed_at"]), unpaid_inv.pre_bill_printed_at)
        self.assertEqual(
            row["bill"], {"id": str(unpaid_inv.id), "number": unpaid_inv.number, "count": 1}
        )

        row = rows[paid["order"]["id"]]
        inv = Invoice.objects.get(pk=paid["invoice"]["id"])
        self.assertEqual(
            (row["state"], row["status"], row["total"], row["amount_due"]),
            ("paid", "billed", "67.00", "0.00"),
        )
        self.assertEqual(when(row["paid_at"]), inv.closed_at)
        self.assertEqual(row["payments"], [{"method": "cash", "amount": "67.00"}])
        self.assertEqual(row["bill"]["number"], inv.number)
        self.assertIsInstance(row["minutes_to_paid"], float)
        self.assertIsNone(row["bill_printed_at"])

        row = rows[str(gone.id)]
        # What was lost, before tax: 2 × 12 + 25 = 49.00; every line listed (all void now).
        self.assertEqual(
            (row["state"], row["total"], row["amount_due"], row["sent_to_kitchen"]),
            ("cancelled", "49.00", "0.00", True),
        )
        self.assertEqual([i["name"] for i in row["items"]], ["QB Tea", "QB Puff"])
        self.assertEqual((row["quantity"], row["voided_items"], row["bill"]), ("3.000", 2, None))

    def test_cancelled_before_the_kitchen_has_no_red_tag(self):
        gone = self.ticket((self.tea, 1))
        cancel_order(tenant=self.tenant, order=gone, reason="Changed mind")
        row = self.rows()[str(gone.id)]
        self.assertEqual((row["state"], row["sent_to_kitchen"]), ("cancelled", False))

    def test_an_order_with_only_void_lines_is_still_listed(self):
        order = self.ticket((self.tea, 1))
        void_order_line(tenant=self.tenant, line=order.lines.get(), reason="Wrong item")
        row = self.rows()[str(order.id)]
        self.assertEqual(
            (row["state"], row["items"], row["voided_items"], row["total"]), ("open", [], 1, "0.00")
        )


class OrdersHistoryPeriodAndFiltersTests(OrdersHistoryFixture, TestCase):
    slug = "ohfilter"

    def test_period_default_today_and_from_to(self):
        today = self.ticket(label="Now")
        old = self.ticket(label="Old")
        old_day = self.shop_today() - timedelta(days=2)
        tz = ZoneInfo(self.tenant.timezone or "Asia/Kolkata")
        Order.objects.filter(pk=old.pk).update(
            created_at=datetime(old_day.year, old_day.month, old_day.day, 13, tzinfo=tz)
        )
        self.assertEqual(list(self.rows()), [str(today.id)])
        self.assertEqual(list(self.rows(f"?date={old_day}")), [str(old.id)])
        res = self.get(f"?from={old_day}&to={self.shop_today()}")
        self.assertEqual([r["id"] for r in res.data["data"]], [str(today.id), str(old.id)])
        self.assertEqual(res.data["meta"]["date_from"], str(old_day))
        for bad in ("?date=31-10-2026", f"?from={self.shop_today()}&to={old_day}"):
            res = self.get(bad, expect=400)
            self.assertEqual(res.data["error"]["code"], "validation_error")

    def test_kind_state_and_taken_by_filters(self):
        floor = create_table(tenant=self.tenant, code="F1")
        on_table = create_order(tenant=self.tenant, table=floor, taken_by=self.waiter)
        add_order_line(tenant=self.tenant, order=on_table, menu_item=self.tea)
        # Takeaway with a token, not packed.
        token = create_order(tenant=self.tenant, is_parcel=False, taken_by=self.owner)
        add_order_line(tenant=self.tenant, order=token, menu_item=self.tea)
        # Parcel with tokens off (no token).
        self.set_flags(tokens_enabled=False)
        parcel = create_order(tenant=self.tenant)
        add_order_line(tenant=self.tenant, order=parcel, menu_item=self.tea)
        paid, _inv = self.paid_order(label="P1", taken_by=self.waiter)

        self.assertEqual(set(self.rows("?kind=table")), {str(on_table.id)})
        rows = self.rows("?kind=token")
        self.assertEqual(set(rows), {str(token.id)})
        self.assertEqual(rows[str(token.id)]["token_label"], f"Token {token.token_number}")
        self.assertEqual(set(self.rows("?kind=parcel")), {str(parcel.id)})
        self.assertEqual(set(self.rows("?state=paid")), {str(paid.id)})
        self.assertEqual(
            set(self.rows("?state=OPEN")), {str(on_table.id), str(token.id), str(parcel.id)}
        )
        self.assertEqual(
            set(self.rows(f"?taken_by={self.waiter.id}")), {str(on_table.id), str(paid.id)}
        )
        self.assertEqual(set(self.rows("?taken_by=me")), {str(token.id)})
        self.assertEqual(set(self.rows("?taken_by=none")), {str(parcel.id)})
        self.assertEqual(set(self.rows(f"?taken_by={self.waiter.id}&state=paid")), {str(paid.id)})

        # Counts and summary ignore the state; count follows it.
        everything = self.get().data["meta"]
        only_paid = self.get("?state=paid").data["meta"]
        self.assertEqual(only_paid["counts"], everything["counts"])
        self.assertEqual(only_paid["summary"], everything["summary"])
        self.assertEqual((only_paid["count"], everything["count"]), (1, 4))
        # ... but follow kind / taken_by.
        waiter_meta = self.get(f"?taken_by={self.waiter.id}&state=open").data["meta"]
        self.assertEqual(
            waiter_meta["counts"], {"all": 2, "open": 1, "unpaid": 0, "paid": 1, "cancelled": 0}
        )
        self.assertEqual(waiter_meta["count"], 1)

        for bad in ("?state=done", "?kind=bar", "?taken_by=xyz", "?limit=abc", "?offset=-1",
                    "?branch=nowhere"):
            res = self.get(bad, expect=400)
            self.assertEqual(res.data["error"]["code"], "validation_error", bad)

    def test_limit_and_offset(self):
        made = [self.ticket(label=f"T{i}") for i in range(5)]
        newest_first = [str(o.id) for o in reversed(made)]
        res = self.get("?limit=2&offset=1")
        self.assertEqual([r["id"] for r in res.data["data"]], newest_first[1:3])
        self.assertEqual(
            (res.data["meta"]["count"], res.data["meta"]["limit"], res.data["meta"]["offset"]),
            (5, 2, 1),
        )
        self.assertEqual(self.get("?limit=900").data["meta"]["limit"], 200)


class OrdersHistoryInsightsTests(OrdersHistoryFixture, TestCase):
    slug = "ohinsight"

    def test_summary_over_paid_orders_ignores_state(self):
        first, inv1 = self.paid_order((self.tea, 3), (self.puff, 1))  # 67.00
        second, inv2 = self.paid_order((self.tea, 1))  # 12.60 → 13.00
        self.ticket((self.tea, 2), label="Open")
        # First item 10 and 20 minutes before each bill closed → usual 15.0 min.
        for order, inv, minutes in ((first, inv1, 10), (second, inv2, 20)):
            OrderLine.objects.filter(order=order).update(
                created_at=inv.closed_at - timedelta(minutes=minutes)
            )

        res = self.get("?state=open")
        summary = res.data["meta"]["summary"]
        self.assertEqual(
            summary,
            {
                "paid_total": "80.00",
                "paid_orders": 2,
                "average_bill": "40.00",
                "usual_minutes_to_paid": 15.0,
                "usual_kitchen_minutes": None,
                "currency_code": "INR",
            },
        )
        rows = self.rows()
        self.assertEqual(rows[str(first.id)]["minutes_to_paid"], 10.0)
        self.assertEqual(rows[str(second.id)]["minutes_to_paid"], 20.0)

    def test_empty_period(self):
        meta = self.get().data["meta"]
        self.assertEqual(
            meta["counts"], {"all": 0, "open": 0, "unpaid": 0, "paid": 0, "cancelled": 0}
        )
        self.assertEqual(
            (meta["summary"]["paid_total"], meta["summary"]["average_bill"],
             meta["summary"]["usual_minutes_to_paid"]),
            ("0.00", None, None),
        )

    def test_split_payment_discount_reprints_voids_and_items(self):
        split = self.sale(payment=None, payments=SPLIT, expected_total="67.00").data["data"]
        discounted = self.sale(
            user=self.owner,
            client_uuid=str(uuid.uuid4()),
            discount={"type": "fixed", "value": "20", "reason": "Promotion"},
            expected_total="45.00",
        ).data["data"]
        Invoice.objects.filter(pk=discounted["invoice"]["id"]).update(reprint_count=2)
        # A ticket with 8 rows (one voided, one with modifiers).
        big = create_order(tenant=self.tenant, table_label="T9")
        lines = [
            add_order_line(tenant=self.tenant, order=big, menu_item=self.tea, quantity=D("1"))
            for _ in range(8)
        ]
        void_order_line(tenant=self.tenant, line=lines[1], reason="Wrong item")
        OrderLine.objects.filter(pk=lines[0].pk).update(
            modifiers=[{"name": "Less sugar", "price": "0.00"}, {"name": "Extra hot", "price": "0"}]
        )

        rows = self.rows()
        row = rows[split["order"]["id"]]
        self.assertEqual(
            row["payments"],
            [{"method": "cash", "amount": "40.00"}, {"method": "upi", "amount": "27.00"}],
        )
        self.assertEqual((row["discount"], row["reprints"]), ("0.00", 0))
        row = rows[discounted["order"]["id"]]
        self.assertEqual((row["total"], row["discount"], row["reprints"]), ("45.00", "20.00", 2))
        row = rows[str(big.id)]
        self.assertEqual(len(row["items"]), 6)
        self.assertEqual(row["items"][0]["modifiers"], ["Less sugar", "Extra hot"])
        self.assertEqual((row["items_more"], row["quantity"], row["voided_items"]), (1, "7.000", 1))

    def test_kitchen_minutes_and_slow(self):
        MenuItem.objects.filter(pk=self.puff.pk).update(cook_minutes=10)
        drink = self.ticket(label="Drinks")
        MenuItem.objects.filter(pk=self.tea.pk).update(cooking_time=False)
        sent = timezone.now() - timedelta(hours=1)

        def send(order, at, *rows):
            for item, ready in rows:
                line = add_order_line(tenant=self.tenant, order=order, menu_item=item)
                OrderLine.objects.filter(pk=line.pk).update(
                    sent_at=at, status=OrderLine.Status.SERVED,
                    ready_at=None if ready is None else at + timedelta(minutes=ready),
                )

        # Puff normal 10 min (set): ready after 17 min is late (> 10 + 5).
        late = create_order(tenant=self.tenant, table_label="K1")
        send(late, sent, (self.puff, 17))
        send(late, sent + timedelta(minutes=20), (self.puff, 5))
        quick = create_order(tenant=self.tenant, table_label="K2")
        send(quick, sent, (self.puff, 12))
        never_ready = create_order(tenant=self.tenant, table_label="K3")
        send(never_ready, sent, (self.puff, None))
        send(drink, sent, (self.tea, 3))  # no cooking: not a kitchen send

        rows = self.rows()

        def kitchen(order, key="kitchen_slow"):
            row = rows[str(order.id)]
            return row["kitchen_minutes"], row[key]

        self.assertEqual(kitchen(late), (17.0, True))
        self.assertEqual(kitchen(quick), (12.0, False))
        self.assertEqual(kitchen(never_ready), (None, False))
        self.assertEqual(kitchen(drink, "sent_to_kitchen"), (None, True))
        # Counted sends 17, 5 and 12 → usual 12.0.
        self.assertEqual(self.get().data["meta"]["summary"]["usual_kitchen_minutes"], 12.0)


class OrdersHistoryScopeTests(OrdersHistoryFixture, TestCase):
    slug = "ohscope"

    def test_branch_scope(self):
        self.set_feature("tenant.branches", True)
        main = ensure_default_branch(tenant=self.tenant)
        east = create_branch(tenant=self.tenant, code="east", name="East")
        here = self.ticket(label="M1", branch=main)
        there = self.ticket(label="E1", branch=east)
        self.assertEqual(set(self.rows("?branch=east")), {str(there.id)})
        self.assertEqual(set(self.rows(f"?branch={main.id}")), {str(here.id)})
        self.assertEqual(set(self.rows()), {str(here.id), str(there.id)})
        self.assertEqual(self.get("?branch=east").data["meta"]["counts"]["all"], 1)

    def test_other_shops_orders_are_never_visible(self):
        mine = self.ticket(label="Mine")
        other = self.other["tenant"]
        theirs = create_order(tenant=other, table_label="Theirs")
        add_order_line(tenant=other, order=theirs, menu_item=self.other["tea"])
        self.assertEqual(set(self.rows()), {str(mine.id)})
        self.assertEqual(self.get().data["meta"]["counts"]["all"], 1)
        res = self.client_for(self.other["owner"]).get(URL)
        self.assertEqual([r["id"] for r in res.data["data"]], [str(theirs.id)])
        # Another shop's staff id as taken_by finds nothing here.
        self.assertEqual(self.rows(f"?taken_by={self.other['cashier'].id}"), {})

    def test_owner_and_manager_only_and_follows_pos_billing(self):
        manager = User.objects.create_user(
            tenant=self.tenant, login_name="ohman", password="pass12345", role=User.Role.MANAGER
        )
        cook = User.objects.create_user(
            tenant=self.tenant, login_name="ohcook", password="pass12345", role=User.Role.KITCHEN
        )
        self.get(user=manager)
        for user in (self.cashier, self.waiter, cook):
            res = self.get(user=user, expect=403)
            self.assertEqual(res.data["error"]["code"], "role_forbidden")
        self.set_feature("billing.pos", False)
        res = self.get(expect=403)
        self.assertEqual(res.data["error"]["code"], "feature_disabled")


class OrdersHistoryQueriesTests(OrdersHistoryFixture, TestCase):
    slug = "ohquery"

    def one_of_each(self, n: int):
        sent = timezone.now() - timedelta(hours=1)
        for i in range(n):
            open_order = self.ticket((self.tea, 1), (self.puff, 1), label=f"O{i}")
            OrderLine.objects.filter(order=open_order).update(
                sent_at=sent,
                ready_at=sent + timedelta(minutes=8 + i),
                status=OrderLine.Status.SERVED,
            )
            self.printed_bill()
            self.sale(payment=None, payments=SPLIT, expected_total="67.00")
            gone = self.ticket((self.tea, 1), label=f"C{i}")
            cancel_order(tenant=self.tenant, order=gone, reason="Left")

    @staticmethod
    def fresh(tenant) -> Tenant:
        """A new instance with the plan cache on, as ``TenantMiddleware`` gives a request."""
        return Tenant.objects.get(pk=tenant.pk).enable_feature_cache()

    def test_fixed_number_of_queries(self):
        client = self.client_for(self.owner)
        client.get(URL)  # the sign-in token settles on the first call
        self.one_of_each(1)
        tenant = self.fresh(self.tenant)
        with CaptureQueriesContext(connection) as ctx:
            build_orders_history(tenant=tenant)
        few = len(ctx.captured_queries)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(len(client.get(URL).data["data"]), 4)
        few_api = len(ctx.captured_queries)

        self.one_of_each(5)
        tenant = self.fresh(self.tenant)
        with self.assertNumQueries(few):
            data = build_orders_history(tenant=tenant)
        self.assertEqual(data["meta"]["counts"]["all"], 24)
        self.assertEqual(len(data["rows"]), 24)
        with self.assertNumQueries(few_api):
            self.assertEqual(len(client.get(URL).data["data"]), 24)
        # 10 + the shop's module switches (loaded once per request by TenantMiddleware).
        self.assertLessEqual(few, 11)
