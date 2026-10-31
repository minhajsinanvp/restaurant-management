from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.plan_modules import features_for_preset
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.orders.services import create_invoice_from_order, create_order
from apps.catalog.models import MenuItem
from apps.orders.services import add_order_line
from decimal import Decimal
from apps.tables.models import Table
from apps.tables.services import create_table


class TablesTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="tblcafe",
            name="Tbl Cafe",
            owner_email="owner@tblcafe.test",
            password="pass12345",
            # Restaurant + Reservations (server-gated switch, plan-modules.md).
            features=features_for_preset("restaurant") | {"tables.reservations"},
        )
        self.client = APIClient()
        # Kerala demo seed ships T1..T8; start these floor tests from an empty floor.
        Table.objects.for_tenant(self.tenant).delete()
        self.t5 = create_table(tenant=self.tenant, code="T5", name="Window 5", capacity=4)
        # Floor/table reads now need a shop member token (Phase 0 tenant auth).
        from rest_framework.authtoken.models import Token

        from apps.core.models import User

        owner = User.objects.get(email="owner@tblcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        self.read = {
            "HTTP_X_TENANT_SLUG": "tblcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

    def test_list_and_floor(self):
        res = self.client.get("/api/v1/tables/", **self.read)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"][0]["code"], "T5")

        floor = self.client.get("/api/v1/tables/floor/", **self.read)
        self.assertEqual(floor.status_code, 200)
        self.assertIsNone(floor.data["data"][0]["current_order_id"])

    def test_order_occupies_and_bill_frees(self):
        from apps.billing.services import close_invoice, record_payment

        order = create_order(tenant=self.tenant, table=self.t5)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.OCCUPIED)
        self.assertEqual(order.table_label, "T5")

        floor = self.client.get("/api/v1/tables/floor/", **self.read)
        self.assertEqual(floor.data["data"][0]["current_order_number"], order.number)

        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        add_order_line(
            tenant=self.tenant, order=order, menu_item=biryani, quantity=Decimal("1")
        )
        create_invoice_from_order(tenant=self.tenant, order=order)
        self.t5.refresh_from_db()
        # Open bill keeps table occupied until invoice closed
        self.assertEqual(self.t5.status, Table.Status.OCCUPIED)

        order.refresh_from_db()
        inv = order.invoice
        assert inv is not None
        record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=inv.total
        )
        close_invoice(tenant=self.tenant, invoice=inv)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.FREE)

    def test_update_and_soft_delete(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        User = get_user_model()
        owner = User.objects.get(email="owner@tblcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "tblcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

        patch = self.client.patch(
            f"/api/v1/tables/{self.t5.id}/",
            {"name": "Corner 5", "capacity": 6},
            format="json",
            **auth,
        )
        self.assertEqual(patch.status_code, 200)
        self.assertEqual(patch.data["data"]["name"], "Corner 5")
        self.assertEqual(patch.data["data"]["capacity"], 6)

        delete = self.client.delete(f"/api/v1/tables/{self.t5.id}/", **auth)
        self.assertEqual(delete.status_code, 200)
        self.assertFalse(delete.data["data"]["is_active"])

        listed = self.client.get("/api/v1/tables/", **self.read)
        codes = {t["code"] for t in listed.data["data"]}
        self.assertNotIn("T5", codes)

        # recreate same code reactivates
        again = self.client.post(
            "/api/v1/tables/",
            {"code": "T5", "name": "Window 5", "capacity": 4},
            format="json",
            **auth,
        )
        self.assertEqual(again.status_code, 201)
        self.assertTrue(again.data["data"]["is_active"])
        self.assertEqual(again.data["data"]["id"], str(self.t5.id))

    def test_cannot_remove_occupied(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        User = get_user_model()
        owner = User.objects.get(email="owner@tblcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "tblcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        create_order(tenant=self.tenant, table=self.t5)
        res = self.client.delete(f"/api/v1/tables/{self.t5.id}/", **auth)
        self.assertEqual(res.status_code, 400)
        self.assertIn("open ticket", res.data["error"]["message"].lower())

    def test_reservation_create_and_cancel_frees_table(self):
        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from rest_framework.authtoken.models import Token

        from apps.tables.models import Reservation, Table

        User = get_user_model()
        owner = User.objects.get(email="owner@tblcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "tblcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        starts = timezone.now().isoformat()
        create = self.client.post(
            "/api/v1/tables/reservations/",
            {
                "guest_name": "Asha",
                "party_size": 4,
                "starts_at": starts,
                "table_id": str(self.t5.id),
            },
            format="json",
            **auth,
        )
        self.assertEqual(create.status_code, 201)
        self.assertEqual(create.data["data"]["status"], "booked")
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.RESERVED)

        rid = create.data["data"]["id"]
        cancel = self.client.post(
            f"/api/v1/tables/reservations/{rid}/status/",
            {"status": "cancelled"},
            format="json",
            **auth,
        )
        self.assertEqual(cancel.status_code, 200)
        self.assertEqual(cancel.data["data"]["status"], "cancelled")
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.FREE)
        self.assertEqual(
            Reservation.objects.get(pk=rid).status, Reservation.Status.CANCELLED
        )

    def test_reserved_blocks_walk_in_until_seated(self):
        from datetime import timedelta

        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from rest_framework.authtoken.models import Token

        from apps.tables.models import Table

        User = get_user_model()
        owner = User.objects.get(email="owner@tblcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "tblcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        starts = timezone.now() + timedelta(minutes=30)
        create = self.client.post(
            "/api/v1/tables/reservations/",
            {
                "guest_name": "Bala",
                "party_size": 6,
                "starts_at": starts.isoformat(),
                "table_id": str(self.t5.id),
            },
            format="json",
            **auth,
        )
        self.assertEqual(create.status_code, 201)
        self.assertTrue(create.data["data"]["capacity_warning"])
        self.assertIn("hold_until", create.data["data"])

        blocked = self.client.post(
            "/api/v1/orders/",
            {"table_id": str(self.t5.id)},
            format="json",
            **auth,
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("reserved", blocked.data["error"]["message"].lower())

        rid = create.data["data"]["id"]
        seat = self.client.post(
            f"/api/v1/tables/reservations/{rid}/status/",
            {"status": "seated"},
            format="json",
            **auth,
        )
        self.assertEqual(seat.status_code, 200)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.FREE)

        opened = self.client.post(
            "/api/v1/orders/",
            {"table_id": str(self.t5.id)},
            format="json",
            **auth,
        )
        self.assertEqual(opened.status_code, 201)

    def _book(self, starts):
        return self.client.post(
            "/api/v1/tables/reservations/",
            {
                "guest_name": "Ravi",
                "party_size": 4,
                "starts_at": starts.isoformat(),
                "table_id": str(self.t5.id),
            },
            format="json",
            **self.read,
        )

    def _floor_status(self):
        floor = self.client.get("/api/v1/tables/floor/", **self.read)
        return floor.data["data"][0]["table"]["status"]

    def test_booking_tomorrow_leaves_table_open_for_walk_in(self):
        from datetime import timedelta

        from django.utils import timezone

        self.assertEqual(self._book(timezone.now() + timedelta(days=1)).status_code, 201)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.FREE)
        self.assertEqual(self._floor_status(), "free")

        opened = self.client.post(
            "/api/v1/orders/", {"table_id": str(self.t5.id)}, format="json", **self.read
        )
        self.assertEqual(opened.status_code, 201)

    def test_booking_within_the_hour_holds_table(self):
        from datetime import timedelta

        from django.utils import timezone

        self.assertEqual(self._book(timezone.now() + timedelta(minutes=45)).status_code, 201)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.RESERVED)
        self.assertEqual(self._floor_status(), "reserved")

        blocked = self.client.post(
            "/api/v1/orders/", {"table_id": str(self.t5.id)}, format="json", **self.read
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("reserved for ravi", blocked.data["error"]["message"].lower())

    def test_hold_window_is_hour_before_to_grace_after(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.tables.models import Reservation
        from apps.tables.services import active_booked_hold

        starts = timezone.now() + timedelta(hours=3)
        Reservation.objects.create(
            tenant=self.tenant, table=self.t5, guest_name="Ravi", starts_at=starts
        )

        def held(at):
            return active_booked_hold(tenant=self.tenant, table=self.t5, now=at)

        self.assertIsNone(held(starts - timedelta(minutes=61)))
        self.assertIsNotNone(held(starts - timedelta(minutes=59)))
        self.assertIsNotNone(held(starts + timedelta(minutes=14)))
        self.assertIsNone(held(starts + timedelta(minutes=16)))

    def test_floor_frees_table_saved_reserved_by_far_off_booking(self):
        """Tables marked reserved by an older server (booking days ahead) open again."""
        from datetime import timedelta

        from django.utils import timezone

        from apps.tables.models import Reservation

        Reservation.objects.create(
            tenant=self.tenant,
            table=self.t5,
            guest_name="Ravi",
            starts_at=timezone.now() + timedelta(days=3),
        )
        Table.objects.filter(pk=self.t5.pk).update(status=Table.Status.RESERVED)
        self.assertEqual(self._floor_status(), "free")

        opened = self.client.post(
            "/api/v1/orders/", {"table_id": str(self.t5.id)}, format="json", **self.read
        )
        self.assertEqual(opened.status_code, 201)
        self.t5.refresh_from_db()
        self.assertEqual(self.t5.status, Table.Status.OCCUPIED)
