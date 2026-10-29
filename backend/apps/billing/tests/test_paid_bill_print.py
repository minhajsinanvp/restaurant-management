"""Printing when a bill is paid: shop setting ``paid_bill_print`` ("always" |
"skip_after_pre_bill" | "on_request"), the pre-bill marker, ``meta.bill_print_skipped`` on
close / settle / quick-sale pay, and print on request (``POST …/print/``) —
docs/v2/types/quick-bill.md § Printing when a bill is paid (also receipt.md,
shop-profile.md, print-jobs.md, audit.md)."""
from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps as django_apps
from django.core.cache import cache
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.controls import AlreadyPrinted, claim_receipt_original, print_bill_on_request
from apps.billing.models import Invoice, Payment
from apps.billing.services import (
    add_invoice_line,
    discard_open_invoice,
    mark_pre_bill_printed,
    record_payment,
)
from apps.billing.tests.test_settle_unpaid import SettleUnpaidFixture
from apps.orders.tests.test_quick_sale import ack_pre_bills
from apps.core.models import Tenant, User
from apps.core.services import ensure_platform_tenant
from apps.fiscal.tests.base import FiscalFixture
from apps.printjobs.models import BranchPrintSettings, PrintAgent, PrintJob, PrintStation
from apps.printjobs.services import (
    ack_print_job,
    enqueue_pre_bill_if_enabled,
    expire_stale_print_jobs,
    update_branch_print_settings,
)

D = Decimal
SETTINGS = "/api/v1/tenant/settings/"
QUICK_SALE = "/api/v1/orders/quick-sale/"
ALWAYS = Tenant.PaidBillPrint.ALWAYS
SKIP = Tenant.PaidBillPrint.SKIP_AFTER_PRE_BILL
ON_REQUEST = Tenant.PaidBillPrint.ON_REQUEST
NO_PRINTER_MSG = "No printer prints bills here — use Print / Save PDF on the bill page."
ALREADY_MSG = "This bill was already printed — use Reprint (prints DUPLICATE)."


class PaidBillPrintFixture(SettleUnpaidFixture):
    def set_flags(self, **fields):
        Tenant.objects.filter(pk=self.tenant.pk).update(**fields)
        self.tenant.refresh_from_db()

    def receipt_print(self, inv, *, user=None):
        return self.client_for(user or self.cashier).post(
            f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json"
        )

    def print_bill(self, inv, *, user=None, expect=200, **headers):
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/billing/invoices/{inv.id}/print/", {}, format="json", **headers
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def close(self, inv, *, user=None, expect=200):
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/billing/invoices/{inv.id}/close/", {}, format="json"
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def quick_sale(self, action: str, **body):
        """Quick sale of 3 tea + 1 puff = 67.00."""
        payload = {
            "action": action,
            "lines": [
                {"menu_item_id": str(self.tea.id), "quantity": "3"},
                {"menu_item_id": str(self.puff.id), "quantity": "1"},
            ],
            "expected_total": "67.00",
            **body,
        }
        if action == "pay" and "payment" not in body:
            payload["payment"] = {"method": "cash"}
        res = self.client_for(self.cashier).post(QUICK_SALE, payload, format="json")
        self.assertIn(res.status_code, (200, 201), res.content)
        return res

    def quick_bill(self) -> Invoice:
        """Quick bill "Print bill · pay later" (67.00, open, pre-bill queued)."""
        res = self.quick_sale("bill")
        return Invoice.objects.get(pk=res.data["data"]["invoice"]["id"])

    def app_prints_pre_bills(self, status=PrintJob.Status.PRINTED) -> list:
        return ack_pre_bills(self.tenant, status)

    def pre_billed(self) -> Invoice:
        """An open 67.00 bill whose guest got a browser pre-bill."""
        inv = self.order_bill()
        self.assertEqual(self.receipt_print(inv).status_code, 200)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, inv.total)
        return inv

    def assert_meta(self, res, **expected):
        self.assertEqual({k: res.data["meta"].get(k) for k in expected}, expected)

    def tax_invoice_jobs(self, inv) -> list:
        """BILL jobs linked to the invoice (close / on-request originals; pre-bills are
        order-linked only)."""
        return list(PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL).order_by("created_at"))

    def bill_jobs(self) -> list:
        return list(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL).order_by("created_at")
        )


# --- the setting ------------------------------------------------------------------------


