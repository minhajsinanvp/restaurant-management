"""Available / not available — docs/v2/types/item-availability.md."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.models import Category, MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.models import OrderLine
from apps.orders.services import add_order_line, create_order, send_to_kitchen

BULK = "/api/v1/catalog/items/availability/"


def _token(tenant, role=User.Role.OWNER, login=None):
    if role == User.Role.OWNER:
        user = User.objects.filter(tenant=tenant, role=User.Role.OWNER).first()
    else:
        user = User.objects.create_user(
            tenant=tenant, login_name=login or f"u-{role}", password="pass12345", role=role
        )
    return Token.objects.get_or_create(user=user)[0].key


class _Shop(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="availcafe", name="Avail Cafe", owner_email="owner@availcafe.test", password="pass12345"
        )
        cls.other = provision_trial_tenant(
            slug="availother", name="Other", owner_email="owner@availother.test", password="pass12345"
        )
        cls.owner_token = _token(cls.tenant)
        cls.other_token = _token(cls.other)
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")

    def setUp(self):
        self.client = APIClient()

    def api(self, method, path, data=None, *, token=None, slug="availcafe"):
        headers = {"HTTP_X_TENANT_SLUG": slug, "HTTP_AUTHORIZATION": f"Token {token or self.owner_token}"}
        return getattr(self.client, method)(path, data or {}, format="json", **headers)

    def items(self):
        return MenuItem.objects.for_tenant(self.tenant).filter(is_active=True)


class ItemAvailabilityTests(_Shop):
    def test_new_items_are_available_and_payload_has_flag(self):
        res = self.api("get", "/api/v1/catalog/items/")
        self.assertEqual(res.status_code, 200)
        rows = res.json()["data"]
        self.assertTrue(rows)
        self.assertTrue(all(r["is_available"] is True for r in rows))

    def test_patch_one_item_unavailable_is_audited(self):
        res = self.api("patch", f"/api/v1/catalog/items/{self.biryani.id}/", {"is_available": False})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["data"]["is_available"])
        # Still on the menu — not available is not removed.
        self.assertTrue(res.json()["data"]["is_active"])
        log = AuditLog.objects.filter(action="catalog.item.update", object_id=str(self.biryani.id)).latest(
            "created_at"
        )
        self.assertEqual(log.payload["changed"], ["is_available"])
        self.assertEqual(log.payload["after"]["is_available"], "False")

    def test_bulk_selected_ids(self):
        ids = list(self.items().values_list("id", flat=True)[:3])
        res = self.api("post", BULK, {"is_available": False, "item_ids": [str(i) for i in ids]})
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["updated"], 3)
        self.assertEqual(sorted(data["changed_ids"]), sorted(str(i) for i in ids))
        self.assertEqual(self.items().filter(is_available=False).count(), 3)

        # Idempotent: a repeat changes nothing and writes no audit row.
        before = AuditLog.objects.filter(action="catalog.item.availability").count()
        res = self.api("post", BULK, {"is_available": False, "item_ids": [str(i) for i in ids]})
        self.assertEqual(res.json()["data"]["updated"], 0)
        self.assertEqual(AuditLog.objects.filter(action="catalog.item.availability").count(), before)

    def test_bulk_category_then_all(self):
        cat = self.biryani.category
        in_cat = self.items().filter(category=cat).count()
        res = self.api("post", BULK, {"is_available": False, "category_id": str(cat.id)})
        self.assertEqual(res.json()["data"]["updated"], in_cat)
        self.assertEqual(
            set(self.items().filter(is_available=False).values_list("category_id", flat=True)), {cat.id}
        )
        log = AuditLog.objects.filter(action="catalog.item.availability").latest("created_at")
        self.assertEqual(log.payload["scope"], "category")
        self.assertEqual(log.payload["category_id"], str(cat.id))

        res = self.api("post", BULK, {"is_available": False, "all": True})
        self.assertEqual(res.json()["data"]["updated"], self.items().count() - in_cat)
        self.assertFalse(self.items().filter(is_available=True).exists())

        res = self.api("post", BULK, {"is_available": True, "all": True})
        self.assertEqual(res.json()["data"]["updated"], self.items().count())
        self.assertFalse(self.items().filter(is_available=False).exists())

    def test_bulk_all_skips_removed_items(self):
        removed = self.items().exclude(pk=self.biryani.pk).first()
        removed.is_active = False
        removed.save(update_fields=["is_active"])
        self.api("post", BULK, {"is_available": False, "all": True})
        removed.refresh_from_db()
        self.assertTrue(removed.is_available)

    def test_bulk_never_touches_other_shop(self):
        self.api("post", BULK, {"is_available": False, "all": True})
        self.assertFalse(MenuItem.objects.for_tenant(self.other).filter(is_available=False).exists())

    def test_bulk_foreign_or_unknown_id_fails_whole_call(self):
        theirs = MenuItem.objects.for_tenant(self.other).first()
        res = self.api(
            "post", BULK, {"is_available": False, "item_ids": [str(self.biryani.id), str(theirs.id)]}
        )
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json()["error"]["details"]["item_ids"], [str(theirs.id)])
        self.biryani.refresh_from_db()
        self.assertTrue(self.biryani.is_available)

    def test_bulk_foreign_category_is_not_found(self):
        theirs = Category.objects.for_tenant(self.other).first()
        res = self.api("post", BULK, {"is_available": False, "category_id": str(theirs.id)})
        self.assertEqual(res.status_code, 404)

    def test_bulk_needs_exactly_one_scope(self):
        cat = self.biryani.category
        for body in (
            {"is_available": False},
            {"is_available": False, "all": False},
            {"is_available": False, "all": True, "category_id": str(cat.id)},
            {"is_available": False, "item_ids": []},
            {"all": True},
        ):
            with self.subTest(body=body):
                res = self.api("post", BULK, body)
                self.assertEqual(res.status_code, 400)

    def test_floor_and_kitchen_roles_cannot_toggle(self):
        for role in (User.Role.CASHIER, User.Role.WAITER, User.Role.KITCHEN):
            tok = _token(self.tenant, role, login=f"s{role}")
            with self.subTest(role=role):
                res = self.api("post", BULK, {"is_available": False, "all": True}, token=tok)
                self.assertEqual(res.status_code, 403)
                res = self.api(
                    "patch", f"/api/v1/catalog/items/{self.biryani.id}/", {"is_available": False}, token=tok
                )
                self.assertEqual(res.status_code, 403)
        self.assertFalse(self.items().filter(is_available=False).exists())


class NotAvailableOrderingTests(_Shop):
    def setUp(self):
        super().setUp()
        self.order = create_order(tenant=self.tenant, table_label="T1")

    def mark_unavailable(self, item):
        item.is_available = False
        item.save(update_fields=["is_available"])

    def test_cannot_add_unavailable_item(self):
        self.mark_unavailable(self.biryani)
        res = self.api(
            "post", f"/api/v1/orders/{self.order.id}/lines/", {"menu_item_id": str(self.biryani.id), "quantity": "1"}
        )
        self.assertEqual(res.status_code, 400)
        err = res.json()["error"]
        self.assertEqual(err["code"], "item_unavailable")
        self.assertEqual(err["message"], "Chicken Biryani is not available right now.")
        self.assertEqual(err["details"]["menu_item_id"], str(self.biryani.id))
        self.assertFalse(self.order.lines.exists())

    def test_cannot_add_removed_item(self):
        self.biryani.is_active = False
        self.biryani.save(update_fields=["is_active"])
        res = self.api(
            "post", f"/api/v1/orders/{self.order.id}/lines/", {"menu_item_id": str(self.biryani.id), "quantity": "1"}
        )
        self.assertEqual(res.json()["error"]["code"], "item_unavailable")
        self.assertEqual(res.json()["error"]["message"], "Chicken Biryani is no longer on the menu.")

    def test_lines_added_before_still_fire_and_can_shrink_not_grow(self):
        line = add_order_line(
            tenant=self.tenant, order=self.order, menu_item=self.biryani, quantity=Decimal("2")
        )
        self.mark_unavailable(self.biryani)
        send_to_kitchen(tenant=self.tenant, order=self.order)
        line.refresh_from_db()
        self.assertEqual(line.status, OrderLine.Status.PREPARING)

        res = self.api("post", f"/api/v1/orders/lines/{line.id}/quantity/", {"quantity": "3"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "item_unavailable")
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal("2"))

    def test_available_again_can_be_added(self):
        self.mark_unavailable(self.biryani)
        self.api("post", BULK, {"is_available": True, "item_ids": [str(self.biryani.id)]})
        res = self.api(
            "post", f"/api/v1/orders/{self.order.id}/lines/", {"menu_item_id": str(self.biryani.id), "quantity": "1"}
        )
        self.assertEqual(res.status_code, 200, res.content)
