"""Manager PIN on a printed, unpaid bill — manager-approval.md § Where it is enforced.

Discarding a bill the guest already has (pre-bill printed) needs ``Approval.DISCARD_INVOICE``;
lowering its service charge needs ``Approval.SERVICE_CHARGE_REMOVE``. Bills not printed yet stay
free, the shop's one PIN switch (superadmin) turns both off — the old per-action skip list is
ignored since 2026-10-30 — and the 403 names the action (``details.action``).
"""
from __future__ import annotations

from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.services import mark_pre_bill_printed
from apps.core.approvals import Approval
from apps.core.models import Tenant
from apps.fiscal.tests.base import FiscalFixture

D = Decimal


class PrintedBillPinFixture(FiscalFixture):
    def setUp(self):
        cache.clear()
        self.make_shop()
        self.c = self.client_for(self.cashier)

    def printed(self, inv: Invoice) -> Invoice:
        mark_pre_bill_printed(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        return inv

    def skip(self, *actions, required=True):
        """The PIN switch, plus an old skip list (``manager_pin_skip``, ignored since
        2026-10-30) to show it no longer turns anything off."""
        Tenant.objects.filter(pk=self.tenant.pk).update(
            manager_pin_required=required, manager_pin_skip=list(actions)
        )

    def token(self, action, inv, user=None):
        return self.approval(
            action, user or self.cashier, object_type="Invoice", object_id=str(inv.id)
        )

    def assert_needs(self, res, action):
        self.assertEqual(res.status_code, 403, res.data)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        self.assertEqual(res.data["error"]["details"]["action"], action)


class DiscardPrintedBillTests(PrintedBillPinFixture, TestCase):
    slug = "pinsdiscard"

    def discard(self, inv, *, client=None, token=None):
        headers = {"HTTP_X_MANAGER_APPROVAL": token} if token else {}
        return (client or self.c).post(
            f"/api/v1/billing/invoices/{inv.id}/discard/", {"reason": "Guest added a dish"},
            format="json", **headers,
        )

    def test_bill_not_printed_yet_is_free(self):
        inv = self.open_bill()
        res = self.discard(inv)
        self.assertEqual(res.status_code, 200, res.data)
        row = AuditLog.objects.get(tenant=self.tenant, action="invoice.discard")
        self.assertIs(row.payload["printed"], False)
        self.assertNotIn("approved_by", row.payload)

    def test_printed_bill_needs_a_manager_and_403_saves_nothing(self):
        inv = self.printed(self.open_bill())
        self.assert_needs(self.discard(inv), "discard_invoice")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.OPEN)
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action="invoice.discard").exists())

        res = self.discard(inv, token=self.token(Approval.DISCARD_INVOICE, inv))
        self.assertEqual(res.status_code, 200, res.data)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.VOID)
        row = AuditLog.objects.get(tenant=self.tenant, action="invoice.discard")
        self.assertEqual(row.payload["approved_by"], str(self.owner.id))
        self.assertIs(row.payload["printed"], True)
        self.assertEqual(row.payload["reason"], "Guest added a dish")

    def test_token_is_bound_to_the_bill(self):
        inv_a = self.printed(self.open_bill())
        inv_b = self.printed(self.open_bill())
        token = self.token(Approval.DISCARD_INVOICE, inv_a)
        self.assert_needs(self.discard(inv_b, token=token), "discard_invoice")
        self.assertEqual(self.discard(inv_a, token=token).status_code, 200)

    def test_owner_needs_no_pin(self):
        inv = self.printed(self.open_bill())
        self.assertEqual(self.discard(inv, client=self.client_for(self.owner)).status_code, 200)

    def test_only_the_shop_switch_turns_it_off(self):
        self.skip("discard_invoice")  # old skip list: ignored
        self.assert_needs(self.discard(self.printed(self.open_bill())), "discard_invoice")
        self.skip(required=False)
        self.assertEqual(self.discard(self.printed(self.open_bill())).status_code, 200)
        self.skip()
        self.assert_needs(self.discard(self.printed(self.open_bill())), "discard_invoice")


