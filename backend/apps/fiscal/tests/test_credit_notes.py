from __future__ import annotations

from decimal import Decimal

from django.test import TestCase

from apps.audit.models import AuditLog
from apps.billing.services import financial_year_label
from apps.core.approvals import Approval
from apps.core.services import provision_trial_tenant
from apps.fiscal.models import CreditNote
from apps.fiscal.numbering import tenant_local_today
from apps.fiscal.services import CreditNoteError, create_credit_note
from apps.fiscal.tests.base import FiscalFixture
from apps.printjobs.models import PrintJob


class CreditNoteServiceTests(FiscalFixture, TestCase):
    def setUp(self):
        self.make_shop()
        self.fy = financial_year_label(on=tenant_local_today(self.tenant))
        self.inv = self.closed_bill(qty="2")  # 2 × 220 + 5% = 462.00
        self.line = self.inv.lines.get()

    def _note(self, **kw):
        defaults = dict(
            tenant=self.tenant, invoice=self.inv, reason_code="returned", refund_method="cash"
        )
        defaults.update(kw)
        return create_credit_note(**defaults)

    def test_full_credit_reverses_everything(self):
        note = self._note(mode="full")
        self.assertEqual(note.number, f"CN{self.fy}-0001")
        self.assertEqual(note.total, self.inv.total)
        self.assertEqual(note.taxable_total, Decimal("440.00"))
        self.assertEqual(note.cgst_total + note.sgst_total, Decimal("22.00"))
        self.assertEqual(note.original_invoice_number, self.inv.number)
        with self.assertRaises(CreditNoteError):
            self._note(mode="full")

    def test_partial_lines_then_remainder(self):
        n1 = self._note(mode="lines", lines=[{"invoice_line_id": self.line.id, "quantity": "1"}])
        self.assertEqual(n1.total, Decimal("231.00"))
        with self.assertRaises(CreditNoteError):
            self._note(mode="lines", lines=[{"invoice_line_id": self.line.id, "quantity": "2"}])
        n2 = self._note(mode="lines", lines=[{"invoice_line_id": self.line.id, "quantity": "1"}])
        self.assertEqual(n1.total + n2.total, self.inv.total)
        self.assertEqual(n2.number, f"CN{self.fy}-0002")

    def _odd_bill(self, price: str, rate: str):
        from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
        from apps.catalog.models import MenuItem

        item = MenuItem.objects.create(
            tenant=self.tenant, category=self.biryani.category, name=f"Odd {price}",
            slug=f"odd-{price.replace('.', '-')}", base_price=Decimal(price),
        )
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=item, quantity=Decimal("2"),
                         tax_rate=Decimal(rate))
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        return inv

    def test_line_slices_carry_round_off_on_last_slice(self):
        # Review fix: crediting every line slice-by-slice must refund exactly the bill
        # total, whichever way the bill was rounded.
        for price, rate, sign in (("99.50", "5", 1), ("52.20", "0", -1)):
            with self.subTest(price=price):
                inv = self._odd_bill(price, rate)
                self.assertEqual((inv.round_off > 0) - (inv.round_off < 0), sign)
                line = inv.lines.get()
                body = dict(tenant=self.tenant, invoice=inv, reason_code="returned",
                            refund_method="cash", mode="lines")
                n1 = create_credit_note(lines=[{"invoice_line_id": line.id, "quantity": "1"}], **body)
                n2 = create_credit_note(lines=[{"invoice_line_id": line.id, "quantity": "1"}], **body)
                self.assertEqual(n1.total + n2.total, inv.total)
                self.assertEqual(n2.round_off, inv.round_off)

    def test_amount_mode_capped(self):
        note = self._note(mode="amount", amount=Decimal("100.00"), reason_code="overcharge")
        self.assertEqual(note.total, Decimal("100.00"))
        self.assertGreater(note.tax_total, 0)
        with self.assertRaises(CreditNoteError):
            self._note(mode="amount", amount=Decimal("400.00"))
        rest = self._note(mode="full")
        self.assertEqual(rest.total, self.inv.total - Decimal("100.00"))

    def test_other_reason_needs_note_and_open_bill_rejected(self):
        with self.assertRaises(CreditNoteError):
            self._note(mode="full", reason_code="other")
        open_inv = self.open_bill()
        from apps.billing.locking import InvoiceNotClosed

        with self.assertRaises(InvoiceNotClosed):
            self._note(mode="full", invoice=open_inv)

    def test_restock_puts_nothing_back(self):
        """Sales no longer take stock out (production-vs-sales.md), so a return adds none."""
        self.chicken.refresh_from_db()
        before = self.chicken.qty_on_hand
        self._note(
            mode="lines", restock=True,
            lines=[{"invoice_line_id": self.line.id, "quantity": "1"}],
        )
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, before)


