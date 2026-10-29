"""GST bill: tax engine maths, regimes, IGST, snapshot immutability, receipt + buyer API."""
from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.amount_words import integer_in_words, rupees_in_words
from apps.billing.legal import set_buyer_details
from apps.billing.models import Invoice
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    record_payment,
    set_invoice_pricing,
)
from apps.billing.tax_engine import LineInput, allocate, compute_bill
from apps.catalog.models import MenuItem
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, Tenant
from apps.core.services import provision_trial_tenant
from apps.core.shop_profile import resolve_supplier

User = get_user_model()
D = Decimal

KL_GSTIN = "32ABCDE1234F1Z9"  # Kerala, valid check digit
KA_GSTIN = "29AAACM1234K1ZJ"  # Karnataka, valid check digit
FSSAI = "11223344556677"


class TaxEngineTests(SimpleTestCase):
    def test_allocate_is_exact_and_proportional(self):
        shares = allocate(D("10.00"), [D("33.33"), D("33.33"), D("33.34")])
        self.assertEqual(sum(shares), D("10.00"))
        self.assertEqual(sorted(shares), [D("3.33"), D("3.33"), D("3.34")])
        self.assertEqual(allocate(D("5"), [D("0"), D("0")]), [D("0.00"), D("0.00")])

    def test_multi_rate_with_discount_and_service_charge(self):
        bill = compute_bill(
            lines=[LineInput(D("300.00"), D("5")), LineInput(D("100.00"), D("18"))],
            discount_amount=D("40.00"),  # 30 + 10
            service_charge_amount=D("18.00"),  # on 270/90 → 13.50 + 4.50
        )
        a, b = bill.lines
        self.assertEqual((a.discount_share, b.discount_share), (D("30.00"), D("10.00")))
        self.assertEqual((a.service_share, b.service_share), (D("13.50"), D("4.50")))
        self.assertEqual(a.taxable_value, D("283.50"))
        self.assertEqual(b.taxable_value, D("94.50"))
        # 5% → 2.5% each: 7.0875 → 7.09 ; 18% → 9% each: 8.505 → 8.51
        self.assertEqual((a.cgst_amount, a.sgst_amount), (D("7.09"), D("7.09")))
        self.assertEqual((b.cgst_amount, b.sgst_amount), (D("8.51"), D("8.51")))
        self.assertEqual(bill.taxable_value, D("378.00"))
        self.assertEqual(bill.tax_amount, D("31.20"))
        self.assertEqual(bill.exact_total, D("409.20"))
        self.assertEqual(bill.total, D("409.00"))
        self.assertEqual(bill.round_off, D("-0.20"))
        # Totals reconcile exactly with the lines
        self.assertEqual(bill.cgst_amount + bill.sgst_amount, bill.tax_amount)

    def test_round_off_can_be_negative_and_positive(self):
        up = compute_bill(lines=[LineInput(D("99.50"), D("5"))], discount_amount=D("0"), service_charge_amount=D("0"))
        # 99.50 + 2.49 + 2.49 = 104.48 → 104.00
        self.assertEqual(up.exact_total, D("104.48"))
        self.assertEqual(up.total, D("104.00"))
        self.assertEqual(up.round_off, D("-0.48"))
        dn = compute_bill(lines=[LineInput(D("100.50"), D("5"))], discount_amount=D("0"), service_charge_amount=D("0"))
        # 100.50 + 2.51 + 2.51 = 105.52 → 106.00
        self.assertEqual(dn.total, D("106.00"))
        self.assertEqual(dn.round_off, D("0.48"))

    def test_igst_path(self):
        bill = compute_bill(
            lines=[LineInput(D("200.00"), D("5"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
            inter_state=True,
        )
        ln = bill.lines[0]
        self.assertEqual((ln.cgst_amount, ln.sgst_amount), (D("0.00"), D("0.00")))
        self.assertEqual((ln.igst_rate, ln.igst_amount), (D("5"), D("10.00")))
        self.assertEqual(bill.total, D("210.00"))

    def test_composition_collects_no_tax(self):
        bill = compute_bill(
            lines=[LineInput(D("199.50"), D("5"))],
            discount_amount=D("0"),
            service_charge_amount=D("0"),
            collect_tax=False,
        )
        self.assertEqual(bill.tax_amount, D("0.00"))
        self.assertEqual(bill.total, D("200.00"))
        self.assertEqual(bill.round_off, D("0.50"))

    def test_amount_in_words(self):
        self.assertEqual(rupees_in_words(D("1205.00")), "Rupees One Thousand Two Hundred Five Only")
        self.assertEqual(integer_in_words(12345678), "One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight")
        self.assertEqual(rupees_in_words(D("10.50")), "Rupees Ten and Fifty Paise Only")


class TaxEngineReviewTests(SimpleTestCase):
    def test_full_discount_with_fixed_service_charge_reconciles(self):
        # Review fix: 100 % off leaves no base for a service charge; header must equal
        # the sum of line shares so taxable = subtotal − discount + service charge.
        bill = compute_bill(
            lines=[LineInput(D("100.00"), D("5"))],
            discount_amount=D("100.00"),
            service_charge_amount=D("10.00"),
        )
        self.assertEqual(bill.service_charge_amount, D("0.00"))
        self.assertEqual(
            bill.taxable_value,
            bill.subtotal - bill.discount_amount + bill.service_charge_amount,
        )
        self.assertEqual(bill.total, D("0.00"))


class GstBillTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="gstcafe", name="GST Cafe", owner_email="owner@gstcafe.test", password="pass12345"
        )
        t = self.tenant
        t.legal_name = "GST Cafe Pvt Ltd"
        t.gstin = KL_GSTIN
        t.state_code = "32"
        t.fssai_license = FSSAI
        t.address_line1 = "1 MG Road"
        t.city = "Kochi"
        t.pincode = "682001"
        t.upi_vpa = "gstcafe@okaxis"
        t.upi_payee_name = "GST Cafe"
        t.bill_upi_qr = True  # superadmin switch (receipt.md § Bill looks), off by default
        t.save()
        self.user = User.objects.get(email="owner@gstcafe.test")
        self.biryani = MenuItem.objects.for_tenant(t).get(slug="chicken-biryani")  # 220
        self.tea = MenuItem.objects.create(
            tenant=t, category=self.biryani.category, name="Tea", slug="tea-x",
            base_price=D("15.00"), hsn_sac_code="996332",
        )
        self.client = APIClient()
        token = Token.objects.create(user=self.user)
        self.h = {"HTTP_X_TENANT_SLUG": "gstcafe", "HTTP_AUTHORIZATION": f"Token {token.key}"}

    def _bill(self, *items):
        inv = create_invoice(tenant=self.tenant)
        for item, qty, rate in items:
            add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=item, quantity=D(qty), tax_rate=rate)
        inv.refresh_from_db()
        return inv

    def _pay_close(self, inv):
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        return close_invoice(tenant=self.tenant, invoice=inv)

    def _receipt(self, inv):
        res = self.client.get(f"/api/v1/billing/invoices/{inv.id}/receipt/", **self.h)
        self.assertEqual(res.status_code, 200, res.data)
        return res.data["data"]

    def test_per_line_split_and_rate_summary(self):
        inv = self._bill((self.biryani, "1", D("5")), (self.tea, "3", D("18")))
        # biryani 220 → 5.50+5.50 ; tea 45 → 4.05+4.05
        self.assertEqual(inv.tax_amount, D("19.10"))
        self.assertEqual(inv.total, D("284.00"))
        self.assertEqual(inv.round_off, D("-0.10"))
        self.assertEqual(inv.document_type, Invoice.DocumentType.TAX_INVOICE)
        data = self._receipt(inv)
        self.assertEqual(data["document_title"], "BILL")
        self.assertTrue(data["is_provisional"])
        rows = {r["rate"]: r for r in data["tax_summary"]}
        self.assertEqual(rows["5"]["cgst_amount"], "5.50")
        self.assertEqual(rows["18"]["taxable_value"], "45.00")
        self.assertEqual(rows["18"]["sgst_rate"], "9")
        self.assertEqual(data["round_off"], "-0.10")
        self.assertEqual(data["amount_in_words"], "")  # receipt.md § Compact bill
        self.assertEqual(data["upi_qr"]["amount"], "284.00")
        self.assertIn("pa=gstcafe@okaxis", data["upi_qr"]["uri"])
        self.assertIn("am=284.00&cu=INR", data["upi_qr"]["uri"])

    def test_discount_and_voluntary_service_charge_allocated(self):
        inv = self._bill((self.biryani, "1", D("5")), (self.tea, "2", D("18")))
        set_invoice_pricing(
            tenant=self.tenant, invoice=inv, discount_type="fixed", discount_value=D("25"),
            service_charge_type="percent", service_charge_value=D("10"),
        )
        inv.refresh_from_db()
        lines = list(inv.lines.order_by("created_at"))
        self.assertEqual(sum(ln.taxable_value for ln in lines), inv.subtotal - inv.discount_amount + inv.service_charge_amount)
        self.assertEqual(sum(ln.line_tax for ln in lines), inv.tax_amount)
        data = self._receipt(inv)
        self.assertTrue(data["service_charge"]["applied"])
        self.assertEqual(data["service_charge"]["label"], "Service charge (voluntary)")
        # Removal is always allowed and leaves no charge behind
        set_invoice_pricing(tenant=self.tenant, invoice=inv, service_charge_type="none")
        inv.refresh_from_db()
        self.assertEqual(inv.service_charge_amount, D("0.00"))
        self.assertFalse(self._receipt(inv)["service_charge"]["applied"])

    def test_service_charge_off_by_default(self):
        inv = self._bill((self.biryani, "1", None))
        self.assertEqual(inv.service_charge_type, Invoice.ChargeType.NONE)
        self.assertEqual(inv.service_charge_amount, D("0.00"))

    def test_specified_premises_defaults_to_18(self):
        self.tenant.tax_regime = "specified_premises"
        self.tenant.save()
        self.biryani.refresh_from_db()
        inv = self._bill((self.biryani, "1", None))
        self.assertEqual(inv.lines.get().tax_rate, D("18.00"))
        self.assertEqual(inv.tax_amount, D("39.60"))

    def test_composition_bill_of_supply(self):
        self.tenant.tax_regime = "composition"
        self.tenant.save()
        inv = self._bill((self.biryani, "1", D("5")))
        self.assertEqual(inv.tax_amount, D("0.00"))
        self.assertEqual(inv.total, D("220.00"))
        self.assertEqual(inv.document_type, Invoice.DocumentType.BILL_OF_SUPPLY)
        self._pay_close(inv)
        inv.refresh_from_db()
        # Fiscal number comes from the bill-of-supply series (fiscal app, at close)
        self.assertTrue(inv.number.startswith("BS"), inv.number)
        self.assertEqual(inv.document_type, Invoice.DocumentType.BILL_OF_SUPPLY)
        data = self._receipt(inv)
        self.assertEqual(data["document_title"], "BILL")
        self.assertEqual(data["invoice_number"], inv.number)
        self.assertFalse(data["is_provisional"])
        self.assertEqual(data["tax_summary"], [])
        self.assertIsNone(data["lines"][0]["tax_rate"])
        self.assertIn("not eligible to collect tax", data["legend"])

    def test_unregistered_shop_prints_plain_bill(self):
        """Not GST registered (shop-profile.md § Regimes): no GST, no GSTIN, titled BILL."""
        self.tenant.tax_regime = "unregistered"
        self.tenant.gstin = ""
        self.tenant.prices_include_tax = True  # nothing to back out either
        self.tenant.save()
        inv = self._bill((self.biryani, "1", D("5")), (self.tea, "2", D("18")))
        self.assertEqual(inv.tax_amount, D("0.00"))
        self.assertEqual(inv.total, D("250.00"))
        self.assertEqual(inv.document_type, Invoice.DocumentType.BILL_OF_SUPPLY)
        self.assertEqual(self._receipt(inv)["document_title"], "BILL")
        self._pay_close(inv)
        inv.refresh_from_db()
        self.assertEqual(inv.supplier_snapshot["tax_regime"], "unregistered")
        self.assertEqual(inv.supplier_snapshot["gstin"], "")
        data = self._receipt(inv)
        self.assertEqual(data["document_title"], "BILL")
        self.assertEqual(data["document_type"], "bill_of_supply")  # agents hide GST rows on it
        self.assertEqual(data["supplier"]["gstin"], "")
        self.assertEqual(data["supplier"]["tax_regime"], "unregistered")
        self.assertEqual(data["tax_summary"], [])
        self.assertEqual(data["tax_amount"], "0.00")
        self.assertIsNone(data["lines"][0]["tax_rate"])
        self.assertFalse(data["prices_include_tax"])
        self.assertEqual(data["legend"], "")

    def test_unregistered_never_prints_a_branch_gstin(self):
        """Belt and braces: even a GSTIN saved before the switch stays off the bill."""
        branch = ensure_default_branch(tenant=self.tenant)
        Branch.objects.filter(pk=branch.pk).update(gstin=KL_GSTIN)
        Tenant.objects.filter(pk=self.tenant.pk).update(tax_regime="unregistered")
        self.tenant.refresh_from_db()
        branch.refresh_from_db()
        self.assertEqual(resolve_supplier(self.tenant, branch)["gstin"], "")

    def test_other_state_buyer_gstin_keeps_cgst_sgst(self):
        """IGST Act §12(4): restaurant service is supplied at the outlet."""
        inv = self._bill((self.biryani, "1", D("5")))
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/buyer/",
            {"buyer_name": "Acme Ltd", "buyer_gstin": KA_GSTIN.lower(), "buyer_address": "Bengaluru"},
            format="json", **self.h,
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["place_of_supply_state"], "")
        self.assertEqual(res.data["data"]["buyer_gstin"], KA_GSTIN)
        self.assertEqual(res.data["data"]["igst_amount"], "0.00")
        ln = inv.lines.get()
        self.assertEqual(ln.igst_amount, D("0.00"))
        self.assertEqual(ln.cgst_amount + ln.sgst_amount, D("11.00"))
        data = self._receipt(inv)
        self.assertFalse(data["inter_state"])
        self.assertEqual(data["buyer"]["gstin"], KA_GSTIN)
        self.assertEqual(data["place_of_supply"]["state_code"], "32")
        # Clearing an explicit override goes back to the outlet's state.
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/buyer/",
            {"place_of_supply_state": "29"}, format="json", **self.h,
        )
        self.assertEqual(res.data["data"]["igst_amount"], "11.00")
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/buyer/",
            {"place_of_supply_state": ""}, format="json", **self.h,
        )
        self.assertEqual(res.data["data"]["igst_amount"], "0.00")

    def test_explicit_place_of_supply_switches_to_igst(self):
        """Service performed in another state (e.g. outdoor catering) → IGST."""
        inv = self._bill((self.biryani, "1", D("5")))
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/buyer/",
            {
                "buyer_name": "Acme Ltd",
                "buyer_gstin": KA_GSTIN.lower(),
                "buyer_address": "Bengaluru",
                "place_of_supply_state": "29",
            },
            format="json", **self.h,
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["place_of_supply_state"], "29")
        self.assertEqual(res.data["data"]["buyer_gstin"], KA_GSTIN)
        self.assertEqual(res.data["data"]["igst_amount"], "11.00")
        ln = inv.lines.get()
        self.assertEqual((ln.igst_amount, ln.cgst_amount), (D("11.00"), D("0.00")))
        data = self._receipt(inv)
        self.assertTrue(data["inter_state"])
        self.assertEqual(data["buyer"]["name"], "Acme Ltd")
        self.assertEqual(data["place_of_supply"]["state_name"], "Karnataka")

    def test_buyer_rejects_bad_gstin_and_cross_tenant(self):
        inv = self._bill((self.biryani, "1", D("5")))
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/buyer/", {"buyer_gstin": "32ABCDE1234F1Z8"}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("buyer_gstin", res.data["error"]["details"])
        other = provision_trial_tenant(slug="othercafe", name="Other", owner_email="o@other.test", password="pass12345")
        other_inv = create_invoice(tenant=other)
        res = self.client.post(
            f"/api/v1/billing/invoices/{other_inv.id}/buyer/", {"buyer_name": "X"}, format="json", **self.h
        )
        self.assertEqual(res.status_code, 404)

    def test_regime_switch_before_close_sets_document_type(self):
        """Bill opened while regular, shop switches to composition → closes as BS…."""
        inv = self._bill((self.biryani, "1", D("5")))
        self.assertEqual(inv.document_type, Invoice.DocumentType.TAX_INVOICE)
        self.tenant.tax_regime = "composition"
        self.tenant.save()
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=D("220.00"))
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        self.assertEqual(inv.document_type, Invoice.DocumentType.BILL_OF_SUPPLY)
        self.assertTrue(inv.number.startswith("BS"), inv.number)
        self.assertEqual(inv.supplier_snapshot["tax_regime"], "composition")

    def test_snapshot_is_immutable_after_close(self):
        inv = self._bill((self.biryani, "1", D("5")))
        self._pay_close(inv)
        inv.refresh_from_db()
        self.assertEqual(inv.supplier_snapshot["gstin"], KL_GSTIN)
        self.assertEqual(inv.place_of_supply_state, "32")
        self.assertEqual(inv.lines.get().hsn_sac_code, "996331")
        before = self._receipt(inv)
        # Shop edits its profile after the bill was closed
        self.tenant.legal_name = "Renamed Pvt Ltd"
        self.tenant.fssai_license = "99999999999999"
        self.tenant.tax_regime = "composition"
        self.tenant.address_line1 = "New address"
        self.tenant.bill_footer = "New footer"
        self.tenant.save()
        after = self._receipt(inv)
        self.assertEqual(after["supplier"], before["supplier"])
        self.assertEqual(after["supplier"]["legal_name"], "GST Cafe Pvt Ltd")
        self.assertEqual(after["fssai_line"], f"FSSAI Lic. No. {FSSAI}")
        self.assertEqual(after["document_title"], "BILL")
        self.assertEqual(after["footer"], before["footer"])
        self.assertIsNone(after["upi_qr"])  # closed bill → no pay QR
        self.assertFalse(after["is_duplicate"])  # viewing never claims the original

    def test_duplicate_flag_from_reprint_count(self):
        inv = self._bill((self.biryani, "1", D("5")))
        self._pay_close(inv)
        Invoice.objects.filter(pk=inv.pk).update(reprint_count=1)
        self.assertTrue(self._receipt(inv)["is_duplicate"])

    def test_buyer_service_refuses_closed_invoice(self):
        inv = self._bill((self.biryani, "1", D("5")))
        self._pay_close(inv)
        with self.assertRaises(ValueError):
            set_buyer_details(tenant=self.tenant, invoice=inv, data={"buyer_name": "Late"})

    def test_stale_open_invoice_cannot_get_line_or_pricing_after_close(self):
        # Review fix: add_invoice_line / set_invoice_pricing re-read the row under lock,
        # so a caller holding a stale OPEN copy cannot mutate a bill closed meanwhile.
        from apps.billing.locking import InvoiceNotOpen

        inv = self._bill((self.biryani, "1", D("5")))
        stale = Invoice.objects.get(pk=inv.pk)
        self._pay_close(inv)
        self.assertEqual(stale.status, Invoice.Status.OPEN)
        with self.assertRaises(InvoiceNotOpen):
            add_invoice_line(
                tenant=self.tenant, invoice=stale, menu_item=self.tea, quantity=D("1"), tax_rate=D("5")
            )
        with self.assertRaises(InvoiceNotOpen):
            set_invoice_pricing(
                tenant=self.tenant, invoice=stale, discount_type="percent", discount_value=D("10")
            )
        inv.refresh_from_db()
        self.assertEqual(inv.lines.count(), 1)
        self.assertEqual(inv.discount_amount, D("0.00"))
