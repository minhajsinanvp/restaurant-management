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

    def test_stale_pending_auto_fails_and_is_not_polled(self):
        from datetime import timedelta

        from django.utils import timezone

        self.tenant.print_job_timeout_seconds = 15
        self.tenant.save(update_fields=["print_job_timeout_seconds"])
        order = create_order(tenant=self.tenant, table_label="T9")
        add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        send_to_kitchen(tenant=self.tenant, order=order)
        job = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT).latest(
            "created_at"
        )
        PrintJob.objects.filter(pk=job.pk).update(
            queued_at=timezone.now() - timedelta(seconds=60)
        )

        lst = self.client.get(
            "/api/v1/print-jobs/?status=pending",
            **self.agent_auth,
        )
        self.assertEqual(lst.status_code, 200)
        ids = {row["id"] for row in lst.data["data"]}
        self.assertNotIn(str(job.id), ids)

        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.FAILED)
        self.assertIn("Timed out", job.error_message)

        retry = self.client.post(
            f"/api/v1/print-jobs/{job.id}/retry/",
            {},
            format="json",
            **self.auth,
        )
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.data["data"]["status"], "pending")

        lst2 = self.client.get(
            "/api/v1/print-jobs/?status=pending",
            **self.agent_auth,
        )
        ids2 = {row["id"] for row in lst2.data["data"]}
        self.assertIn(str(job.id), ids2)

    def test_timed_out_job_says_why_like_the_printer_pill(self):
        """print-jobs.md § Timeout: the message ends with the pill's reason when it is known."""
        from datetime import timedelta

        from django.utils import timezone

        from apps.printjobs.models import PrintAgent
        from apps.printjobs.services import expire_stale_print_jobs, timeout_reason

        now = timezone.now()
        self.assertEqual(timeout_reason(self.tenant), "no print app")

        agent = PrintAgent.objects.create(
            tenant=self.tenant, agent_id="counter-1", last_seen=now - timedelta(minutes=10)
        )
        # Retired app that prints nothing is ignored, even while it runs.
        PrintAgent.objects.create(tenant=self.tenant, agent_id="old-pc", last_seen=now, prints_nothing=True)
        self.assertEqual(timeout_reason(self.tenant), "print app offline")

        agent.last_seen = now
        agent.printer_status = "offline"
        agent.meta = {"printer_error": "Bluetooth link down"}
        agent.save()
        self.assertEqual(timeout_reason(self.tenant), "printer offline: Bluetooth link down")
        agent.meta = {}
        agent.save()
        self.assertEqual(timeout_reason(self.tenant), "printer offline")

        agent.printer_status = "online"
        agent.save()
        self.assertEqual(timeout_reason(self.tenant), "")

        agent.printer_status = "offline"
        agent.meta = {"printer_error": "Bluetooth link down"}
        agent.save()
        job = PrintJob.objects.create(
            tenant=self.tenant, kind=PrintJob.Kind.BILL, queued_at=now - timedelta(seconds=30)
        )
        self.assertEqual(expire_stale_print_jobs(tenant=self.tenant), 1)
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.FAILED)
        self.assertEqual(
            job.error_message,
            "Timed out after 5s waiting for printer (printer offline: Bluetooth link down)",
        )

    def test_printed_is_final_for_late_acks(self):
        """CAT 8: a late "printing" / "failed" after "printed" keeps the slip Printed."""
        from apps.printjobs.services import ack_print_job

        job = PrintJob.objects.create(
            tenant=self.tenant, kind=PrintJob.Kind.KOT, status=PrintJob.Status.PRINTING, payload={}
        )
        ack_print_job(tenant=self.tenant, job=job, status=PrintJob.Status.PRINTED)
        for late in (PrintJob.Status.PRINTING, PrintJob.Status.FAILED, PrintJob.Status.CANCELLED):
            ack_print_job(tenant=self.tenant, job=job, status=late, error_message="late")
            job.refresh_from_db()
            self.assertEqual(job.status, PrintJob.Status.PRINTED)
        ack_print_job(tenant=self.tenant, job=job, status=PrintJob.Status.PRINTED)  # resend ok
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.PRINTED)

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

    def test_shop_staff_cannot_fetch_agent_token_endpoint(self):
        """Token mint/rotate is ops-only — shop staff URL removed."""
        got = self.client.get("/api/v1/print-jobs/agent/token/", **self.auth)
        self.assertEqual(got.status_code, 404)

    def test_staff_token_still_lists_agents(self):
        lst = self.client.get("/api/v1/print-jobs/agents/", **self.auth)
        self.assertEqual(lst.status_code, 200)
