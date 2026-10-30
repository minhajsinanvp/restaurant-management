"""Counter quick bill: ``POST /api/v1/orders/quick-sale/`` — docs/v2/types/quick-bill.md.

One call makes the order (+ kitchen, bill, payment, close). Any error saves nothing.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, Payment
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.core.models import PlanFeature, TaxProfile, Tenant, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order, OrderLine, TokenSequence
from apps.printjobs.models import PrintJob
from apps.printjobs.services import (
    ack_print_job,
    agent_issued_bill_original,
    claim_bill_original_from_agents,
    retry_print_jobs,
    update_branch_print_settings,
)

D = Decimal
URL = "/api/v1/orders/quick-sale/"
KL_GSTIN = "32ABCDE1234F1Z9"  # Kerala, valid check digit


def ack_pre_bills(tenant, status=PrintJob.Status.PRINTED) -> list:
    """The print app answers every pre-bill slip still on its way (``printed`` sets the
    bill's pre-bill marker, quick-bill.md § Printing when a bill is paid)."""
    jobs = PrintJob.objects.for_tenant(tenant).filter(
        kind=PrintJob.Kind.BILL,
        status__in=(PrintJob.Status.PENDING, PrintJob.Status.PRINTING),
        payload__is_provisional=True,
    )
    return [ack_print_job(tenant=tenant, job=job, status=status) for job in jobs.order_by("created_at")]


class QuickSaleFixture:
    slug = "qbcafe"

    @classmethod
    def make_shop(cls, slug: str) -> dict:
        tenant = provision_trial_tenant(
            slug=slug,
            name=f"{slug} cafe",
            owner_email=f"owner@{slug}.test",
            password="pass12345",
            # Counter shop: no kitchen screen. GST, bill history and tables on (server-gated
            # since module switches slice 3, plan-modules.md).
            features={
                "billing.pos", "hardware.print", "settings.tax", "billing.bills", "tables.floor",
            },
        )
        # Bills print; no KOTs (a counter shop with no kitchen) unless a test turns them on.
        Tenant.objects.filter(pk=tenant.pk).update(print_kot_on_send=False)
        tenant.refresh_from_db()
        category = Category.objects.for_tenant(tenant).order_by("sort_order").first()
        gst5 = TaxProfile.objects.for_tenant(tenant).get(code="gst_5")
        gst18 = TaxProfile.objects.for_tenant(tenant).get(code="gst_18")
        return {
            "tenant": tenant,
            "owner": User.objects.get(email=f"owner@{slug}.test"),
            "cashier": User.objects.create_user(
                tenant=tenant, login_name="qbcash", password="pass12345", role=User.Role.CASHIER
            ),
            "waiter": User.objects.create_user(
                tenant=tenant, login_name="qbwait", password="pass12345", role=User.Role.WAITER
            ),
            "tea": create_menu_item(
                tenant=tenant, category=category, name="QB Tea", base_price=D("12.00"),
                tax_profile=gst5,
            ),
            "puff": create_menu_item(
                tenant=tenant, category=category, name="QB Puff", base_price=D("25.00"),
                tax_profile=gst18, packing_charge=D("5.00"),
            ),
        }

    @classmethod
    def setUpTestData(cls):
        shop = cls.make_shop(cls.slug)
        for key, value in shop.items():
            setattr(cls, key, value)
        cls.other = cls.make_shop(f"{cls.slug}o")

    def setUp(self):
        self.tenant.refresh_from_db()

    # --- helpers -----------------------------------------------------------------

    def client_for(self, user: User) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}",
            HTTP_X_TENANT_SLUG=user.tenant.slug,
        )
        return client

    def sale(self, action="pay", *, user=None, lines=None, expect=201, headers=None, **body):
        if lines is None:
            lines = [
                {"menu_item_id": str(self.tea.id), "quantity": "3"},
                {"menu_item_id": str(self.puff.id), "quantity": "1"},
            ]
        payload = {"action": action, "lines": lines, **body}
        if action == "pay" and "payment" not in body:
            payload["payment"] = {"method": "cash"}
        res = self.client_for(user or self.cashier).post(
            URL, payload, format="json", **(headers or {})
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def set_flags(self, **fields):
        Tenant.objects.filter(pk=self.tenant.pk).update(**fields)
        self.tenant.refresh_from_db()

    def set_feature(self, key: str, enabled: bool):
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan, feature_key=key, defaults={"enabled": enabled}
        )

    def jobs(self, kind):
        return list(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=kind).order_by("created_at")
        )

    def app_prints_pre_bills(self, status=PrintJob.Status.PRINTED):
        ack_pre_bills(self.tenant, status)

    def assert_nothing_saved(self):
        self.assertFalse(Order.objects.for_tenant(self.tenant).exists())
        self.assertFalse(OrderLine.objects.for_tenant(self.tenant).exists())
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exists())
        self.assertFalse(
            AuditLog.objects.filter(tenant=self.tenant, action__startswith="invoice.").exists()
        )
        # The day's token counter was rolled back with the order (no gap, no row).
        self.assertFalse(
            TokenSequence.objects.filter(tenant=self.tenant, last_value__gt=0).exists()
        )


