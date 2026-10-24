"""Quick bill discount + split pay — docs/v2/types/quick-bill.md § Discount and split pay.

``POST /orders/quick-sale/`` with ``discount`` (manager approval bound to the sale's
``client_uuid``) and ``payments`` (split: the last part takes the rest);
``POST /billing/invoices/<id>/settle/`` with ``payments``.

Cart used throughout (fixture): 3 × QB Tea ₹12 @ 5 % + 1 × QB Puff ₹25 @ 18 %, prices before
GST → ₹67.00. 10 % off → ₹61.00; ₹20 off → ₹45.00 (``billing/tax_engine.py``).
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, Payment
from apps.core.approvals import issue_approval, set_manager_pin
from apps.orders.tests.test_quick_sale import QuickSaleFixture
from apps.printjobs.models import PrintJob
from apps.printjobs.services import update_branch_print_settings

D = Decimal
TEN_PERCENT = {"type": "percent", "value": "10", "reason": "Regular customer"}


class DiscountSplitFixture(QuickSaleFixture):
    def setUp(self):
        super().setUp()
        cache.clear()  # approval tokens live in the cache

    def approval(self, client_uuid, *, value="10", unit="percent", requested_by=None) -> dict:
        """``X-Manager-Approval`` header: the owner approved this discount for this sale."""
        token = issue_approval(
            tenant=self.tenant,
            approver=self.owner,
            action="discount",
            requested_by=requested_by or self.cashier,
            object_type="QuickSale",
            object_id=str(client_uuid),
            amount=D(value),
            amount_unit=unit,
        )
        return {"HTTP_X_MANAGER_APPROVAL": token}

    def only_invoice(self) -> Invoice:
        (inv,) = Invoice.objects.for_tenant(self.tenant)
        return inv

    def settle(self, invoice_id, body, *, expect=200):
        res = self.client_for(self.cashier).post(
            f"/api/v1/billing/invoices/{invoice_id}/settle/", body, format="json"
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res


class QuickSaleDiscountTests(DiscountSplitFixture, TestCase):
    slug = "qbdisc"

    def test_owner_discount_pays_the_discounted_total(self):
        cu = uuid.uuid4()
        res = self.sale(
            user=self.owner, client_uuid=str(cu), discount=TEN_PERCENT, expected_total="61.00"
        )
        invoice = res.json()["data"]["invoice"]
        self.assertEqual(invoice["status"], "closed")
        self.assertEqual(D(invoice["total"]), D("61.00"))
        inv = self.only_invoice()
        self.assertEqual(inv.discount_type, "percent")
        self.assertEqual(inv.discount_value, D("10"))
        self.assertEqual(inv.discount_amount, D("6.10"))
        self.assertEqual(inv.discount_reason, "Regular customer")
        (pay,) = Payment.objects.for_tenant(self.tenant)
        self.assertEqual(pay.amount, D("61.00"))
        audit = AuditLog.objects.get(tenant=self.tenant, action="invoice.pricing")
        self.assertEqual(audit.payload["approved_by"], str(self.owner.id))
        self.assertEqual(audit.payload["approved_discount"]["value"], "10.00")

    def test_fixed_discount(self):
        self.sale(
            user=self.owner,
            client_uuid=str(uuid.uuid4()),
            discount={"type": "fixed", "value": "20", "reason": "Promotion"},
            expected_total="45.00",
        )
        inv = self.only_invoice()
        self.assertEqual((inv.discount_amount, inv.total), (D("20.00"), D("45.00")))

    def test_cashier_needs_a_manager_pin(self):
        res = self.sale(
            client_uuid=str(uuid.uuid4()), discount=TEN_PERCENT, expected_total="61.00", expect=403
        )
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        self.assert_nothing_saved()

    def test_cashier_with_approval_for_this_sale(self):
        set_manager_pin(user=self.owner, pin="4321")
        cu = uuid.uuid4()
        self.sale(
            client_uuid=str(cu), discount=TEN_PERCENT, expected_total="61.00",
            headers=self.approval(cu),
        )
        inv = self.only_invoice()
        self.assertEqual((inv.status, inv.total), ("closed", D("61.00")))
        audit = AuditLog.objects.get(tenant=self.tenant, action="invoice.pricing")
        self.assertEqual(audit.payload["approved_by"], str(self.owner.id))

    def test_approval_for_another_sale_is_refused(self):
        res = self.sale(
            client_uuid=str(uuid.uuid4()), discount=TEN_PERCENT, expected_total="61.00",
            headers=self.approval(uuid.uuid4()), expect=403,
        )
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        self.assert_nothing_saved()

    def test_approval_for_a_smaller_discount_is_refused(self):
        cu = uuid.uuid4()
        self.sale(
            client_uuid=str(cu), discount=TEN_PERCENT, expected_total="61.00",
            headers=self.approval(cu, value="5"), expect=403,
        )
        self.assert_nothing_saved()

    def test_total_changed_keeps_the_token_for_the_retry(self):
        cu = uuid.uuid4()
        headers = self.approval(cu)
        res = self.sale(
            client_uuid=str(cu), discount=TEN_PERCENT, expected_total="67.00",
            headers=headers, expect=409,
        )
        self.assertEqual(res.json()["error"]["details"]["total"], "61.00")
        self.assert_nothing_saved()
        # "Tell the customer, then tap again": the same token still works.
        self.sale(client_uuid=str(cu), discount=TEN_PERCENT, expected_total="61.00", headers=headers)
        self.assertEqual(self.only_invoice().status, "closed")

    def test_print_bill_keeps_the_discount_on_the_open_bill(self):
        res = self.sale(
            "bill", user=self.owner, client_uuid=str(uuid.uuid4()), discount=TEN_PERCENT,
            expected_total="61.00",
        )
        self.assertEqual(res.json()["data"]["invoice"]["status"], "open")
        inv = self.only_invoice()
        self.assertEqual((inv.discount_amount, inv.total), (D("6.10"), D("61.00")))
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())

    def test_discount_validation(self):
        cu = str(uuid.uuid4())
        cases = [
            ("hold", {"client_uuid": cu, "discount": TEN_PERCENT}, "discount"),
            ("pay", {"discount": TEN_PERCENT}, "client_uuid"),
            ("pay", {"client_uuid": cu, "discount": {**TEN_PERCENT, "reason": "  "}}, "discount"),
            ("pay", {"client_uuid": cu, "discount": {**TEN_PERCENT, "value": "150"}}, "discount"),
            ("pay", {"client_uuid": cu, "discount": {**TEN_PERCENT, "value": "0"}}, "discount"),
            ("pay", {"client_uuid": cu, "discount": {**TEN_PERCENT, "type": "nc"}}, "discount"),
        ]
        for action, body, field in cases:
            with self.subTest(action=action, body=body):
                res = self.sale(action, user=self.owner, expect=400, **body)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
                self.assertIn(field, res.json()["error"]["details"])
        self.assert_nothing_saved()


class QuickSaleSplitPayTests(DiscountSplitFixture, TestCase):
    slug = "qbsplit"

    SPLIT = [{"method": "cash", "amount": "40.00"}, {"method": "upi", "reference": "UTR1"}]

    def test_cash_part_and_the_rest_on_upi(self):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)
        cu = uuid.uuid4()
        res = self.sale(client_uuid=str(cu), payment=None, payments=self.SPLIT, expected_total="67.00")
        invoice = res.json()["data"]["invoice"]
        self.assertEqual((invoice["status"], invoice["amount_due"]), ("closed", "0.00"))
        pays = {p.method: p for p in Payment.objects.for_tenant(self.tenant)}
        self.assertEqual(pays["cash"].amount, D("40.00"))
        self.assertEqual(pays["upi"].amount, D("27.00"))
        self.assertEqual(pays["upi"].reference, "UTR1")
        self.assertEqual(pays["cash"].idempotency_key, f"qs:{cu}:cash")
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.payment").count(), 2
        )
        (kick,) = self.jobs(PrintJob.Kind.DRAWER_KICK)  # the cash part only
        self.assertEqual(D(kick.payload["amount"]), D("40.00"))

    def test_replay_pays_once(self):
        cu = str(uuid.uuid4())
        self.sale(client_uuid=cu, payment=None, payments=self.SPLIT, expected_total="67.00")
        res = self.sale(
            client_uuid=cu, payment=None, payments=self.SPLIT, expected_total="67.00", expect=200
        )
        self.assertTrue(res.json()["meta"]["replayed"])
        self.assertEqual(Payment.objects.for_tenant(self.tenant).count(), 2)

    def test_offline_replay_puts_a_price_change_on_the_last_part(self):
        self.tea.base_price = D("14.00")  # 3 × 14 + 25 = 67 → ₹74.00 with GST
        self.tea.save(update_fields=["base_price"])
        self.sale(client_uuid=str(uuid.uuid4()), payment=None, payments=self.SPLIT)
        pays = {p.method: p.amount for p in Payment.objects.for_tenant(self.tenant)}
        self.assertEqual(pays, {"cash": D("40.00"), "upi": D("34.00")})
        self.assertEqual(self.only_invoice().status, "closed")

    def test_with_a_discount(self):
        self.sale(
            user=self.owner, client_uuid=str(uuid.uuid4()), discount=TEN_PERCENT,
            payment=None, payments=[{"method": "card", "amount": "50"}, {"method": "cash"}],
            expected_total="61.00",
        )
        pays = {p.method: p.amount for p in Payment.objects.for_tenant(self.tenant)}
        self.assertEqual(pays, {"card": D("50.00"), "cash": D("11.00")})

    def test_first_part_covering_the_bill_is_refused(self):
        res = self.sale(
            client_uuid=str(uuid.uuid4()), payment=None,
            payments=[{"method": "cash", "amount": "67.00"}, {"method": "upi"}],
            expected_total="67.00", expect=400,
        )
        self.assertEqual(res.json()["error"]["code"], "billing_error")
        self.assert_nothing_saved()

    def test_three_parts(self):
        self.sale(
            client_uuid=str(uuid.uuid4()), payment=None,
            payments=[
                {"method": "cash", "amount": "20"},
                {"method": "card", "amount": "30"},
                {"method": "upi"},
            ],
            expected_total="67.00",
        )
        pays = {p.method: p.amount for p in Payment.objects.for_tenant(self.tenant)}
        self.assertEqual(pays, {"cash": D("20.00"), "card": D("30.00"), "upi": D("17.00")})

    def test_split_validation(self):
        cases = [
            ("pay", {"payment": None, "payments": [{"method": "cash"}]}),
            ("pay", {"payment": None, "payments": [{"method": "cash", "amount": "5"}, {"method": "cash"}]}),
            ("pay", {"payment": None, "payments": [{"method": "cash", "amount": "5"}, {"method": "upi", "amount": "5"}]}),
            ("pay", {"payment": None, "payments": [{"method": "cash"}, {"method": "upi"}]}),
            ("pay", {"payment": None, "payments": [
                {"method": "cash", "amount": "1"}, {"method": "card", "amount": "1"},
                {"method": "upi", "amount": "1"}, {"method": "upi"},
            ]}),
            ("pay", {"payment": {"method": "cash"}, "payments": self.SPLIT}),
            ("bill", {"payments": self.SPLIT}),
        ]
        for action, body in cases:
            with self.subTest(action=action, body=body):
                res = self.sale(action, client_uuid=str(uuid.uuid4()), expect=400, **body)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assert_nothing_saved()


class SettleSplitPayTests(DiscountSplitFixture, TestCase):
    slug = "qbsetsp"

    def printed_bill(self) -> str:
        res = self.sale("bill", client_uuid=str(uuid.uuid4()), expected_total="67.00")
        return res.json()["data"]["invoice"]["id"]

    def test_settle_split(self):
        inv_id = self.printed_bill()
        res = self.settle(
            inv_id,
            {"payments": [{"method": "card", "amount": "60"}, {"method": "cash"}], "expected_due": "67.00"},
        )
        self.assertEqual(res.json()["data"]["status"], "closed")
        pays = {p.method: p for p in Payment.objects.for_tenant(self.tenant)}
        self.assertEqual((pays["card"].amount, pays["cash"].amount), (D("60.00"), D("7.00")))
        self.assertEqual(pays["cash"].idempotency_key, f"settle:{inv_id}:cash")

    def test_settle_split_after_a_part_payment(self):
        inv_id = self.printed_bill()
        inv = Invoice.objects.get(pk=inv_id)
        Payment.objects.create(tenant=self.tenant, invoice=inv, method="cash", amount=D("17.00"))
        self.settle(
            inv_id,
            {"payments": [{"method": "card", "amount": "20"}, {"method": "upi"}], "expected_due": "50.00"},
        )
        pays = sorted(Payment.objects.for_tenant(self.tenant).values_list("method", "amount"))
        self.assertEqual(pays, [("card", D("20.00")), ("cash", D("17.00")), ("upi", D("30.00"))])

    def test_settle_split_checks_the_due_first(self):
        inv_id = self.printed_bill()
        res = self.settle(
            inv_id,
            {"payments": [{"method": "cash", "amount": "10"}, {"method": "upi"}], "expected_due": "70.00"},
            expect=409,
        )
        self.assertEqual(res.json()["error"]["code"], "total_changed")
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())

    def test_settle_needs_a_method_or_payments_not_both(self):
        inv_id = self.printed_bill()
        for body in ({}, {"method": "cash", "payments": [{"method": "cash", "amount": "5"}, {"method": "upi"}]}):
            with self.subTest(body=body):
                res = self.settle(inv_id, body, expect=400)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())
