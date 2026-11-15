"""Service speed report — ``GET /api/v1/reporting/service-speed/`` (service-speed.md § 3).

Hand-built shop day: table visits (sent / not sent, split bill, merged tables, left out,
takeaway, other branch, other shop) and kitchen sends (on time, late, left out, drinks only).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.billing.services import close_invoice, record_payment
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.core.branch_services import create_branch, ensure_default_branch
from apps.core.models import PlanFeature, Tenant, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order, OrderLine
from apps.orders.services import add_order_line, create_invoice_from_order, create_order
from apps.orders.table_moves import merge_orders
from apps.reporting.service_speed import build_service_speed_report
from apps.tables.services import create_table

D = Decimal
IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 3, 10)
PREV = DAY - timedelta(days=1)
URL = "/api/v1/reporting/service-speed/"


def ist(day: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=IST)


class SpeedFixture(TestCase):
    slug = "speedrpt"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug, name="Speed", owner_email=f"owner@{cls.slug}.test",
            password="pass12345", seed_demo=False,
        )  # small preset: kitchen screen + tables
        Tenant.objects.filter(pk=cls.tenant.pk).update(print_kot_on_send=False)
        cls.tenant.refresh_from_db()
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        cls.waiter = User.objects.create_user(
            tenant=cls.tenant, login_name="ravi", password="pass12345", role=User.Role.WAITER
        )
        PlanFeature.objects.update_or_create(
            plan=cls.tenant.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        cls.main = ensure_default_branch(tenant=cls.tenant)
        cls.east = create_branch(tenant=cls.tenant, code="east", name="East")
        cat = Category.objects.create(tenant=cls.tenant, name="Mains", slug="mains")
        cls.biryani = create_menu_item(tenant=cls.tenant, category=cat, name="Biryani",
                                       base_price=D("200.00"), cook_minutes=12)
        cls.porotta = create_menu_item(tenant=cls.tenant, category=cat, name="Porotta",
                                       base_price=D("20.00"))
        cls.tea = create_menu_item(tenant=cls.tenant, category=cat, name="Tea",
                                   base_price=D("10.00"), cooking_time=False)
        cls.tables = {
            code: create_table(tenant=cls.tenant, code=code, branch=cls.main)
            for code in ("T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9")
        }
        cls.east_table = create_table(tenant=cls.tenant, code="E1", branch=cls.east)

    # --- builders -----------------------------------------------------------------------

    def order(self, table=None, *items, label="", branch=None, waiter=None) -> Order:
        order = create_order(tenant=self.tenant, table=table, table_label=label,
                             branch=branch, taken_by=waiter)
        for item in items or (self.biryani,):
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=D("1"))
        return order

    def pay(self, order: Order, closed_at: datetime, line_ids=None) -> Invoice:
        order = create_invoice_from_order(tenant=self.tenant, order=order, line_ids=line_ids,
                                          tax_rate=D("0"))
        invoice = Invoice.objects.get(pk=order.invoice_id)
        record_payment(tenant=self.tenant, invoice=invoice, method="cash", amount=invoice.total)
        close_invoice(tenant=self.tenant, invoice=invoice)
        Invoice.objects.filter(pk=invoice.pk).update(closed_at=closed_at)
        invoice.refresh_from_db()
        return invoice

    def stamp(self, order: Order, *, sent=None, added=None):
        lines = OrderLine.objects.filter(order=order)
        if sent is not None:
            lines.update(sent_at=sent, status=OrderLine.Status.SERVED)
        if added is not None:
            lines.update(created_at=added)

    def visit(self, code, start: datetime, minutes: float, *, sent=True, items=(), waiter=None,
              branch_table=None) -> Order:
        order = self.order(branch_table or self.tables[code], *items, waiter=waiter)
        self.stamp(order, sent=start if sent else None, added=start)
        self.pay(order, start + timedelta(minutes=minutes))
        return order

    def send(self, order: Order, sent: datetime, *lines: tuple):
        """``lines`` = (item, ready_minutes | None[, void]) — new lines, one send."""
        for item, ready, *rest in lines:
            line = add_order_line(tenant=self.tenant, order=order, menu_item=item,
                                  quantity=D("1"))
            OrderLine.objects.filter(pk=line.pk).update(
                sent_at=sent,
                ready_at=None if ready is None else sent + timedelta(minutes=ready),
                status=OrderLine.Status.VOID if rest and rest[0] else OrderLine.Status.SERVED,
            )

    def report(self, **kwargs) -> dict:
        kwargs.setdefault("day", DAY)
        return build_service_speed_report(tenant=self.tenant, **kwargs)


class TableTimeTests(SpeedFixture):
    def build_day(self):
        self.v1 = self.visit("T1", ist(DAY, 12), 40, waiter=self.waiter)  # 30–60
        self.visit("T2", ist(DAY, 13, 5), 20)  # under 30
        self.v3 = self.visit("T3", ist(DAY, 19), 95)  # over 90
        self.visit("T4", ist(DAY, 19, 10), 70, sent=False)  # no kitchen: first item added
        self.visit("T5", ist(DAY, 14), 3)  # left out: under 5 min
        self.visit("T6", ist(DAY, 8), 5 * 60)  # left out: over 4 h
        # Split bill: first bill 12:30, last 12:50 → 50 min from 12:00.
        split = self.order(self.tables["T7"], self.biryani, self.porotta)
        self.stamp(split, sent=ist(DAY, 12), added=ist(DAY, 11, 58))
        first_line = OrderLine.objects.filter(order=split).order_by("created_at", "id").first()
        self.pay(split, ist(DAY, 12, 30), line_ids=[first_line.id])
        self.pay(split, ist(DAY, 12, 50))
        # Two tables joined into one ticket: one visit (the merged ticket is status merged).
        joined = self.order(self.tables["T8"])
        other = self.order(self.tables["T9"], self.porotta)
        merge_orders(tenant=self.tenant, target=joined, source_ids=[other.id])
        self.stamp(joined, sent=ist(DAY, 20))
        self.pay(joined, ist(DAY, 20, 45))
        # Takeaway never counts.
        takeaway = self.order(None, label="Takeaway")
        self.stamp(takeaway, sent=ist(DAY, 12))
        self.pay(takeaway, ist(DAY, 12, 30))
        # Last bill the next business day (after 05:00, business-day.md): not on DAY.
        late = self.order(self.tables["T1"])
        self.stamp(late, sent=ist(DAY + timedelta(days=1), 4, 30))
        self.pay(late, ist(DAY + timedelta(days=1), 5, 15))
        # The day before (compare): one 50 min visit.
        self.visit("T2", ist(PREV, 13), 50)
        # East branch.
        self.visit(None, ist(DAY, 13), 30, branch_table=self.east_table)

    def test_numbers(self):
        self.build_day()
        table = self.report(branch=self.main)["table"]
        # Counted: 40, 20, 95, 70, 50 (split), 45 (joined) → median (45 + 50) / 2.
        self.assertEqual(table["tables"], 6)
        self.assertEqual(table["left_out"], 2)
        self.assertEqual(table["usual_minutes"], 47.5)
        self.assertEqual(table["compare_usual_minutes"], 50.0)
        self.assertEqual(
            table["buckets"], {"under_30": 1, "m30_60": 3, "m60_90": 1, "over_90": 1}
        )
        hours = {r["hour"]: r for r in table["by_hour"]}
        self.assertEqual(len(table["by_hour"]), 24)
        self.assertEqual((hours[12]["tables"], hours[12]["usual_minutes"]), (2, 45.0))
        self.assertEqual((hours[13]["tables"], hours[13]["usual_minutes"]), (1, 20.0))
        self.assertEqual((hours[19]["tables"], hours[19]["usual_minutes"]), (2, 82.5))
        self.assertEqual((hours[20]["tables"], hours[20]["usual_minutes"]), (1, 45.0))
        self.assertEqual((hours[8]["tables"], hours[8]["usual_minutes"]), (0, None))

        longest = table["longest"]
        self.assertEqual([r["minutes"] for r in longest], [95.0, 70.0, 50.0, 45.0, 40.0])
        top = longest[0]
        self.assertEqual(top["order_id"], str(self.v3.id))
        self.assertEqual(top["table_label"], "T3")
        self.assertEqual(top["bill_total"], D("200.00"))
        self.assertIsNone(top["waiter"])
        v1 = longest[4]
        self.assertEqual((v1["order_number"], v1["waiter"]), (self.v1.number, "ravi"))
        split_row = longest[2]
        self.assertEqual(split_row["bill_total"], D("220.00"))  # both bills, each once
        self.assertEqual(split_row["started_at"], "2026-03-10T06:30:00Z")  # 12:00 IST
        self.assertEqual(split_row["paid_at"], "2026-03-10T07:20:00Z")  # the last bill, 12:50

    def test_no_kitchen_start_is_first_item_added(self):
        self.visit("T4", ist(DAY, 19, 10), 70, sent=False)
        row = self.report()["table"]["longest"][0]
        self.assertEqual(row["minutes"], 70.0)

    def test_branch_scope_and_all(self):
        self.build_day()
        self.assertEqual(self.report()["table"]["tables"], 7)
        east = self.report(branch=self.east)
        self.assertEqual((east["table"]["tables"], east["branch_scope"]), (1, "branch"))
        self.assertEqual(east["branch"]["code"], "east")

    def test_counted_on_the_day_of_the_last_bill(self):
        # The last bill after midnight but before 05:00 is still DAY (business-day.md) ...
        night = self.order(self.tables["T2"], self.biryani)
        self.stamp(night, sent=ist(DAY, 23, 0))
        self.pay(night, ist(DAY + timedelta(days=1), 0, 20))
        table = self.report()["table"]
        self.assertEqual((table["tables"], table["usual_minutes"]), (1, 80.0))
        # ... a last bill after 05:00 the next morning moves the visit to that day.
        split = self.order(self.tables["T1"], self.biryani, self.porotta)
        self.stamp(split, sent=ist(DAY + timedelta(days=1), 4, 0))
        first_line = OrderLine.objects.filter(order=split).order_by("created_at", "id").first()
        self.pay(split, ist(DAY + timedelta(days=1), 4, 30), line_ids=[first_line.id])  # first bill on DAY
        self.pay(split, ist(DAY + timedelta(days=1), 5, 20))  # last bill the next day
        self.assertEqual(self.report()["table"]["tables"], 1)
        nxt = self.report(day=DAY + timedelta(days=1))["table"]
        self.assertEqual((nxt["tables"], nxt["usual_minutes"]), (1, 80.0))
        hours = {r["hour"]: r["tables"] for r in nxt["by_hour"]}
        self.assertEqual(hours[4], 1)  # hour of the start (04:00)

    def test_empty(self):
        table = self.report()["table"]
        self.assertEqual((table["tables"], table["usual_minutes"], table["longest"]), (0, None, []))


class KitchenTimeTests(SpeedFixture):
    def build_day(self):
        # Porotta learned 5.0 min from the last days (5 lines) — normal = learned.
        recent = timezone.now() - timedelta(days=1)
        learn = self.order(None, label="Learn")
        self.send(learn, recent, *[(self.porotta, 5)] * 5)
        o1 = self.order(None, label="O1")
        self.send(o1, ist(DAY, 12), (self.biryani, 15), (self.porotta, 8), (self.tea, None))
        self.send(o1, ist(DAY, 12, 20), (self.biryani, None))  # B: Ready never tapped
        o2 = self.order(None, label="O2")
        self.send(o2, ist(DAY, 13, 5), (self.porotta, 10 / 60))  # C: 10 s → left out
        o3 = self.order(None, label="O3")
        self.send(o3, ist(DAY, 19), (self.biryani, 25))  # D: late
        o4 = self.order(None, label="O4")
        self.send(o4, ist(DAY, 19, 10), (self.tea, None))  # E: drinks only → not a send
        o5 = self.order(None, label="O5")
        self.send(o5, ist(DAY, 19, 30), (self.biryani, 2, True), (self.porotta, 6))  # F
        o6 = self.order(None, label="O6")
        self.send(o6, ist(DAY, 19, 40), (self.biryani, 100))  # G: over 90 min → left out
        o7 = self.order(None, label="O7")
        self.send(o7, ist(DAY, 20), (self.biryani, 20), (self.porotta, 9))  # H: late
        prev = self.order(None, label="P")
        self.send(prev, ist(PREV, 12), (self.biryani, 30))
        east = self.order(None, label="E", branch=self.east)
        self.send(east, ist(DAY, 12), (self.biryani, 10))

    def test_numbers(self):
        self.build_day()
        k = self.report(branch=self.main)["kitchen"]
        self.assertTrue(k["available"])
        # Counted sends A 15, D 25, F 6, H 20 → median 17.5; B, C, G left out.
        self.assertEqual((k["sends"], k["left_out"]), (4, 3))
        self.assertEqual(k["usual_minutes"], 17.5)
        self.assertEqual(k["compare_usual_minutes"], 30.0)
        self.assertEqual(k["on_time_percent"], 50.0)  # A and F
        hours = {r["hour"]: r for r in k["by_hour"]}
        self.assertEqual(len(k["by_hour"]), 24)
        self.assertEqual((hours[12]["sends"], hours[12]["usual_minutes"]), (1, 15.0))
        self.assertEqual((hours[19]["sends"], hours[19]["usual_minutes"]), (2, 15.5))
        self.assertEqual((hours[20]["sends"], hours[20]["usual_minutes"]), (1, 20.0))
        self.assertEqual(hours[13]["sends"], 0)

        slow = k["slow_items"]
        self.assertEqual([r["name"] for r in slow], ["Biryani", "Porotta"])  # tea: no cooking
        biryani, porotta = slow
        self.assertEqual(
            (biryani["menu_item_id"], biryani["normal_minutes"], biryani["normal_source"],
             biryani["usual_minutes"], biryani["late_percent"], biryani["made"]),
            (str(self.biryani.id), 12.0, "set", 20.0, 66.7, 3),
        )
        self.assertEqual(
            (porotta["normal_minutes"], porotta["normal_source"], porotta["usual_minutes"],
             porotta["late_percent"], porotta["made"]),
            (5.0, "learned", 8.0, 0.0, 3),
        )

    def test_item_without_normal_is_never_late(self):
        MenuItem.objects.filter(pk=self.biryani.pk).update(cook_minutes=None)
        o = self.order(None, label="X")
        for minute in (0, 10, 20):
            self.send(o, ist(DAY, 12, minute), (self.biryani, 60))
        k = self.report()["kitchen"]
        self.assertEqual((k["sends"], k["on_time_percent"]), (3, 100.0))
        row = k["slow_items"][0]
        self.assertEqual((row["normal_minutes"], row["normal_source"], row["late_percent"]),
                         (None, None, 0.0))

    def test_turning_cooking_time_off_drops_the_item(self):
        self.build_day()
        MenuItem.objects.filter(pk=self.biryani.pk).update(cooking_time=False)
        k = self.report(branch=self.main)["kitchen"]
        # Left: A (porotta 8), C (10 s, left out), F (6), H (porotta 9) → B, D, G vanish.
        self.assertEqual((k["sends"], k["left_out"]), (3, 1))
        self.assertEqual([r["name"] for r in k["slow_items"]], ["Porotta"])

    def test_branch_scope_and_no_kds(self):
        self.build_day()
        self.assertEqual(self.report()["kitchen"]["sends"], 5)
        self.assertEqual(self.report(branch=self.east)["kitchen"]["sends"], 1)
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="orders.kds").update(
            enabled=False
        )
        self.assertFalse(self.report()["kitchen"]["available"])

    def test_empty(self):
        k = self.report()["kitchen"]
        self.assertEqual(
            (k["sends"], k["left_out"], k["usual_minutes"], k["on_time_percent"], k["slow_items"]),
            (0, 0, None, None, []),
        )


class ApiAndIsolationTests(SpeedFixture):
    def client_for(self, user) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}",
            HTTP_X_TENANT_SLUG=user.tenant.slug,
        )
        return client

    def test_api_shape_params_and_rights(self):
        self.visit("T1", ist(DAY, 12), 40)
        o = self.order(None, label="O")
        self.send(o, ist(DAY, 12), (self.biryani, 14))
        res = self.client_for(self.owner).get(URL, {"from": "2026-03-10", "to": "2026-03-10",
                                                    "branch": "main"})
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(
            set(data),
            {"date_from", "date_to", "timezone", "branch", "branch_scope", "compare", "table",
             "kitchen"},
        )
        self.assertEqual((data["date_from"], data["date_to"]), ("2026-03-10", "2026-03-10"))
        self.assertEqual(data["compare"], {"date_from": "2026-03-09", "date_to": "2026-03-09"})
        self.assertEqual(data["branch"]["code"], "main")
        self.assertEqual(data["table"]["longest"][0]["bill_total"], "200.00")
        self.assertEqual(data["table"]["usual_minutes"], 40.0)
        self.assertEqual(data["kitchen"]["usual_minutes"], 14.0)
        self.assertEqual(
            set(data["table"]["longest"][0]),
            {"order_id", "order_number", "table_label", "started_at", "paid_at", "minutes",
             "bill_total", "waiter"},
        )
        # A 7-day range compares with the 7 days before.
        week = self.client_for(self.owner).get(URL, {"from": "2026-03-04", "to": "2026-03-10"})
        self.assertEqual(week.json()["data"]["compare"],
                         {"date_from": "2026-02-25", "date_to": "2026-03-03"})

        self.assertEqual(self.client_for(self.waiter).get(URL).status_code, 403)
        self.assertEqual(self.client_for(self.owner).get(URL, {"from": "x"}).status_code, 400)
        self.assertEqual(self.client_for(self.owner).get(URL, {"branch": "nope"}).status_code, 400)
        self.assertEqual(
            self.client_for(self.owner).get(URL, {"from": "2026-03-10", "to": "2026-03-01"}).status_code,
            400,
        )

    def test_other_shop_never_counts(self):
        other = provision_trial_tenant(
            slug=f"{self.slug}x", name="Other", owner_email=f"o@{self.slug}x.test",
            password="pass12345", seed_demo=False,
        )
        cat = Category.objects.create(tenant=other, name="M", slug="m")
        dish = create_menu_item(tenant=other, category=cat, name="Biryani", base_price=D("100"))
        table = create_table(tenant=other, code="T1")
        order = create_order(tenant=other, table=table)
        add_order_line(tenant=other, order=order, menu_item=dish, quantity=D("1"))
        OrderLine.objects.filter(order=order).update(
            sent_at=ist(DAY, 12), ready_at=ist(DAY, 12, 15), status="served"
        )
        order = create_invoice_from_order(tenant=other, order=order, tax_rate=D("0"))
        inv = Invoice.objects.get(pk=order.invoice_id)
        record_payment(tenant=other, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=other, invoice=inv)
        Invoice.objects.filter(pk=inv.pk).update(closed_at=ist(DAY, 12, 40))

        mine = self.report()
        self.assertEqual((mine["table"]["tables"], mine["kitchen"]["sends"]), (0, 0))
        theirs = build_service_speed_report(tenant=other, day=DAY)
        self.assertEqual((theirs["table"]["tables"], theirs["kitchen"]["sends"]), (1, 1))

    def test_fixed_number_of_queries(self):
        def run() -> int:
            tenant = Tenant.objects.get(pk=self.tenant.pk)  # fresh: no cached plan
            with CaptureQueriesContext(connection) as ctx:
                build_service_speed_report(tenant=tenant, day=DAY)
            return len(ctx.captured_queries)

        self.visit("T1", ist(DAY, 12), 40)
        o = self.order(None, label="O")
        self.send(o, ist(DAY, 12), (self.biryani, 14))
        few = run()
        for i, code in enumerate(("T2", "T3", "T4", "T5", "T6", "T7")):
            self.visit(code, ist(DAY, 13 + i), 30 + i, items=(self.biryani, self.porotta))
            o = self.order(None, label=f"O{i}")
            self.send(o, ist(DAY, 13 + i), (self.biryani, 14 + i), (self.porotta, 5))
            self.send(o, ist(DAY, 13 + i, 30), (self.porotta, 7))
        self.assertEqual(run(), few)
        self.assertLessEqual(few, 9)