class PaidBillPrintSettingTests(PaidBillPrintFixture, TestCase):
    """Superadmin only since 2026-10-29: ``ops/tenants/<id>/bill-printing/``; the shop's
    ``PATCH /tenant/settings/`` refuses it and ``GET`` leaves it out."""

    slug = "pbset"

    def setUp(self):
        super().setUp()
        ops = User.objects.create_superuser(
            email="ops@pbset.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opspbset",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.ops_user = ops
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/bill-printing/"

    def audit_rows(self) -> list:
        return list(
            AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update")
            .order_by("created_at")
        )

    def test_default_always_superadmin_round_trip_and_audit(self):
        self.assertEqual(self.tenant.paid_bill_print, ALWAYS)
        res = self.ops.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"paid_bill_print": "always"})
        for value in ("on_request", "skip_after_pre_bill", "always"):
            with self.subTest(value=value):
                res = self.ops.patch(self.url, {"paid_bill_print": value}, format="json")
                self.assertEqual(res.status_code, 200, res.content)
                self.assertEqual(res.data["data"], {"paid_bill_print": value})
                self.tenant.refresh_from_db()
                self.assertEqual(self.tenant.paid_bill_print, value)
        rows = self.audit_rows()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0].payload["changed"], ["paid_bill_print"])
        self.assertEqual(rows[0].payload["before"], {"paid_bill_print": "always"})
        self.assertEqual(rows[0].payload["after"], {"paid_bill_print": "on_request"})
        self.assertEqual(rows[0].actor_id, self.ops_user.id)
        # Same value again: no audit row.
        self.ops.patch(self.url, {"paid_bill_print": "always"}, format="json")
        self.assertEqual(len(self.audit_rows()), 3)

    def test_invalid_values_are_400(self):
        message = "paid_bill_print must be one of: always, skip_after_pre_bill, on_request"
        for body in (
            {"paid_bill_print": "never"}, {"paid_bill_print": "ALWAYS"}, {"paid_bill_print": ""},
            {"paid_bill_print": True}, {"paid_bill_print": 1}, {"paid_bill_print": None},
            {"paid_bill_print": ["always"]}, {}, {"print_bill_after_pre_bill": False},
        ):
            with self.subTest(body=body):
                res = self.ops.patch(self.url, body, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertEqual(res.data["error"]["details"], {"paid_bill_print": message})
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.paid_bill_print, ALWAYS)
        self.assertEqual(self.audit_rows(), [])

    def test_shop_staff_cannot_read_or_change_it_on_settings(self):
        for user in (self.owner, self.cashier):
            with self.subTest(role=user.role):
                c = self.client_for(user)
                data = c.get(SETTINGS).data["data"]
                self.assertNotIn("paid_bill_print", data)
                self.assertNotIn("print_bill_after_pre_bill", data)
                res = c.patch(SETTINGS, {"paid_bill_print": "on_request"}, format="json")
                self.assertEqual(res.status_code, 403, res.content)
        owner = self.client_for(self.owner)
        res = owner.patch(SETTINGS, {"paid_bill_print": "on_request"}, format="json")
        self.assertEqual(res.data["error"]["code"], "managed_by_support")
        self.assertEqual(res.data["error"]["message"], "Bill printing is set by MeelMate support.")
        # A mixed body is refused whole: nothing saved.
        res = owner.patch(
            SETTINGS, {"bill_footer": "New footer", "paid_bill_print": "on_request"}, format="json"
        )
        self.assertEqual(res.status_code, 403, res.content)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.paid_bill_print, ALWAYS)
        self.assertNotEqual(self.tenant.bill_footer, "New footer")
        # The removed switch is no longer a setting either.
        res = owner.patch(SETTINGS, {"print_bill_after_pre_bill": False}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        # /tenant/me/ still shows it, read-only.
        me = self.client_for(self.cashier).get("/api/v1/tenant/me/").data["data"]
        self.assertEqual(me["paid_bill_print"], "always")
        self.assertNotIn("print_bill_after_pre_bill", me)
        self.assertEqual(self.audit_rows(), [])

    def test_only_superadmin_and_per_shop(self):
        res = self.client_for(self.owner).get(self.url)
        self.assertIn(res.status_code, (401, 403), res.content)
        res = self.client_for(self.owner).patch(self.url, {"paid_bill_print": "on_request"}, format="json")
        self.assertIn(res.status_code, (401, 403), res.content)
        self.ops.patch(self.url, {"paid_bill_print": "on_request"}, format="json")
        self.other["tenant"].refresh_from_db()
        self.assertEqual(self.other["tenant"].paid_bill_print, ALWAYS)
        res = self.ops.get("/api/v1/ops/tenants/00000000-0000-0000-0000-000000000000/bill-printing/")
        self.assertEqual(res.status_code, 404, res.content)

    def test_data_migration_maps_the_old_switch(self):
        migration = import_module("apps.core.migrations.0027_tenant_paid_bill_print")
        Tenant.objects.filter(pk=self.tenant.pk).update(
            print_bill_after_pre_bill=False, paid_bill_print=ALWAYS
        )
        Tenant.objects.filter(pk=self.other["tenant"].pk).update(
            print_bill_after_pre_bill=True, paid_bill_print=ALWAYS
        )
        migration.copy_switch(django_apps, None)
        self.tenant.refresh_from_db()
        self.other["tenant"].refresh_from_db()
        self.assertEqual(self.tenant.paid_bill_print, SKIP)
        self.assertEqual(self.other["tenant"].paid_bill_print, ALWAYS)
        # Backwards: anything that skips → switch off; always → on.
        Tenant.objects.filter(pk=self.other["tenant"].pk).update(paid_bill_print=ON_REQUEST)
        Tenant.objects.filter(pk=self.tenant.pk).update(print_bill_after_pre_bill=True)
        migration.copy_back(django_apps, None)
        self.tenant.refresh_from_db()
        self.other["tenant"].refresh_from_db()
        self.assertFalse(self.tenant.print_bill_after_pre_bill)
        self.assertFalse(self.other["tenant"].print_bill_after_pre_bill)


# --- pre-bill marker --------------------------------------------------------------------


class PreBillMarkerTests(PaidBillPrintFixture, TestCase):
    slug = "pbmark"

    def test_quick_sale_bill_marks_the_bill_only_when_the_app_printed_it(self):
        inv = self.quick_bill()
        (pre,) = self.bill_jobs()
        self.assertIsNone(pre.invoice_id)  # order-linked pre-bill, never the original
        self.assertEqual(pre.payload["invoice_id"], str(inv.id))
        self.assertEqual(inv.status, Invoice.Status.OPEN)
        # Queued is not printed: no marker while the slip is on its way.
        self.assertIsNone(inv.pre_bill_printed_at)
        self.assertIsNone(inv.pre_bill_total)
        before = timezone.now()
        self.app_prints_pre_bills(PrintJob.Status.PRINTING)
        inv.refresh_from_db()
        self.assertIsNone(inv.pre_bill_printed_at)
        self.app_prints_pre_bills()
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        self.assertGreaterEqual(inv.pre_bill_printed_at, before)

    def test_printed_ack_marks_the_total_the_slip_showed(self):
        inv = self.quick_bill()
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.tea, quantity=D("1"))
        self.app_prints_pre_bills()
        inv.refresh_from_db()
        self.assertNotEqual(inv.total, D("67.00"))
        self.assertEqual(inv.pre_bill_total, D("67.00"))  # the slip, not the bill now

    def test_failed_or_timed_out_slip_leaves_no_marker(self):
        inv = self.quick_bill()
        (failed,) = self.app_prints_pre_bills(PrintJob.Status.FAILED)
        inv.refresh_from_db()
        self.assertIsNone(inv.pre_bill_printed_at)
        other = self.quick_bill()
        PrintJob.objects.for_tenant(self.tenant).filter(status=PrintJob.Status.PENDING).update(
            queued_at=timezone.now() - timedelta(minutes=5)
        )
        self.assertEqual(expire_stale_print_jobs(tenant=self.tenant), 1)
        other.refresh_from_db()
        self.assertIsNone(other.pre_bill_printed_at)
        self.assertEqual(failed.status, PrintJob.Status.FAILED)

    def test_failed_reprint_keeps_the_slip_the_guest_already_has(self):
        inv = self.quick_bill()
        self.app_prints_pre_bills()
        inv.refresh_from_db()
        first_at = inv.pre_bill_printed_at
        # Reprint: a second pre-bill, and the printer is off.
        self.assertIsNotNone(enqueue_pre_bill_if_enabled(tenant=self.tenant, invoice=inv))
        self.app_prints_pre_bills(PrintJob.Status.FAILED)
        inv.refresh_from_db()
        self.assertEqual((inv.pre_bill_printed_at, inv.pre_bill_total), (first_at, D("67.00")))

    def test_printed_ack_after_the_bill_closed_or_twice_changes_nothing(self):
        inv = self.quick_bill()
        (pre,) = self.bill_jobs()
        self.settle(inv, {"method": "cash", "expected_due": "67.00"})
        self.app_prints_pre_bills()
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.CLOSED)
        self.assertIsNone(inv.pre_bill_printed_at)
        open_inv = self.quick_bill()
        (job,) = self.app_prints_pre_bills()
        open_inv.refresh_from_db()
        marked_at = open_inv.pre_bill_printed_at
        ack_print_job(tenant=self.tenant, job=job, status=PrintJob.Status.PRINTED)
        open_inv.refresh_from_db()
        self.assertEqual(open_inv.pre_bill_printed_at, marked_at)
        self.assertEqual(pre.kind, PrintJob.Kind.BILL)

    def test_quick_sale_bill_still_prints_its_pre_bill_on_request_mode(self):
        self.set_flags(paid_bill_print=ON_REQUEST)
        self.quick_bill()
        self.assertEqual(len(self.bill_jobs()), 1)  # the cashier asked for it

    def test_quick_sale_bill_without_a_pre_bill_job_leaves_no_marker(self):
        self.set_flags(print_bill_on_close=False)
        inv = self.quick_bill()
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exists())
        self.assertIsNone(inv.pre_bill_printed_at)
        self.assertIsNone(inv.pre_bill_total)

    def test_receipt_print_on_an_open_bill_marks_it_latest_wins(self):
        inv = self.order_bill()
        self.assertIsNone(inv.pre_bill_printed_at)
        res = self.receipt_print(inv)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.data["meta"]["claimed"], False)
        self.assertIs(res.data["data"]["is_provisional"], True)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        first_at = inv.pre_bill_printed_at
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.tea, quantity=D("1"))
        inv.refresh_from_db()
        self.assertNotEqual(inv.total, D("67.00"))
        self.receipt_print(inv)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, inv.total)
        self.assertGreaterEqual(inv.pre_bill_printed_at, first_at)
        api = self.client_for(self.cashier)
        detail = api.get(f"/api/v1/billing/invoices/{inv.id}/").data["data"]
        self.assertTrue(detail["pre_bill_printed_at"])
        (row,) = api.get("/api/v1/billing/invoices/unpaid/").data["data"]
        self.assertEqual(row["pre_bill_printed_at"], detail["pre_bill_printed_at"])
        self.assertNotIn("pre_bill_total", detail)

    def test_receipt_print_on_a_closed_bill_does_not_mark_it(self):
        inv = self.order_bill()
        self.settle(inv)
        inv.refresh_from_db()
        updated_at = inv.updated_at
        res = self.receipt_print(inv)
        self.assertIs(res.data["meta"]["claimed"], True)
        inv.refresh_from_db()
        self.assertIsNone(inv.pre_bill_printed_at)
        self.assertEqual(inv.updated_at, updated_at)

    def test_marker_service_never_touches_a_closed_bill_or_another_shop(self):
        inv = self.order_bill()
        mark_pre_bill_printed(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        marked_at = inv.pre_bill_printed_at
        self.settle(inv)
        inv.refresh_from_db()
        self.assertFalse(mark_pre_bill_printed(tenant=self.tenant, invoice=inv))
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_printed_at, marked_at)
        theirs = self.order_bill(tenant=self.other["tenant"])
        with self.assertRaises(ValueError):
            mark_pre_bill_printed(tenant=self.tenant, invoice=theirs)
        theirs.refresh_from_db()
        self.assertIsNone(theirs.pre_bill_printed_at)


