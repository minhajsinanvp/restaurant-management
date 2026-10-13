"""KOT add-on / cancel payload, credit-note and Z-report print jobs (print-jobs.md)."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.models import OrderLine
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_order,
    send_to_kitchen,
    void_order_line,
)
from apps.printjobs.models import PrintJob


class PrintKindsTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="kindcafe",
            name="Kind Cafe",
            owner_email="owner@kindcafe.test",
            password="pass12345",
        )
        self.user = User.objects.get(email="owner@kindcafe.test")
        self.token = Token.objects.create(user=self.user)
        self.item = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.client = APIClient()
        self.auth = {
            "HTTP_X_TENANT_SLUG": "kindcafe",
            "HTTP_AUTHORIZATION": f"Token {self.token.key}",
        }

    def _jobs(self, kind):
        return PrintJob.objects.for_tenant(self.tenant).filter(kind=kind).order_by("created_at")

    def _line(self, order, qty="1", note=""):
        return add_order_line(
            tenant=self.tenant, order=order, menu_item=self.item,
            quantity=Decimal(qty), kitchen_note=note,
        )

    def test_first_send_is_new_then_addon(self):
        order = create_order(tenant=self.tenant, table_label="T4")
        self._line(order, note="less spicy")
        send_to_kitchen(tenant=self.tenant, order=order)
        self._line(order, qty="2")
        send_to_kitchen(tenant=self.tenant, order=order)
        first, second = [j.payload for j in self._jobs(PrintJob.Kind.KOT)]
        self.assertEqual(first["kot_type"], "new")
        self.assertFalse(first["is_addon"])
        self.assertEqual(first["kot_seq"], 1)
        self.assertEqual(first["lines"][0]["kitchen_note"], "less spicy")
        self.assertFalse(first["lines"][0]["cancelled"])
        self.assertTrue(first["sent_at_local"])
        self.assertEqual(second["kot_type"], "addon")
        self.assertTrue(second["is_addon"])
        self.assertEqual(second["kot_seq"], 2)
        self.assertEqual(len(second["lines"]), 1)

    def test_void_fired_line_prints_cancel_kot(self):
        order = create_order(tenant=self.tenant, table_label="T5")
        line = self._line(order)
        send_to_kitchen(tenant=self.tenant, order=order)
        line.refresh_from_db()
        void_order_line(tenant=self.tenant, line=line, reason="Guest left", approved_by=self.user)
        jobs = list(self._jobs(PrintJob.Kind.KOT))
        self.assertEqual(len(jobs), 2)
        cancel = jobs[1].payload
        self.assertEqual(cancel["kot_type"], "cancel")
        self.assertEqual(cancel["reason"], "Guest left")
        self.assertTrue(cancel["lines"][0]["cancelled"])

    def test_void_pending_line_prints_nothing(self):
        order = create_order(tenant=self.tenant, table_label="T6")
        line = self._line(order)
        void_order_line(tenant=self.tenant, line=line, reason="Mistake")
        self.assertEqual(self._jobs(PrintJob.Kind.KOT).count(), 0)

    def test_cancel_order_prints_cancel_kot_for_fired_lines_only(self):
        order = create_order(tenant=self.tenant, table_label="T7")
        self._line(order)
        send_to_kitchen(tenant=self.tenant, order=order)
        self._line(order, qty="3")  # still pending, kitchen never saw it
        cancel_order(tenant=self.tenant, order=order, reason="Walked out", approved_by=self.user)
        jobs = list(self._jobs(PrintJob.Kind.KOT))
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[1].payload["kot_type"], "cancel")
        self.assertEqual([ln["quantity"] for ln in jobs[1].payload["lines"]], ["1"])
        self.assertEqual(
            OrderLine.objects.filter(order=order).exclude(status=OrderLine.Status.VOID).count(), 0
        )

    def test_kot_respects_tenant_switch(self):
        self.tenant.print_kot_on_send = False
        self.tenant.save(update_fields=["print_kot_on_send"])
        order = create_order(tenant=self.tenant, table_label="T8")
        line = self._line(order)
        send_to_kitchen(tenant=self.tenant, order=order)
        line.refresh_from_db()
        void_order_line(tenant=self.tenant, line=line, reason="Guest left", approved_by=self.user)
        self.assertEqual(self._jobs(PrintJob.Kind.KOT).count(), 0)

    def _closed_bill(self):
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.item, quantity=Decimal("2"))
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        return inv

    def test_credit_note_create_and_reprint_enqueue(self):
        inv = self._closed_bill()
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/credit-notes/",
            {"mode": "full", "reason_code": "quality", "refund_method": "cash"},
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 201, res.content)
        jobs = list(self._jobs(PrintJob.Kind.CREDIT_NOTE))
        self.assertEqual(len(jobs), 1)
        p = jobs[0].payload
        self.assertEqual(p["document_title"], "CREDIT NOTE")
        self.assertEqual(p["original_invoice_number"], inv.number)
        self.assertTrue(p["issued_at_local"])
        self.assertFalse(p["is_duplicate"])
        self.assertEqual(jobs[0].invoice_id, inv.id)

        note_id = res.data["data"]["id"]
        res = self.client.post(f"/api/v1/billing/credit-notes/{note_id}/reprint/", **self.auth)
        self.assertEqual(res.status_code, 200, res.content)
        jobs = list(self._jobs(PrintJob.Kind.CREDIT_NOTE))
        self.assertEqual(len(jobs), 2)
        self.assertTrue(jobs[1].payload["is_duplicate"])

    def test_day_close_enqueues_z_report(self):
        res = self.client.post(
            "/api/v1/cashdesk/sessions/open/", {"opening_float": "500.00"}, format="json", **self.auth
        )
        self.assertEqual(res.status_code, 201, res.content)
        self._closed_bill()
        res = self.client.post(
            "/api/v1/cashdesk/sessions/current/close/",
            {"counted_cash": "500.00", "force": True, "force_reason": "test close"},
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 201, res.content)
        jobs = list(self._jobs(PrintJob.Kind.Z_REPORT))
        self.assertEqual(len(jobs), 1)
        p = jobs[0].payload
        self.assertEqual(p["kind"], "z")
        self.assertEqual(p["number"], 1)
        self.assertIn("close", p)
        self.assertTrue(p["local_times"]["closed_at"])
        self.assertTrue(p["local_times"]["opened_at"])