class ServiceChargeOnPrintedBillTests(PrintedBillPinFixture, TestCase):
    slug = "pinsservice"

    def pricing(self, inv, body, *, client=None, token=None):
        headers = {"HTTP_X_MANAGER_APPROVAL": token} if token else {}
        return (client or self.c).post(
            f"/api/v1/billing/invoices/{inv.id}/pricing/", body, format="json", **headers
        )

    def bill_with_service(self, value="10") -> Invoice:
        inv = self.open_bill()
        res = self.pricing(inv, {"service_charge_type": "percent", "service_charge_value": value})
        self.assertEqual(res.status_code, 200, res.data)  # adding one is free
        inv.refresh_from_db()
        self.assertGreater(inv.service_charge_amount, 0)
        return inv

    def test_removing_it_before_printing_is_free(self):
        inv = self.bill_with_service()
        res = self.pricing(inv, {"service_charge_type": "none"})
        self.assertEqual(res.status_code, 200, res.data)

    def test_removing_or_lowering_it_on_a_printed_bill_needs_a_manager(self):
        inv = self.printed(self.bill_with_service("10"))
        total = inv.total
        for body in (
            {"service_charge_type": "none"},
            {"service_charge_type": "percent", "service_charge_value": "5"},
            {"service_charge_type": "fixed", "service_charge_value": "1"},
        ):
            self.assert_needs(self.pricing(inv, body), "service_charge_remove")
            inv.refresh_from_db()
            self.assertEqual((inv.service_charge_value, inv.total), (D("10.00"), total))
        # Raising it is free.
        res = self.pricing(inv, {"service_charge_type": "percent", "service_charge_value": "12"})
        self.assertEqual(res.status_code, 200, res.data)
        # With the PIN.
        res = self.pricing(
            inv, {"service_charge_type": "none"},
            token=self.token(Approval.SERVICE_CHARGE_REMOVE, inv),
        )
        self.assertEqual(res.status_code, 200, res.data)
        inv.refresh_from_db()
        self.assertEqual(inv.service_charge_amount, D("0.00"))
        row = AuditLog.objects.filter(tenant=self.tenant, action="invoice.pricing").latest("created_at")
        self.assertEqual(row.payload["approved_by"], str(self.owner.id))

    def test_one_discount_pin_covers_a_service_charge_cut_in_the_same_save(self):
        inv = self.printed(self.bill_with_service("10"))
        body = {
            "service_charge_type": "none",
            "discount_type": "percent",
            "discount_value": "10",
            "discount_reason": "Regular customer",
        }
        self.assert_needs(self.pricing(inv, body), "discount")
        token = self.approval(
            Approval.DISCOUNT, self.cashier, object_type="Invoice", object_id=str(inv.id),
            amount=D("10"), amount_unit="percent",
        )
        self.assertEqual(self.pricing(inv, body, token=token).status_code, 200)

    def test_old_discount_skip_still_asks_for_the_discount(self):
        self.skip("discount")  # ignored since 2026-10-30: the discount PIN covers both
        inv = self.printed(self.bill_with_service("10"))
        body = {
            "service_charge_type": "none",
            "discount_type": "percent",
            "discount_value": "10",
            "discount_reason": "Regular customer",
        }
        self.assert_needs(self.pricing(inv, body), "discount")
        self.assertEqual(
            self.pricing(inv, body, token=self.token(Approval.SERVICE_CHARGE_REMOVE, inv))
            .status_code,
            403,
        )

    def test_switch_off_needs_no_pin_for_either(self):
        self.skip(required=False)
        inv = self.printed(self.bill_with_service("10"))
        body = {
            "service_charge_type": "none",
            "discount_type": "percent",
            "discount_value": "10",
            "discount_reason": "Regular customer",
        }
        res = self.pricing(inv, body)
        self.assertEqual(res.status_code, 200, res.data)
        row = AuditLog.objects.filter(tenant=self.tenant, action="invoice.pricing").latest("created_at")
        self.assertEqual(row.payload["approved_by"], str(self.cashier.id))

    def test_shop_switch_turns_it_off_and_owner_needs_none(self):
        inv = self.printed(self.bill_with_service("10"))
        self.assertEqual(
            self.pricing(inv, {"service_charge_type": "none"}, client=self.client_for(self.owner))
            .status_code,
            200,
        )
        inv = self.printed(self.bill_with_service("10"))
        self.skip("service_charge_remove")  # old skip list: ignored
        self.assert_needs(self.pricing(inv, {"service_charge_type": "none"}), "service_charge_remove")
        self.skip(required=False)
        self.assertEqual(self.pricing(inv, {"service_charge_type": "none"}).status_code, 200)
