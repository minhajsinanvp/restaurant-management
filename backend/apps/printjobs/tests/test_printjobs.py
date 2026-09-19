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
from apps.orders.services import add_order_line, create_order, send_to_kitchen
from apps.printjobs.models import PrintJob
from apps.printjobs.tokens import ensure_print_agent_token


class PrintJobHookTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="printcafe",
            name="Print Cafe",
            owner_email="owner@printcafe.test",
            password="pass12345",
        )
        self.user = User.objects.get(email="owner@printcafe.test")
        self.token = Token.objects.create(user=self.user)
        self.agent_token = ensure_print_agent_token(self.tenant)
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.client = APIClient()
        self.auth = {
            "HTTP_X_TENANT_SLUG": "printcafe",
            "HTTP_AUTHORIZATION": f"Token {self.token.key}",
        }
        self.agent_auth = {
            "HTTP_X_TENANT_SLUG": "printcafe",
            "HTTP_AUTHORIZATION": f"PrintAgent {self.agent_token}",
        }

    def test_kot_and_bill_enqueue(self):
        order = create_order(tenant=self.tenant, table_label="T1")
        add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
            seat="A",
        )
        send_to_kitchen(tenant=self.tenant, order=order)
        kot = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT)
        self.assertEqual(kot.count(), 1)
        self.assertEqual(kot.first().status, PrintJob.Status.PENDING)
        self.assertEqual(kot.first().payload["lines"][0]["seat"], "A")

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
        bill = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL)
        self.assertEqual(bill.count(), 1)

        lst = self.client.get(
            "/api/v1/print-jobs/?status=pending",
            **self.agent_auth,
        )
        self.assertEqual(lst.status_code, 200)
        self.assertGreaterEqual(len(lst.data["data"]), 2)

        job_id = bill.first().id
        ack = self.client.post(
            f"/api/v1/print-jobs/{job_id}/ack/",
            {"status": "printed", "device_label": "H58-lab"},
            format="json",
            **self.agent_auth,
        )
        self.assertEqual(ack.status_code, 200)
        self.assertEqual(ack.data["data"]["status"], "printed")

    def test_print_agent_token_survives_password_change(self):
        before = self.tenant.print_agent_token
        self.assertTrue(before)
        self.user.set_password("brand-new-password")
        self.user.save()
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.print_agent_token, before)

        hb = self.client.post(
            "/api/v1/print-jobs/agent/heartbeat/",
            {"agent_id": "cafe-main", "transport": "usb"},
            format="json",
            **self.agent_auth,
        )
        self.assertEqual(hb.status_code, 200)

    def test_staff_can_view_and_rotate_agent_token(self):
        got = self.client.get("/api/v1/print-jobs/agent/token/", **self.auth)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.data["data"]["token"], self.agent_token)

        rotated = self.client.post("/api/v1/print-jobs/agent/token/", **self.auth)
        self.assertEqual(rotated.status_code, 200)
        new_key = rotated.data["data"]["token"]
        self.assertNotEqual(new_key, self.agent_token)

        bad = self.client.get(
            "/api/v1/print-jobs/?status=pending",
            **self.agent_auth,
        )
        self.assertEqual(bad.status_code, 401)

        ok = self.client.get(
            "/api/v1/print-jobs/?status=pending",
            HTTP_X_TENANT_SLUG="printcafe",
            HTTP_AUTHORIZATION=f"PrintAgent {new_key}",
        )
        self.assertEqual(ok.status_code, 200)

    def test_staff_token_still_lists_agents(self):
        lst = self.client.get("/api/v1/print-jobs/agents/", **self.auth)
        self.assertEqual(lst.status_code, 200)