# --- close / settle / quick-sale pay per mode ------------------------------------------


class PaidBillPrintAtCloseTests(PaidBillPrintFixture, TestCase):
    slug = "pbclose"

    def test_always_prints_after_a_pre_bill_too(self):
        inv = self.pre_billed()
        res = self.settle(inv)
        self.assert_meta(res, already_closed=False, bill_print_skipped=False)
        (job,) = self.tax_invoice_jobs(inv)
        self.assertFalse(job.payload["is_duplicate"])
        self.assertFalse(job.payload["is_provisional"])

    def test_skip_after_pre_bill_settle_skips_the_print(self):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)
        self.set_flags(paid_bill_print=SKIP)
        inv = self.pre_billed()
        res = self.settle(inv, {"method": "cash", "expected_due": "67.00"})
        self.assert_meta(res, already_closed=False, bill_print_skipped=True)
        data = res.data["data"]
        self.assertEqual(data["status"], Invoice.Status.CLOSED)
        self.assertFalse(data["number"].startswith("OPEN-"))
        self.assertEqual(self.tax_invoice_jobs(inv), [])
        self.assertEqual(self.bill_jobs(), [])
        (kick,) = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.DRAWER_KICK)
        self.assertEqual(kick.payload["amount"], "67.00")
        self.assertTrue(AuditLog.objects.filter(tenant=self.tenant, action="invoice.close").exists())
        self.assertTrue(Payment.objects.filter(invoice=inv, idempotency_key=f"settle:{inv.id}").exists())
        # The ORIGINAL is still unissued: the receipt page's Print claims it.
        first = self.receipt_print(inv)
        self.assertIs(first.data["meta"]["claimed"], True)
        self.assertFalse(first.data["data"]["is_duplicate"])
        again = self.receipt_print(inv)
        self.assertIs(again.data["meta"]["claimed"], False)
        self.assertTrue(again.data["data"]["is_duplicate"])

    def test_skip_after_pre_bill_prints_without_a_pre_bill(self):
        self.set_flags(paid_bill_print=SKIP)
        inv = self.order_bill()
        self.assert_meta(self.settle(inv), bill_print_skipped=False)
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 1)

    def test_skip_after_pre_bill_prints_when_the_total_changed(self):
        self.set_flags(paid_bill_print=SKIP)
        inv = self.pre_billed()
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.tea, quantity=D("1"))
        res = self.settle(inv)
        self.assert_meta(res, bill_print_skipped=False)
        (job,) = self.tax_invoice_jobs(inv)
        self.assertEqual(job.payload["total"], res.data["data"]["total"])
        other = self.pre_billed()
        Invoice.objects.filter(pk=other.pk).update(pre_bill_total=D("60.00"))
        self.assert_meta(self.settle(other), bill_print_skipped=False)
        self.assertEqual(len(self.tax_invoice_jobs(other)), 1)

    def test_skip_after_pre_bill_old_pre_bill_same_total_still_skips(self):
        self.set_flags(paid_bill_print=SKIP)
        inv = self.pre_billed()
        Invoice.objects.filter(pk=inv.pk).update(
            pre_bill_printed_at=timezone.now() - timedelta(hours=3)
        )
        self.assert_meta(self.settle(inv), bill_print_skipped=True)

    def test_on_request_never_prints_at_close(self):
        self.set_flags(paid_bill_print=ON_REQUEST)
        plain = self.order_bill()
        self.assert_meta(self.settle(plain), already_closed=False, bill_print_skipped=True)
        pre = self.pre_billed()
        self.assert_meta(self.settle(pre), bill_print_skipped=True)
        changed = self.pre_billed()
        add_invoice_line(tenant=self.tenant, invoice=changed, menu_item=self.tea, quantity=D("1"))
        self.assert_meta(self.settle(changed), bill_print_skipped=True)
        self.assertEqual(self.bill_jobs(), [])

    def test_bill_printing_off_prints_nothing_and_is_never_a_skip(self):
        self.set_flags(print_bill_on_close=False)
        for mode in (ALWAYS, SKIP, ON_REQUEST):
            with self.subTest(mode=mode):
                self.set_flags(paid_bill_print=mode)
                inv = self.order_bill()
                mark_pre_bill_printed(tenant=self.tenant, invoice=inv)
                self.assert_meta(self.settle(inv), bill_print_skipped=False)
                pay = self.quick_sale("pay")
                self.assert_meta(pay, bill_print_skipped=False)
        self.assertEqual(self.bill_jobs(), [])

    def test_already_closed_settle_is_not_a_skip(self):
        self.set_flags(paid_bill_print=ON_REQUEST)
        inv = self.order_bill()
        self.assert_meta(self.settle(inv), bill_print_skipped=True)
        self.assert_meta(self.settle(inv), already_closed=True, bill_print_skipped=False)

    def test_close_endpoint_meta_per_mode(self):
        for mode, skipped in ((ALWAYS, False), (SKIP, True), (ON_REQUEST, True)):
            with self.subTest(mode=mode):
                self.set_flags(paid_bill_print=mode)
                inv = self.pre_billed()
                record_payment(tenant=self.tenant, invoice=inv, method="upi", amount=inv.total)
                res = self.close(inv)
                self.assert_meta(res, bill_print_skipped=skipped)
                self.assertEqual(res.data["data"]["status"], Invoice.Status.CLOSED)
                self.assertEqual(len(self.tax_invoice_jobs(inv)), 0 if skipped else 1)
                # Closing again (offline replay): nothing printed or skipped by this call.
                self.assert_meta(self.close(inv), bill_print_skipped=False)
                self.assertEqual(len(self.tax_invoice_jobs(inv)), 0 if skipped else 1)

    def test_quick_sale_pay_meta_per_mode(self):
        for mode, skipped in ((ALWAYS, False), (SKIP, False), (ON_REQUEST, True)):
            with self.subTest(mode=mode):
                self.set_flags(paid_bill_print=mode)
                res = self.quick_sale("pay")
                self.assert_meta(res, replayed=False, bill_print_skipped=skipped)
                inv = Invoice.objects.get(pk=res.data["data"]["invoice"]["id"])
                self.assertEqual(inv.status, Invoice.Status.CLOSED)
                self.assertEqual(len(self.tax_invoice_jobs(inv)), 0 if skipped else 1)

    def test_quick_sale_meta_on_bill_hold_and_replay(self):
        self.set_flags(paid_bill_print=ON_REQUEST)
        self.assert_meta(self.quick_sale("bill"), bill_print_skipped=False)
        self.assert_meta(self.quick_sale("hold"), bill_print_skipped=False)
        cu = "6f0d3c5e-1d2b-4a9e-8f00-0000000000a1"
        first = self.quick_sale("pay", client_uuid=cu)
        self.assert_meta(first, replayed=False, bill_print_skipped=True)
        again = self.quick_sale("pay", client_uuid=cu)
        self.assert_meta(again, replayed=True, bill_print_skipped=False)

    def test_quick_bill_then_settle(self):
        for mode, skipped, bills in ((ALWAYS, False, 2), (SKIP, True, 1), (ON_REQUEST, True, 1)):
            with self.subTest(mode=mode):
                PrintJob.objects.for_tenant(self.tenant).delete()
                self.set_flags(paid_bill_print=mode)
                inv = self.quick_bill()
                self.app_prints_pre_bills()
                res = self.settle(inv, {"method": "upi", "expected_due": "67.00"})
                self.assert_meta(res, bill_print_skipped=skipped)
                self.assertEqual(len(self.bill_jobs()), bills)  # pre-bill (+ tax invoice)

    def test_skip_after_pre_bill_prints_when_the_pre_bill_never_printed(self):
        self.set_flags(paid_bill_print=SKIP)
        inv = self.quick_bill()
        self.app_prints_pre_bills(PrintJob.Status.FAILED)  # printer off: the guest has nothing
        res = self.settle(inv, {"method": "upi", "expected_due": "67.00"})
        self.assert_meta(res, bill_print_skipped=False)
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 1)


