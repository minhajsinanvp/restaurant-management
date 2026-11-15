"""Copies per print kind, set by superadmin (print-jobs.md § Copies)."""
from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import ensure_platform_tenant
from apps.fiscal.tests.base import FiscalFixture
from apps.printjobs.models import PrintJob
from apps.printjobs.services import enqueue_pre_bill_if_enabled, set_print_copies, with_copies


class PrintCopiesTests(FiscalFixture, TestCase):
    slug = "copycafe"

    def setUp(self):
        cache.clear()
        self.make_shop()
        ops = User.objects.create_superuser(
            email="ops@copies.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opscopies",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/print-copies/"

    def bill_payload(self, inv) -> dict:
        return PrintJob.objects.get(invoice=inv, kind=PrintJob.Kind.BILL).payload

    def test_default_is_one_each_and_jobs_carry_no_copies(self):
        res = self.ops.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            res.data["data"],
            {"copies": {"bill": 1, "kot": 1, "credit_note": 1, "z_report": 1, "pre_bill": 1}, "custom": False},
        )
        self.assertNotIn("copies", self.bill_payload(self.closed_bill()))

    def test_superadmin_sets_bill_copies_and_new_bills_carry_them(self):
        res = self.ops.patch(self.url, {"bill": 2}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["copies"]["bill"], 2)
        self.assertTrue(res.data["data"]["custom"])
        self.tenant.refresh_from_db()
        # Saving one kind stores them all, so the server decides KOT copies from now on.
        self.assertEqual(
            self.tenant.print_copies,
            {"bill": 2, "kot": 1, "credit_note": 1, "z_report": 1, "pre_bill": 1},
        )
        self.assertEqual(self.bill_payload(self.closed_bill())["copies"], 2)
        row = AuditLog.objects.get(tenant=self.tenant, action="print.copies.update")
        self.assertEqual(row.payload["changed"], ["bill"])
        self.assertEqual(row.payload["after"], {"bill": 2})

    def test_kinds_follow_their_setting_and_duplicates_print_once(self):
        set_print_copies(self.tenant, {"kot": 3, "bill": 2})
        self.assertEqual(with_copies(self.tenant, "kot", {})["copies"], 3)
        self.assertEqual(with_copies(self.tenant, "kot_move", {})["copies"], 3)
        self.assertEqual(with_copies(self.tenant, "credit_note", {})["copies"], 1)
        self.assertNotIn("copies", with_copies(self.tenant, "bill", {"is_duplicate": True}))
        self.assertNotIn("copies", with_copies(self.tenant, "drawer_kick", {}))

    def test_demoted_original_drops_its_copies(self):
        set_print_copies(self.tenant, {"bill": 2})
        inv = self.closed_bill()
        self.assertEqual(self.bill_payload(inv)["copies"], 2)
        c = self.client_for(self.cashier)
        res = c.post(f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)  # web took the original
        payload = self.bill_payload(inv)
        self.assertTrue(payload["is_duplicate"])
        self.assertNotIn("copies", payload)

    def test_validation(self):
        for body in ({}, {"bill": 0}, {"bill": 4}, {"bill": "2"}, {"bill": True}, {"receipt": 2}):
            res = self.ops.patch(self.url, body, format="json")
            self.assertEqual(res.status_code, 400, (body, res.content))
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.print_copies, {})

    def test_shop_sees_copies_read_only(self):
        set_print_copies(self.tenant, {"bill": 2})
        owner = self.client_for(self.owner)
        res = owner.get("/api/v1/print-jobs/settings/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["print_copies"]["copies"]["bill"], 2)
        res = owner.patch("/api/v1/print-jobs/settings/", {"print_copies": {"bill": 3}}, format="json")
        self.assertEqual(res.status_code, 403)  # not a shop setting (printer setup is superadmin's)
        self.assertEqual(res.data["error"]["code"], "managed_by_support")
        self.assertEqual(owner.get(self.url).status_code, 403)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.print_copies["bill"], 2)


class PreBillCopiesTests(FiscalFixture, TestCase):
    """2026-11-15 (Mazak): "Print bill" before payment gives N identical PRE-BILL slips."""

    slug = "prebillcopies"

    def setUp(self):
        cache.clear()
        self.make_shop()

    def pre_bills(self, inv):
        return list(
            PrintJob.objects.filter(tenant=self.tenant, kind=PrintJob.Kind.BILL)
            .filter(payload__invoice_id=str(inv.id))
            .order_by("created_at")
        )

    def test_default_one_slip(self):
        inv = self.open_bill()
        job = enqueue_pre_bill_if_enabled(tenant=self.tenant, invoice=inv)
        self.assertIsNotNone(job)
        self.assertEqual(len(self.pre_bills(inv)), 1)

    def test_two_identical_slips_without_copies_labels(self):
        set_print_copies(self.tenant, {"pre_bill": 2, "bill": 2})
        inv = self.open_bill()
        first = enqueue_pre_bill_if_enabled(tenant=self.tenant, invoice=inv)
        jobs = self.pre_bills(inv)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(first.id, jobs[0].id)
        self.assertEqual(jobs[0].payload, jobs[1].payload)  # exactly the same slip
        for job in jobs:
            self.assertNotIn("copies", job.payload)  # no ORIGINAL / DUPLICATE lines
            self.assertTrue(job.payload.get("is_provisional"))
            self.assertIsNone(job.invoice_id)  # never the bill's original
        # The paid bill keeps its own 2 copies.
        from apps.billing.services import close_invoice, record_payment

        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        paid = PrintJob.objects.filter(tenant=self.tenant, invoice=inv, kind=PrintJob.Kind.BILL)
        self.assertTrue(all(j.payload.get("copies") == 2 for j in paid))

    def test_three_and_validation(self):
        set_print_copies(self.tenant, {"pre_bill": 3})
        inv = self.open_bill()
        enqueue_pre_bill_if_enabled(tenant=self.tenant, invoice=inv)
        self.assertEqual(len(self.pre_bills(inv)), 3)
        from apps.printjobs.services import PrintConfigError

        for bad in (0, 4, True, "2"):
            with self.assertRaises(PrintConfigError):
                set_print_copies(self.tenant, {"pre_bill": bad})

    def test_printers_off_queues_nothing(self):
        from apps.core.models import PlanFeature

        set_print_copies(self.tenant, {"pre_bill": 2})
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="hardware.print").update(enabled=False)
        cache.clear()
        inv = self.open_bill()
        self.assertIsNone(enqueue_pre_bill_if_enabled(tenant=self.tenant, invoice=inv))
        self.assertEqual(self.pre_bills(inv), [])
