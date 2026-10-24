"""Tax-inclusive menu prices — tax-profile.md § Tax-inclusive prices, billing.md § Tax maths 6b.

Engine maths (GST backed out of the gross), the shop switch on ``/tenant/settings/``, the bill
snapshot (new bills only), close, and the receipt payload.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    record_payment,
    set_invoice_pricing,
)
from apps.billing.tax_engine import LineInput, compute_bill
from apps.catalog.models import MenuItem
from apps.core.models import Tenant
from apps.core.services import provision_trial_tenant

User = get_user_model()
D = Decimal

KL_GSTIN = "32ABCDE1234F1Z9"  # Kerala, valid check digit
FSSAI = "11223344556677"


def _inclusive(lines, **kwargs):
    return compute_bill(
        lines=lines,
        discount_amount=kwargs.pop("discount_amount", D("0")),
        service_charge_amount=kwargs.pop("service_charge_amount", D("0")),
        prices_include_tax=True,
        **kwargs,
    )


class InclusiveEngineTests(SimpleTestCase):
    def test_round_price_backs_out_exact_gst(self):
        bill = _inclusive([LineInput(D("105.00"), D("5"))])
        (ln,) = bill.lines
        self.assertEqual(ln.taxable_value, D("100.00"))
        self.assertEqual((ln.cgst_rate, ln.sgst_rate), (D("2.5"), D("2.5")))
        self.assertEqual((ln.cgst_amount, ln.sgst_amount), (D("2.50"), D("2.50")))
        self.assertEqual(bill.subtotal, D("105.00"))
        self.assertEqual(bill.tax_amount, D("5.00"))
        self.assertEqual((bill.total, bill.round_off), (D("105.00"), D("0.00")))

    def test_customer_pays_the_menu_price(self):
        # 100 × 2.5 / 105 = 2.3809… → 2.38 each; taxable takes the rest.
        bill = _inclusive([LineInput(D("100.00"), D("5"))])
        (ln,) = bill.lines
        self.assertEqual(ln.cgst_amount, D("2.38"))
        self.assertEqual(ln.taxable_value, D("95.24"))
        self.assertEqual(bill.exact_total, D("100.00"))
        self.assertEqual((bill.total, bill.round_off), (D("100.00"), D("0.00")))

    def test_igst_and_non_gst_paths(self):
        igst = _inclusive([LineInput(D("118.00"), D("18"))], inter_state=True).lines[0]
        self.assertEqual((igst.taxable_value, igst.igst_amount, igst.cgst_amount), (D("100.00"), D("18.00"), D("0")))
        vat = _inclusive([LineInput(D("110.00"), D("10"))], gst=False, round_total=False)
        self.assertEqual((vat.lines[0].taxable_value, vat.lines[0].other_tax), (D("100.00"), D("10.00")))
        self.assertEqual(vat.total, D("110.00"))

    def test_composition_and_zero_rate_keep_gross(self):
        comp = _inclusive([LineInput(D("220.00"), D("5"))], collect_tax=False)
        self.assertEqual((comp.lines[0].taxable_value, comp.tax_amount, comp.total), (D("220.00"), D("0.00"), D("220.00")))
        zero = _inclusive([LineInput(D("50.00"), D("0"))])
        self.assertEqual((zero.lines[0].taxable_value, zero.tax_amount), (D("50.00"), D("0.00")))

    def test_discount_service_and_packing_are_inclusive_too(self):
        bill = _inclusive(
            [LineInput(D("300.00"), D("5"), packing=D("10.50")), LineInput(D("100.00"), D("18"))],
            discount_amount=D("40.00"),  # 30 + 10
            service_charge_amount=D("18.00"),  # 13.50 + 4.50
        )
        a, b = bill.lines
        # a: 300 − 30 + 13.50 + 10.50 = 294.00 gross → 294 × 2.5 / 105 = 7.00 each
        self.assertEqual((a.cgst_amount, a.taxable_value), (D("7.00"), D("280.00")))
        # b: 94.50 gross → 94.50 × 9 / 118 = 7.207… → 7.21 each
        self.assertEqual((b.cgst_amount, b.taxable_value), (D("7.21"), D("80.08")))
        self.assertEqual(bill.exact_total, D("388.50"))
        self.assertEqual(bill.taxable_value + bill.tax_amount, bill.exact_total)

    def test_every_line_reconciles_and_halves_match_the_taxable(self):
        """taxable + tax == gross exactly; re-taxing the taxable is within a paisa."""
        for rate in (D("5"), D("12"), D("18"), D("28")):
            half = rate / 2
            for paise in range(100, 300_001, 1_237):
                gross = D(paise) / 100
                ln = _inclusive([LineInput(gross, rate)]).lines[0]
                with self.subTest(rate=rate, gross=gross):
                    self.assertEqual(ln.taxable_value + ln.tax, gross)
                    again = (ln.taxable_value * half / 100).quantize(D("0.01"), rounding=ROUND_HALF_UP)
                    self.assertLessEqual(abs(again - ln.cgst_amount), D("0.01"))

    def test_exclusive_default_is_unchanged(self):
        bill = compute_bill(
            lines=[LineInput(D("100.00"), D("5"))], discount_amount=D("0"), service_charge_amount=D("0")
        )
        self.assertEqual((bill.lines[0].taxable_value, bill.tax_amount, bill.total), (D("100.00"), D("5.00"), D("105.00")))


class InclusiveBillTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="inclcafe", name="Incl Cafe", owner_email="owner@inclcafe.test", password="pass12345"
        )
        t = self.tenant
        t.legal_name = "Incl Cafe LLP"
        t.gstin = KL_GSTIN
        t.state_code = "32"
        t.fssai_license = FSSAI
        t.address_line1 = "1 MG Road"
        t.prices_include_tax = True
        t.save()
        self.owner = User.objects.get(email="owner@inclcafe.test")
        self.cashier = User.objects.create_user(
            tenant=t, login_name="inclcash", password="Cash-pass-123", role=User.Role.CASHIER
        )
        self.biryani = MenuItem.objects.for_tenant(t).get(slug="chicken-biryani")  # 220

    def _client(self, user):
        c = APIClient()
        c.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}",
            HTTP_X_TENANT_SLUG="inclcafe",
        )
        return c

    def _bill(self, qty="1", rate=D("5")):
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.biryani, quantity=D(qty), tax_rate=rate)
        inv.refresh_from_db()
        return inv

    def test_bill_total_is_the_menu_price(self):
        inv = self._bill()
        self.assertTrue(inv.prices_include_tax)
        ln = inv.lines.get()
        # 220 × 2.5 / 105 = 5.238… → 5.24 each
        self.assertEqual((ln.cgst_amount, ln.sgst_amount), (D("5.24"), D("5.24")))
        self.assertEqual(ln.taxable_value, D("209.52"))
        self.assertEqual(ln.line_total, D("220.00"))
        self.assertEqual((inv.subtotal, inv.tax_amount, inv.total, inv.round_off),
                         (D("220.00"), D("10.48"), D("220.00"), D("0.00")))

    def test_percent_discount_comes_off_the_inclusive_price(self):
        inv = self._bill()
        set_invoice_pricing(tenant=self.tenant, invoice=inv, discount_type="percent", discount_value=D("10"))
        inv.refresh_from_db()
        ln = inv.lines.get()
        self.assertEqual(inv.discount_amount, D("22.00"))
        # 198 gross → 4.71 each
        self.assertEqual((ln.cgst_amount, ln.taxable_value), (D("4.71"), D("188.58")))
        self.assertEqual(inv.total, D("198.00"))

    def test_switch_applies_to_new_bills_only_and_survives_close(self):
        open_bill = self._bill()
        Tenant.objects.filter(pk=self.tenant.pk).update(prices_include_tax=False)
        self.tenant.refresh_from_db()
        # Recalculating the open bill keeps its mode.
        add_invoice_line(tenant=self.tenant, invoice=open_bill, menu_item=self.biryani, quantity=D("1"), tax_rate=D("5"))
        open_bill.refresh_from_db()
        self.assertTrue(open_bill.prices_include_tax)
        self.assertEqual(open_bill.total, D("440.00"))
        record_payment(tenant=self.tenant, invoice=open_bill, method="cash", amount=open_bill.total)
        close_invoice(tenant=self.tenant, invoice=open_bill)
        open_bill.refresh_from_db()
        self.assertEqual((open_bill.status, open_bill.total, open_bill.tax_amount),
                         (Invoice.Status.CLOSED, D("440.00"), D("20.96")))
        # A new bill after the switch adds GST on top again.
        new_bill = self._bill()
        self.assertFalse(new_bill.prices_include_tax)
        self.assertEqual(new_bill.total, D("231.00"))

    def test_receipt_and_invoice_api_say_inclusive(self):
        inv = self._bill()
        api = self._client(self.cashier)
        data = api.get(f"/api/v1/billing/invoices/{inv.id}/receipt/").json()["data"]
        self.assertIs(data["prices_include_tax"], True)
        self.assertEqual(data["legend"], "")  # receipt.md § Compact bill: rows show it
        self.assertEqual(data["subtotal"], "220.00")
        self.assertEqual(data["taxable_value"], "209.52")
        self.assertEqual(data["tax_summary"][0]["cgst_amount"], "5.24")
        self.assertEqual(data["grand_total"], "220.00")
        detail = api.get(f"/api/v1/billing/invoices/{inv.id}/").json()["data"]
        self.assertIs(detail["prices_include_tax"], True)

    def test_composition_receipt_keeps_its_own_legend(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(tax_regime="composition")
        self.tenant.refresh_from_db()
        inv = self._bill()
        self.assertEqual((inv.tax_amount, inv.total), (D("0.00"), D("220.00")))
        data = self._client(self.cashier).get(f"/api/v1/billing/invoices/{inv.id}/receipt/").json()["data"]
        self.assertIs(data["prices_include_tax"], False)
        self.assertIn("not eligible to collect tax", data["legend"])

    def test_settings_switch_patch_audit_and_roles(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(prices_include_tax=False)
        cash = self._client(self.cashier)
        self.assertIs(cash.get("/api/v1/tenant/settings/").json()["data"]["prices_include_tax"], False)
        res = self._client(self.owner).patch("/api/v1/tenant/settings/", {"prices_include_tax": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.json()["data"]["prices_include_tax"], True)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.prices_include_tax)
        row = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(row.payload["changed"], ["prices_include_tax"])
        self.assertIs(cash.get("/api/v1/tenant/me/").json()["data"]["prices_include_tax"], True)
        bad = self._client(self.owner).patch("/api/v1/tenant/settings/", {"prices_include_tax": "yes"}, format="json")
        self.assertEqual(bad.status_code, 400)
        res = cash.patch("/api/v1/tenant/settings/", {"prices_include_tax": False}, format="json")
        self.assertEqual(res.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.prices_include_tax)