class QuickSalePayTests(QuickSaleFixture, TestCase):
    slug = "qbpay"

    def test_pay_bills_pays_closes_and_prints(self):
        cu = str(uuid.uuid4())
        res = self.sale("pay", client_uuid=cu, expected_total="67.00")
        data = res.data["data"]
        order, invoice = data["order"], data["invoice"]
        self.assertIs(res.data["meta"]["replayed"], False)
        # Order: counter takeaway, token, not a parcel, taken by the cashier, billed.
        self.assertEqual(order["status"], Order.Status.BILLED)
        self.assertEqual(order["table_label"], "Counter")
        self.assertIsNone(order["table"])
        self.assertEqual(order["token_number"], 1)
        self.assertEqual(order["token_label"], "Token 1")
        self.assertIs(order["is_parcel"], False)
        self.assertEqual(order["client_uuid"], cu)
        self.assertEqual(order["taken_by"]["id"], str(self.cashier.id))
        self.assertEqual(str(order["invoice"]), invoice["id"])
        # No kitchen in this shop: lines are billed but never fired, no KOT.
        self.assertEqual({ln["status"] for ln in order["lines"]}, {OrderLine.Status.PENDING})
        self.assertEqual(self.jobs(PrintJob.Kind.KOT), [])
        # Bill: closed with a fiscal number, paid in full.
        self.assertEqual(invoice["status"], Invoice.Status.CLOSED)
        self.assertFalse(invoice["number"].startswith("OPEN-"), invoice["number"])
        self.assertEqual(invoice["client_uuid"], cu)
        self.assertEqual((invoice["total"], invoice["amount_paid"], invoice["amount_due"]),
                         ("67.00", "67.00", "0.00"))
        self.assertEqual(invoice["currency_code"], "INR")
        inv = Invoice.objects.get(pk=invoice["id"])
        self.assertTrue(inv.financial_year)
        self.assertIsNotNone(inv.closed_at)
        (payment,) = Payment.objects.for_tenant(self.tenant)
        self.assertEqual((payment.method, payment.amount, payment.idempotency_key),
                         ("cash", D("67.00"), f"qs:{cu}"))
        self.assertEqual(payment.received_by_id, self.cashier.id)
        # Same audits as …/payments/ + …/close/.
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.payment").count(), 1
        )
        close_audit = AuditLog.objects.get(tenant=self.tenant, action="invoice.close")
        self.assertEqual(close_audit.payload["number"], inv.number)
        # The closed bill prints as the ORIGINAL tax invoice.
        (bill_job,) = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual(bill_job.invoice_id, inv.id)
        self.assertEqual(bill_job.order_id, inv.orders.get().id)
        self.assertFalse(bill_job.payload["is_duplicate"])
        self.assertFalse(bill_job.payload["is_provisional"])
        self.assertEqual(bill_job.payload["invoice_number"], inv.number)
        self.assertEqual(bill_job.payload["token_number"], 1)

    def test_pay_without_client_uuid_uses_invoice_payment_key(self):
        res = self.sale("pay", payment={"method": "upi", "reference": "UTR123456"})
        invoice = res.data["data"]["invoice"]
        payment = Payment.objects.get(invoice_id=invoice["id"])
        self.assertEqual(payment.idempotency_key, f"qs:{invoice['id']}")
        self.assertEqual((payment.method, payment.reference), ("upi", "UTR123456"))
        self.assertIsNone(Invoice.objects.get(pk=invoice["id"]).client_uuid)

    def test_kot_prints_when_kot_printing_is_on(self):
        self.set_flags(print_kot_on_send=True)
        res = self.sale("pay")
        order = res.data["data"]["order"]
        self.assertEqual({ln["status"] for ln in order["lines"]}, {OrderLine.Status.PREPARING})
        (kot,) = self.jobs(PrintJob.Kind.KOT)
        self.assertEqual(str(kot.order_id), order["id"])
        # Pay-first café: the bill is closed, the kitchen still has the ticket (kds.md).
        self.assertEqual(order["status"], Order.Status.BILLED)
        self.assertEqual(res.data["data"]["invoice"]["status"], Invoice.Status.CLOSED)

    def test_kitchen_screen_gets_the_lines_without_a_kot(self):
        self.set_feature("orders.kds", True)
        res = self.sale("pay")
        order = res.data["data"]["order"]
        self.assertEqual({ln["status"] for ln in order["lines"]}, {OrderLine.Status.PREPARING})
        self.assertEqual(self.jobs(PrintJob.Kind.KOT), [])
        kds = self.client_for(self.owner).get("/api/v1/orders/kds/")
        self.assertIn(order["id"], [o["id"] for o in kds.data["data"]])

    def test_cash_opens_the_drawer_upi_does_not(self):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)
        self.sale("pay", payment={"method": "upi"})
        self.assertEqual(self.jobs(PrintJob.Kind.DRAWER_KICK), [])
        res = self.sale("pay")
        (kick,) = self.jobs(PrintJob.Kind.DRAWER_KICK)
        self.assertEqual(str(kick.invoice_id), res.data["data"]["invoice"]["id"])
        self.assertEqual(kick.payload["amount"], "67.00")

    def test_parcel_charges_packing_when_the_shop_has_it(self):
        self.set_flags(packing_charge_enabled=True)
        # Default: a counter sale is not a parcel, even though it has no table.
        plain = self.sale("pay").data["data"]
        self.assertIs(plain["order"]["is_parcel"], False)
        self.assertEqual(plain["invoice"]["packing_charge_amount"], "0.00")
        parcel = self.sale("pay", is_parcel=True, table_label="Parcel · Ali").data["data"]
        self.assertIs(parcel["order"]["is_parcel"], True)
        self.assertEqual(parcel["order"]["table_label"], "Parcel · Ali")
        self.assertIs(parcel["invoice"]["packing_applied"], True)
        # Puff packing 5.00 at 18 %: 30.00 + 2.70 + 2.70 = 35.40; tea 37.80 → 73.20 → 73.00.
        self.assertEqual(parcel["invoice"]["packing_charge_amount"], "5.00")
        self.assertEqual(parcel["invoice"]["total"], "73.00")

    def test_zero_total_sale_closes_without_a_payment(self):
        category = Category.objects.for_tenant(self.tenant).first()
        water = create_menu_item(
            tenant=self.tenant, category=category, name="QB Water", base_price=D("0.00")
        )
        res = self.sale("pay", lines=[{"menu_item_id": str(water.id), "quantity": "2"}],
                        expected_total="0.00")
        invoice = res.data["data"]["invoice"]
        self.assertEqual((invoice["status"], invoice["total"]), (Invoice.Status.CLOSED, "0.00"))
        self.assertFalse(invoice["number"].startswith("OPEN-"))
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())
        self.assertEqual(res.data["data"]["order"]["status"], Order.Status.BILLED)

    def test_variant_modifiers_and_kitchen_note_like_the_ticket(self):
        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        variant = biryani.variants.order_by("sort_order").first()
        self.assertIsNotNone(variant)
        res = self.sale(
            "hold",
            lines=[{
                "menu_item_id": str(biryani.id),
                "variant_id": str(variant.id),
                "quantity": "1",
                "kitchen_note": "  less   spicy ",
            }],
        )
        (line,) = res.data["data"]["order"]["lines"]
        self.assertEqual(str(line["variant"]), str(variant.id))
        self.assertEqual(D(line["unit_price"]), variant.price)
        self.assertEqual(line["kitchen_note"], "less spicy")


