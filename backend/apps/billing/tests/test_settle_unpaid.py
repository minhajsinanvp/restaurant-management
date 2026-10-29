"""Counter quick bill, pay later: ``GET /billing/invoices/unpaid/`` and
``POST /billing/invoices/<id>/settle/`` — docs/v2/types/quick-bill.md."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.db import connection, reset_queries
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, Payment
from apps.billing.services import (
    add_invoice_line,
    create_invoice,
    discard_open_invoice,
    record_payment,
)
from apps.catalog.models import Category
from apps.catalog.services import create_menu_item
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, TaxProfile, Tenant, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.orders.services import add_order_line, create_invoice_from_order, create_order
from apps.printjobs.models import PrintJob
from apps.printjobs.services import update_branch_print_settings
from apps.tables.models import Table

D = Decimal
UNPAID = "/api/v1/billing/invoices/unpaid/"


def _shop(slug: str) -> dict:
    tenant = provision_trial_tenant(
        slug=slug,
        name=f"{slug} cafe",
        owner_email=f"owner@{slug}.test",
        password="pass12345",
        # GST, bill history and tables are server-gated switches (plan-modules.md).
        features={
            "billing.pos", "hardware.print", "settings.tax", "billing.bills", "tables.floor",
        },
    )
    Tenant.objects.filter(pk=tenant.pk).update(print_kot_on_send=False)
    tenant.refresh_from_db()
    category = Category.objects.for_tenant(tenant).order_by("sort_order").first()
    return {
        "tenant": tenant,
        "owner": User.objects.get(email=f"owner@{slug}.test"),
        "cashier": User.objects.create_user(
            tenant=tenant, login_name="stcash", password="pass12345", role=User.Role.CASHIER
        ),
        "waiter": User.objects.create_user(
            tenant=tenant, login_name="stwait", password="pass12345", role=User.Role.WAITER
        ),
        "kitchen": User.objects.create_user(
            tenant=tenant, login_name="stchef", password="pass12345", role=User.Role.KITCHEN
        ),
        # 3 × 12.00 @ 5 % + 25.00 @ 18 % = 67.30 → 67.00 (see test_quick_sale tax cases).
        "tea": create_menu_item(
            tenant=tenant, category=category, name="ST Tea", base_price=D("12.00"),
            tax_profile=TaxProfile.objects.for_tenant(tenant).get(code="gst_5"),
        ),
        "puff": create_menu_item(
            tenant=tenant, category=category, name="ST Puff", base_price=D("25.00"),
            tax_profile=TaxProfile.objects.for_tenant(tenant).get(code="gst_18"),
        ),
    }


class SettleUnpaidFixture:
    slug = "stcafe"

    @classmethod
    def setUpTestData(cls):
        for key, value in _shop(cls.slug).items():
            setattr(cls, key, value)
        cls.other = _shop(f"{cls.slug}o")
        cls.branch = ensure_default_branch(tenant=cls.tenant)

    def setUp(self):
        self.tenant.refresh_from_db()

    def client_for(self, user: User, **headers) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}",
            HTTP_X_TENANT_SLUG=user.tenant.slug,
            **headers,
        )
        return client

    def order_bill(self, *, tenant=None, table=None, label="Counter", taken_by=None,
                   branch=None) -> Invoice:
        """An open bill made from an order (3 tea + 1 puff = 67.00)."""
        tenant = tenant or self.tenant
        mine = tenant.pk == self.tenant.pk
        tea = self.tea if mine else self.other["tea"]
        puff = self.puff if mine else self.other["puff"]
        order = create_order(
            tenant=tenant, table=table, table_label=label, taken_by=taken_by, branch=branch,
            is_parcel=False,
        )
        add_order_line(tenant=tenant, order=order, menu_item=tea, quantity=D("3"))
        add_order_line(tenant=tenant, order=order, menu_item=puff, quantity=D("1"))
        order = create_invoice_from_order(tenant=tenant, order=order)
        return Invoice.objects.get(pk=order.invoice_id)

    def direct_bill(self, *, branch=None) -> Invoice:
        inv = create_invoice(tenant=self.tenant, branch=branch, taken_by=self.cashier)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.tea, quantity=D("1"))
        inv.refresh_from_db()
        return inv

    def settle(self, inv, body=None, *, user=None, expect=200, **headers):
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/billing/invoices/{inv.id}/settle/",
            body if body is not None else {"method": "cash"},
            format="json",
            **headers,
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res


class UnpaidBillsTests(SettleUnpaidFixture, TestCase):
    slug = "stunpaid"

    def test_lists_open_bills_of_this_branch_oldest_first(self):
        table = Table.objects.for_tenant(self.tenant).order_by("code").first()
        counter = self.order_bill(taken_by=self.waiter)  # takeaway: token 1
        dine_in = self.order_bill(table=table, taken_by=self.waiter)
        direct = self.direct_bill()
        record_payment(tenant=self.tenant, invoice=dine_in, method="cash", amount=D("20.00"))
        # Oldest first by created_at: direct, counter, dine-in.
        now = timezone.now()
        for inv, minutes in ((direct, 30), (counter, 20), (dine_in, 10)):
            Invoice.objects.filter(pk=inv.pk).update(created_at=now - timedelta(minutes=minutes))
        # Not listed: closed, void, another branch, another shop.
        paid = self.order_bill()
        record_payment(tenant=self.tenant, invoice=paid, method="upi", amount=paid.total)
        from apps.billing.services import close_invoice

        close_invoice(tenant=self.tenant, invoice=paid)
        discard_open_invoice(tenant=self.tenant, invoice=self.direct_bill())
        branch2 = Branch.objects.create(tenant=self.tenant, code="annex", name="Annex")
        annex = self.direct_bill(branch=branch2)
        self.order_bill(tenant=self.other["tenant"])

        res = self.client_for(self.cashier).get(UNPAID)
        self.assertEqual(res.status_code, 200, res.content)
        rows = res.data["data"]
        self.assertEqual([r["id"] for r in rows], [str(direct.id), str(counter.id), str(dine_in.id)])
        self.assertEqual(res.data["meta"]["count"], 3)
        by_id = {r["id"]: r for r in rows}

        c = by_id[str(counter.id)]
        counter_order = Order.objects.get(invoice=counter)
        self.assertEqual(c["number"], counter.number)
        self.assertTrue(c["number"].startswith("OPEN-"))
        self.assertEqual(c["order_id"], str(counter_order.id))
        self.assertEqual(c["order_number"], counter_order.number)
        self.assertEqual(c["label"], "Counter")
        self.assertEqual(c["token_number"], 1)
        self.assertEqual((c["total"], c["amount_paid"], c["amount_due"]), ("67.00", "0.00", "67.00"))
        self.assertEqual(c["currency_code"], "INR")
        self.assertEqual(c["taken_by"]["id"], str(self.waiter.id))
        self.assertTrue(c["created_at"])

        t = by_id[str(dine_in.id)]
        self.assertEqual(t["label"], table.code)
        self.assertIsNone(t["token_number"])  # dine-in: no token
        self.assertEqual((t["amount_paid"], t["amount_due"]), ("20.00", "47.00"))

        d = by_id[str(direct.id)]
        self.assertIsNone(d["order_id"])
        self.assertEqual((d["order_number"], d["label"]), ("", ""))
        self.assertIsNone(d["token_number"])

        # The annex counter sees only its own bill (X-Branch-Id, like the rest of the POS).
        annex_res = self.client_for(self.cashier, HTTP_X_BRANCH_ID=str(branch2.id)).get(UNPAID)
        self.assertEqual([r["id"] for r in annex_res.data["data"]], [str(annex.id)])

    def test_split_bill_finds_its_order_through_the_lines(self):
        order = create_order(tenant=self.tenant, table_label="T9")
        first = add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("1"))
        add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("1"))
        create_invoice_from_order(tenant=self.tenant, order=order, line_ids=[first.id])
        create_invoice_from_order(tenant=self.tenant, order=order)  # order.invoice = this one
        rows = self.client_for(self.cashier).get(UNPAID).data["data"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["order_number"] for r in rows}, {order.number})
        self.assertEqual({r["label"] for r in rows}, {"T9"})

    def test_no_query_per_bill(self):
        api = self.client_for(self.cashier)
        api.get(UNPAID)  # warm-up: first use of the token touches it
        self.order_bill()
        self.direct_bill()
        # The test client empties the query log at each request: start every capture from an
        # empty log, or a capture silently drops its first queries.
        reset_queries()
        with CaptureQueriesContext(connection) as few:
            self.assertEqual(len(api.get(UNPAID).data["data"]), 2)
        for _ in range(3):
            self.order_bill()
            self.direct_bill()
        reset_queries()
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(len(api.get(UNPAID).data["data"]), 8)
        self.assertEqual(len(many), len(few))

    def test_capped_oldest_first(self):
        bills = [self.direct_bill() for _ in range(3)]
        with mock.patch("apps.billing.selectors.UNPAID_BILLS_CAP", 2):
            res = self.client_for(self.cashier).get(UNPAID)
        self.assertEqual([r["id"] for r in res.data["data"]], [str(b.id) for b in bills[:2]])
        self.assertEqual(res.data["meta"]["limit"], 2)

    def test_needs_billing_rights(self):
        self.direct_bill()
        self.assertEqual(self.client_for(self.waiter).get(UNPAID).status_code, 200)
        Tenant.objects.filter(pk=self.tenant.pk).update(waiters_can_bill=False)
        res = self.client_for(self.waiter).get(UNPAID)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "bill_forbidden")
        self.assertEqual(self.client_for(self.kitchen).get(UNPAID).status_code, 403)

    def test_other_shops_staff_are_refused(self):
        self.direct_bill()
        api = self.client_for(self.other["cashier"])
        api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.other['cashier'])[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        self.assertEqual(api.get(UNPAID).status_code, 403)
        # Their own shop's list does not show this shop's bills.
        self.assertEqual(self.client_for(self.other["cashier"]).get(UNPAID).data["data"], [])


class SettleTests(SettleUnpaidFixture, TestCase):
    slug = "stsettle"

    def counts(self) -> tuple:
        return (
            Payment.objects.for_tenant(self.tenant).count(),
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.payment").count(),
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.close").count(),
            PrintJob.objects.for_tenant(self.tenant).count(),
        )

    def test_settle_pays_what_is_due_and_closes(self):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)
        inv = self.order_bill()
        record_payment(tenant=self.tenant, invoice=inv, method="upi", amount=D("20.00"))
        res = self.settle(inv, {"method": "cash", "reference": "", "expected_due": "47.00"})
        data = res.data["data"]
        self.assertIs(res.data["meta"]["already_closed"], False)
        self.assertEqual(data["status"], Invoice.Status.CLOSED)
        self.assertFalse(data["number"].startswith("OPEN-"))
        self.assertEqual((data["total"], data["amount_paid"], data["amount_due"]),
                         ("67.00", "67.00", "0.00"))
        payment = Payment.objects.get(invoice=inv, idempotency_key=f"settle:{inv.id}")
        self.assertEqual((payment.method, payment.amount, payment.received_by_id),
                         ("cash", D("47.00"), self.cashier.id))
        self.assertEqual(Payment.objects.filter(invoice=inv).count(), 2)
        pay_audit = AuditLog.objects.get(tenant=self.tenant, action="invoice.payment")
        self.assertEqual(pay_audit.object_id, str(payment.id))
        close_audit = AuditLog.objects.get(tenant=self.tenant, action="invoice.close")
        self.assertEqual(close_audit.payload["number"], data["number"])
        (bill_job,) = PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL)
        self.assertFalse(bill_job.payload["is_duplicate"])
        (kick,) = PrintJob.objects.filter(kind=PrintJob.Kind.DRAWER_KICK)
        self.assertEqual(kick.payload["amount"], "47.00")
        self.assertEqual(Order.objects.get(invoice=inv).status, Order.Status.BILLED)

    def test_settle_twice_pays_once(self):
        inv = self.order_bill()
        self.settle(inv, {"method": "upi", "reference": "UTR1"})
        before = self.counts()
        again = self.settle(inv, {"method": "cash", "expected_due": "67.00"})
        self.assertIs(again.data["meta"]["already_closed"], True)
        self.assertEqual(again.data["data"]["status"], Invoice.Status.CLOSED)
        self.assertEqual(self.counts(), before)
        (payment,) = Payment.objects.filter(invoice=inv)
        self.assertEqual((payment.method, payment.reference), ("upi", "UTR1"))

    def test_idempotency_key_replay(self):
        inv = self.order_bill()
        key = {"HTTP_IDEMPOTENCY_KEY": f"settle-{uuid.uuid4()}"}
        first = self.settle(inv, **key)
        before = self.counts()
        again = self.settle(inv, **key)
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertIs(again.data["meta"]["replayed"], True)
        self.assertEqual(again.data["data"]["number"], first.data["data"]["number"])
        self.assertEqual(self.counts(), before)

    def test_expected_due_mismatch_saves_nothing(self):
        inv = self.order_bill()
        before = self.counts()
        res = self.settle(inv, {"method": "cash", "expected_due": "60.00"}, expect=409)
        self.assertEqual(res.data["error"]["code"], "total_changed")
        self.assertEqual(res.data["error"]["details"]["amount_due"], "67.00")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.OPEN)
        self.assertTrue(inv.number.startswith("OPEN-"))
        self.assertEqual(self.counts(), before)

    def test_void_bill_is_409(self):
        inv = self.direct_bill()
        discard_open_invoice(tenant=self.tenant, invoice=inv)
        res = self.settle(inv, expect=409)
        self.assertEqual(res.data["error"]["code"], "invoice_void")
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())

    def test_fully_paid_open_bill_just_closes(self):
        inv = self.order_bill()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        res = self.settle(inv, {"method": "cash", "expected_due": "0.00"})
        self.assertEqual(res.data["data"]["status"], Invoice.Status.CLOSED)
        self.assertFalse(Payment.objects.filter(idempotency_key=f"settle:{inv.id}").exists())
        self.assertEqual(Payment.objects.filter(invoice=inv).count(), 1)

    def test_upi_does_not_open_the_drawer(self):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)
        self.settle(self.order_bill(), {"method": "upi"})
        self.assertFalse(PrintJob.objects.filter(kind=PrintJob.Kind.DRAWER_KICK).exists())

    def test_other_shops_bill_is_404(self):
        theirs = self.order_bill(tenant=self.other["tenant"])
        res = self.settle(theirs, expect=404)
        self.assertEqual(res.data["error"]["code"], "not_found")
        theirs.refresh_from_db()
        self.assertEqual(theirs.status, Invoice.Status.OPEN)
        self.assertFalse(Payment.objects.filter(invoice=theirs).exists())

    def test_role_without_billing_rights_is_refused(self):
        inv = self.order_bill()
        Tenant.objects.filter(pk=self.tenant.pk).update(waiters_can_bill=False)
        res = self.settle(inv, user=self.waiter, expect=403)
        self.assertEqual(res.data["error"]["code"], "bill_forbidden")
        self.settle(inv, user=self.kitchen, expect=403)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.OPEN)

    def test_validation(self):
        inv = self.order_bill()
        for body in ({}, {"method": "cheque"}, {"method": "upi", "reference": "x" * 65}):
            with self.subTest(body=str(body)[:40]):
                res = self.settle(inv, body, expect=400)
                self.assertEqual(res.data["error"]["code"], "validation_error")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.OPEN)
