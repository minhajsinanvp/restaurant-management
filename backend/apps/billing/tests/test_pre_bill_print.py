"""Second print after a pre-bill: shop switch ``print_bill_after_pre_bill``, the pre-bill
marker on the bill and the skipped BILL job at close — docs/v2/types/quick-bill.md
§ Second print after a pre-bill (also receipt.md, shop-profile.md, print-jobs.md)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, Payment
from apps.billing.services import add_invoice_line, mark_pre_bill_printed, record_payment
from apps.billing.tests.test_settle_unpaid import SettleUnpaidFixture
from apps.core.models import Tenant
from apps.printjobs.models import PrintJob
from apps.printjobs.services import update_branch_print_settings

D = Decimal
SETTINGS = "/api/v1/tenant/settings/"
QUICK_SALE = "/api/v1/orders/quick-sale/"


class PreBillFixture(SettleUnpaidFixture):
    def set_flags(self, **fields):
        Tenant.objects.filter(pk=self.tenant.pk).update(**fields)
        self.tenant.refresh_from_db()

    def receipt_print(self, inv, *, user=None):
        return self.client_for(user or self.cashier).post(
            f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json"
        )

    def close(self, inv, *, user=None, expect=200):
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/billing/invoices/{inv.id}/close/", {}, format="json"
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def quick_bill(self) -> Invoice:
        """Quick bill "Print bill · pay later" (3 tea + 1 puff = 67.00)."""
        res = self.client_for(self.cashier).post(
            QUICK_SALE,
            {
                "action": "bill",
                "lines": [
                    {"menu_item_id": str(self.tea.id), "quantity": "3"},
                    {"menu_item_id": str(self.puff.id), "quantity": "1"},
                ],
                "expected_total": "67.00",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return Invoice.objects.get(pk=res.data["data"]["invoice"]["id"])

    def assert_meta(self, res, **expected):
        self.assertEqual({k: res.data["meta"].get(k) for k in expected}, expected)

    def tax_invoice_jobs(self, inv) -> list:
        """BILL jobs linked to the invoice (the close-time tax invoice; pre-bills are
        order-linked only)."""
        return list(PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL))


class PrintBillAfterPreBillSettingTests(PreBillFixture, TestCase):
    slug = "pbset"

    def test_default_on_patch_round_trip_audit_and_roles(self):
        self.assertTrue(self.tenant.print_bill_after_pre_bill)
        cash = self.client_for(self.cashier)
        self.assertIs(cash.get(SETTINGS).data["data"]["print_bill_after_pre_bill"], True)
        self.assertIs(cash.get("/api/v1/tenant/me/").data["data"]["print_bill_after_pre_bill"], True)

        owner = self.client_for(self.owner)
        res = owner.patch(SETTINGS, {"print_bill_after_pre_bill": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.data["data"]["print_bill_after_pre_bill"], False)
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.print_bill_after_pre_bill)
        row = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(row.payload["changed"], ["print_bill_after_pre_bill"])
        self.assertEqual(row.payload["before"], {"print_bill_after_pre_bill": "True"})
        self.assertEqual(row.payload["after"], {"print_bill_after_pre_bill": "False"})
        self.assertIs(cash.get(SETTINGS).data["data"]["print_bill_after_pre_bill"], False)

        # Same value again: no second audit row.
        owner.patch(SETTINGS, {"print_bill_after_pre_bill": False}, format="json")
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update").count(), 1
        )
        # Back on.
        res = owner.patch(SETTINGS, {"print_bill_after_pre_bill": True}, format="json")
        self.assertIs(res.data["data"]["print_bill_after_pre_bill"], True)

    def test_non_boolean_is_400_and_cashier_cannot_write(self):
        owner = self.client_for(self.owner)
        for bad in ("no", 0, None):
            with self.subTest(value=bad):
                res = owner.patch(SETTINGS, {"print_bill_after_pre_bill": bad}, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn("print_bill_after_pre_bill", res.data["error"]["details"])
        res = self.client_for(self.cashier).patch(
            SETTINGS, {"print_bill_after_pre_bill": False}, format="json"
        )
        self.assertEqual(res.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_bill_after_pre_bill)

    def test_switch_is_per_shop(self):
        self.client_for(self.owner).patch(
            SETTINGS, {"print_bill_after_pre_bill": False}, format="json"
        )
        self.other["tenant"].refresh_from_db()
        self.assertTrue(self.other["tenant"].print_bill_after_pre_bill)


class PreBillMarkerTests(PreBillFixture, TestCase):
    slug = "pbmark"

    def test_quick_sale_bill_marks_the_bill_when_a_pre_bill_is_queued(self):
        before = timezone.now()
        inv = self.quick_bill()
        (pre,) = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL)
        self.assertIsNone(pre.invoice_id)  # order-linked pre-bill, never the original
        self.assertEqual(inv.status, Invoice.Status.OPEN)
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        self.assertGreaterEqual(inv.pre_bill_printed_at, before)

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
        self.assertEqual(inv.status, Invoice.Status.OPEN)
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        first_at = inv.pre_bill_printed_at
        self.assertIsNotNone(first_at)
        # The bill grows, the guest asks for the bill again: the latest pre-bill wins.
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.tea, quantity=D("1"))
        inv.refresh_from_db()
        self.assertNotEqual(inv.total, D("67.00"))
        self.receipt_print(inv)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, inv.total)
        self.assertGreaterEqual(inv.pre_bill_printed_at, first_at)
        # Exposed read-only on Invoice and UnpaidBill.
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
        self.assertIsNone(inv.pre_bill_total)
        self.assertEqual(inv.updated_at, updated_at)  # closed bill row untouched

    def test_marker_service_never_touches_a_closed_or_void_bill(self):
        inv = self.order_bill()
        mark_pre_bill_printed(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        marked_at = inv.pre_bill_printed_at
        self.settle(inv)
        inv.refresh_from_db()
        self.assertFalse(mark_pre_bill_printed(tenant=self.tenant, invoice=inv))
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_printed_at, marked_at)
        # Another shop's bill: refused, not marked.
        theirs = self.order_bill(tenant=self.other["tenant"])
        with self.assertRaises(ValueError):
            mark_pre_bill_printed(tenant=self.tenant, invoice=theirs)
        theirs.refresh_from_db()
        self.assertIsNone(theirs.pre_bill_printed_at)

    def test_other_shops_bill_is_404_and_not_marked(self):
        theirs = self.order_bill(tenant=self.other["tenant"])
        res = self.receipt_print(theirs)
        self.assertEqual(res.status_code, 404)
        theirs.refresh_from_db()
        self.assertIsNone(theirs.pre_bill_printed_at)


class SecondPrintAfterPreBillTests(PreBillFixture, TestCase):
    slug = "pbclose"

    def pre_billed(self) -> Invoice:
        """An open 67.00 bill whose guest got a browser pre-bill."""
        inv = self.order_bill()
        self.assertEqual(self.receipt_print(inv).status_code, 200)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, inv.total)
        return inv

    def test_setting_off_settle_skips_the_tax_invoice_print(self):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.pre_billed()
        res = self.settle(inv, {"method": "cash", "expected_due": "67.00"})
        self.assert_meta(res, already_closed=False, bill_print_skipped=True)
        data = res.data["data"]
        # Everything else about the close is unchanged.
        self.assertEqual(data["status"], Invoice.Status.CLOSED)
        self.assertFalse(data["number"].startswith("OPEN-"))
        self.assertIsNotNone(data["pre_bill_printed_at"])
        self.assertEqual(self.tax_invoice_jobs(inv), [])
        self.assertFalse(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL).exists()
        )
        (kick,) = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.DRAWER_KICK)
        self.assertEqual(kick.payload["amount"], "67.00")
        self.assertTrue(AuditLog.objects.filter(tenant=self.tenant, action="invoice.close").exists())
        self.assertTrue(Payment.objects.filter(invoice=inv, idempotency_key=f"settle:{inv.id}").exists())
        # The ORIGINAL is still unissued: the receipt page's Print claims it.
        api = self.client_for(self.cashier)
        receipt = api.get(f"/api/v1/billing/invoices/{inv.id}/receipt/").data["data"]
        self.assertFalse(receipt["is_duplicate"])
        first = self.receipt_print(inv)
        self.assertIs(first.data["meta"]["claimed"], True)
        self.assertFalse(first.data["data"]["is_duplicate"])
        self.assertEqual(first.data["data"]["document_title"], "TAX INVOICE")
        again = self.receipt_print(inv)
        self.assertIs(again.data["meta"]["claimed"], False)
        self.assertTrue(again.data["data"]["is_duplicate"])

    def test_setting_on_prints_as_before(self):
        inv = self.pre_billed()
        res = self.settle(inv)
        self.assert_meta(res, already_closed=False, bill_print_skipped=False)
        (job,) = self.tax_invoice_jobs(inv)
        self.assertFalse(job.payload["is_duplicate"])
        self.assertFalse(job.payload["is_provisional"])

    def test_no_pre_bill_prints_even_with_the_setting_off(self):
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.order_bill()
        res = self.settle(inv)
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 1)

    def test_total_changed_after_the_pre_bill_prints(self):
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.pre_billed()
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.tea, quantity=D("1"))
        res = self.settle(inv)
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        (job,) = self.tax_invoice_jobs(inv)
        self.assertEqual(job.payload["total"], res.data["data"]["total"])

    def test_marker_total_differs_prints(self):
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.pre_billed()
        Invoice.objects.filter(pk=inv.pk).update(pre_bill_total=D("60.00"))
        res = self.settle(inv)
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 1)

    def test_bill_printing_off_prints_nothing_and_is_not_a_skip(self):
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.pre_billed()
        self.set_flags(print_bill_on_close=False)
        res = self.settle(inv)
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        self.assertFalse(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL).exists()
        )

    def test_already_closed_settle_is_not_a_skip(self):
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.pre_billed()
        self.assertIs(self.settle(inv).data["meta"]["bill_print_skipped"], True)
        again = self.settle(inv)
        self.assert_meta(again, already_closed=True, bill_print_skipped=False)

    def test_close_endpoint_meta(self):
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.pre_billed()
        record_payment(tenant=self.tenant, invoice=inv, method="upi", amount=inv.total)
        res = self.close(inv)
        self.assert_meta(res, bill_print_skipped=True)
        self.assertEqual(res.data["data"]["status"], Invoice.Status.CLOSED)
        self.assertEqual(self.tax_invoice_jobs(inv), [])
        # Closing again (offline replay): nothing printed or skipped by this call.
        self.assert_meta(self.close(inv), bill_print_skipped=False)
        self.assertEqual(self.tax_invoice_jobs(inv), [])

        plain = self.order_bill()
        record_payment(tenant=self.tenant, invoice=plain, method="cash", amount=plain.total)
        self.assert_meta(self.close(plain), bill_print_skipped=False)
        self.assertEqual(len(self.tax_invoice_jobs(plain)), 1)

    def test_quick_bill_then_settle_prints_only_the_pre_bill(self):
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.quick_bill()
        res = self.settle(inv, {"method": "upi", "expected_due": "67.00"})
        self.assertIs(res.data["meta"]["bill_print_skipped"], True)
        (pre,) = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL)
        self.assertIsNone(pre.invoice_id)
        self.assertIs(pre.payload["is_provisional"], True)
        self.assertIs(self.receipt_print(inv).data["meta"]["claimed"], True)

    def test_quick_bill_then_settle_with_setting_on_prints_both(self):
        inv = self.quick_bill()
        res = self.settle(inv, {"method": "cash"})
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        self.assertEqual(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL).count(), 2
        )
        self.assertEqual(len(self.tax_invoice_jobs(inv)), 1)

    def test_old_pre_bill_same_total_still_skips(self):
        """Only the total matters, not how long ago the pre-bill printed."""
        self.set_flags(print_bill_after_pre_bill=False)
        inv = self.pre_billed()
        Invoice.objects.filter(pk=inv.pk).update(
            pre_bill_printed_at=timezone.now() - timedelta(hours=3)
        )
        self.assertIs(self.settle(inv).data["meta"]["bill_print_skipped"], True)
