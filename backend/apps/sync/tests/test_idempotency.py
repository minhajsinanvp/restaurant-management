"""Idempotency-Key replay safety (docs/v2/types/offline.md)."""
from __future__ import annotations

import threading
import time
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import Invoice, Payment
from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order, OrderLine
from apps.orders.services import add_order_line, create_order
from apps.printjobs.models import PrintJob
from apps.sync.idempotency import REPLAYED_HEADER
from apps.sync.models import IdempotencyRecord, SyncTransaction
from apps.sync.services import purge_old_idempotency_records


def _shop(slug: str):
    tenant = provision_trial_tenant(
        slug=slug, name=f"{slug} cafe", owner_email=f"owner@{slug}.test", password="pass12345"
    )
    owner = User.objects.get(email=f"owner@{slug}.test")
    item = MenuItem.objects.for_tenant(tenant).get(slug="chicken-biryani")
    return tenant, owner, item


class _Api:
    """Auth via force_authenticate: these tests cover the decorator, not token storage."""

    slug: str
    user: User

    def post(self, path, data=None, *, key=None, user=None, slug=None):
        self.client.force_authenticate(user=user or self.user)
        headers = {"HTTP_X_TENANT_SLUG": slug or self.slug}
        if key is not None:
            headers["HTTP_IDEMPOTENCY_KEY"] = key
        return self.client.post(
            f"/api/v1{path}", data if data is not None else {}, format="json", **headers
        )


