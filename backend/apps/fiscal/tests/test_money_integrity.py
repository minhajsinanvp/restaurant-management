"""Locking, payment idempotency, closed-invoice immutability, discard approval, history."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase

from apps.audit.models import AuditLog
from apps.billing.locking import IdempotencyConflict, InvoiceNotOpen
from apps.billing.models import Invoice, Payment
from apps.billing.services import close_invoice, record_payment
from apps.core.approvals import Approval
from apps.core.services import provision_trial_tenant
from apps.fiscal.tests.base import FiscalFixture


class PaymentIdempotencyTests(FiscalFixture, TestCase):
    def setUp(self):
        self.make_shop()

    def test_service_repeat_key_returns_original(self):
        inv = self.open_bill()
        p1 = record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=Decimal("100.00"),
            idempotency_key="k-1",
        )
        p2 = record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=Decimal("100.00"),
            idempotency_key="k-1",
        )
        self.assertEqual(p1.id, p2.id)
        self.assertFalse(p1.replayed)
        self.assertTrue(p2.replayed)
        self.assertEqual(inv.payments.count(), 1)

    def test_key_reused_on_other_bill_conflicts(self):
        a, b = self.open_bill(), self.open_bill()
        record_payment(tenant=self.tenant, invoice=a, method="cash", amount=Decimal("10"),
                       idempotency_key="dup")
        with self.assertRaises(IdempotencyConflict):
            record_payment(tenant=self.tenant, invoice=b, method="cash", amount=Decimal("10"),
                           idempotency_key="dup")

    def test_api_header_and_body_key_replay_after_close(self):
        inv = self.open_bill()
        c = self.client_for(self.cashier)
        url = f"/api/v1/billing/invoices/{inv.id}/payments/"
        body = {"method": "upi", "amount": str(inv.total)}
        r1 = c.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY="hdr-1")
        self.assertEqual(r1.status_code, 200, r1.data)
        self.assertFalse(r1.data["meta"]["replayed"])
        # Close, then a lost-response retry arrives: original payment, 200, no new row.
        r_close = c.post(f"/api/v1/billing/invoices/{inv.id}/close/", {}, format="json")
        self.assertEqual(r_close.status_code, 200, r_close.data)
        r2 = c.post(url, {**body, "idempotency_key": "hdr-1"}, format="json")
        self.assertEqual(r2.status_code, 200, r2.data)
        self.assertTrue(r2.data["meta"]["replayed"])
        self.assertEqual(r2.data["meta"]["payment_id"], r1.data["meta"]["payment_id"])
        self.assertEqual(Payment.objects.filter(invoice=inv).count(), 1)
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.payment").count(), 1
        )

    def test_overpay_rejected(self):
        inv = self.open_bill()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        with self.assertRaises(ValueError):
            record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=Decimal("1"))


class ImmutabilityTests(FiscalFixture, TestCase):
    def setUp(self):
        self.make_shop()
        self.c = self.client_for(self.owner)

    def test_mutations_on_closed_bill_return_409(self):
        inv = self.closed_bill()
        base = f"/api/v1/billing/invoices/{inv.id}"
        cases = [
            ("lines/", {"menu_item_id": str(self.biryani.id), "quantity": "1"}),
            ("pricing/", {"discount_type": "fixed", "discount_value": "10", "discount_reason": "x"}),
            ("buyer/", {"buyer_name": "Acme"}),
            ("payments/", {"method": "cash", "amount": "1.00"}),
            ("discard/", {}),
        ]
        for path, body in cases:
            res = self.c.post(f"{base}/{path}", body, format="json")
            self.assertEqual(res.status_code, 409, (path, res.data))
            self.assertEqual(res.data["error"]["code"], "invoice_closed", path)

    def test_void_bill_409_and_close_idempotent(self):
        inv = self.closed_bill()
        res = self.c.post(f"/api/v1/billing/invoices/{inv.id}/close/", {}, format="json")
        self.assertEqual(res.status_code, 200)  # replay of close is a no-op
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("10.000"))  # sales never move stock

        void = self.open_bill()
        self.c.post(f"/api/v1/billing/invoices/{void.id}/discard/", {}, format="json")
        res = self.c.post(f"/api/v1/billing/invoices/{void.id}/close/", {}, format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "invoice_void")
        with self.assertRaises(InvoiceNotOpen):
            close_invoice(tenant=self.tenant, invoice=Invoice.objects.get(pk=void.pk))


class DiscardNoPinTests(FiscalFixture, TestCase):
    """Fiscal numbers are assigned at close, so discarding an OPEN unpaid bill leaves no gap
    — no manager PIN, but the reason is kept and the discard is always audited."""

    def setUp(self):
        self.make_shop()

    def test_cashier_discards_without_pin_and_is_audited(self):
        inv = self.open_bill()
        c = self.client_for(self.cashier)
        url = f"/api/v1/billing/invoices/{inv.id}/discard/"
        res = c.post(url, {"reason": "guest left"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["status"], "void")
        self.assertTrue(res.data["data"]["number"].startswith("OPEN-"))  # never numbered
        log = AuditLog.objects.get(tenant=self.tenant, action="invoice.discard")
        self.assertEqual(log.actor, self.cashier)
        self.assertEqual(log.payload["reason"], "guest left")
        self.assertNotIn("approved_by", log.payload)

    def test_reason_optional_and_paid_bill_refused(self):
        inv = self.open_bill()
        res = self.client_for(self.owner).post(
            f"/api/v1/billing/invoices/{inv.id}/discard/", {}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.data)
        paid = self.open_bill()
        record_payment(tenant=self.tenant, invoice=paid, method="cash", amount=Decimal("1.00"))
        res = self.client_for(self.cashier).post(
            f"/api/v1/billing/invoices/{paid.id}/discard/", {}, format="json"
        )
        self.assertEqual(res.status_code, 400)
        paid.refresh_from_db()
        self.assertEqual(paid.status, Invoice.Status.OPEN)


class BillHistoryTests(FiscalFixture, TestCase):
    def setUp(self):
        self.make_shop()

    def test_filters_and_pagination(self):
        closed = [self.closed_bill(qty="1") for _ in range(3)]
        self.open_bill()
        c = self.client_for(self.cashier)
        res = c.get("/api/v1/billing/invoices/?status=closed&limit=2")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["meta"]["count"], 3)
        self.assertEqual(res.data["meta"]["next_offset"], 2)
        self.assertEqual(len(res.data["data"]), 2)
        self.assertEqual(res.data["data"][0]["id"], str(closed[-1].id))  # newest first

        res = c.get(f"/api/v1/billing/invoices/?q={closed[0].number}")
        self.assertEqual([r["id"] for r in res.data["data"]], [str(closed[0].id)])

        res = c.get("/api/v1/billing/invoices/?status=open,void")
        self.assertEqual(res.data["meta"]["count"], 1)

        res = c.get("/api/v1/billing/invoices/?from=2000-01-01&to=2000-01-02")
        self.assertEqual(res.data["meta"]["count"], 0)

        res = c.get("/api/v1/billing/invoices/?status=bogus")
        self.assertEqual(res.status_code, 400)

    def test_waiter_cannot_list_history_and_tenants_are_isolated(self):
        self.closed_bill()
        res = self.client_for(self.waiter).get("/api/v1/billing/invoices/")
        self.assertEqual(res.status_code, 403)

        other = provision_trial_tenant(
            slug="othercafe", name="Other", owner_email="o@other.test", password="pass12345"
        )
        self.assertEqual(
            self.client_for(self.owner).get("/api/v1/billing/invoices/").data["meta"]["count"], 1
        )
        # Owner of shop A using shop B's slug is refused.
        c = self.client_for(self.owner)
        c.credentials(
            HTTP_AUTHORIZATION=c._credentials["HTTP_AUTHORIZATION"],
            HTTP_X_TENANT_SLUG=other.slug,
        )
        self.assertEqual(c.get("/api/v1/billing/invoices/").status_code, 403)
