"""Superadmin yearly plan (ops-admin.md § Yearly plan): made active, a shop loses its trial
date and starts a paid year; the superadmin marks the next year paid or sets the date by hand."""
from __future__ import annotations

import importlib
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone

from django.apps import apps as django_apps
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import Tenant, User
from apps.core.onboarding_services import build_onboarding_status
from apps.core.services import add_one_year, ensure_platform_tenant, provision_trial_tenant
from apps.fiscal.numbering import tenant_local_today


class OpsPaidYearTests(TestCase):
    def setUp(self):
        ops = User.objects.create_superuser(
            email="ops@paid.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opspaid",
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.tenant = provision_trial_tenant(
            slug="paidcafe", name="Paid Cafe", owner_username="paidcafe",
            password="pass12345", trial_days=10, seed_demo=False,
        )
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/"

    def patch(self, body):
        return self.client.patch(self.url, body, format="json")

    def make_active(self):
        res = self.patch({"status": "active"})
        self.assertEqual(res.status_code, 200, res.data)
        self.tenant.refresh_from_db()
        return res.data["data"]

    def test_made_active_clears_trial_and_starts_paid_year(self):
        trial_end = self.tenant.trial_ends_at
        data = self.make_active()
        today = tenant_local_today(self.tenant)
        self.assertIsNone(data["days_left"])
        self.assertIsNone(data["trial_days"])
        self.assertIsNone(data["trial_ends_at"])
        self.assertEqual(data["active_since"], today.isoformat())
        self.assertEqual(data["paid_until"], add_one_year(today).isoformat())
        self.assertEqual(data["payment_due_in_days"], (add_one_year(today) - today).days)
        self.assertIsNone(self.tenant.trial_ends_at)
        row = AuditLog.objects.get(action="tenant.status.update")
        self.assertEqual(row.payload["after"], "active")
        self.assertEqual(row.payload["paid_until"], add_one_year(today).isoformat())
        self.assertEqual(row.payload["trial_ends_at"], trial_end.isoformat())

    def test_trial_shop_still_shows_trial_days(self):
        row = next(r for r in self.client.get("/api/v1/ops/tenants/").data["data"]
                   if r["id"] == str(self.tenant.id))
        self.assertEqual(row["days_left"], 10)
        self.assertIsNone(row["paid_until"])
        self.assertIsNone(row["payment_due_in_days"])

    def test_trial_days_ignored_on_active_shop(self):
        self.make_active()
        res = self.patch({"trial_days": 14})
        self.assertEqual(res.status_code, 200)
        self.tenant.refresh_from_db()
        self.assertIsNone(self.tenant.trial_ends_at)
        self.assertIsNone(res.data["data"]["days_left"])
        self.assertFalse(AuditLog.objects.filter(action="tenant.trial.update").exists())

    def test_reactivating_keeps_the_due_date(self):
        self.make_active()
        Tenant.objects.filter(pk=self.tenant.pk).update(
            active_since=date(2026, 1, 5), paid_until=date(2027, 1, 5)
        )
        self.assertEqual(self.patch({"status": "suspended"}).status_code, 200)
        data = self.make_active()
        self.assertEqual(data["active_since"], "2026-01-05")
        self.assertEqual(data["paid_until"], "2027-01-05")
        self.assertNotIn("paid_until", AuditLog.objects.filter(
            action="tenant.status.update").first().payload)

    def test_renew_moves_one_year_from_the_old_due_date(self):
        self.make_active()
        late = tenant_local_today(self.tenant) - timedelta(days=10)
        Tenant.objects.filter(pk=self.tenant.pk).update(paid_until=late)
        res = self.patch({"renew_year": True, "paid_until_was": late.isoformat()})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["paid_until"], add_one_year(late).isoformat())
        row = AuditLog.objects.get(action="tenant.subscription.renew")
        self.assertEqual(row.payload, {"before": late.isoformat(),
                                       "after": add_one_year(late).isoformat()})

    def test_renew_twice_with_the_same_date_is_refused(self):
        due = self.make_active()["paid_until"]
        first = self.patch({"renew_year": True, "paid_until_was": due})
        self.assertEqual(first.status_code, 200)
        again = self.patch({"renew_year": True, "paid_until_was": due})
        self.assertEqual(again.status_code, 400)
        self.assertIn("Reload", again.data["error"]["message"])
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.paid_until, add_one_year(date.fromisoformat(due)))
        self.assertEqual(AuditLog.objects.filter(action="tenant.subscription.renew").count(), 1)

    def test_renew_needs_an_active_shop(self):
        res = self.patch({"renew_year": True, "paid_until_was": None})
        self.assertEqual(res.status_code, 400)
        self.tenant.refresh_from_db()
        self.assertIsNone(self.tenant.paid_until)

    def test_active_shop_without_a_date_renews_from_today(self):
        self.make_active()
        Tenant.objects.filter(pk=self.tenant.pk).update(paid_until=None)
        res = self.patch({"renew_year": True, "paid_until_was": None})
        self.assertEqual(res.status_code, 200, res.data)
        today = tenant_local_today(self.tenant)
        self.assertEqual(res.data["data"]["paid_until"], add_one_year(today).isoformat())

    def test_set_the_due_date_by_hand(self):
        self.make_active()
        res = self.patch({"paid_until": "2027-12-01"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["paid_until"], "2027-12-01")
        self.assertEqual(self.patch({"paid_until": "2027-12-01"}).status_code, 200)
        self.assertEqual(AuditLog.objects.filter(action="tenant.subscription.update").count(), 1)
        self.assertEqual(self.patch({"paid_until": "01-12-2027"}).status_code, 400)
        self.assertEqual(self.patch({"paid_until": None}).status_code, 400)
        both = self.patch({"paid_until": "2028-01-01", "renew_year": True})
        self.assertEqual(both.status_code, 400)

    def test_trial_shop_has_no_paid_date(self):
        res = self.patch({"paid_until": "2027-12-01"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("trial", res.data["error"]["message"])

    def test_owner_setup_panel_shows_trial_days_only_on_trial(self):
        self.assertIn(build_onboarding_status(self.tenant)["days_left"], (9, 10))  # rounds down
        self.make_active()
        self.assertIsNone(build_onboarding_status(self.tenant)["days_left"])

    def test_add_one_year_on_29_february(self):
        self.assertEqual(add_one_year(date(2028, 2, 29)), date(2029, 2, 28))
        self.assertEqual(add_one_year(date(2026, 10, 30)), date(2027, 10, 30))


class PaidYearBackfillTests(TestCase):
    """Migration core.0037 for shops made active before the paid year existed."""

    def test_backfill(self):
        made_active = provision_trial_tenant(
            slug="wasactive", name="Was Active", owner_username="wasactive",
            password="pass12345", seed_demo=False,
        )
        no_row = provision_trial_tenant(
            slug="norow", name="No Row", owner_username="norow",
            password="pass12345", seed_demo=False,
        )
        on_trial = provision_trial_tenant(
            slug="stilltrial", name="Still Trial", owner_username="stilltrial",
            password="pass12345", seed_demo=False,
        )
        Tenant.objects.filter(pk__in=[made_active.pk, no_row.pk]).update(status="active")
        row = AuditLog.objects.create(
            tenant=made_active, action="tenant.status.update",
            payload={"before": "trial", "after": "active"},
        )
        # 30 Oct 2026, 20:00 UTC = 31 Oct 01:30 IST: the shop's own day counts.
        AuditLog.objects.filter(pk=row.pk).update(
            created_at=datetime(2026, 10, 30, 20, 0, tzinfo=dt_timezone.utc)
        )
        migration = importlib.import_module("apps.core.migrations.0037_tenant_paid_year")
        migration.backfill(django_apps, None)

        made_active.refresh_from_db()
        self.assertIsNone(made_active.trial_ends_at)
        self.assertEqual(made_active.active_since, date(2026, 10, 31))
        self.assertEqual(made_active.paid_until, date(2027, 10, 31))
        no_row.refresh_from_db()
        self.assertIsNone(no_row.trial_ends_at)
        self.assertIsNone(no_row.paid_until)
        on_trial.refresh_from_db()
        self.assertIsNotNone(on_trial.trial_ends_at)
        self.assertIsNone(on_trial.paid_until)
