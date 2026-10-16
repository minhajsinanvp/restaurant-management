"""Low-stock daily digest task (low-stock-alerts.md "Daily digest")."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.core.models import Branch, Tenant
from apps.core.services import provision_trial_tenant
from apps.inventory.models import StockItem
from apps.inventory.tasks import DIGEST_ACTION, low_stock_digest


class LowStockDigestTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.big = provision_trial_tenant(
            slug="stockbig", name="Stock Big", owner_email="o@big.test", password="pass12345", preset="big"
        )
        cls.small = provision_trial_tenant(
            slug="stocksmall", name="Stock Small", owner_email="o@small.test", password="pass12345"
        )
        for t in (cls.big, cls.small):
            StockItem.objects.for_tenant(t).update(qty_on_hand=Decimal("100"), reorder_level=Decimal("1"))
        cls.branch = Branch.objects.get(tenant=cls.big, is_default=True)
        cls.low = StockItem.objects.for_tenant(cls.big).filter(branch=cls.branch).first()
        StockItem.objects.filter(pk=cls.low.pk).update(qty_on_hand=Decimal("0"), reorder_level=Decimal("5"))
        StockItem.objects.for_tenant(cls.small).update(qty_on_hand=Decimal("0"), reorder_level=Decimal("5"))

    def test_digest_per_branch_is_persisted_and_idempotent(self):
        with self.assertLogs("apps.inventory.services", level="INFO"):
            result = low_stock_digest(force=True)
        self.assertEqual(result["digests"], 1)
        log = AuditLog.objects.get(action=DIGEST_ACTION, tenant=self.big)
        self.assertEqual(log.object_type, "branch")
        self.assertEqual(log.object_id, str(self.branch.id))
        self.assertIsNone(log.actor)
        self.assertEqual(log.payload["count"], 1)
        self.assertEqual(log.payload["sample_names"], [self.low.name])
        self.assertEqual(log.payload["channel"], "log")
        # Same local day → no second notification.
        self.assertEqual(low_stock_digest(force=True)["digests"], 0)
        self.assertEqual(AuditLog.objects.filter(action=DIGEST_ACTION).count(), 1)

    def test_plan_without_inventory_is_skipped(self):
        low_stock_digest(force=True)
        self.assertFalse(AuditLog.objects.filter(action=DIGEST_ACTION, tenant=self.small).exists())

    def test_expired_and_suspended_shops_are_skipped(self):
        for status, extra in (("expired", {}), ("suspended", {}), ("trial", {"trial_ends_at": timezone.now() - timedelta(days=1)})):
            with self.subTest(status=status):
                Tenant.objects.filter(pk=self.big.pk).update(status=status, **extra)
                self.assertEqual(low_stock_digest(force=True)["digests"], 0)
        Tenant.objects.filter(pk=self.big.pk).update(status="active")
        self.assertEqual(low_stock_digest(force=True)["digests"], 1)

    def test_nothing_low_sends_nothing(self):
        StockItem.objects.filter(pk=self.low.pk).update(qty_on_hand=Decimal("50"))
        self.assertEqual(low_stock_digest(force=True)["digests"], 0)

    @override_settings(LOW_STOCK_DIGEST_LOCAL_HOUR=8)
    def test_fires_only_at_local_hour(self):
        # 02:35 UTC = 08:05 IST (Asia/Kolkata) → fires; 05:00 UTC = 10:30 IST → not.
        at_8 = datetime(2026, 10, 17, 2, 35, tzinfo=dt_timezone.utc)
        at_10 = datetime(2026, 10, 17, 5, 0, tzinfo=dt_timezone.utc)
        with mock.patch("apps.inventory.tasks.timezone.now", return_value=at_10):
            self.assertEqual(low_stock_digest()["tenants"], 0)
        with mock.patch("apps.inventory.tasks.timezone.now", return_value=at_8):
            result = low_stock_digest()
        self.assertEqual(result["digests"], 1)
        log = AuditLog.objects.get(action=DIGEST_ACTION, tenant=self.big)
        self.assertEqual(log.payload["date"], "2026-10-17")
