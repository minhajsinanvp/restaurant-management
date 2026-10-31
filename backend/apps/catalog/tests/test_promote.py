"""Promote an item — docs/v2/types/promote-item.md."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.describe import describe_rows
from apps.audit.models import AuditLog
from apps.catalog.models import MenuItem, MenuItemPromotion
from apps.catalog.promotion_services import day_end_after, end_expired_promotions
from apps.core.models import User
from apps.core.services import provision_trial_tenant

IST = ZoneInfo("Asia/Kolkata")
ITEMS = "/api/v1/catalog/items/"
PROMOTED = "/api/v1/catalog/items/promoted/"


def _promote_url(item) -> str:
    return f"/api/v1/catalog/items/{item.id}/promote/"


def _user(tenant, role, login):
    return User.objects.create_user(tenant=tenant, login_name=login, password="pass12345", role=role)


def _token(user) -> str:
    return Token.objects.get_or_create(user=user)[0].key


class _Shop(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="promocafe", name="Promo Cafe", owner_email="owner@promocafe.test", password="pass12345"
        )
        cls.other = provision_trial_tenant(
            slug="promoother", name="Other", owner_email="owner@promoother.test", password="pass12345"
        )
        cls.owner = User.objects.get(tenant=cls.tenant, role=User.Role.OWNER)
        cls.manager = _user(cls.tenant, User.Role.MANAGER, "ramesh")
        cls.cashier = _user(cls.tenant, User.Role.CASHIER, "sajeev")
        cls.waiter = _user(cls.tenant, User.Role.WAITER, "anu")
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")
        cls.other_item = MenuItem.objects.for_tenant(cls.other).filter(is_active=True).first()

    def setUp(self):
        self.client = APIClient()

    def api(self, method, path, data=None, *, user=None, slug="promocafe"):
        headers = {
            "HTTP_X_TENANT_SLUG": slug,
            "HTTP_AUTHORIZATION": f"Token {_token(user or self.owner)}",
        }
        return getattr(self.client, method)(path, data or {}, format="json", **headers)

    def promote(self, item=None, on=True, user=None):
        return self.api("post", _promote_url(item or self.biryani), {"promoted": on}, user=user)

    def listed(self, user=None) -> dict:
        rows = self.api("get", ITEMS, user=user).json()["data"]
        return {r["id"]: r for r in rows}


class DayEndTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="dayendcafe", name="Day End", owner_email="o@dayend.test", password="pass12345"
        )

    def test_afternoon_ends_next_morning_at_five(self):
        at = datetime(2026, 10, 31, 15, 10, tzinfo=IST)
        self.assertEqual(day_end_after(self.tenant, at), datetime(2026, 11, 1, 5, 0, tzinfo=IST))

    def test_after_midnight_ends_the_same_morning(self):
        at = datetime(2026, 11, 1, 1, 30, tzinfo=IST)
        self.assertEqual(day_end_after(self.tenant, at), datetime(2026, 11, 1, 5, 0, tzinfo=IST))

    def test_exactly_five_ends_next_day(self):
        at = datetime(2026, 11, 1, 5, 0, tzinfo=IST)
        self.assertEqual(day_end_after(self.tenant, at), datetime(2026, 11, 2, 5, 0, tzinfo=IST))

    def test_utc_input_uses_shop_time(self):
        at = datetime(2026, 10, 31, 22, 0, tzinfo=ZoneInfo("UTC"))  # 03:30 IST on 1 Nov
        self.assertEqual(day_end_after(self.tenant, at), datetime(2026, 11, 1, 5, 0, tzinfo=IST))


class PromoteTests(_Shop):
    def test_manager_promotes_and_everyone_sees_it(self):
        res = self.promote(user=self.manager)
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["menu_item_id"], str(self.biryani.id))
        promo = data["promotion"]
        self.assertEqual(promo["started_by"]["username"], "ramesh")
        row = MenuItemPromotion.objects.get(pk=promo["id"])
        self.assertEqual(row.ends_at, day_end_after(self.tenant, row.started_at))
        self.assertEqual(row.end_reason, "")

        # The waiter's menu and the POS poll both carry it.
        item = self.listed(user=self.waiter)[str(self.biryani.id)]
        self.assertEqual(item["promotion"]["id"], promo["id"])
        others = [r for r in self.listed(user=self.waiter).values() if r["id"] != str(self.biryani.id)]
        self.assertTrue(all(r["promotion"] is None for r in others))
        polled = self.api("get", PROMOTED, user=self.waiter)
        self.assertEqual(polled.status_code, 200)
        self.assertEqual(
            polled.json()["data"],
            [{"menu_item_id": str(self.biryani.id), "promotion": promo}],
        )
        detail = self.api("get", f"{ITEMS}{self.biryani.id}/", user=self.cashier).json()["data"]
        self.assertEqual(detail["promotion"]["id"], promo["id"])

        log = AuditLog.objects.get(action="catalog.item.promote")
        self.assertEqual(log.actor, self.manager)
        self.assertEqual(log.object_id, str(self.biryani.id))
        self.assertEqual(log.payload["name"], "Chicken Biryani")
        self.assertEqual(log.payload["ends_at"], row.ends_at.isoformat())

    def test_promote_twice_keeps_the_same_run(self):
        first = self.promote().json()["data"]["promotion"]
        again = self.promote().json()["data"]["promotion"]
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(MenuItemPromotion.objects.count(), 1)
        self.assertEqual(AuditLog.objects.filter(action="catalog.item.promote").count(), 1)

    def test_stop_and_stop_again(self):
        self.promote()
        res = self.promote(on=False, user=self.manager)
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.json()["data"]["promotion"])
        row = MenuItemPromotion.objects.get()
        self.assertEqual(row.end_reason, "stopped")
        self.assertEqual(row.stopped_by, self.manager)
        self.assertIsNotNone(row.stopped_at)
        self.assertIsNone(self.listed()[str(self.biryani.id)]["promotion"])
        self.assertEqual(self.api("get", PROMOTED).json()["data"], [])
        log = AuditLog.objects.get(action="catalog.item.promote_stop")
        self.assertEqual(log.payload["started_at"], row.started_at.isoformat())

        # Not on: nothing changes, no audit row.
        self.assertIsNone(self.promote(on=False).json()["data"]["promotion"])
        self.assertEqual(AuditLog.objects.filter(action="catalog.item.promote_stop").count(), 1)

        # On again = a new run (history kept for Reports).
        self.promote()
        self.assertEqual(MenuItemPromotion.objects.count(), 2)

    def test_cashier_and_waiter_cannot_switch_it(self):
        for user in (self.cashier, self.waiter):
            res = self.promote(user=user)
            self.assertEqual(res.status_code, 403, user.role)
            self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        self.assertFalse(MenuItemPromotion.objects.exists())

    def test_promoted_must_be_a_boolean(self):
        for body in ({}, {"promoted": "true"}, {"promoted": 1}, {"promoted": None}):
            res = self.api("post", _promote_url(self.biryani), body)
            self.assertEqual(res.status_code, 400, body)
            err = res.json()["error"]
            self.assertEqual(err["code"], "validation_error")
            self.assertIn("promoted", err["details"])
        self.assertFalse(MenuItemPromotion.objects.exists())

    def test_other_shop_and_removed_items_are_not_found(self):
        self.assertEqual(self.promote(item=self.other_item).status_code, 404)
        self.biryani.is_active = False
        self.biryani.save(update_fields=["is_active"])
        self.assertEqual(self.promote().status_code, 404)
        self.assertFalse(MenuItemPromotion.objects.exists())

    def test_removing_the_item_ends_its_promotion(self):
        self.promote()
        res = self.api("delete", f"{ITEMS}{self.biryani.id}/")
        self.assertEqual(res.status_code, 200)
        row = MenuItemPromotion.objects.get()
        self.assertEqual(row.end_reason, "removed")
        self.assertIsNone(row.stopped_by)
        self.assertEqual(self.api("get", PROMOTED).json()["data"], [])

    def test_not_available_item_can_be_promoted(self):
        self.biryani.is_available = False
        self.biryani.save(update_fields=["is_available"])
        res = self.promote()
        self.assertEqual(res.status_code, 200)
        self.assertIsNotNone(res.json()["data"]["promotion"])
        # The poll still lists it; screens hide it while not available.
        self.assertEqual(len(self.api("get", PROMOTED).json()["data"]), 1)

    def test_other_shop_never_sees_it(self):
        self.promote()
        res = self.api("get", PROMOTED, user=User.objects.get(tenant=self.other, role="owner"), slug="promoother")
        self.assertEqual(res.json()["data"], [])

    def test_menu_list_query_count_does_not_grow_with_promotions(self):
        def count() -> int:
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.api("get", ITEMS).status_code, 200)
            return len(ctx.captured_queries)

        self.promote()
        one = count()
        for item in MenuItem.objects.for_tenant(self.tenant).filter(is_active=True).exclude(pk=self.biryani.pk)[:3]:
            self.promote(item=item)
        self.assertEqual(count(), one)


class DayEndRunTests(_Shop):
    def age(self, hours: int = 1):
        """Move the open run so its day end passed ``hours`` ago."""
        row = MenuItemPromotion.objects.get(stopped_at__isnull=True)
        ends = timezone.now() - timedelta(hours=hours)
        MenuItemPromotion.objects.filter(pk=row.pk).update(started_at=ends - timedelta(hours=14), ends_at=ends)
        return MenuItemPromotion.objects.get(pk=row.pk)

    def test_past_day_end_is_off_before_the_task_runs(self):
        self.promote()
        self.age()
        self.assertIsNone(self.listed()[str(self.biryani.id)]["promotion"])
        self.assertEqual(self.api("get", PROMOTED).json()["data"], [])
        # Switching it on again closes the old run as day end first.
        new = self.promote().json()["data"]["promotion"]
        old = MenuItemPromotion.objects.exclude(pk=new["id"]).get()
        self.assertEqual(old.end_reason, "day_end")
        self.assertEqual(old.stopped_at, old.ends_at)

    def test_task_closes_and_audits_once_per_shop(self):
        lime = MenuItem.objects.for_tenant(self.tenant).filter(is_active=True).exclude(pk=self.biryani.pk).first()
        self.promote()
        self.age()
        self.promote(item=lime)
        lime_row = MenuItemPromotion.objects.get(menu_item=lime)
        MenuItemPromotion.objects.filter(pk=lime_row.pk).update(ends_at=timezone.now() - timedelta(minutes=5))
        # A run still on in another shop is left alone.
        self.api("post", _promote_url(self.other_item), {"promoted": True},
                 user=User.objects.get(tenant=self.other, role="owner"), slug="promoother")

        self.assertEqual(end_expired_promotions(), 2)
        rows = MenuItemPromotion.objects.filter(tenant=self.tenant)
        self.assertTrue(all(r.end_reason == "day_end" and r.stopped_at == r.ends_at for r in rows))
        self.assertTrue(MenuItemPromotion.objects.filter(tenant=self.other, stopped_at__isnull=True).exists())
        log = AuditLog.objects.get(action="catalog.item.promote_end")
        self.assertIsNone(log.actor)
        self.assertEqual(log.tenant, self.tenant)
        self.assertEqual(sorted(log.payload["names"]), sorted(["Chicken Biryani", lime.name]))

        # Idempotent.
        self.assertEqual(end_expired_promotions(), 0)
        self.assertEqual(AuditLog.objects.filter(action="catalog.item.promote_end").count(), 1)


class PromoteActivityTests(_Shop):
    def test_activity_sentences(self):
        self.promote(user=self.manager)
        self.promote(on=False, user=self.manager)
        rows = list(AuditLog.objects.filter(action__startswith="catalog.item.promote").order_by("created_at"))
        described, _ = describe_rows(rows)
        self.assertEqual(described[0]["text"], "promoted Chicken Biryani for waiters until the day ends")
        self.assertEqual(described[0]["label"], "Promoted")
        self.assertEqual(described[1]["text"], "stopped promoting Chicken Biryani")

        self.promote()
        MenuItemPromotion.objects.filter(stopped_at__isnull=True).update(
            ends_at=timezone.now() - timedelta(minutes=1)
        )
        end_expired_promotions()
        described, _ = describe_rows([AuditLog.objects.get(action="catalog.item.promote_end")])
        self.assertEqual(described[0]["text"], "Promote ended at day end: Chicken Biryani")