# --- print on request -------------------------------------------------------------------


class PrintOnRequestTests(PaidBillPrintFixture, TestCase):
    slug = "pbreq"

    def setUp(self):
        super().setUp()
        self.agent = PrintAgent.objects.create(tenant=self.tenant, agent_id="counter-1")

    def closed_on_request(self) -> Invoice:
        """A paid bill whose close printed nothing (shop prints only when asked)."""
        self.set_flags(paid_bill_print=ON_REQUEST)
        inv = self.order_bill()
        self.assert_meta(self.settle(inv), bill_print_skipped=True)
        inv.refresh_from_db()
        return inv

    def assert_409(self, res, code, message=None):
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data["error"]["code"], code)
        if message is not None:
            self.assertEqual(res.data["error"]["message"], message)

    def test_open_bill_queues_a_pre_bill_and_marks_it_once_printed(self):
        inv = self.order_bill()
        res = self.print_bill(inv)
        data = res.data["data"]
        self.assertEqual(data["kind"], "pre_bill")
        job = PrintJob.objects.get(pk=data["print_job_id"])
        self.assertEqual((job.kind, job.status), (PrintJob.Kind.BILL, PrintJob.Status.PENDING))
        self.assertIsNone(job.invoice_id)  # never the original
        self.assertEqual(job.order_id, inv.orders.get().id)
        self.assertIs(job.payload["is_provisional"], True)
        self.assertEqual(job.payload["invoice_id"], str(inv.id))
        inv.refresh_from_db()
        self.assertIsNone(inv.pre_bill_printed_at)
        self.app_prints_pre_bills()
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        # Asking again prints another pre-bill.
        self.assertEqual(self.print_bill(inv).data["data"]["kind"], "pre_bill")
        self.assertEqual(len(self.bill_jobs()), 2)

    def test_discard_while_the_pre_bill_is_on_its_way_needs_a_manager(self):
        inv = self.order_bill()
        self.print_bill(inv)
        url = f"/api/v1/billing/invoices/{inv.id}/discard/"
        res = self.client_for(self.cashier).post(url, {}, format="json")
        self.assertEqual(res.status_code, 403, res.content)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.OPEN)
        # No app took it in time: the guest has nothing, so leaving drops the bill quietly again.
        PrintJob.objects.for_tenant(self.tenant).update(queued_at=timezone.now() - timedelta(minutes=5))
        res = self.client_for(self.cashier).post(url, {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_on_request_close_then_original_once_then_already_printed(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(print_copies={"bill": 2})
        inv = self.closed_on_request()
        self.assertEqual(self.bill_jobs(), [])
        res = self.print_bill(inv)
        self.assertEqual(res.data["data"]["kind"], "original")
        job = PrintJob.objects.get(pk=res.data["data"]["print_job_id"])
        self.assertEqual(job.invoice_id, inv.id)
        self.assertFalse(job.payload["is_duplicate"])
        self.assertFalse(job.payload["is_provisional"])
        self.assertEqual(job.payload["invoice_number"], inv.number)
        self.assertEqual(job.payload["copies"], 2)
        again = self.print_bill(inv, expect=409)
        self.assert_409(again, "already_printed", ALREADY_MSG)
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 1)

    def test_receipt_print_after_the_agent_printed_is_a_duplicate(self):
        inv = self.closed_on_request()
        job_id = self.print_bill(inv).data["data"]["print_job_id"]
        PrintJob.objects.filter(pk=job_id).update(status=PrintJob.Status.PRINTED)
        res = self.receipt_print(inv)
        self.assertIs(res.data["meta"]["claimed"], False)
        self.assertTrue(res.data["data"]["is_duplicate"])
        self.assert_409(self.print_bill(inv, expect=409), "already_printed")

    def test_receipt_print_before_the_agent_takes_it_claims_and_demotes_the_job(self):
        inv = self.closed_on_request()
        job_id = self.print_bill(inv).data["data"]["print_job_id"]
        res = self.receipt_print(inv)  # pending agent job does not block (receipt.md)
        self.assertIs(res.data["meta"]["claimed"], True)
        self.assertFalse(res.data["data"]["is_duplicate"])
        job = PrintJob.objects.get(pk=job_id)
        self.assertTrue(job.payload["is_duplicate"])  # exactly one original
        self.assert_409(self.print_bill(inv, expect=409), "already_printed")

    def test_browser_original_or_reprint_first_is_already_printed(self):
        claimed = self.closed_on_request()
        self.assertIs(self.receipt_print(claimed).data["meta"]["claimed"], True)
        self.assert_409(self.print_bill(claimed, expect=409), "already_printed")
        reprinted = self.closed_on_request()
        Invoice.objects.filter(pk=reprinted.pk).update(reprint_count=1)
        self.assert_409(self.print_bill(reprinted, expect=409), "already_printed")
        self.assertEqual(self.bill_jobs(), [])

    def test_always_mode_queued_original_counts_until_it_times_out(self):
        inv = self.order_bill()
        self.settle(inv)
        (closing_job,) = self.tax_invoice_jobs(inv)
        self.assert_409(self.print_bill(inv, expect=409), "already_printed")
        # Nobody took it: past the shop timeout it fails unclaimed, so it never blocks.
        PrintJob.objects.filter(pk=closing_job.pk).update(
            queued_at=timezone.now() - timedelta(minutes=5)
        )
        res = self.print_bill(inv)
        self.assertEqual(res.data["data"]["kind"], "original")
        closing_job.refresh_from_db()
        self.assertEqual(closing_job.status, PrintJob.Status.FAILED)
        self.assertIsNone(closing_job.claimed_at)
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 2)

    def test_no_bill_printer(self):
        inv = self.closed_on_request()
        open_inv = self.order_bill()
        # Bill printing off.
        self.set_flags(print_bill_on_close=False)
        self.assert_409(self.print_bill(inv, expect=409), "no_bill_printer", NO_PRINTER_MSG)
        self.assert_409(self.print_bill(open_inv, expect=409), "no_bill_printer")
        self.set_flags(print_bill_on_close=True)
        # No print app at all (or only one that prints nothing).
        PrintAgent.objects.filter(pk=self.agent.pk).update(prints_nothing=True)
        self.assert_409(self.print_bill(inv, expect=409), "no_bill_printer")
        PrintAgent.objects.filter(pk=self.agent.pk).delete()
        self.assert_409(self.print_bill(open_inv, expect=409), "no_bill_printer")
        open_inv.refresh_from_db()
        self.assertIsNone(open_inv.pre_bill_printed_at)
        # Managed routing (printer map): the branch's Bills station needs a printer.
        agent = PrintAgent.objects.create(tenant=self.tenant, agent_id="counter-2")
        BranchPrintSettings.objects.update_or_create(
            tenant=self.tenant, branch=self.branch, defaults={"routing_managed": True}
        )
        station = PrintStation.objects.for_tenant(self.tenant).filter(
            branch=self.branch, is_receipt=True
        ).first() or PrintStation.objects.create(
            tenant=self.tenant, branch=self.branch, code="bills", name="Bills", is_receipt=True
        )
        self.assert_409(self.print_bill(inv, expect=409), "no_bill_printer")
        self.assertEqual(self.bill_jobs(), [])
        agent.stations.add(station)
        res = self.print_bill(inv)
        self.assertEqual(res.data["data"]["kind"], "original")
        self.assertEqual(PrintJob.objects.get(pk=res.data["data"]["print_job_id"]).station_id, station.id)

    def test_void_bill_is_409(self):
        inv = self.order_bill()
        discard_open_invoice(tenant=self.tenant, invoice=inv)
        res = self.print_bill(inv, expect=409)
        self.assert_409(res, "invoice_void")
        self.assertEqual(self.bill_jobs(), [])

    def test_other_shop_is_404_and_rights_match_receipt_print(self):
        theirs = self.order_bill(tenant=self.other["tenant"])
        self.assertEqual(self.print_bill(theirs, expect=404).data["error"]["code"], "not_found")
        self.assertFalse(PrintJob.objects.filter(order__invoice=theirs).exists())
        inv = self.order_bill()
        Tenant.objects.filter(pk=self.tenant.pk).update(waiters_can_bill=False)
        # Reading bills is enough (same as …/receipt/print/), even without billing rights.
        self.assertEqual(self.print_bill(inv, user=self.waiter).data["data"]["kind"], "pre_bill")
        self.assertEqual(
            self.print_bill(inv, user=self.kitchen, expect=None).status_code,
            self.receipt_print(inv, user=self.kitchen).status_code,
        )

    def test_idempotency_key_replay_returns_the_same_job(self):
        inv = self.closed_on_request()
        key = {"HTTP_IDEMPOTENCY_KEY": "print-once-1"}
        first = self.print_bill(inv, **key)
        again = self.print_bill(inv, **key)
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertEqual(again.data["data"], first.data["data"])
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 1)


