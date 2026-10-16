from __future__ import annotations

from decimal import Decimal

from django.test import TestCase, TransactionTestCase
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.catalog.models import MenuItem
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order, OrderLine
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    set_line_status,
)
from apps.tables.models import Table
from apps.tables.services import create_table


class OrdersTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="ordcafe",
            name="Ord Cafe",
            owner_email="owner@ordcafe.test",
            password="pass12345",
        )
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.client = APIClient()

    def test_kitchen_flow_and_bill(self):
        order = create_order(tenant=self.tenant, table_label="T3")
        line = add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        send_to_kitchen(tenant=self.tenant, order=order)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.IN_KITCHEN)

        set_line_status(
            tenant=self.tenant, line=line, status=OrderLine.Status.PREPARING
        )
        set_line_status(tenant=self.tenant, line=line, status=OrderLine.Status.READY)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.READY)

        create_invoice_from_order(tenant=self.tenant, order=order)
        order.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.BILLED)
        self.assertIsNotNone(order.invoice_id)
        inv = Invoice.objects.get(pk=order.invoice_id)
        self.assertEqual(inv.lines.count(), 1)
        line.refresh_from_db()
        self.assertEqual(line.invoice_id, inv.id)

        from apps.billing.services import close_invoice, record_payment

        record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=inv.total
        )
        close_invoice(tenant=self.tenant, invoice=inv)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.BILLED)

    def test_split_bill_by_seat_and_lines(self):
        from apps.billing.services import close_invoice, record_payment

        table = create_table(
            tenant=self.tenant, code="S1", name="Split 1", capacity=4, sort_order=1
        )
        order = create_order(tenant=self.tenant, table=table)
        a = add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
            seat="A",
        )
        b = add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
            seat="B",
        )
        create_invoice_from_order(
            tenant=self.tenant, order=order, seat="A", filter_by_seat=True
        )
        order.refresh_from_db()
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.BILLED)
        self.assertIsNotNone(a.invoice_id)
        self.assertIsNone(b.invoice_id)
        table.refresh_from_db()
        self.assertEqual(table.status, Table.Status.OCCUPIED)

        create_invoice_from_order(
            tenant=self.tenant, order=order, line_ids=[b.id]
        )
        order.refresh_from_db()
        # Still paying — table stays occupied until closes
        self.assertNotEqual(order.status, Order.Status.BILLED)
        table.refresh_from_db()
        self.assertEqual(table.status, Table.Status.OCCUPIED)

        a.refresh_from_db()
        b.refresh_from_db()
        for inv_id in {a.invoice_id, b.invoice_id}:
            inv = Invoice.objects.get(pk=inv_id)
            record_payment(
                tenant=self.tenant, invoice=inv, method="cash", amount=inv.total
            )
            close_invoice(tenant=self.tenant, invoice=inv)

        order.refresh_from_db()
        table.refresh_from_db()
        self.assertEqual(order.status, Order.Status.BILLED)
        self.assertEqual(table.status, Table.Status.FREE)

    def test_set_line_quantity(self):
        from apps.orders.services import set_line_quantity

        order = create_order(tenant=self.tenant, table_label="Q1")
        line = add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        set_line_quantity(tenant=self.tenant, line=line, quantity=Decimal("3"))
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal("3"))

    def test_void_line_with_reason(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        from apps.audit.models import AuditLog
        from apps.orders.services import void_order_line

        order = create_order(tenant=self.tenant, table_label="V1")
        line = add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        void_order_line(
            tenant=self.tenant, line=line, reason="Guest changed mind"
        )
        line.refresh_from_db()
        self.assertEqual(line.status, OrderLine.Status.VOID)
        self.assertEqual(line.void_reason, "Guest changed mind")
        self.assertTrue(
            AuditLog.objects.filter(
                action="order.line.void", object_id=str(line.id)
            ).exists()
        )

        with self.assertRaises(ValueError):
            set_line_status(
                tenant=self.tenant, line=line, status=OrderLine.Status.VOID
            )

        User = get_user_model()
        owner = User.objects.get(email="owner@ordcafe.test")
        token = Token.objects.create(user=owner)
        other = add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        res = self.client.post(
            f"/api/v1/orders/lines/{other.id}/void/",
            {"reason": "Wrong item"},
            format="json",
            HTTP_X_TENANT_SLUG="ordcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        other.refresh_from_db()
        self.assertEqual(other.status, OrderLine.Status.VOID)

    def test_kds_api(self):
        order = create_order(tenant=self.tenant, table_label="T1")
        add_order_line(
            tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1")
        )
        send_to_kitchen(tenant=self.tenant, order=order)
        # KDS queue needs a member token now; kitchen role is allowed.
        anon = self.client.get("/api/v1/orders/kds/", HTTP_X_TENANT_SLUG="ordcafe")
        self.assertEqual(anon.status_code, 401)
        from rest_framework.authtoken.models import Token

        from apps.core.models import User

        kitchen = User.objects.filter(tenant=self.tenant, role=User.Role.KITCHEN).first() or User.objects.create_user(
            tenant=self.tenant, login_name="kds1", password="pass12345", role=User.Role.KITCHEN
        )
        token, _ = Token.objects.get_or_create(user=kitchen)
        res = self.client.get(
            "/api/v1/orders/kds/",
            HTTP_X_TENANT_SLUG="ordcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        numbers = {o["number"] for o in res.data["data"]}
        self.assertIn(order.number, numbers)

    def test_client_uuid_idempotent(self):
        import uuid

        cid = uuid.uuid4()
        a = create_order(tenant=self.tenant, client_uuid=cid)
        b = create_order(tenant=self.tenant, client_uuid=cid)
        self.assertEqual(a.id, b.id)

    def test_bill_client_uuid_idempotent(self):
        import uuid

        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        order = create_order(tenant=self.tenant, table_label="T-off")
        add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        cid = uuid.uuid4()
        User = get_user_model()
        owner = User.objects.get(email="owner@ordcafe.test")
        token = Token.objects.create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "ordcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        r1 = self.client.post(
            f"/api/v1/orders/{order.id}/bill/",
            {"client_uuid": str(cid)},
            format="json",
            **auth,
        )
        self.assertEqual(r1.status_code, 200, r1.content)
        inv1 = r1.json()["data"]["invoice"]
        r2 = self.client.post(
            f"/api/v1/orders/{order.id}/bill/",
            {"client_uuid": str(cid)},
            format="json",
            **auth,
        )
        self.assertEqual(r2.status_code, 200, r2.content)
        self.assertEqual(r2.json()["data"]["invoice"], inv1)
        from apps.billing.models import Invoice

        self.assertEqual(
            Invoice.objects.for_tenant(self.tenant).filter(client_uuid=cid).count(),
            1,
        )
        self.assertEqual(
            Invoice.objects.get(pk=inv1).lines.count(),
            1,
        )

    def test_takeaway_defaults_label_and_list(self):
        order = create_order(tenant=self.tenant)
        self.assertIsNone(order.table_id)
        self.assertEqual(order.table_label, "Takeaway")

        custom = create_order(tenant=self.tenant, table_label="Parcel · Ali")
        self.assertEqual(custom.table_label, "Parcel · Ali")

        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        User = get_user_model()
        owner = User.objects.get(email="owner@ordcafe.test")
        token = Token.objects.create(user=owner)
        res = self.client.get(
            "/api/v1/orders/?no_table=1&active=1",
            HTTP_X_TENANT_SLUG="ordcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        ids = {o["id"] for o in res.data["data"]}
        self.assertIn(str(order.id), ids)
        self.assertIn(str(custom.id), ids)

    def test_fire_new_and_cancel_releases_table(self):
        table = create_table(tenant=self.tenant, code="T9", name="Nine")
        order = create_order(tenant=self.tenant, table=table)
        add_order_line(
            tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1")
        )
        send_to_kitchen(tenant=self.tenant, order=order)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.IN_KITCHEN)
        self.assertEqual(
            order.lines.filter(status=OrderLine.Status.PREPARING).count(), 1
        )

        add_order_line(
            tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1")
        )
        self.assertEqual(order.lines.filter(status=OrderLine.Status.PENDING).count(), 1)
        send_to_kitchen(tenant=self.tenant, order=order)
        self.assertEqual(order.lines.filter(status=OrderLine.Status.PENDING).count(), 0)
        self.assertEqual(
            order.lines.filter(status=OrderLine.Status.PREPARING).count(), 2
        )

        cancel_order(tenant=self.tenant, order=order)
        order.refresh_from_db()
        table.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(table.status, Table.Status.FREE)


class CancelOrderAtomicityTests(TestCase):
    """Review fix: cancel_order is atomic — a failure mid-way leaves the order untouched."""

    def test_failure_after_status_change_rolls_back(self):
        from unittest import mock

        tenant = provision_trial_tenant(
            slug="cancelatomic", name="Cancel", owner_email="o@cancelatomic.test", password="pass12345"
        )
        item = MenuItem.objects.for_tenant(tenant).get(slug="chicken-biryani")
        order = create_order(tenant=tenant, table_label="T1")
        add_order_line(tenant=tenant, order=order, menu_item=item, quantity=Decimal("1"))
        with mock.patch("apps.audit.services.record_audit", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                cancel_order(tenant=tenant, order=order, reason="test")
        order.refresh_from_db()
        self.assertNotEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(order.lines.filter(status=OrderLine.Status.VOID).count(), 0)


class KdsKeepsTicketsUntilServedTests(TestCase):
    """Pay-first café: the bill closes before the food is ready; the ticket must stay."""

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="kdspaid", name="KDS Paid", owner_email="o@kdspaid.test", password="pass12345"
        )
        self.item = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")

    def _queue_numbers(self):
        from apps.orders.selectors import kds_queue

        return [o.number for o in kds_queue(self.tenant)]

    def test_billed_order_stays_until_lines_served(self):
        from apps.billing.services import close_invoice, record_payment

        order = create_order(tenant=self.tenant, table_label="Counter")
        a = add_order_line(tenant=self.tenant, order=order, menu_item=self.item, quantity=Decimal("1"))
        b = add_order_line(tenant=self.tenant, order=order, menu_item=self.item, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        order = create_invoice_from_order(tenant=self.tenant, order=order)
        inv = Invoice.objects.get(pk=order.invoice_id)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.BILLED)
        self.assertEqual(self._queue_numbers(), [order.number])

        a.refresh_from_db()
        set_line_status(tenant=self.tenant, line=a, status=OrderLine.Status.READY)
        set_line_status(tenant=self.tenant, line=a, status=OrderLine.Status.SERVED)
        self.assertEqual(self._queue_numbers(), [order.number])  # b still preparing
        b.refresh_from_db()
        set_line_status(tenant=self.tenant, line=b, status=OrderLine.Status.SERVED)
        self.assertEqual(self._queue_numbers(), [])
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.BILLED)  # bumps never reopen the order

    def test_cancelled_and_unfired_orders_not_on_board(self):
        fired = create_order(tenant=self.tenant, table_label="T1")
        add_order_line(tenant=self.tenant, order=fired, menu_item=self.item, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=fired)
        draft = create_order(tenant=self.tenant, table_label="T2")
        add_order_line(tenant=self.tenant, order=draft, menu_item=self.item, quantity=Decimal("1"))
        self.assertEqual(self._queue_numbers(), [fired.number])
        cancel_order(tenant=self.tenant, order=fired, reason="guest left")
        self.assertEqual(self._queue_numbers(), [])
        line = fired.lines.first()
        with self.assertRaises(ValueError):
            set_line_status(tenant=self.tenant, line=line, status=OrderLine.Status.READY)


class KdsForwardOnlyBumpTests(TestCase):
    """Kitchen bumps only move forward; an owner/manager may recall one step (kds.md)."""

    def setUp(self):
        from rest_framework.authtoken.models import Token

        from apps.core.models import User

        self.tenant = provision_trial_tenant(
            slug="kdsfwd", name="KDS Fwd", owner_email="o@kdsfwd.test", password="pass12345"
        )
        self.item = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.kitchen = User.objects.create_user(
            tenant=self.tenant, login_name="cook1", password="pass12345", role=User.Role.KITCHEN
        )
        self.manager = User.objects.create_user(
            tenant=self.tenant, login_name="mgr1", password="pass12345", role=User.Role.MANAGER
        )
        self.tokens = {
            "kitchen": Token.objects.create(user=self.kitchen).key,
            "manager": Token.objects.create(user=self.manager).key,
        }
        self.client = APIClient()
        order = create_order(tenant=self.tenant, table_label="T1")
        self.line = add_order_line(
            tenant=self.tenant, order=order, menu_item=self.item, quantity=Decimal("1")
        )
        send_to_kitchen(tenant=self.tenant, order=order)
        self.line.refresh_from_db()

    def _bump(self, who: str, status: str):
        return self.client.post(
            f"/api/v1/orders/lines/{self.line.id}/status/",
            {"status": status},
            format="json",
            HTTP_X_TENANT_SLUG="kdsfwd",
            HTTP_AUTHORIZATION=f"Token {self.tokens[who]}",
        )

    def _status(self) -> str:
        self.line.refresh_from_db()
        return self.line.status

    def test_kitchen_moves_forward_and_repeat_is_noop(self):
        self.assertEqual(self._bump("kitchen", "ready").status_code, 200)
        self.assertEqual(self._status(), OrderLine.Status.READY)
        # Double tap / retry of the same bump is harmless.
        self.assertEqual(self._bump("kitchen", "ready").status_code, 200)
        self.assertEqual(self._bump("kitchen", "served").status_code, 200)
        self.assertEqual(self._status(), OrderLine.Status.SERVED)

    def test_kitchen_cannot_move_backward(self):
        self._bump("kitchen", "ready")
        res = self._bump("kitchen", "preparing")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "order_error")
        self.assertIn("forward-only", res.data["error"]["message"])
        self.assertEqual(self._status(), OrderLine.Status.READY)
        self._bump("kitchen", "served")
        self.assertEqual(self._bump("kitchen", "ready").status_code, 400)
        self.assertEqual(self._status(), OrderLine.Status.SERVED)

    def test_manager_can_recall_one_step_and_it_is_audited(self):
        from apps.audit.models import AuditLog

        self._bump("kitchen", "ready")
        self._bump("kitchen", "served")
        res = self._bump("manager", "ready")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self._status(), OrderLine.Status.READY)
        order = Order.objects.get(pk=self.line.order_id)
        self.assertEqual(order.status, Order.Status.READY)
        log = AuditLog.objects.get(action="order.line.recall", object_id=str(self.line.id))
        self.assertEqual(log.actor_id, self.manager.id)
        self.assertEqual(log.payload["from"], "served")
        self.assertEqual(log.payload["to"], "ready")

    def test_manager_cannot_skip_back_or_unfire(self):
        self._bump("kitchen", "served")
        # Two steps back is refused even for a manager.
        self.assertEqual(self._bump("manager", "preparing").status_code, 400)
        self._bump("manager", "ready")
        self._bump("manager", "preparing")
        self.assertEqual(self._status(), OrderLine.Status.PREPARING)
        # Back to pending would re-fire the KOT on the next send-kitchen.
        res = self._bump("manager", "pending")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self._status(), OrderLine.Status.PREPARING)

    def test_service_without_actor_is_strictly_forward_only(self):
        set_line_status(tenant=self.tenant, line=self.line, status=OrderLine.Status.READY)
        with self.assertRaises(ValueError):
            set_line_status(
                tenant=self.tenant, line=self.line, status=OrderLine.Status.PREPARING
            )
        # A stale in-memory line object cannot move a newer DB status backwards.
        stale = OrderLine.objects.get(pk=self.line.pk)
        set_line_status(tenant=self.tenant, line=self.line, status=OrderLine.Status.SERVED)
        with self.assertRaises(ValueError):
            set_line_status(tenant=self.tenant, line=stale, status=OrderLine.Status.READY)
        self.assertEqual(self._status(), OrderLine.Status.SERVED)