class IdempotentReplayTests(_Api, TestCase):
    def setUp(self):
        self.tenant, self.owner, self.item = _shop("idemcafe")
        self.slug, self.user = "idemcafe", self.owner
        self.client = APIClient()
        self.order = create_order(tenant=self.tenant, table_label="T1")

    def _line_body(self, qty="1"):
        return {"menu_item_id": str(self.item.id), "quantity": qty, "client_uuid": "x"}

    def test_add_line_replay_returns_identical_response_without_duplicate(self):
        key = str(uuid.uuid4())
        first = self.post(f"/orders/{self.order.id}/lines/", self._line_body(), key=key)
        second = self.post(f"/orders/{self.order.id}/lines/", self._line_body(), key=key)

        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(second.status_code, 200, second.data)
        # What the client sees (parsed JSON; jsonb does not keep key order).
        self.assertEqual(second.json()["data"], first.json()["data"])
        self.assertTrue(second.data["meta"]["replayed"])
        self.assertEqual(second[REPLAYED_HEADER], "true")
        self.assertFalse(first.has_header(REPLAYED_HEADER))
        self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 1)
        rec = IdempotencyRecord.objects.for_tenant(self.tenant).get(key=key)
        self.assertEqual(rec.response_status, 200)
        self.assertEqual(rec.user_id, self.owner.id)
        self.assertEqual(rec.view_name, "orders-add-line")

    def test_without_header_behaviour_is_unchanged(self):
        self.post(f"/orders/{self.order.id}/lines/", self._line_body())
        self.post(f"/orders/{self.order.id}/lines/", self._line_body())
        self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 2)
        self.assertFalse(IdempotencyRecord.objects.exists())

    def test_send_kitchen_replay_fires_one_kot(self):
        add_order_line(tenant=self.tenant, order=self.order, menu_item=self.item, quantity=Decimal("2"))
        key = str(uuid.uuid4())
        first = self.post(f"/orders/{self.order.id}/send-kitchen/", {}, key=key)
        # Without idempotency this replay would be a 400 "No pending lines" (queue stall).
        second = self.post(f"/orders/{self.order.id}/send-kitchen/", {}, key=key)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(second.json()["data"], first.json()["data"])
        kots = PrintJob.objects.filter(tenant=self.tenant, order=self.order, kind=PrintJob.Kind.KOT)
        self.assertEqual(kots.count(), 1)

    def test_same_key_different_body_is_a_conflict(self):
        key = str(uuid.uuid4())
        ok = self.post(f"/orders/{self.order.id}/lines/", self._line_body("1"), key=key)
        clash = self.post(f"/orders/{self.order.id}/lines/", self._line_body("2"), key=key)
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(clash.status_code, 409)
        self.assertEqual(clash.data["error"]["code"], "idempotency_conflict")
        self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 1)

    def test_same_key_on_another_endpoint_is_a_conflict(self):
        add_order_line(tenant=self.tenant, order=self.order, menu_item=self.item)
        key = str(uuid.uuid4())
        self.assertEqual(self.post(f"/orders/{self.order.id}/send-kitchen/", {}, key=key).status_code, 200)
        clash = self.post(f"/orders/{self.order.id}/lines/", self._line_body(), key=key)
        self.assertEqual(clash.status_code, 409)
        self.assertEqual(clash.data["error"]["code"], "idempotency_conflict")

    def test_another_user_cannot_replay_or_reuse_a_key(self):
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="idemcash", password="pass12345", role=User.Role.CASHIER
        )
        key = str(uuid.uuid4())
        self.post(f"/orders/{self.order.id}/lines/", self._line_body(), key=key)
        res = self.post(
            f"/orders/{self.order.id}/lines/", self._line_body(), key=key, user=cashier
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "idempotency_conflict")
        self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 1)

    def test_error_response_is_not_recorded_so_a_retry_runs_again(self):
        key = str(uuid.uuid4())
        refused = self.post(f"/orders/{self.order.id}/send-kitchen/", {}, key=key)
        self.assertEqual(refused.status_code, 400)  # nothing to send yet
        self.assertFalse(IdempotencyRecord.objects.filter(key=key).exists())

        add_order_line(tenant=self.tenant, order=self.order, menu_item=self.item)
        retried = self.post(f"/orders/{self.order.id}/send-kitchen/", {}, key=key)
        self.assertEqual(retried.status_code, 200, retried.data)
        self.assertFalse(retried.has_header(REPLAYED_HEADER))
        self.assertEqual(OrderLine.objects.get(order=self.order).status, OrderLine.Status.PREPARING)

    def test_validation_exception_rolls_back_and_records_nothing(self):
        key = str(uuid.uuid4())
        res = self.post(f"/orders/{self.order.id}/lines/", {"quantity": "1"}, key=key)
        self.assertEqual(res.status_code, 400)
        self.assertFalse(IdempotencyRecord.objects.filter(key=key).exists())

    def test_invalid_key_is_rejected(self):
        for bad in ("", " ", "has space", "x" * 129, "-leading-dash", "ключ"):
            res = self.post(f"/orders/{self.order.id}/lines/", self._line_body(), key=bad)
            self.assertEqual(res.status_code, 400, bad)
            self.assertEqual(res.data["error"]["code"], "invalid_idempotency_key")
        self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 0)

    def test_order_create_replay_returns_same_order(self):
        key = str(uuid.uuid4())
        body = {"table_label": "T7", "client_uuid": key}
        first = self.post("/orders/", body, key=key)
        second = self.post("/orders/", body, key=key)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.json()["data"]["id"], first.json()["data"]["id"])
        self.assertEqual(Order.objects.for_tenant(self.tenant).filter(table_label="T7").count(), 1)

    def test_bill_and_close_replays_do_not_double_apply(self):
        add_order_line(tenant=self.tenant, order=self.order, menu_item=self.item)
        bill_key = str(uuid.uuid4())
        bill_body = {"client_uuid": bill_key}
        billed = self.post(f"/orders/{self.order.id}/bill/", bill_body, key=bill_key)
        again = self.post(f"/orders/{self.order.id}/bill/", bill_body, key=bill_key)
        self.assertEqual(billed.status_code, 200, billed.data)
        self.assertEqual(again.json()["data"]["invoice"], billed.json()["data"]["invoice"])
        self.assertEqual(Invoice.objects.for_tenant(self.tenant).count(), 1)

        inv = Invoice.objects.for_tenant(self.tenant).get()
        pay_key = str(uuid.uuid4())
        pay_body = {"method": "cash", "amount": str(inv.total), "idempotency_key": pay_key}
        self.assertEqual(self.post(f"/billing/invoices/{inv.id}/payments/", pay_body, key=pay_key).status_code, 200)
        close_key = str(uuid.uuid4())
        closed = self.post(f"/billing/invoices/{inv.id}/close/", {}, key=close_key)
        replay = self.post(f"/billing/invoices/{inv.id}/close/", {}, key=close_key)
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["data"], closed.json()["data"])
        self.assertEqual(replay[REPLAYED_HEADER], "true")

    def test_payment_keeps_its_own_idempotency(self):
        """Payments are not wrapped: the header is the domain payment key (billing.md)."""
        add_order_line(tenant=self.tenant, order=self.order, menu_item=self.item)
        self.post(f"/orders/{self.order.id}/bill/", {})
        inv = Invoice.objects.for_tenant(self.tenant).get()
        key = str(uuid.uuid4())
        body = {"method": "cash", "amount": "10.00"}
        first = self.post(f"/billing/invoices/{inv.id}/payments/", body, key=key)
        second = self.post(f"/billing/invoices/{inv.id}/payments/", body, key=key)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertFalse(first.data["meta"]["replayed"])
        self.assertTrue(second.data["meta"]["replayed"])
        self.assertEqual(Payment.objects.filter(invoice=inv).count(), 1)
        self.assertFalse(IdempotencyRecord.objects.filter(key=key).exists())