class CreditNoteApiTests(FiscalFixture, TestCase):
    def setUp(self):
        self.make_shop()
        self.inv = self.closed_bill(qty="2")
        self.line = self.inv.lines.get()
        self.url = f"/api/v1/billing/invoices/{self.inv.id}/credit-notes/"
        self.body = {
            "mode": "lines",
            "lines": [{"invoice_line_id": str(self.line.id), "quantity": "1"}],
            "reason_code": "quality",
            "refund_method": "upi",
        }

    def test_cashier_needs_refund_approval_then_audited(self):
        c = self.client_for(self.cashier)
        res = c.post(self.url, self.body, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        self.assertFalse(CreditNote.objects.exists())

        token = self.approval(
            Approval.REFUND, self.cashier, object_type="Invoice", object_id=str(self.inv.id),
            amount=Decimal("231.00"),
        )
        res = c.post(
            self.url, {**self.body, "idempotency_key": "cn-1"}, format="json",
            HTTP_X_MANAGER_APPROVAL=token,
        )
        self.assertEqual(res.status_code, 201, res.data)
        note_id = res.data["data"]["id"]
        self.assertEqual(str(res.data["data"]["approved_by"]), str(self.owner.id))
        log = AuditLog.objects.get(tenant=self.tenant, action="invoice.refund")
        self.assertEqual(log.object_id, str(note_id))

        # Retry with the same key → same note, no new PIN needed.
        res = c.post(self.url, {**self.body, "idempotency_key": "cn-1"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(str(res.data["data"]["id"]), str(note_id))
        self.assertEqual(CreditNote.objects.count(), 1)

        detail = c.get(self.url)
        self.assertEqual(detail.data["data"]["remaining_total"], "231.00")

    def test_waiter_cannot_refund_and_open_bill_409(self):
        self.assertEqual(
            self.client_for(self.waiter).post(self.url, self.body, format="json").status_code, 403
        )
        open_inv = self.open_bill()
        res = self.client_for(self.owner).post(
            f"/api/v1/billing/invoices/{open_inv.id}/credit-notes/", self.body, format="json"
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "invoice_not_closed")

    def test_list_detail_receipt_and_day_report(self):
        c = self.client_for(self.owner)
        res = c.post(self.url, {**self.body, "refund_method": "cash"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        nid = res.data["data"]["id"]

        lst = c.get("/api/v1/billing/credit-notes/")
        self.assertEqual(lst.data["meta"]["count"], 1)
        self.assertEqual(c.get(f"/api/v1/billing/credit-notes/{nid}/").status_code, 200)

        rec = c.get(f"/api/v1/billing/credit-notes/{nid}/receipt/").data["data"]
        self.assertEqual(rec["document_title"], "CREDIT NOTE")
        self.assertEqual(rec["original_invoice_number"], self.inv.number)
        self.assertEqual(rec["total"], "231.00")
        self.assertEqual(rec["tax_summary"][0]["rate_percent"], "5")
        self.assertEqual(rec["reason_label"], "Quality complaint")
        # Same supplier block as the invoice (incl. phone) + place of supply.
        self.inv.refresh_from_db()
        snap = self.inv.supplier_snapshot
        for key in ("legal_name", "gstin", "phone", "state_code", "address_lines"):
            self.assertIn(key, rec["supplier"])
        self.assertEqual(rec["supplier"]["phone"], snap.get("phone") or self.tenant.phone or "")
        pos = self.inv.place_of_supply_state or rec["supplier"]["state_code"]
        self.assertEqual((rec["place_of_supply"] or {}).get("state_code"), pos or None)
        self.assertFalse(rec["inter_state"])

        day = c.get("/api/v1/reporting/day/").data["data"]
        self.assertEqual(day["credit_notes_total"], "231.00")
        self.assertEqual(day["refunds_by_method"]["cash"], "231.00")
        self.assertEqual(
            Decimal(day["net_sales_total"]), Decimal(day["sales_total"]) - Decimal("231.00")
        )

    def test_cross_tenant_credit_note_access(self):
        note = create_credit_note(
            tenant=self.tenant, invoice=self.inv, mode="full", reason_code="returned",
            refund_method="none",
        )
        other = provision_trial_tenant(
            slug="cnother", name="Other", owner_email="o@cnother.test", password="pass12345"
        )
        from apps.core.models import User
        from rest_framework.authtoken.models import Token
        from rest_framework.test import APIClient

        owner_b = User.objects.get(email="o@cnother.test")
        c = APIClient()
        c.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=owner_b).key}",
            HTTP_X_TENANT_SLUG=other.slug,
        )
        self.assertEqual(c.get(f"/api/v1/billing/credit-notes/{note.id}/").status_code, 404)
        self.assertEqual(c.get(f"/api/v1/billing/credit-notes/{note.id}/receipt/").status_code, 404)
        self.assertEqual(c.post(self.url, self.body, format="json").status_code, 404)
        self.assertEqual(c.get("/api/v1/billing/credit-notes/").data["meta"]["count"], 0)


class ReprintTests(FiscalFixture, TestCase):
    def setUp(self):
        self.make_shop()
        self.inv = self.closed_bill()
        self.url = f"/api/v1/billing/invoices/{self.inv.id}/reprint/"

    def test_cashier_reprint_needs_pin_marks_duplicate_and_enqueues(self):
        c = self.client_for(self.cashier)
        self.assertEqual(c.post(self.url, {}, format="json").status_code, 403)
        jobs_before = PrintJob.objects.filter(invoice=self.inv).count()
        res = c.post(
            self.url, {}, format="json",
            HTTP_X_MANAGER_APPROVAL=self.approval(
                Approval.REPRINT, self.cashier, object_type="Invoice", object_id=str(self.inv.id)
            ),
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["meta"]["reprint_count"], 1)
        self.assertTrue(res.data["data"]["is_duplicate"])
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.reprint_count, 1)
        self.assertEqual(PrintJob.objects.filter(invoice=self.inv).count(), jobs_before + 1)
        self.assertTrue(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.reprint").exists()
        )

    def test_open_bill_cannot_be_reprinted(self):
        open_inv = self.open_bill()
        res = self.client_for(self.owner).post(
            f"/api/v1/billing/invoices/{open_inv.id}/reprint/", {}, format="json"
        )
        self.assertEqual(res.status_code, 409)


class CreditNoteSupplierBlockTests(FiscalFixture, TestCase):
    """The credit note carries the invoice's supplier block (phone) and place of supply."""

    slug = "cnsupplier"

    def test_receipt_has_phone_and_place_of_supply(self):
        from apps.fiscal.receipt import build_credit_note_receipt

        self.make_shop()
        self.tenant.state_code = "32"
        self.tenant.phone = "+91 98470 12345"
        self.tenant.save(update_fields=["state_code", "phone"])
        inv = self.closed_bill()
        note = create_credit_note(
            tenant=self.tenant, invoice=inv, mode="full", reason_code="returned",
            refund_method="none",
        )
        self.tenant.phone = "000"  # later profile edits never change the printed note
        self.tenant.save(update_fields=["phone"])
        rec = build_credit_note_receipt(note)
        self.assertEqual(rec["supplier"]["phone"], "+91 98470 12345")
        self.assertEqual(rec["supplier"]["state_name"], "Kerala")
        self.assertEqual(rec["place_of_supply"], {"state_code": "32", "state_name": "Kerala"})
        self.assertFalse(rec["inter_state"])