class PrintOnRequestRaceTests(FiscalFixture, TransactionTestCase):
    """Two taps (or a tap and the browser Print) at the same instant: one original."""

    slug = "pbrace"

    def setUp(self):
        cache.clear()
        self.make_shop()
        Tenant.objects.filter(pk=self.tenant.pk).update(paid_bill_print=ON_REQUEST)
        self.tenant.refresh_from_db()
        PrintAgent.objects.create(tenant=self.tenant, agent_id="counter-1")

    def _race(self, *calls):
        barrier = threading.Barrier(len(calls))
        out: dict = {}

        def run(name, fn):
            try:
                barrier.wait()
                out[name] = fn()
            except AlreadyPrinted:
                out[name] = "already_printed"
            except Exception as exc:  # pragma: no cover - surfaced below
                out[f"{name}_error"] = exc
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=c) for c in calls]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        close_old_connections()
        self.assertFalse([k for k in out if k.endswith("_error")], out)
        return out

    def _tap(self, inv):
        return lambda: print_bill_on_request(tenant=self.tenant, invoice=inv)[0]

    def test_two_taps_queue_exactly_one_original(self):
        for _ in range(5):
            inv = self.closed_bill()
            self.assertFalse(PrintJob.objects.filter(invoice=inv).exists())
            out = self._race(("a", self._tap(inv)), ("b", self._tap(inv)))
            self.assertEqual(sorted(out.values()), ["already_printed", "original"], out)
            (job,) = PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL)
            self.assertFalse(job.payload["is_duplicate"])

    def test_tap_and_browser_print_issue_exactly_one_original(self):
        for _ in range(5):
            inv = self.closed_bill()
            request = SimpleNamespace(user=self.cashier, request_id="race")
            out = self._race(
                ("tap", self._tap(inv)),
                ("web", lambda inv=inv: claim_receipt_original(request, inv)),
            )
            jobs = list(PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL))
            agent_originals = [j for j in jobs if not j.payload.get("is_duplicate")]
            originals = len(agent_originals) + int(out["web"] is True)
            self.assertEqual(originals, 1, out)