class IdempotencyTenantIsolationTests(_Api, TestCase):
    def setUp(self):
        self.a, self.owner_a, self.item_a = _shop("idema")
        self.b, self.owner_b, self.item_b = _shop("idemb")
        self.client = APIClient()
        self.order_a = create_order(tenant=self.a, table_label="A1")
        self.order_b = create_order(tenant=self.b, table_label="B1")

    def test_same_key_in_two_shops_applies_in_each(self):
        key = str(uuid.uuid4())
        res_a = self.post(
            f"/orders/{self.order_a.id}/lines/",
            {"menu_item_id": str(self.item_a.id), "quantity": "1"},
            key=key, user=self.owner_a, slug="idema",
        )
        res_b = self.post(
            f"/orders/{self.order_b.id}/lines/",
            {"menu_item_id": str(self.item_b.id), "quantity": "1"},
            key=key, user=self.owner_b, slug="idemb",
        )
        self.assertEqual(res_a.status_code, 200, res_a.data)
        self.assertEqual(res_b.status_code, 200, res_b.data)
        self.assertFalse(res_b.has_header(REPLAYED_HEADER))
        self.assertEqual(OrderLine.objects.filter(order=self.order_a).count(), 1)
        self.assertEqual(OrderLine.objects.filter(order=self.order_b).count(), 1)
        self.assertEqual(
            sorted(IdempotencyRecord.objects.filter(key=key).values_list("tenant__slug", flat=True)),
            ["idema", "idemb"],
        )

    def test_other_shop_cannot_read_a_stored_response_with_the_key(self):
        key = str(uuid.uuid4())
        body = {"menu_item_id": str(self.item_a.id), "quantity": "1"}
        self.post(f"/orders/{self.order_a.id}/lines/", body, key=key, user=self.owner_a, slug="idema")
        # Shop B replays A's exact request (A's order id + A's key) with its own login.
        res = self.post(f"/orders/{self.order_a.id}/lines/", body, key=key, user=self.owner_b, slug="idemb")
        self.assertEqual(res.status_code, 404)
        self.assertNotIn("data", res.data)
        # User A + slug B is refused before the decorator runs.
        res = self.post(f"/orders/{self.order_a.id}/lines/", body, key=key, user=self.owner_a, slug="idemb")
        self.assertIn(res.status_code, (401, 403))
        self.assertEqual(OrderLine.objects.filter(order=self.order_a).count(), 1)


