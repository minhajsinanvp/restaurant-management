"""Who took the order / bill / payment + ``?taken_by=`` filters — docs/v2/types/staff-sales.md."""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice, Payment
from apps.billing.services import create_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.orders.services import add_order_line, create_invoice_from_order, create_order
from apps.tables.services import create_table


class StaffAttributionTests(TestCase):
    slug = "staffsales"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug,
            name="Staff Sales Cafe",
            owner_email=f"owner@{cls.slug}.test",
            password="pass12345",
        )
        cls.other_tenant = provision_trial_tenant(
            slug=f"{cls.slug}2",
            name="Other Cafe",
            owner_email=f"owner@{cls.slug}2.test",
            password="pass12345",
        )
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        # The Kerala demo seed creates "waiter" / "cashier" / "kitchen" logins.
        cls.waiter = User.objects.get(tenant=cls.tenant, login_name="waiter")
        cls.cashier = User.objects.get(tenant=cls.tenant, login_name="cashier")
        cls.waiter2 = User.objects.create_user(
            tenant=cls.tenant, login_name="wally", password="pass12345", role=User.Role.WAITER
        )
        cls.outsider = User.objects.get(tenant=cls.other_tenant, login_name="waiter")
        cls.item = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")

    def setUp(self):
        self.client = APIClient()

    # --- helpers -----------------------------------------------------------------

    def _auth(self, user: User, slug: str | None = None) -> dict:
        token, _ = Token.objects.get_or_create(user=user)
        return {
            "HTTP_X_TENANT_SLUG": slug or self.slug,
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

    def _post(self, path, body, user, **extra):
        return self.client.post(path, body, format="json", **self._auth(user), **extra)

    def _get(self, path, user):
        return self.client.get(path, **self._auth(user))

    def _api_order(self, user: User, **body) -> dict:
        res = self._post("/api/v1/orders/", {"table_label": "T1", **body}, user)
        self.assertEqual(res.status_code, 201, res.data)
        order = res.data["data"]
        line = self._post(
            f"/api/v1/orders/{order['id']}/lines/", {"menu_item_id": str(self.item.id)}, user
        )
        self.assertEqual(line.status_code, 200, line.data)
        return order

    def _ref(self, user: User) -> dict:
        return {"id": str(user.id), "username": user.login_name, "role": user.role}

    # --- recording ---------------------------------------------------------------

    def test_create_order_records_signed_in_user(self):
        order = self._api_order(self.waiter)
        self.assertEqual(order["taken_by"], self._ref(self.waiter))
        self.assertEqual(Order.objects.get(pk=order["id"]).taken_by_id, self.waiter.id)
        detail = self._get(f"/api/v1/orders/{order['id']}/", self.owner)
        self.assertEqual(detail.data["data"]["taken_by"], self._ref(self.waiter))

    def test_order_made_without_a_user_is_not_recorded(self):
        order = create_order(tenant=self.tenant, table_label="T9")
        self.assertIsNone(order.taken_by_id)
        res = self._get(f"/api/v1/orders/{order.id}/", self.owner)
        self.assertIsNone(res.data["data"]["taken_by"])

    def test_offline_replay_keeps_the_original_taker(self):
        client_uuid = str(uuid.uuid4())
        first = self._post(
            "/api/v1/orders/", {"table_label": "T2", "client_uuid": client_uuid}, self.waiter
        )
        self.assertEqual(first.status_code, 201, first.data)
        # Same ticket replayed later from the counter (another login): unchanged.
        again = self._post(
            "/api/v1/orders/", {"table_label": "T2", "client_uuid": client_uuid}, self.cashier
        )
        self.assertEqual(again.status_code, 201, again.data)
        self.assertEqual(again.data["data"]["id"], first.data["data"]["id"])
        self.assertEqual(again.data["data"]["taken_by"], self._ref(self.waiter))
        self.assertEqual(
            Order.objects.for_tenant(self.tenant).filter(client_uuid=client_uuid).count(), 1
        )
        self.assertEqual(
            Order.objects.get(pk=first.data["data"]["id"]).taken_by_id, self.waiter.id
        )

    def test_idempotency_key_replay_keeps_the_original_taker(self):
        key = f"ord-{uuid.uuid4()}"
        first = self._post(
            "/api/v1/orders/", {"table_label": "T2"}, self.waiter, HTTP_IDEMPOTENCY_KEY=key
        )
        self.assertEqual(first.status_code, 201, first.data)
        again = self._post(
            "/api/v1/orders/", {"table_label": "T2"}, self.waiter, HTTP_IDEMPOTENCY_KEY=key
        )
        self.assertEqual(again.status_code, 201)
        self.assertEqual(again.data["data"]["id"], first.data["data"]["id"])
        self.assertEqual(
            Order.objects.get(pk=first.data["data"]["id"]).taken_by_id, self.waiter.id
        )

    def test_bill_from_order_snapshots_order_taker_and_payment_records_receiver(self):
        order = self._api_order(self.waiter)
        # The counter cashier bills the waiter's table and takes the cash.
        billed = self._post(f"/api/v1/orders/{order['id']}/bill/", {}, self.cashier)
        self.assertEqual(billed.status_code, 200, billed.data)
        invoice_id = str(billed.data["data"]["invoice"])
        inv = Invoice.objects.get(pk=invoice_id)
        self.assertEqual(inv.taken_by_id, self.waiter.id)

        key = f"pay-{uuid.uuid4()}"
        paid = self._post(
            f"/api/v1/billing/invoices/{invoice_id}/payments/",
            {"method": "cash", "amount": str(inv.total), "idempotency_key": key},
            self.cashier,
        )
        self.assertEqual(paid.status_code, 200, paid.data)
        body = paid.data["data"]
        self.assertEqual(body["taken_by"], self._ref(self.waiter))
        self.assertEqual(body["payments"][0]["received_by"], self._ref(self.cashier))
        payment = Payment.objects.get(pk=paid.data["meta"]["payment_id"])
        self.assertEqual(payment.received_by_id, self.cashier.id)

        # Replay of the same payment key by someone else: original person kept.
        replay = self._post(
            f"/api/v1/billing/invoices/{invoice_id}/payments/",
            {"method": "cash", "amount": str(inv.total), "idempotency_key": key},
            self.owner,
        )
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertTrue(replay.data["meta"]["replayed"])
        payment.refresh_from_db()
        self.assertEqual(payment.received_by_id, self.cashier.id)
        self.assertEqual(Payment.objects.filter(invoice_id=invoice_id).count(), 1)

        detail = self._get(f"/api/v1/billing/invoices/{invoice_id}/", self.owner)
        self.assertEqual(detail.data["data"]["taken_by"], self._ref(self.waiter))
        self.assertEqual(
            detail.data["data"]["payments"][0]["received_by"], self._ref(self.cashier)
        )

    def test_bill_replay_with_client_uuid_keeps_taker(self):
        order = self._api_order(self.waiter)
        client_uuid = str(uuid.uuid4())
        first = self._post(
            f"/api/v1/orders/{order['id']}/bill/", {"client_uuid": client_uuid}, self.waiter
        )
        self.assertEqual(first.status_code, 200, first.data)
        inv = Invoice.objects.get(client_uuid=client_uuid)
        self.assertEqual(inv.taken_by_id, self.waiter.id)
        # Replay by the counter with the same bill uuid: no new bill, taker unchanged.
        again = self._post(
            f"/api/v1/orders/{order['id']}/bill/", {"client_uuid": client_uuid}, self.cashier
        )
        self.assertEqual(again.status_code, 200, again.data)
        inv.refresh_from_db()
        self.assertEqual(inv.taken_by_id, self.waiter.id)
        self.assertEqual(Invoice.objects.filter(client_uuid=client_uuid).count(), 1)

    def test_unrecorded_order_bills_as_not_recorded(self):
        order = create_order(tenant=self.tenant, table_label="T7")
        add_order_line(tenant=self.tenant, order=order, menu_item=self.item)
        res = self._post(f"/api/v1/orders/{order.id}/bill/", {}, self.cashier)
        self.assertEqual(res.status_code, 200, res.data)
        inv = Invoice.objects.get(pk=res.data["data"]["invoice"])
        # Snapshot of the order's (empty) taker — not the person pressing Bill.
        self.assertIsNone(inv.taken_by_id)

    def test_direct_bill_records_signed_in_user(self):
        res = self._post("/api/v1/billing/invoices/", {}, self.cashier)
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["taken_by"], self._ref(self.cashier))
        self.assertEqual(Invoice.objects.get(pk=res.data["data"]["id"]).taken_by_id, self.cashier.id)

    def test_table_move_to_empty_table_copies_taker(self):
        order = self._api_order(self.waiter)
        line_id = self._get(f"/api/v1/orders/{order['id']}/", self.waiter).data["data"]["lines"][0]["id"]
        self._post(
            f"/api/v1/orders/{order['id']}/lines/", {"menu_item_id": str(self.item.id)}, self.waiter
        )
        free = create_table(tenant=self.tenant, code="SS1")
        # The manager moves one item to a free table: the new ticket is still the waiter's.
        res = self._post(
            f"/api/v1/orders/{order['id']}/move-lines/",
            {"line_ids": [line_id], "to_table_id": str(free.id)},
            self.owner,
        )
        self.assertEqual(res.status_code, 200, res.data)
        target = res.data["data"]["to_order"]
        self.assertNotEqual(target["id"], order["id"])
        self.assertEqual(target["taken_by"], self._ref(self.waiter))
        self.assertEqual(Order.objects.get(pk=target["id"]).taken_by_id, self.waiter.id)

    def test_services_refuse_another_shops_user(self):
        with self.assertRaises(ValueError):
            create_order(tenant=self.tenant, table_label="X", taken_by=self.outsider)
        with self.assertRaises(ValueError):
            create_invoice(tenant=self.tenant, taken_by=self.outsider)
        inv = create_invoice(tenant=self.tenant)
        with self.assertRaises(ValueError):
            record_payment(
                tenant=self.tenant,
                invoice=inv,
                method="cash",
                amount=Decimal("1"),
                received_by=self.outsider,
            )

    def test_service_billing_copies_order_taker(self):
        order = create_order(tenant=self.tenant, table_label="T8", taken_by=self.waiter2)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.item)
        order = create_invoice_from_order(tenant=self.tenant, order=order)
        self.assertEqual(order.invoice.taken_by_id, self.waiter2.id)

    # --- filters -----------------------------------------------------------------

    def test_orders_taken_by_filter(self):
        mine = self._api_order(self.waiter)
        theirs = self._api_order(self.waiter2)
        legacy = create_order(tenant=self.tenant, table_label="T5")

        def ids(query, user=None):
            res = self._get(f"/api/v1/orders/?{query}", user or self.owner)
            self.assertEqual(res.status_code, 200, res.data)
            return {row["id"] for row in res.data["data"]}

        self.assertEqual(ids(f"taken_by={self.waiter.id}"), {mine["id"]})
        self.assertEqual(ids(f"taken_by={self.waiter2.id}&active=1"), {theirs["id"]})
        self.assertEqual(ids("taken_by=me", self.waiter), {mine["id"]})
        self.assertEqual(ids("taken_by=ME", self.waiter2), {theirs["id"]})
        self.assertIn(str(legacy.id), ids("taken_by=none"))
        self.assertFalse({mine["id"], theirs["id"]} & ids("taken_by=none"))
        self.assertEqual(ids("taken_by=me"), set())  # the owner took none
        # Another shop's user id simply matches nothing here.
        self.assertEqual(ids(f"taken_by={self.outsider.id}"), set())
        everything = ids("")
        self.assertTrue({mine["id"], theirs["id"], str(legacy.id)} <= everything)

        bad = self._get("/api/v1/orders/?taken_by=raju", self.owner)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.data["error"]["code"], "validation_error")
        self.assertIn("taken_by", bad.data["error"]["details"])

    def test_invoices_taken_by_filter(self):
        mine = self._post("/api/v1/billing/invoices/", {}, self.cashier).data["data"]["id"]
        order = self._api_order(self.waiter)
        waiters = str(
            self._post(f"/api/v1/orders/{order['id']}/bill/", {}, self.cashier).data["data"]["invoice"]
        )
        legacy = str(create_invoice(tenant=self.tenant).id)

        def ids(query, user=None):
            res = self._get(f"/api/v1/billing/invoices/?{query}", user or self.owner)
            self.assertEqual(res.status_code, 200, res.data)
            return {row["id"] for row in res.data["data"]}

        self.assertEqual(ids(f"taken_by={self.waiter.id}"), {waiters})
        self.assertEqual(ids("taken_by=me", self.cashier), {mine})
        self.assertEqual(ids("taken_by=none"), {legacy})
        self.assertEqual(ids(f"taken_by={self.cashier.id}&status=open"), {mine})
        self.assertEqual(ids(f"taken_by={self.outsider.id}"), set())

        bad = self._get("/api/v1/billing/invoices/?taken_by=not-a-uuid", self.owner)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.data["error"]["code"], "validation_error")

    def test_order_list_queries_do_not_grow_with_takers(self):
        auth = self._auth(self.owner)

        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get("/api/v1/orders/?active=1", **auth).status_code, 200)
            return len(ctx.captured_queries)

        self._api_order(self.waiter)
        count()  # warm per-request caches
        base = count()
        self._api_order(self.waiter2)
        self._api_order(self.cashier)
        self.assertEqual(count(), base)

    def test_invoice_list_queries_do_not_grow_with_takers(self):
        auth = self._auth(self.owner)

        def count():
            with CaptureQueriesContext(connection) as ctx:
                res = self.client.get("/api/v1/billing/invoices/", **auth)
                self.assertEqual(res.status_code, 200)
            return len(ctx.captured_queries)

        self._post("/api/v1/billing/invoices/", {}, self.cashier)
        count()
        base = count()
        self._post("/api/v1/billing/invoices/", {}, self.owner)
        order = self._api_order(self.waiter)
        self._post(f"/api/v1/orders/{order['id']}/bill/", {}, self.cashier)
        self.assertEqual(count(), base)