class QuickSaleBillLaterTests(QuickSaleFixture, TestCase):
    slug = "qbbill"

    def setUp(self):
        super().setUp()
        self.set_flags(upi_vpa="qbbill@okaxis", bill_upi_qr=True, print_copies={"bill": 2})

    def test_bill_leaves_it_open_and_prints_a_pre_bill(self):
        res = self.sale("bill", client_uuid=str(uuid.uuid4()), expected_total="67.00")
        data = res.data["data"]
        invoice = data["invoice"]
        self.assertEqual(invoice["status"], Invoice.Status.OPEN)
        self.assertTrue(invoice["number"].startswith("OPEN-"))
        self.assertEqual((invoice["total"], invoice["amount_due"]), ("67.00", "67.00"))
        self.assertNotEqual(data["order"]["status"], Order.Status.BILLED)
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())
        self.assertFalse(
            AuditLog.objects.filter(
                tenant=self.tenant, action__in=["invoice.payment", "invoice.close"]
            ).exists()
        )
        (job,) = self.jobs(PrintJob.Kind.BILL)
        # Linked to the order, never to the invoice: it can't be the bill's original.
        self.assertIsNone(job.invoice_id)
        self.assertEqual(str(job.order_id), data["order"]["id"])
        self.assertEqual(job.payload["document_title"], "BILL")
        self.assertIs(job.payload["is_provisional"], True)
        self.assertIs(job.payload["is_duplicate"], False)
        self.assertEqual(job.payload["upi_qr"]["amount"], "67.00")
        self.assertEqual(job.payload["upi_qr"]["vpa"], "qbbill@okaxis")
        self.assertEqual(job.payload["token_number"], 1)
        self.assertNotIn("copies", job.payload)  # one slip, never ORIGINAL/DUPLICATE copies
        # The POS follows this slip to printed / failed (quick-bill.md § Pre-bill slip).
        self.assertEqual(res.data["meta"]["pre_bill_job_id"], str(job.id))

    def test_pay_later_bill_is_kept_even_when_its_slip_never_printed(self):
        """quick-bill.md § Leaving an open bill: the guest walked off with a pay-later bill, so
        discarding it needs the manager PIN although no print app took the slip."""
        data = self.sale("bill", client_uuid=str(uuid.uuid4())).data["data"]
        self.assertIs(data["invoice"]["pay_later"], True)
        PrintJob.objects.for_tenant(self.tenant).update(
            queued_at=timezone.now() - timedelta(minutes=5)
        )  # printer offline: the slip timed out
        url = f"/api/v1/billing/invoices/{data['invoice']['id']}/discard/"
        res = self.client_for(self.cashier).post(url, {}, format="json")
        self.assertEqual(res.status_code, 403, res.content)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        inv = Invoice.objects.get(pk=data["invoice"]["id"])
        self.assertEqual(inv.status, Invoice.Status.OPEN)
        self.assertIsNone(inv.pre_bill_printed_at)
        # Discard bill on purpose still works for a manager (or with a manager's PIN).
        res = self.client_for(self.owner).post(url, {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["status"], Invoice.Status.VOID)

    def test_paid_sale_and_ticket_bill_are_not_pay_later(self):
        from apps.orders.services import create_invoice_from_order

        paid = self.sale("pay").data["data"]["invoice"]
        self.assertIs(paid["pay_later"], False)
        held = Order.objects.get(pk=self.sale("hold").data["data"]["order"]["id"])
        create_invoice_from_order(tenant=self.tenant, order=held)  # the ticket's Print bill / Cash
        held.refresh_from_db()
        self.assertFalse(held.invoice.pay_later)

    def test_no_pre_bill_when_bill_printing_is_off(self):
        self.set_flags(print_bill_on_close=False)
        res = self.sale("bill")
        self.assertEqual(self.jobs(PrintJob.Kind.BILL), [])
        self.assertIsNone(res.data["meta"]["pre_bill_job_id"])

    def test_pay_and_replay_name_no_pre_bill_slip(self):
        key = str(uuid.uuid4())
        self.assertIsNone(self.sale("pay").data["meta"]["pre_bill_job_id"])
        self.sale("bill", client_uuid=key)
        replay = self.sale("bill", client_uuid=key, expect=200)
        self.assertIs(replay.data["meta"]["replayed"], True)
        self.assertIsNone(replay.data["meta"]["pre_bill_job_id"])

    def test_printed_pre_bill_does_not_make_the_tax_invoice_a_duplicate(self):
        data = self.sale("bill").data["data"]
        (pre,) = self.jobs(PrintJob.Kind.BILL)
        PrintJob.objects.filter(pk=pre.pk).update(status=PrintJob.Status.PRINTED)
        api = self.client_for(self.cashier)
        settled = api.post(
            f"/api/v1/billing/invoices/{data['invoice']['id']}/settle/",
            {"method": "upi", "expected_due": "67.00"},
            format="json",
        )
        self.assertEqual(settled.status_code, 200, settled.content)
        inv = Invoice.objects.get(pk=data["invoice"]["id"])
        self.assertEqual(inv.status, Invoice.Status.CLOSED)
        self.assertFalse(agent_issued_bill_original(tenant_id=self.tenant.id, invoice_id=inv.id))
        # The close-time BILL job is the ORIGINAL (with the shop's copies).
        tax_job = PrintJob.objects.get(invoice=inv, kind=PrintJob.Kind.BILL)
        self.assertFalse(tax_job.payload["is_duplicate"])
        self.assertFalse(tax_job.payload["is_provisional"])
        self.assertEqual(tax_job.payload["copies"], 2)
        receipt = api.get(f"/api/v1/billing/invoices/{inv.id}/receipt/").data["data"]
        self.assertFalse(receipt["is_duplicate"])
        self.assertEqual(receipt["document_title"], "BILL")
        # A browser print still claims the original (the agent job is pending).
        printed = api.post(f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json")
        self.assertTrue(printed.data["meta"]["claimed"])
        pre.refresh_from_db()
        self.assertFalse(pre.payload["is_duplicate"])  # the pre-bill job is left alone

    def test_pre_bill_payload_never_counts_even_if_linked_to_the_invoice(self):
        """Defence in depth: ``_holds_original`` / claim / retry ignore pre-bill payloads."""
        data = self.sale("bill").data["data"]
        inv = Invoice.objects.get(pk=data["invoice"]["id"])
        (pre,) = self.jobs(PrintJob.Kind.BILL)
        PrintJob.objects.filter(pk=pre.pk).update(invoice=inv, status=PrintJob.Status.PRINTED)
        self.assertFalse(agent_issued_bill_original(tenant_id=self.tenant.id, invoice_id=inv.id))
        self.assertTrue(claim_bill_original_from_agents(tenant_id=self.tenant.id, invoice_id=inv.id))
        pre.refresh_from_db()
        self.assertFalse(pre.payload["is_duplicate"])
        # A claimed-then-failed pre-bill retries as a pre-bill, not as DUPLICATE.
        from django.utils import timezone

        PrintJob.objects.filter(pk=pre.pk).update(
            status=PrintJob.Status.FAILED, claimed_at=timezone.now()
        )
        (retried,) = retry_print_jobs(tenant=self.tenant, job_ids=[pre.id])
        self.assertFalse(retried.payload["is_duplicate"])


class QuickSaleHoldAndErrorsTests(QuickSaleFixture, TestCase):
    slug = "qbhold"

    def test_hold_makes_order_and_lines_only(self):
        res = self.sale("hold", is_parcel=True)
        data = res.data["data"]
        self.assertIsNone(data["invoice"])
        self.assertEqual(data["order"]["status"], Order.Status.OPEN)
        self.assertIs(data["order"]["is_parcel"], True)
        self.assertEqual(len(data["order"]["lines"]), 2)
        self.assertEqual({ln["status"] for ln in data["order"]["lines"]}, {OrderLine.Status.PENDING})
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exists())

    def test_hold_does_not_fire_even_with_a_kitchen(self):
        self.set_flags(print_kot_on_send=True)
        self.set_feature("orders.kds", True)
        data = self.sale("hold").data["data"]
        self.assertEqual({ln["status"] for ln in data["order"]["lines"]}, {OrderLine.Status.PENDING})
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exists())

    def test_total_changed_rolls_everything_back(self):
        self.set_flags(print_kot_on_send=True)  # a KOT would have been queued too
        res = self.sale("pay", expected_total="60.00", expect=409)
        err = res.data["error"]
        self.assertEqual(err["code"], "total_changed")
        self.assertEqual(err["details"], {"total": "67.00", "expected_total": "60.00"})
        self.assert_nothing_saved()
        # The next sale still gets token 1.
        ok = self.sale("pay", expected_total="67.00")
        self.assertEqual(ok.data["data"]["order"]["token_number"], 1)

    def test_total_changed_on_bill_too(self):
        res = self.sale("bill", expected_total="66.00", expect=409)
        self.assertEqual(res.data["error"]["details"]["total"], "67.00")
        self.assert_nothing_saved()

    def test_unavailable_item_rolls_back(self):
        MenuItem.objects.filter(pk=self.puff.pk).update(is_available=False)
        res = self.sale("pay", expect=400)
        self.assertEqual(res.data["error"]["code"], "item_unavailable")
        self.assertEqual(res.data["error"]["details"], {"menu_item_id": str(self.puff.id)})
        self.assert_nothing_saved()

    def test_other_shops_item_or_variant_is_404(self):
        res = self.sale(
            "pay",
            lines=[
                {"menu_item_id": str(self.tea.id), "quantity": "1"},
                {"menu_item_id": str(self.other["tea"].id), "quantity": "1"},
            ],
            expect=404,
        )
        self.assertEqual(res.data["error"]["code"], "not_found")
        self.assertEqual(res.data["error"]["details"], {"menu_item_id": str(self.other["tea"].id)})
        other_biryani = MenuItem.objects.for_tenant(self.other["tenant"]).get(slug="chicken-biryani")
        mine = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        res = self.sale(
            "hold",
            lines=[{
                "menu_item_id": str(mine.id),
                "variant_id": str(other_biryani.variants.first().id),
                "quantity": "1",
            }],
            expect=404,
        )
        self.assertIn("variant_id", res.data["error"]["details"])
        self.assert_nothing_saved()
        self.assertFalse(Order.objects.for_tenant(self.other["tenant"]).exists())

    def test_other_shops_staff_cannot_use_this_shop(self):
        api = self.client_for(self.other["cashier"])
        api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.other['cashier'])[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        res = api.post(URL, {"action": "hold", "lines": [
            {"menu_item_id": str(self.tea.id), "quantity": "1"}]}, format="json")
        self.assertEqual(res.status_code, 403, res.content)
        self.assert_nothing_saved()

    def test_waiter_without_billing_rights_can_only_hold(self):
        self.set_flags(waiters_can_bill=False)
        for action in ("pay", "bill"):
            res = self.sale(action, user=self.waiter, expect=403)
            self.assertEqual(res.data["error"]["code"], "bill_forbidden")
        self.assert_nothing_saved()
        held = self.sale("hold", user=self.waiter)
        self.assertEqual(held.data["data"]["order"]["taken_by"]["id"], str(self.waiter.id))

    def test_waiter_with_billing_rights_can_pay(self):
        res = self.sale("pay", user=self.waiter)
        self.assertEqual(res.data["data"]["invoice"]["status"], Invoice.Status.CLOSED)

    def test_validation(self):
        tea = str(self.tea.id)
        cases = [
            ({"action": "pay", "lines": [], "payment": {"method": "cash"}}, "lines"),
            ({"action": "pay", "payment": {"method": "cash"}}, "lines"),
            ({"action": "hold", "lines": [{"menu_item_id": tea, "quantity": "1"}] * 101}, "lines"),
            ({"action": "hold", "lines": [{"menu_item_id": tea, "quantity": "0"}]}, "lines"),
            ({"action": "hold", "lines": [{"menu_item_id": tea, "quantity": "-1"}]}, "lines"),
            ({"action": "hold", "lines": [{"menu_item_id": tea, "quantity": "1000"}]}, "lines"),
            ({"action": "sell", "lines": [{"menu_item_id": tea}]}, "action"),
            ({"action": "pay", "lines": [{"menu_item_id": tea}]}, "payment"),
            ({"action": "pay", "lines": [{"menu_item_id": tea}], "payment": {"method": "cheque"}},
             "payment"),
            ({"action": "pay", "lines": [{"menu_item_id": tea}],
              "payment": {"method": "upi", "reference": "x" * 65}}, "payment"),
            ({"action": "bill", "lines": [{"menu_item_id": tea}], "payment": {"method": "cash"}},
             "payment"),
            ({"action": "hold", "lines": [{"menu_item_id": tea}], "payment": {"method": "cash"}},
             "payment"),
            ({"action": "hold", "lines": [{"menu_item_id": tea}], "table_label": "x" * 65},
             "table_label"),
        ]
        api = self.client_for(self.cashier)
        for body, field in cases:
            with self.subTest(field=field, body=str(body)[:80]):
                res = api.post(URL, body, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn(field, res.data["error"]["details"])
        self.assert_nothing_saved()
        # Exactly 100 rows and qty 999 are fine.
        ok = api.post(URL, {"action": "hold", "lines": [{"menu_item_id": tea, "quantity": "999"}] * 100},
                      format="json")
        self.assertEqual(ok.status_code, 201, ok.content)
        self.assertEqual(len(ok.data["data"]["order"]["lines"]), 100)

    def test_blank_label_becomes_counter(self):
        data = self.sale("hold", table_label="   ").data["data"]
        self.assertEqual(data["order"]["table_label"], "Counter")


class QuickSaleReplayTests(QuickSaleFixture, TestCase):
    slug = "qbreplay"

    def test_client_uuid_replay_returns_the_same_sale(self):
        cu = str(uuid.uuid4())
        first = self.sale("pay", client_uuid=cu).data["data"]
        # Offline replay later (no expected_total), even from another login and action.
        again = self.sale("pay", client_uuid=cu, user=self.owner, expect=200)
        self.assertIs(again.data["meta"]["replayed"], True)
        self.assertEqual(again.data["data"]["order"]["id"], first["order"]["id"])
        self.assertEqual(again.data["data"]["invoice"]["id"], first["invoice"]["id"])
        self.assertEqual(again.data["data"]["invoice"]["number"], first["invoice"]["number"])
        other_action = self.sale("bill", client_uuid=cu, expect=200)
        self.assertEqual(other_action.data["data"]["invoice"]["id"], first["invoice"]["id"])
        self.assertEqual(Order.objects.for_tenant(self.tenant).count(), 1)
        self.assertEqual(Invoice.objects.for_tenant(self.tenant).count(), 1)
        self.assertEqual(Payment.objects.for_tenant(self.tenant).count(), 1)
        self.assertEqual(len(self.jobs(PrintJob.Kind.BILL)), 1)
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.close").count(), 1
        )

    def test_held_sale_replays_as_held(self):
        cu = str(uuid.uuid4())
        self.sale("hold", client_uuid=cu)
        again = self.sale("hold", client_uuid=cu, expect=200)
        self.assertIsNone(again.data["data"]["invoice"])
        self.assertEqual(OrderLine.objects.for_tenant(self.tenant).count(), 2)

    def test_sale_committed_while_waiting_on_the_token_counter_is_a_replay(self):
        """``create_order`` re-checks ``client_uuid`` after the token lock and hands back the
        sale a concurrent request committed; the quick sale answers with it (no lines added)."""
        cu = str(uuid.uuid4())
        first = self.sale("hold", client_uuid=cu).data["data"]
        existing = Order.objects.get(pk=first["order"]["id"])
        with mock.patch("apps.orders.quick_sale.find_sale", return_value=None), \
                mock.patch("apps.orders.quick_sale.create_order", return_value=existing):
            res = self.sale("pay", client_uuid=cu, expect=200)
        self.assertIs(res.data["meta"]["replayed"], True)
        self.assertEqual(res.data["data"]["order"]["id"], first["order"]["id"])
        self.assertIsNone(res.data["data"]["invoice"])
        self.assertEqual(OrderLine.objects.for_tenant(self.tenant).count(), 2)
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())

    def test_unique_client_uuid_race_is_a_replay(self):
        """Shop without tokens: the second insert hits the unique (tenant, client_uuid)."""
        cu = str(uuid.uuid4())
        first = self.sale("hold", client_uuid=cu).data["data"]
        existing = Order.objects.get(pk=first["order"]["id"])
        with mock.patch("apps.orders.quick_sale.find_sale", side_effect=[None, existing]), \
                mock.patch("apps.orders.quick_sale.create_order", side_effect=IntegrityError("dup")):
            res = self.sale("pay", client_uuid=cu, expect=200)
        self.assertIs(res.data["meta"]["replayed"], True)
        self.assertEqual(res.data["data"]["order"]["id"], first["order"]["id"])
        self.assertEqual(Order.objects.for_tenant(self.tenant).count(), 1)

    def test_idempotency_key_replay(self):
        headers = {"HTTP_IDEMPOTENCY_KEY": f"qs-{uuid.uuid4()}"}
        first = self.sale("pay", headers=headers)
        again = self.sale("pay", headers=headers, expect=201)
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertIs(again.data["meta"]["replayed"], True)
        self.assertEqual(again.data["data"]["invoice"]["id"], first.data["data"]["invoice"]["id"])
        self.assertEqual(Order.objects.for_tenant(self.tenant).count(), 1)
        self.assertEqual(Payment.objects.for_tenant(self.tenant).count(), 1)

    def test_failed_attempt_with_a_key_can_be_retried(self):
        headers = {"HTTP_IDEMPOTENCY_KEY": f"qs-{uuid.uuid4()}"}
        cu = str(uuid.uuid4())
        self.sale("pay", client_uuid=cu, expected_total="1.00", headers=headers, expect=409)
        self.assert_nothing_saved()
        # Errors are never stored under the key, so the corrected retry (same key, new
        # body) runs instead of answering 409 idempotency_conflict.
        ok = self.sale("pay", client_uuid=cu, expected_total="67.00", headers=headers)
        self.assertEqual(ok.data["data"]["invoice"]["total"], "67.00")


