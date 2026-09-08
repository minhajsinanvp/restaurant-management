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

        res = self.client.get(
            f"/api/v1/reporting/day/?from={start.isoformat()}&to={today.isoformat()}",
            HTTP_X_TENANT_SLUG="rptcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["closed_invoices"], 1)
        self.assertEqual(res.data["data"]["date_from"], start.isoformat())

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
