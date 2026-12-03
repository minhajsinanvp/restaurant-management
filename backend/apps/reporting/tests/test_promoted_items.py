"""Reports › Promoted items — docs/v2/types/promote-item.md § Report."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.catalog.models import MenuItem, MenuItemPromotion
from apps.catalog.promotion_services import start_promotion, stop_promotion
from apps.core.branch_services import create_branch, ensure_default_branch
from apps.core.models import PlanFeature, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import OrderLine
from apps.orders.services import add_order_line, cancel_order, create_order, void_order_line
from apps.reporting.promoted_items import build_promoted_report

IST = ZoneInfo("Asia/Kolkata")


class PromotedReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="promorpt", name="Promo Rpt", owner_email="owner@promorpt.test", password="pass12345"
        )
        PlanFeature.objects.update_or_create(
            plan=cls.tenant.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        cls.main = ensure_default_branch(tenant=cls.tenant)
        cls.east = create_branch(tenant=cls.tenant, code="east", name="East")
        cls.owner = User.objects.get(email="owner@promorpt.test")
        cls.manager = User.objects.create_user(
            tenant=cls.tenant, login_name="ramesh", password="pass12345", role=User.Role.MANAGER
        )
        cls.anu = User.objects.create_user(
            tenant=cls.tenant, login_name="anu", password="pass12345", role=User.Role.WAITER
        )
        cls.rahul = User.objects.create_user(
            tenant=cls.tenant, login_name="rahul", password="pass12345", role=User.Role.WAITER
        )
        cls.cashier = User.objects.get(tenant=cls.tenant, login_name="cashier")
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")
        cls.other = (
            MenuItem.objects.for_tenant(cls.tenant).filter(is_active=True).exclude(pk=cls.biryani.pk).first()
        )

    def setUp(self):
        """Every test runs at yesterday 2 pm shop time. A promotion ends by itself at the
        shop's day end (05:00), so a run started "3 h ago" from a real clock reading 06:50
        lasted only minutes and the counts came out 0 (failed between 5 and 8 am)."""
        super().setUp()
        real_now = timezone.now
        start = real_now()
        shift = (start.astimezone(IST) - timedelta(days=1)).replace(
            hour=14, minute=0, second=0, microsecond=0
        ) - start
        # The clock keeps ticking (a frozen one makes a sale "now" equal the report's "now").
        clock = mock.patch("django.utils.timezone.now", side_effect=lambda: real_now() + shift)
        clock.start()
        self.addCleanup(clock.stop)

    def sell(self, waiter, qty="1", item=None, branch=None, at=None):
        order = create_order(tenant=self.tenant, table_label="T1", branch=branch or self.main, taken_by=waiter)
        line = add_order_line(
            tenant=self.tenant, order=order, menu_item=item or self.biryani, quantity=Decimal(qty)
        )
        if at is not None:
            OrderLine.objects.filter(pk=line.pk).update(created_at=at)
        return order, line

    def report(self, **kw):
        """Yesterday + today (shop time) unless asked, so runs started hours ago never fall
        outside the period when the suite runs just after midnight."""
        if not kw:
            today = timezone.now().astimezone(IST).date()
            kw = {"date_from": today - timedelta(days=1), "date_to": today}
        return build_promoted_report(tenant=self.tenant, **kw)

    def test_counts_plates_per_waiter_while_promoted(self):
        now = timezone.now()
        start = now - timedelta(minutes=50)
        promo, _ = start_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=start)
        self.sell(self.anu, "1", at=start - timedelta(minutes=5))  # before it was promoted
        self.sell(self.anu, "2")
        self.sell(self.anu, "3")
        self.sell(self.rahul, "3")
        self.sell(None, "1")  # nobody recorded
        self.sell(self.anu, "4", item=self.other)  # another dish
        _, voided = self.sell(self.rahul, "5")
        void_order_line(tenant=self.tenant, line=voided, reason="Wrong item")
        cancelled, _ = self.sell(self.rahul, "6")
        cancel_order(tenant=self.tenant, order=cancelled, reason="Guest left")

        data = self.report()
        self.assertEqual(len(data["items"]), 1)
        row = data["items"][0]
        self.assertEqual(row["promotion_id"], str(promo.id))
        self.assertEqual(row["name"], "Chicken Biryani")
        self.assertIsNone(row["ended_at"])
        self.assertEqual(row["end_reason"], "")
        self.assertEqual(row["started_by"]["username"], "ramesh")
        self.assertIsNone(row["stopped_by"])
        self.assertEqual(row["quantity"], "9.000")
        self.assertEqual(
            [(s["user"]["username"] if s["user"] else None, s["quantity"]) for s in row["by_staff"]],
            [("anu", "5.000"), ("rahul", "3.000"), (None, "1.000")],
        )
        self.assertEqual(data["total_quantity"], "9.000")
        self.assertEqual(data["by_staff"][0]["user"]["username"], "anu")
        self.assertEqual(data["branch_scope"], "all")

    def test_stopped_run_counts_only_until_it_stopped(self):
        now = timezone.now()
        start_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=now - timedelta(hours=2))
        self.sell(self.anu, "2", at=now - timedelta(hours=1))
        stop_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=now - timedelta(minutes=30))
        self.sell(self.anu, "7")  # after it stopped

        row = self.report()["items"][0]
        self.assertEqual(row["quantity"], "2.000")
        self.assertEqual(row["end_reason"], "stopped")
        self.assertEqual(row["stopped_by"]["username"], "ramesh")
        self.assertIsNotNone(row["ended_at"])

    def test_run_past_day_end_reads_as_ended(self):
        now = timezone.now()
        promo, _ = start_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=now - timedelta(hours=3))
        MenuItemPromotion.objects.filter(pk=promo.pk).update(ends_at=now - timedelta(hours=1))
        self.sell(self.rahul, "1", at=now - timedelta(hours=2))
        self.sell(self.rahul, "4")  # after the day end

        row = self.report()["items"][0]
        self.assertEqual(row["quantity"], "1.000")
        self.assertEqual(row["end_reason"], "day_end")
        self.assertEqual(row["ended_at"], (now - timedelta(hours=1)).isoformat())

    def test_two_runs_of_one_dish_are_counted_apart(self):
        now = timezone.now()
        start_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=now - timedelta(hours=3))
        self.sell(self.anu, "1", at=now - timedelta(hours=2, minutes=30))
        stop_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=now - timedelta(hours=2))
        start_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=now - timedelta(hours=1))
        self.sell(self.rahul, "2")

        items = self.report()["items"]
        self.assertEqual([i["quantity"] for i in items], ["2.000", "1.000"])  # newest first
        self.assertEqual(items[0]["by_staff"][0]["user"]["username"], "rahul")
        self.assertEqual(items[1]["by_staff"][0]["user"]["username"], "anu")

    def test_branch_and_period(self):
        now = timezone.now()
        start_promotion(tenant=self.tenant, item=self.biryani, user=self.manager, now=now - timedelta(minutes=30))
        self.sell(self.anu, "2", branch=self.main)
        self.sell(self.rahul, "3", branch=self.east)

        today = timezone.now().astimezone(IST).date()
        both = {"date_from": today - timedelta(days=1), "date_to": today}
        self.assertEqual(self.report(branch=self.east, **both)["items"][0]["quantity"], "3.000")
        self.assertEqual(self.report()["items"][0]["quantity"], "5.000")
        old = today - timedelta(days=3)
        self.assertEqual(self.report(day=old)["items"], [])

    def test_endpoint_rights(self):
        start_promotion(tenant=self.tenant, item=self.biryani, user=self.manager)
        self.sell(self.anu, "1")
        client = APIClient()

        def get(user):
            token = Token.objects.get_or_create(user=user)[0].key
            return client.get(
                "/api/v1/reporting/promoted/",
                HTTP_X_TENANT_SLUG="promorpt",
                HTTP_AUTHORIZATION=f"Token {token}",
            )

        res = get(self.owner)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["items"][0]["quantity"], "1.000")
        self.assertEqual(get(self.manager).status_code, 200)
        self.assertEqual(get(self.cashier).status_code, 403)
        self.assertEqual(get(self.anu).status_code, 403)
