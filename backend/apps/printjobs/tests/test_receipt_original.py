"""Agent BILL job vs browser original: pending/failed never block, exactly one original.

Contract: receipt.md § Original already issued, print-jobs.md § BILL payload.
"""
from __future__ import annotations

import threading
from datetime import timedelta
from types import SimpleNamespace

from django.core.cache import cache
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.controls import claim_receipt_original
from apps.fiscal.tests.base import FiscalFixture
from apps.printjobs.models import PrintJob
from apps.printjobs.services import claim_agent_jobs
from apps.printjobs.tokens import ensure_print_agent_token


class _Helpers:
    def bill_job(self, inv) -> PrintJob:
        return PrintJob.objects.get(invoice=inv, kind=PrintJob.Kind.BILL)

    def web_print(self, inv):
        res = self.c.post(f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        return res.data

    def agent_poll(self):
        res = self.c_agent.get("/api/v1/print-jobs/?status=pending")
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def markers(self, inv) -> int:
        return AuditLog.objects.filter(
            action="invoice.receipt_original", object_id=str(inv.id)
        ).count()


class ReceiptOriginalVsAgentTests(_Helpers, FiscalFixture, TestCase):
    slug = "origcafe"

    def setUp(self):
        cache.clear()
        self.make_shop()
        self.c = self.client_for(self.cashier)
        from rest_framework.test import APIClient

        self.c_agent = APIClient()
        self.c_agent.credentials(
            HTTP_AUTHORIZATION=f"PrintAgent {ensure_print_agent_token(self.tenant)}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )

    def test_pending_job_does_not_block_and_is_demoted(self):
        inv = self.closed_bill()
        job = self.bill_job(inv)
        self.assertEqual(job.status, PrintJob.Status.PENDING)
        self.assertFalse(job.payload["is_duplicate"])
        res = self.web_print(inv)
        self.assertTrue(res["meta"]["claimed"])
        self.assertFalse(res["data"]["is_duplicate"])
        job.refresh_from_db()
        self.assertTrue(job.payload["is_duplicate"])  # late agent print = DUPLICATE
        (polled,) = self.agent_poll()
        self.assertTrue(polled["payload"]["is_duplicate"])

    def test_unclaimed_failed_job_does_not_block_and_retry_prints_duplicate(self):
        inv = self.closed_bill()
        PrintJob.objects.filter(invoice=inv).update(
            queued_at=timezone.now() - timedelta(minutes=5)
        )
        self.agent_poll()  # expire → failed (agent never had it)
        job = self.bill_job(inv)
        self.assertEqual(job.status, PrintJob.Status.FAILED)
        self.assertIsNone(job.claimed_at)
        self.assertTrue(self.web_print(inv)["meta"]["claimed"])
        res = self.c.post(f"/api/v1/print-jobs/{job.id}/retry/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.data["data"]["payload"]["is_duplicate"])

    def test_job_claimed_by_agent_blocks_web_original(self):
        inv = self.closed_bill()
        (polled,) = self.agent_poll()
        self.assertFalse(polled["payload"]["is_duplicate"])  # the agent prints the original
        res = self.web_print(inv)
        self.assertFalse(res["meta"]["claimed"])
        self.assertTrue(res["data"]["is_duplicate"])
        self.assertEqual(self.markers(inv), 0)
        receipt = self.c.get(f"/api/v1/billing/invoices/{inv.id}/receipt/").data["data"]
        self.assertTrue(receipt["is_duplicate"])

    def test_agent_failed_ack_releases_the_original(self):
        inv = self.closed_bill()
        (polled,) = self.agent_poll()
        self.c_agent.post(
            f"/api/v1/print-jobs/{polled['id']}/ack/",
            {"status": "failed", "error_message": "USB unplugged"},
            format="json",
        )
        res = self.web_print(inv)
        self.assertTrue(res["meta"]["claimed"])
        job = self.bill_job(inv)
        self.assertTrue(job.payload["is_duplicate"])

    def test_claimed_then_timed_out_blocks_and_retry_is_duplicate(self):
        inv = self.closed_bill()
        self.agent_poll()
        PrintJob.objects.filter(invoice=inv).update(
            claimed_at=timezone.now() - timedelta(minutes=10)
        )
        self.agent_poll()  # expire the stuck claim
        job = self.bill_job(inv)
        self.assertEqual(job.status, PrintJob.Status.FAILED)
        self.assertIsNotNone(job.claimed_at)  # outcome unknown: may have printed
        res = self.web_print(inv)
        self.assertFalse(res["meta"]["claimed"])
        retry = self.c.post(f"/api/v1/print-jobs/{job.id}/retry/", {}, format="json")
        self.assertTrue(retry.data["data"]["payload"]["is_duplicate"])

    def test_printed_job_blocks(self):
        inv = self.closed_bill()
        (polled,) = self.agent_poll()
        self.c_agent.post(f"/api/v1/print-jobs/{polled['id']}/ack/", {"status": "printed"}, format="json")
        self.assertFalse(self.web_print(inv)["meta"]["claimed"])

    def test_shop_without_agent_jobs_still_claims(self):
        self.tenant.print_bill_on_close = False
        self.tenant.save(update_fields=["print_bill_on_close"])
        inv = self.closed_bill()
        self.assertFalse(PrintJob.objects.filter(invoice=inv).exists())
        self.assertTrue(self.web_print(inv)["meta"]["claimed"])
        self.assertFalse(self.web_print(inv)["meta"]["claimed"])


class ReceiptOriginalRaceTests(FiscalFixture, TransactionTestCase):
    """Agent poll and browser Print hit the same bill at the same instant."""

    slug = "racecafe"

    def setUp(self):
        cache.clear()
        self.make_shop()

    def _race(self, inv):
        barrier = threading.Barrier(2)
        out: dict = {}

        def agent():
            try:
                barrier.wait()
                jobs = claim_agent_jobs(tenant=self.tenant, limit=10)
                out["agent_original"] = any(
                    j.kind == PrintJob.Kind.BILL
                    and j.invoice_id == inv.id
                    and not j.payload.get("is_duplicate")
                    for j in jobs
                )
            except Exception as exc:  # pragma: no cover - surfaced below
                out["agent_error"] = exc
            finally:
                connection.close()

        def web():
            try:
                barrier.wait()
                request = SimpleNamespace(user=self.cashier, request_id="race")
                out["web_claimed"] = claim_receipt_original(request, inv)
            except Exception as exc:  # pragma: no cover
                out["web_error"] = exc
            finally:
                connection.close()

        threads = [threading.Thread(target=agent), threading.Thread(target=web)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        close_old_connections()
        self.assertNotIn("agent_error", out)
        self.assertNotIn("web_error", out)
        return out

    def test_exactly_one_original_under_concurrency(self):
        for _ in range(6):
            inv = self.closed_bill()
            out = self._race(inv)
            originals = int(out["agent_original"]) + int(out["web_claimed"])
            self.assertEqual(originals, 1, out)
            job = PrintJob.objects.get(invoice=inv, kind=PrintJob.Kind.BILL)
            if out["web_claimed"]:
                # agent either skipped the locked row or got the demoted copy
                self.assertTrue(job.payload["is_duplicate"])
            else:
                self.assertEqual(job.status, PrintJob.Status.PRINTING)
            # whatever is left pending can only ever print as DUPLICATE now
            later = claim_agent_jobs(tenant=self.tenant, limit=10)
            for j in later:
                if j.invoice_id == inv.id:
                    self.assertTrue(j.payload["is_duplicate"])