class ConcurrentOrderBillingTests(TransactionTestCase):
    """Two bill calls at once (no client_uuid) must not put the same lines on two invoices."""

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="billrace", name="Bill Race", owner_email="o@billrace.test", password="pass12345"
        )
        self.item = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")

    def test_parallel_bill_calls_bill_each_line_once(self):
        import threading

        from django.db import connection

        order = create_order(tenant=self.tenant, table_label="T9")
        for _ in range(3):
            add_order_line(tenant=self.tenant, order=order, menu_item=self.item, quantity=Decimal("1"))

        n = 3
        barrier = threading.Barrier(n)
        results: list = [None] * n

        def runner(i):
            try:
                barrier.wait(timeout=10)
                results[i] = create_invoice_from_order(tenant=self.tenant, order=order)
            except Exception as exc:  # asserted below
                results[i] = exc
            finally:
                connection.close()

        threads = [threading.Thread(target=runner, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        ok = [r for r in results if isinstance(r, Order)]
        errors = [r for r in results if isinstance(r, Exception)]
        self.assertEqual(len(ok), 1, msg=repr(results))
        self.assertTrue(all(isinstance(e, ValueError) for e in errors), msg=repr(errors))
        invoices = Invoice.objects.for_tenant(self.tenant)
        self.assertEqual(invoices.count(), 1)
        self.assertEqual(invoices.get().lines.count(), 3)
        self.assertEqual(
            OrderLine.objects.filter(order=order).values("invoice_id").distinct().count(), 1
        )
