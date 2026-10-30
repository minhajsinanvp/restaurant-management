"""Superadmin full demo (load / clear) — docs/v2/types/ops-admin.md § Full demo."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.cashdesk.models import CashSession, ZReport
from apps.cashdesk.services import close_session
from apps.core.demo_activity import (
    BLOCK_LOADED,
    BLOCK_NOT_TRIAL,
    DEMO_ID_MAX,
    DEMO_ID_MIN,
    clear_demo_activity,
    is_demo_id,
    load_demo_activity,
)
from apps.core.demo_seed import seed_kerala_cafe
from apps.core.models import Branch, DemoActivity, StaffShift, Tenant, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.fiscal.models import CreditNote, DocKind, DocumentSequence
from apps.fiscal.services import create_credit_note
from apps.inventory.models import PurchaseOrder, StockItem, StockMovement, StockTransfer
from apps.orders.models import Order, OrderLine
from apps.tables.models import Reservation, Table

D = Decimal
DEMO = (DEMO_ID_MIN, DEMO_ID_MAX)


class OpsDemoTests(TestCase):
    def setUp(self):
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="meelmate@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="meelmate",
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.ops).key}")
        # Tables, stock, purchasing, kitchen screen all OFF: the demo fills them anyway.
        self.shop = provision_trial_tenant(
            slug="democafe2",
            name="Demo cafe",
            owner_email="owner@democafe2.test",
            password="pass12345",
            features={"billing.pos", "hardware.print"},
        )

    def _load(self, days: int = 30) -> DemoActivity:
        seed_kerala_cafe(self.shop, all_modules=True)
        return load_demo_activity(self.shop, actor=self.ops, days=days, seed=7)

    def _demo(self, model):
        return model._base_manager.filter(tenant=self.shop, pk__range=DEMO)

    # --- load ------------------------------------------------------------------------

    def test_load_fills_every_page_whatever_the_switches(self):
        res = self.client.post(f"/api/v1/ops/tenants/{self.shop.id}/demo/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.data["data"]
        self.assertIsNone(data["skipped"])
        summary = data["demo"]["summary"]
        self.assertEqual(data["demo"]["days"], 90)
        self.assertGreater(summary["bills"], 1000)
        for key in ("orders", "credit_notes", "cash_days", "stock_moves", "purchase_orders",
                    "reservations", "clock_ins", "audit_rows"):
            self.assertGreater(summary[key], 0, key)
        # Modules off, setup there anyway; switches untouched.
        self.shop.refresh_from_db()
        self.assertFalse(self.shop.has_feature("tables.floor"))
        self.assertTrue(Table.objects.for_tenant(self.shop).exists())
        self.assertTrue(User.objects.filter(tenant=self.shop, login_name="kitchen").exists())
        self.assertTrue(StockTransfer.objects.for_tenant(self.shop).exists())
        self.assertTrue(Branch.objects.filter(tenant=self.shop, code="kakkanad", is_active=False).exists())

        status = self.client.get(f"/api/v1/ops/tenants/{self.shop.id}/demo/")
        self.assertEqual(status.data["data"]["blocked"], BLOCK_LOADED)
        self.assertEqual(status.data["data"]["demo"]["summary"], summary)

    def test_bills_add_up_like_real_bills(self):
        self._load()
        closed = Invoice.objects.for_tenant(self.shop).filter(status=Invoice.Status.CLOSED)
        self.assertTrue(closed.exists())
        self.assertTrue(all(is_demo_id(pk) for pk in closed.values_list("pk", flat=True)))
        paid = defaultdict(lambda: D("0"))
        for p in Payment.objects.filter(invoice__in=closed):
            paid[p.invoice_id] += p.amount
        for inv in closed:
            self.assertEqual(paid[inv.id], inv.total, inv.number)
            lines = InvoiceLine.objects.filter(invoice=inv).aggregate(s=Sum("line_subtotal"), t=Sum("line_tax"))
            self.assertEqual(lines["s"], inv.subtotal)
            self.assertEqual(lines["t"], inv.tax_amount)
            self.assertEqual(inv.total, inv.subtotal - inv.discount_amount + inv.tax_amount + inv.round_off)
        from django.utils import timezone

        self.assertFalse(closed.filter(closed_at__gt=timezone.now()).exists())
        # Gapless numbers in time order, counter moved past them.
        numbers = [n for n in closed.order_by("closed_at").values_list("number", flat=True)]
        values = [int(n.rsplit("-", 1)[1]) for n in numbers]
        self.assertEqual(values, list(range(1, len(values) + 1)))
        # Tax (GST) is off on this shop: bills of supply, their own counter.
        seq = DocumentSequence.objects.get(tenant=self.shop, doc_kind=DocKind.BILL_OF_SUPPLY)
        self.assertEqual(seq.next_value, len(values) + 1)
        # Live now: tables in use, kitchen board, an unpaid counter bill.
        self.assertEqual(Table.objects.for_tenant(self.shop).filter(status=Table.Status.OCCUPIED).count(), 3)
        self.assertTrue(OrderLine.objects.filter(order__tenant=self.shop, status=OrderLine.Status.PREPARING).exists())
        self.assertTrue(Invoice.objects.for_tenant(self.shop).filter(status=Invoice.Status.OPEN, pay_later=True).exists())

    def test_stock_balances_and_cash_days_add_up(self):
        self._load()
        for item in StockItem.objects.for_tenant(self.shop):
            moves = list(StockMovement.objects.filter(stock_item=item).order_by("created_at", "-qty_after"))
            if not moves:
                continue
            for m in moves:
                self.assertGreaterEqual(m.qty_after, 0, (item.name, m.kind, m.created_at))
            self.assertEqual(moves[-1].qty_after, item.qty_on_hand, item.name)
        self.assertTrue(StockItem.objects.for_tenant(self.shop).filter(qty_on_hand__lte=models_f("reorder_level")).exists())
        sessions = CashSession.objects.for_tenant(self.shop)
        self.assertEqual(sessions.filter(status=CashSession.Status.OPEN).count(), 1)
        for s in sessions.filter(status=CashSession.Status.CLOSED):
            z = ZReport.objects.get(session=s)
            self.assertEqual(D(z.snapshot["cash"]["expected_cash"]), s.expected_cash)
            self.assertEqual(s.counted_cash - s.expected_cash, s.variance)
        self.assertTrue(PurchaseOrder.objects.for_tenant(self.shop).filter(status="ordered").exists())
        self.assertTrue(Reservation.objects.for_tenant(self.shop).filter(status="booked").exists())
        self.assertTrue(StaffShift.objects.for_tenant(self.shop).filter(source="biometric").exists())
        self.assertTrue(AuditLog.objects.filter(tenant=self.shop, action="order.line.void").exists())

    def test_load_twice_and_live_shop_are_refused(self):
        self._load(days=7)
        with self.assertRaisesMessage(ValueError, BLOCK_LOADED):
            load_demo_activity(self.shop, actor=self.ops, days=7)
        live = provision_trial_tenant(
            slug="livecafe2", name="Live", owner_email="o@livecafe2.test", password="pass12345",
            features={"billing.pos"},
        )
        Tenant.objects.filter(pk=live.pk).update(status=Tenant.Status.ACTIVE)
        res = self.client.post(f"/api/v1/ops/tenants/{live.id}/demo/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["skipped"], BLOCK_NOT_TRIAL)
        self.assertIsNone(res.data["data"]["demo"])
        self.assertFalse(Invoice.objects.for_tenant(live).exists())
        self.assertTrue(Table.objects.for_tenant(live).exists())  # setup still loaded

    def test_only_superadmin(self):
        owner = User.objects.get(email="owner@democafe2.test")
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=owner).key}")
        self.assertEqual(client.post(f"/api/v1/ops/tenants/{self.shop.id}/demo/", {}).status_code, 403)
        self.assertEqual(client.post(f"/api/v1/ops/tenants/{self.shop.id}/demo/clear/", {}).status_code, 403)

    # --- clear -------------------------------------------------------------------------

    def test_clear_removes_demo_and_puts_counters_back(self):
        seed_kerala_cafe(self.shop, all_modules=True)
        stock_before = dict(StockItem.objects.for_tenant(self.shop).values_list("pk", "qty_on_hand"))
        self._load()
        self.assertTrue(stock_before)
        res = self.client.post(f"/api/v1/ops/tenants/{self.shop.id}/demo/clear/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        activity = res.data["data"]["activity"]
        self.assertGreater(activity["summary"]["bills"], 0)
        self.assertEqual(activity["tables_freed"], 3)
        for model in (Invoice, Order, CreditNote, CashSession, StockMovement, Reservation, StaffShift):
            self.assertFalse(model._base_manager.filter(tenant=self.shop).exists(), model.__name__)
        self.assertFalse(AuditLog.objects.filter(tenant=self.shop, pk__range=DEMO).exists())
        self.assertFalse(Branch.objects.filter(tenant=self.shop, code="kakkanad").exists())
        self.assertEqual(
            set(DocumentSequence.objects.filter(tenant=self.shop).values_list("next_value", flat=True)), {1}
        )
        for pk, qty in stock_before.items():
            self.assertEqual(StockItem.objects.get(pk=pk).qty_on_hand, qty)
        self.assertFalse(Table.objects.for_tenant(self.shop).filter(is_active=True).exists())  # setup hidden
        self.assertIsNotNone(DemoActivity.objects.get(tenant=self.shop).cleared_at)
        # Load works again after a clear.
        self.assertIsNone(self.client.get(f"/api/v1/ops/tenants/{self.shop.id}/demo/").data["data"]["blocked"])

    def test_clear_keeps_own_bills_and_drops_own_rows_on_demo_rows(self):
        self._load(days=7)
        owner = User.objects.get(email="owner@democafe2.test")
        # Own work while presenting: close the demo's open till, refund a demo bill.
        session = CashSession.objects.for_tenant(self.shop).get(status=CashSession.Status.OPEN)
        close_session(tenant=self.shop, session=session, user=owner, counted_cash=D("0"),
                      variance_approver=owner, force=True, force_reason="demo", force_approver=owner)
        demo_bill = Invoice.objects.for_tenant(self.shop).filter(status=Invoice.Status.CLOSED).first()
        create_credit_note(tenant=self.shop, invoice=demo_bill, mode="full", reason_code="returned",
                           refund_method="none")
        own_order = Order.objects.create(tenant=self.shop, number="ORD-9000", table_label="Takeaway")
        clear_demo_activity(self.shop, actor=self.ops)
        self.assertTrue(Order.objects.filter(pk=own_order.pk).exists())
        self.assertFalse(ZReport.objects.filter(tenant=self.shop).exists())
        self.assertFalse(CreditNote.objects.filter(tenant=self.shop).exists())
        self.assertFalse(Invoice.objects.for_tenant(self.shop).exists())
        # The credit note took a number after the demo's, so that counter stays where it is.
        cn_seq = DocumentSequence.objects.get(tenant=self.shop, doc_kind=DocKind.CREDIT_NOTE)
        self.assertGreater(cn_seq.next_value, 1)

    def test_reset_after_demo_lets_it_load_again(self):
        self._load(days=7)
        res = self.client.post(f"/api/v1/ops/tenants/{self.shop.id}/reset/", {"confirm_slug": self.shop.slug},
                               format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(DemoActivity.objects.filter(tenant=self.shop).exists())
        self._load(days=7)


def models_f(name):
    from django.db.models import F

    return F(name)