class PurgeAndLedgerTests(_Api, TestCase):
    def setUp(self):
        self.tenant, self.owner, self.item = _shop("idempurge")
        self.slug, self.user = "idempurge", self.owner
        self.client = APIClient()

    def _record(self, key, age_days):
        rec = IdempotencyRecord.objects.create(
            tenant=self.tenant, key=key, user=self.owner, method="POST", path="/x/",
            request_hash="0" * 64, response_status=200, response_body={},
        )
        IdempotencyRecord.objects.filter(pk=rec.pk).update(
            created_at=timezone.now() - timedelta(days=age_days)
        )

    def test_purge_old_idempotency_records(self):
        self._record("old", 45)
        self._record("recent", 3)
        self.assertEqual(purge_old_idempotency_records(30), 1)
        self.assertEqual(list(IdempotencyRecord.objects.values_list("key", flat=True)), ["recent"])
        self.assertEqual(purge_old_idempotency_records(days=1), 1)
        with self.assertRaises(ValueError):
            purge_old_idempotency_records(0)

    def test_sync_ledger_is_backward_compatible(self):
        cu = str(uuid.uuid4())
        payload = {"transactions": [{"client_uuid": cu, "kind": "order.add_line", "payload": {"a": 1}}]}
        first = self.post("/sync/transactions/", payload)
        second = self.post("/sync/transactions/", payload)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertTrue(first.data["data"]["results"][0]["created"])
        self.assertFalse(second.data["data"]["results"][0]["created"])
        self.assertEqual(
            set(first.data["data"]["results"][0]),
            {"id", "client_uuid", "kind", "status", "created_at", "created"},
        )
        self.assertEqual(SyncTransaction.objects.filter(tenant=self.tenant).count(), 1)


class ConcurrentSameKeyTests(TransactionTestCase):
    """Two requests with one key at the same time: exactly one applies."""

    def setUp(self):
        self.tenant, self.owner, self.item = _shop("idemrace")
        self.order = create_order(tenant=self.tenant, table_label="R1")

    def test_parallel_same_key_applies_once(self):
        from apps.orders import views as order_views

        real_add = order_views.add_order_line

        def slow_add(**kwargs):
            line = real_add(**kwargs)
            time.sleep(0.4)  # hold the first transaction open while the twin arrives
            return line

        key = str(uuid.uuid4())
        body = {"menu_item_id": str(self.item.id), "quantity": "1"}
        n = 2
        barrier = threading.Barrier(n)
        results: list = [None] * n

        def runner(i):
            client = APIClient()
            client.force_authenticate(user=self.owner)
            try:
                barrier.wait(timeout=10)
                if i == 1:
                    time.sleep(0.1)  # let request 0 claim the key first
                results[i] = client.post(
                    f"/api/v1/orders/{self.order.id}/lines/",
                    body,
                    format="json",
                    HTTP_X_TENANT_SLUG="idemrace",
                    HTTP_IDEMPOTENCY_KEY=key,
                )
            except Exception as exc:  # asserted below
                results[i] = exc
            finally:
                connection.close()

        with mock.patch.object(order_views, "add_order_line", side_effect=slow_add):
            threads = [threading.Thread(target=runner, args=(i,)) for i in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=30)

        self.assertTrue(all(getattr(r, "status_code", None) == 200 for r in results), msg=repr(results))
        self.assertEqual(sum(1 for r in results if r.has_header(REPLAYED_HEADER)), 1)
        self.assertEqual(results[0].json()["data"], results[1].json()["data"])
        self.assertEqual(OrderLine.objects.filter(order=self.order).count(), 1)
        self.assertEqual(IdempotencyRecord.objects.filter(key=key).count(), 1)
