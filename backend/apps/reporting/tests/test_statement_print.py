"""Reports › Print › Print on bill printer (reporting.md § Print on bill printer, 2026-11-15)."""
from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import PlanFeature, User
from apps.fiscal.tests.base import FiscalFixture
from apps.printjobs.models import PrintAgent, PrintJob

URL = "/api/v1/reporting/statement/print/"


def sheet(**over) -> dict:
    body = {
        "shop_name": "Mazak Arabic Restaurant",
        "branch_name": "",
        "period_lines": ["From Sun, 1 Nov 2026", "To Sat, 14 Nov 2026"],
        "printed_at": "15 Nov 2026, 4:20 pm",
        "sections": [
            {"heading": "Sales", "rows": [
                {"label": "Bills", "value": "412"},
                {"label": "Net sales", "value": "₹1,84,560.00", "strong": True},
            ]},
            {"heading": "Money received", "rows": [{"label": "Cash", "value": "₹1,20,000.00"}]},
        ],
        "items": [{"name": "Alfaham (Quarter)", "qty": "120", "amount": "₹24,000.00"}],
        "items_note": "",
    }
    body.update(over)
    return body


class StatementPrintTests(FiscalFixture, TestCase):
    slug = "stmtprint"

    def setUp(self):
        cache.clear()
        self.make_shop()
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan, feature_key="reports.sales", defaults={"enabled": True}
        )
        cache.clear()
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.owner).key}",
            HTTP_X_TENANT_SLUG=self.slug,
        )

    def agent(self, version: str, agent_id: str = "counter"):
        return PrintAgent.objects.create(
            tenant=self.tenant, agent_id=agent_id, agent_version=version, last_seen=timezone.now()
        )

    def post(self, body=None):
        return self.client.post(URL, body if body is not None else sheet(), format="json")

    def test_queued_for_a_1_3_0_print_app(self):
        self.agent("1.3.0")
        res = self.post()
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()["data"]
        self.assertEqual((data["status"], data["reason"], data["min_print_app"]), ("queued", None, "1.3.0"))
        job = PrintJob.objects.get(pk=data["job_id"])
        self.assertEqual(job.kind, "sales_statement")
        self.assertEqual(job.payload["doc"], "sales_statement")
        self.assertEqual(job.payload["title"], "SALES STATEMENT")
        self.assertEqual(job.payload["sections"][0]["rows"][1]["strong"], True)
        self.assertEqual(job.payload["items"][0]["name"], "Alfaham (Quarter)")
        self.assertNotIn("copies", job.payload)
        self.assertNotIn("logo", job.payload)

    def test_old_print_app_falls_back_to_browser(self):
        self.agent("1.2.9")
        data = self.post().json()["data"]
        self.assertEqual((data["status"], data["reason"], data["job_id"]), ("browser", "print_app_too_old", None))
        self.assertFalse(PrintJob.objects.filter(tenant=self.tenant, kind="sales_statement").exists())

    def test_no_print_app(self):
        data = self.post().json()["data"]
        self.assertEqual((data["status"], data["reason"]), ("browser", "no_bill_printer"))

    def test_printers_off(self):
        self.agent("1.3.0")
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="hardware.print").update(enabled=False)
        cache.clear()
        data = self.post().json()["data"]
        self.assertEqual((data["status"], data["reason"]), ("browser", "printers_off"))

    def test_validation(self):
        self.agent("1.3.0")
        for body, field in (
            (sheet(shop_name=""), "shop_name"),
            (sheet(period_lines=[]), "period_lines"),
            (sheet(sections=[]), "sections"),
            (sheet(items=[{"name": "", "qty": "1", "amount": "1"}]), "items[0].name"),
            (sheet(items=[{"name": "x", "qty": "1", "amount": "1"}] * 601), "items"),
            (sheet(printed_at="x" * 121), "printed_at"),
        ):
            res = self.post(body)
            self.assertEqual(res.status_code, 400, field)
            self.assertIn(field, res.json()["error"]["details"])

    def test_cashier_and_module_off_refused(self):
        self.agent("1.3.0")
        cashier = User.objects.create_user(
            email="", password="pass12345", tenant=self.tenant, role=User.Role.CASHIER,
            login_name="stmtcash",
        )
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=cashier).key}",
                      HTTP_X_TENANT_SLUG=self.slug)
        self.assertEqual(c.post(URL, sheet(), format="json").status_code, 403)
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="reports.sales").update(enabled=False)
        cache.clear()
        self.assertEqual(self.post().status_code, 403)