class QuickSaleTaxTotalsTests(QuickSaleFixture, TestCase):
    """Server totals the POS estimate (``lib/pos/quickBill.ts``) must match exactly.

    Cart in every case: 3 × QB Tea 12.00 @ 5 % + 1 × QB Puff 25.00 @ 18 % (packing 5.00).
    """

    slug = "qbtax"

    def setUp(self):
        super().setUp()
        self.set_flags(gstin=KL_GSTIN, state_code="32", legal_name="QB Tax Cafe LLP")

    def test_regular_exclusive(self):
        # Tea 36.00 + CGST 0.90 + SGST 0.90 = 37.80; Puff 25.00 + 2.25 + 2.25 = 29.50.
        # Exact 67.30 → total 67.00, round_off −0.30; tax 6.30.
        inv = self.sale("pay", expected_total="67.00").data["data"]["invoice"]
        self.assertEqual(
            (inv["subtotal"], inv["taxable_value"], inv["tax_amount"], inv["round_off"], inv["total"]),
            ("61.00", "61.00", "6.30", "-0.30", "67.00"),
        )
        self.assertEqual((inv["cgst_amount"], inv["sgst_amount"]), ("3.15", "3.15"))
        self.assertEqual(inv["document_type"], "tax_invoice")

    def test_tax_inclusive_shop(self):
        # prices_include_tax: the customer pays the menu price, GST is backed out per line.
        # Tea gross 36.00: CGST = SGST = round(36 × 2.5 / 105) = 0.86, taxable 34.28.
        # Puff gross 25.00: CGST = SGST = round(25 × 9 / 118) = 1.91, taxable 21.18.
        # Total 61.00 (round_off 0.00), tax 5.54, taxable 55.46.
        self.set_flags(prices_include_tax=True)
        inv = self.sale("pay", expected_total="61.00").data["data"]["invoice"]
        self.assertIs(inv["prices_include_tax"], True)
        self.assertEqual(
            (inv["subtotal"], inv["taxable_value"], inv["tax_amount"], inv["round_off"], inv["total"]),
            ("61.00", "55.46", "5.54", "0.00", "61.00"),
        )
        lines = {ln["name_snapshot"]: ln for ln in inv["lines"]}
        self.assertEqual((lines["QB Tea"]["cgst_amount"], lines["QB Tea"]["taxable_value"]),
                         ("0.86", "34.28"))
        self.assertEqual((lines["QB Puff"]["cgst_amount"], lines["QB Puff"]["taxable_value"]),
                         ("1.91", "21.18"))

    def test_tax_inclusive_parcel(self):
        # Puff gross 25.00 + packing 5.00 = 30.00: CGST = SGST = round(30 × 9 / 118) = 2.29,
        # taxable 25.42. Tea as above. Total 66.00 (36.00 + 30.00), round_off 0.00.
        self.set_flags(prices_include_tax=True, packing_charge_enabled=True)
        inv = self.sale("pay", is_parcel=True, expected_total="66.00").data["data"]["invoice"]
        self.assertEqual((inv["packing_charge_amount"], inv["tax_amount"], inv["total"]),
                         ("5.00", "6.30", "66.00"))

    def test_composition_shop(self):
        # Composition: no GST at all, a BILL OF SUPPLY: 36.00 + 25.00 = 61.00.
        self.set_flags(tax_regime="composition")
        inv = self.sale("pay", expected_total="61.00").data["data"]["invoice"]
        self.assertEqual((inv["tax_amount"], inv["round_off"], inv["total"]), ("0.00", "0.00", "61.00"))
        self.assertEqual(inv["document_type"], "bill_of_supply")
        self.assertTrue(inv["number"].startswith("BS"), inv["number"])

    def test_composition_parcel(self):
        # Packing is part of the bill, still no tax: 36.00 + 25.00 + 5.00 = 66.00.
        self.set_flags(tax_regime="composition", packing_charge_enabled=True)
        inv = self.sale("pay", is_parcel=True, expected_total="66.00").data["data"]["invoice"]
        self.assertEqual((inv["tax_amount"], inv["total"]), ("0.00", "66.00"))
