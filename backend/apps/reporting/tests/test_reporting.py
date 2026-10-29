from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    record_payment,
)
from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.reporting.services import build_day_report


class DayReportTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="rptcafe",
            name="Rpt Cafe",
            owner_email="owner@rptcafe.test",
            password="pass12345",
            preset="everything",  # shifts / stock panels need their switches (plan-modules.md)
        )
        self.user = User.objects.get(email="owner@rptcafe.test")
        self.token = Token.objects.create(user=self.user)
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.client = APIClient()

    def test_day_report_after_close(self):
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        inv.refresh_from_db()
        record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=inv.total
        )
        close_invoice(tenant=self.tenant, invoice=inv)

        report = build_day_report(tenant=self.tenant)
        self.assertEqual(report["closed_invoices"], 1)
        self.assertEqual(report["payments_by_method"]["cash"], inv.total)
        self.assertGreaterEqual(len(report["top_items"]), 1)

        res = self.client.get(
            "/api/v1/reporting/day/",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["closed_invoices"], 1)
        self.assertEqual(res.data["data"]["currency_code"], "INR")

        dated = self.client.get(
            f"/api/v1/reporting/day/?date={res.data['data']['date']}",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(dated.status_code, 200)
        self.assertEqual(dated.data["data"]["date"], res.data["data"]["date"])
        self.assertEqual(dated.data["data"]["closed_invoices"], 1)
        self.assertEqual(dated.data["data"]["date_from"], dated.data["data"]["date"])
        self.assertEqual(dated.data["data"]["date_to"], dated.data["data"]["date"])

        bad = self.client.get(
            "/api/v1/reporting/day/?date=not-a-day",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(bad.status_code, 400)

    def test_date_range(self):
        from datetime import timedelta
        from django.utils import timezone
        from zoneinfo import ZoneInfo

        from apps.reporting.services import MAX_RANGE_DAYS, build_day_report

        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        inv.refresh_from_db()
        record_payment(
            tenant=self.tenant, invoice=inv, method="upi", amount=inv.total
        )
        close_invoice(tenant=self.tenant, invoice=inv)

        tz = ZoneInfo(self.tenant.timezone or "Asia/Kolkata")
        today = timezone.now().astimezone(tz).date()
        start = today - timedelta(days=2)

        report = build_day_report(
            tenant=self.tenant, date_from=start, date_to=today
        )
        self.assertEqual(report["date_from"], start.isoformat())
        self.assertEqual(report["date_to"], today.isoformat())
        self.assertEqual(report["closed_invoices"], 1)
        self.assertEqual(report["branch_scope"], "all")
        self.assertEqual(report["tips_total"], Decimal("0"))

        res = self.client.get(
            f"/api/v1/reporting/day/?from={start.isoformat()}&to={today.isoformat()}",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["closed_invoices"], 1)
        self.assertEqual(res.data["data"]["date_from"], start.isoformat())
        self.assertEqual(res.data["data"]["branch_scope"], "all")
        self.assertIn("tips_total", res.data["data"])
        self.assertIn("voids_count", res.data["data"])
        self.assertIn("shift_hours", res.data["data"])
        self.assertIn("low_stock_count", res.data["data"])
        self.assertIn("low_stock_sample", res.data["data"])
        self.assertIsInstance(res.data["data"]["low_stock_sample"], list)

        inverted = self.client.get(
            f"/api/v1/reporting/day/?from={today.isoformat()}&to={start.isoformat()}",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(inverted.status_code, 400)

        too_wide = self.client.get(
            f"/api/v1/reporting/day/?from={(today - timedelta(days=MAX_RANGE_DAYS)).isoformat()}&to={today.isoformat()}",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(too_wide.status_code, 400)

    def test_branch_scope_and_tips(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.billing.models import Payment
        from apps.core.branch_services import create_branch, ensure_default_branch
        from apps.core.models import PlanFeature, StaffShift
        from apps.core.shift_services import clock_in, clock_out
        from apps.orders.services import add_order_line, create_order, void_order_line
        from apps.reporting.services import build_day_report

        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan,
            feature_key="tenant.branches",
            defaults={"enabled": True},
        )
        main = ensure_default_branch(tenant=self.tenant)
        other = create_branch(tenant=self.tenant, code="east", name="East")

        inv_main = create_invoice(tenant=self.tenant, branch=main)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv_main,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        inv_main.refresh_from_db()
        pay = record_payment(
            tenant=self.tenant, invoice=inv_main, method="cash", amount=inv_main.total
        )
        Payment.objects.filter(pk=pay.pk).update(tip_amount=Decimal("10.00"))
        close_invoice(tenant=self.tenant, invoice=inv_main)

        inv_east = create_invoice(tenant=self.tenant, branch=other)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv_east,
            menu_item=self.biryani,
            quantity=Decimal("2"),
        )
        inv_east.refresh_from_db()
        record_payment(
            tenant=self.tenant, invoice=inv_east, method="upi", amount=inv_east.total
        )
        close_invoice(tenant=self.tenant, invoice=inv_east)

        order = create_order(tenant=self.tenant, branch=main, table_label="T1")
        line = add_order_line(
            tenant=self.tenant, order=order, menu_item=self.biryani
        )
        void_order_line(tenant=self.tenant, line=line, reason="Guest left")

        shift = clock_in(tenant=self.tenant, user=self.user, branch=main)
        clock_out(tenant=self.tenant, user=self.user)
        # Keep clock-in "now" (inside today in shop TZ even just after midnight) and move
        # clock-out 30 min ahead, so the test is time-of-day independent.
        start = StaffShift.objects.get(pk=shift.pk).clocked_in_at
        StaffShift.objects.filter(pk=shift.pk).update(
            clocked_out_at=start + timedelta(minutes=30)
        )

        all_report = build_day_report(tenant=self.tenant)
        self.assertEqual(all_report["closed_invoices"], 2)
        self.assertEqual(all_report["tips_total"], Decimal("10.00"))
        self.assertEqual(all_report["voids_count"], 1)
        self.assertEqual(all_report["shifts_started"], 1)
        self.assertGreaterEqual(all_report["shift_hours"], Decimal("0.40"))

        main_report = build_day_report(tenant=self.tenant, branch=main)
        self.assertEqual(main_report["branch_scope"], "branch")
        self.assertEqual(main_report["branch"]["code"], main.code)
        self.assertEqual(main_report["closed_invoices"], 1)
        self.assertEqual(main_report["tips_total"], Decimal("10.00"))
        self.assertEqual(main_report["voids_count"], 1)

        east_report = build_day_report(tenant=self.tenant, branch=other)
        self.assertEqual(east_report["closed_invoices"], 1)
        self.assertEqual(east_report["tips_total"], Decimal("0"))
        self.assertEqual(east_report["voids_count"], 0)

        res = self.client.get(
            f"/api/v1/reporting/day/?branch={other.code}",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["closed_invoices"], 1)
        self.assertEqual(res.data["data"]["branch"]["code"], "east")

        bad = self.client.get(
            "/api/v1/reporting/day/?branch=nope",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(bad.status_code, 400)
