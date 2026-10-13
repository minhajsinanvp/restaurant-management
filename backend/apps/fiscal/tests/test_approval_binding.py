"""Approval tokens bound to the target bill + amount; receipt original vs DUPLICATE."""
from __future__ import annotations

from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.core.approvals import Approval
from apps.fiscal.models import CreditNote
from apps.fiscal.tests.base import FiscalFixture
from apps.printjobs.models import PrintJob


class RefundBindingTests(FiscalFixture, TestCase):
    def setUp(self):
        cache.clear()
        self.make_shop()
        self.bill_a = self.closed_bill(qty="2")
        self.bill_b = self.closed_bill(qty="2")
        self.c = self.client_for(self.cashier)

    def _refund(self, inv, token, body=None):
        return self.c.post(
            f"/api/v1/billing/invoices/{inv.id}/credit-notes/",
            body or {"mode": "full", "reason_code": "quality", "refund_method": "cash"},
            format="json",
            HTTP_X_MANAGER_APPROVAL=token,
        )

    def test_token_for_bill_a_rejected_on_bill_b(self):
        token = self.approval(
            Approval.REFUND, self.cashier, object_type="Invoice", object_id=str(self.bill_a.id),
            amount=self.bill_a.total,
        )
        res = self._refund(self.bill_b, token)
        self.assertEqual(res.status_code, 403, res.data)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        self.assertFalse(CreditNote.objects.exists())
        # Mismatch does not burn the token: it still works on bill A.
        self.assertEqual(self._refund(self.bill_a, token).status_code, 201)

    def test_small_refund_token_rejected_for_large_refund(self):
        token = self.approval(
            Approval.REFUND, self.cashier, object_type="Invoice", object_id=str(self.bill_a.id),
            amount=Decimal("50"),
        )
        res = self._refund(self.bill_a, token)  # full bill, far above ₹50
        self.assertEqual(res.status_code, 403, res.data)
        self.assertFalse(CreditNote.objects.exists())  # rolled back

        res = self._refund(
            self.bill_a, token,
            {"mode": "amount", "amount": "50.00", "reason_code": "quality",
             "refund_method": "cash"},
        )
        self.assertEqual(res.status_code, 201, res.data)
        note = CreditNote.objects.get()
        self.assertEqual(note.approved_by, self.owner)
        self.assertEqual(note.total, Decimal("50.00"))

    def test_unbound_refund_token_rejected(self):
        token = self.approval(Approval.REFUND, self.cashier)
        self.assertEqual(self._refund(self.bill_a, token).status_code, 403)

    def test_reprint_token_bound_to_bill(self):
        token = self.approval(
            Approval.REPRINT, self.cashier, object_type="Invoice", object_id=str(self.bill_a.id)
        )
        url_b = f"/api/v1/billing/invoices/{self.bill_b.id}/reprint/"
        self.assertEqual(self.c.post(url_b, {}, format="json", HTTP_X_MANAGER_APPROVAL=token).status_code, 403)
        url_a = f"/api/v1/billing/invoices/{self.bill_a.id}/reprint/"
        self.assertEqual(self.c.post(url_a, {}, format="json", HTTP_X_MANAGER_APPROVAL=token).status_code, 200)

    def test_discard_needs_no_token(self):
        # Agent G: discard no longer needs Approval.DISCARD_INVOICE (numbers are assigned
        # at close, so an OPEN bill's void leaves no gap). A stray token is ignored.
        inv_b = self.open_bill()
        res = self.c.post(f"/api/v1/billing/invoices/{inv_b.id}/discard/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        inv_b.refresh_from_db()
        self.assertEqual(inv_b.status, Invoice.Status.VOID)


class ReceiptDuplicateTests(FiscalFixture, TestCase):
    """GET receipt is read-only; POST receipt/print/ claims the original once."""

    def setUp(self):
        cache.clear()
        self.make_shop()
        self.c = self.client_for(self.cashier)

    def _receipt(self, inv):
        res = self.c.get(f"/api/v1/billing/invoices/{inv.id}/receipt/")
        self.assertEqual(res.status_code, 200, res.data)
        return res.data["data"]

    def _print(self, inv, client=None):
        res = (client or self.c).post(f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        return res.data

    def _markers(self, inv):
        return AuditLog.objects.filter(action="invoice.receipt_original", object_id=str(inv.id)).count()

    def test_viewing_never_claims(self):
        inv = self.closed_bill()
        for _ in range(3):
            self.assertFalse(self._receipt(inv)["is_duplicate"])
        self.assertEqual(self._markers(inv), 0)

    def test_print_claims_original_once(self):
        inv = self.closed_bill()
        first = self._print(inv)
        self.assertTrue(first["meta"]["claimed"])
        self.assertFalse(first["data"]["is_duplicate"])
        second = self._print(inv, self.client_for(self.waiter))
        self.assertFalse(second["meta"]["claimed"])
        self.assertTrue(second["data"]["is_duplicate"])
        self.assertTrue(self._receipt(inv)["is_duplicate"])  # view now says DUPLICATE
        self.assertEqual(self._markers(inv), 1)
        inv.refresh_from_db()
        self.assertEqual(inv.reprint_count, 0)  # claiming is not a reprint

    def test_printed_by_agent_means_duplicate(self):
        inv = self.closed_bill()
        PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL).update(
            status=PrintJob.Status.PRINTED
        )
        self.assertTrue(self._receipt(inv)["is_duplicate"])
        res = self._print(inv)
        self.assertFalse(res["meta"]["claimed"])
        self.assertTrue(res["data"]["is_duplicate"])

    def test_pending_agent_job_does_not_block_original(self):
        inv = self.closed_bill()
        self.assertTrue(PrintJob.objects.filter(invoice=inv, status=PrintJob.Status.PENDING).exists())
        self.assertTrue(self._print(inv)["meta"]["claimed"])

    def test_open_bill_print_is_prebill_and_not_claimed(self):
        inv = self.open_bill()
        res = self._print(inv)
        self.assertFalse(res["meta"]["claimed"])
        self.assertFalse(res["data"]["is_duplicate"])
        self.assertEqual(self._markers(inv), 0)

    def test_reprinted_bill_is_duplicate(self):
        inv = self.closed_bill()
        Invoice.objects.filter(pk=inv.pk).update(reprint_count=1)
        self.assertTrue(self._receipt(inv)["is_duplicate"])
        self.assertFalse(self._print(inv)["meta"]["claimed"])

    def test_cross_tenant_print_404(self):
        inv = self.closed_bill()
        from apps.core.services import provision_trial_tenant
        from apps.core.models import User

        other = provision_trial_tenant(
            slug="otherprint", name="Other", owner_email="o@otherprint.test", password="pass12345"
        )
        oc = self.client_for(User.objects.get(email="o@otherprint.test"))
        oc.credentials(HTTP_AUTHORIZATION=oc._credentials["HTTP_AUTHORIZATION"], HTTP_X_TENANT_SLUG=other.slug)
        res = oc.post(f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self._markers(inv), 0)
