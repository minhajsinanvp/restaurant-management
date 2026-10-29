"""Phase 2 platform: per-device tokens, background tasks, opt-in pagination.

Contracts: docs/v2/types/auth.md (Per-device tokens), tenant-lifecycle.md, api-envelope.md.
"""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.apps import apps as django_apps
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.authentication import issue_token, token_digest
from apps.core.models import AuthToken, Tenant, User
from apps.core.services import provision_trial_tenant

PASSWORD = "pass12345"


class _Shops(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Every module on: these tests walk inventory, shifts and audit lists, which are
        # server-gated switches (plan-modules.md § Server gating map).
        cls.a = provision_trial_tenant(
            slug="plata", name="Plat A", owner_email="owner@plata.test", password=PASSWORD,
            preset="everything",
        )
        cls.b = provision_trial_tenant(
            slug="platb", name="Plat B", owner_email="owner@platb.test", password=PASSWORD,
            preset="everything",
        )
        cls.owner = User.objects.get(email="owner@plata.test")
        cls.owner_b = User.objects.get(email="owner@platb.test")
        cls.manager = User.objects.create_user(
            tenant=cls.a, login_name="mgr", password=PASSWORD, role=User.Role.MANAGER
        )
        cls.cashier = User.objects.create_user(
            tenant=cls.a, login_name="cash", password=PASSWORD, role=User.Role.CASHIER
        )

    def setUp(self):
        self.client = APIClient()

    def api(self, method, path, *, token=None, slug="plata", data=None, **extra):
        headers = dict(extra)
        if slug:
            headers["HTTP_X_TENANT_SLUG"] = slug
        if token:
            headers["HTTP_AUTHORIZATION"] = f"Token {token}"
        return getattr(self.client, method)(path, data or {}, format="json", **headers)

    def login(self, username, *, slug="plata", device_name=None, ua=None):
        body = {"username": username, "password": PASSWORD}
        if device_name is not None:
            body["device_name"] = device_name
        extra = {"HTTP_USER_AGENT": ua} if ua else {}
        res = self.api("post", "/api/v1/auth/login/", slug=slug, data=body, **extra)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(set(res.json()["data"]), {"token", "user"})  # login shape unchanged
        return res.json()["data"]["token"]

    def ok(self, token, slug="plata"):
        return self.api("get", "/api/v1/auth/me/", token=token, slug=slug).status_code == 200


class PerDeviceTokenTests(_Shops):
    def test_each_login_is_a_separate_device_and_logout_is_per_device(self):
        t1 = self.login("cash", device_name="Counter tablet")
        t2 = self.login("cash", ua="Mozilla/5.0 (Linux; Android 14) AppleWebKit Chrome/129 Mobile Safari")
        self.assertNotEqual(t1, t2)
        self.assertEqual(len(t1), 40)
        self.assertTrue(self.ok(t1) and self.ok(t2))
        labels = set(AuthToken.objects.filter(user=self.cashier).values_list("device_label", flat=True))
        self.assertEqual(labels, {"Counter tablet", "Chrome on Android"})
        # Raw keys are never stored.
        self.assertFalse(AuthToken.objects.filter(digest=t1).exists())
        self.assertTrue(AuthToken.objects.filter(digest=token_digest(t1)).exists())

        self.assertEqual(self.api("post", "/api/v1/auth/logout/", token=t1).status_code, 200)
        self.assertFalse(self.ok(t1))
        self.assertTrue(self.ok(t2))

    def test_logout_all(self):
        t1, t2 = self.login("cash"), self.login("cash")
        res = self.api("post", "/api/v1/auth/logout-all/", token=t1)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["data"], {"logged_out": True, "revoked": 2})
        self.assertFalse(self.ok(t1) or self.ok(t2))
        self.assertTrue(AuditLog.objects.filter(action="auth.logout_all", actor=self.cashier).exists())

    def test_my_devices_list_and_revoke(self):
        t1 = self.login("cash", device_name="Till 1")
        t2 = self.login("cash", device_name="Till 2")
        res = self.api("get", "/api/v1/auth/devices/", token=t1)
        self.assertEqual(res.status_code, 200)
        rows = res.json()["data"]
        self.assertEqual([r["device_label"] for r in rows], ["Till 2", "Till 1"])
        self.assertEqual([r["current"] for r in rows], [False, True])
        self.assertEqual(
            set(rows[0]), {"id", "device_label", "created_at", "last_used_at", "expires_at", "current"}
        )
        other = rows[0]["id"]
        res = self.api("delete", f"/api/v1/auth/devices/{other}/", token=t1)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["data"], {"revoked": True, "current": False})
        self.assertFalse(self.ok(t2))
        self.assertTrue(self.ok(t1))
        # Someone else's device → 404, untouched.
        owner_token = self.login("owner")
        owner_dev = AuthToken.objects.get(user=self.owner).id
        self.assertEqual(self.api("delete", f"/api/v1/auth/devices/{owner_dev}/", token=t1).status_code, 404)
        self.assertTrue(self.ok(owner_token))

    def test_password_change_revokes_all_and_issues_new(self):
        t1, t2 = self.login("cash"), self.login("cash")
        res = self.api(
            "post",
            "/api/v1/auth/password/",
            token=t1,
            data={"current_password": PASSWORD, "new_password": "newpass-123"},
        )
        self.assertEqual(res.status_code, 200, res.content)
        new = res.json()["data"]["token"]
        self.assertFalse(self.ok(t1) or self.ok(t2))
        self.assertTrue(self.ok(new))
        self.assertEqual(AuthToken.objects.filter(user=self.cashier).count(), 1)

    def test_deactivate_and_owner_reset_revoke_tokens(self):
        cash_token = self.login("cash")
        owner_token = self.login("owner")
        res = self.api(
            "post", f"/api/v1/staff/{self.cashier.id}/active/", token=owner_token, data={"is_active": False}
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(AuthToken.objects.filter(user=self.cashier).count(), 0)
        self.assertFalse(self.ok(cash_token))

        mgr_token = self.login("mgr")
        res = self.api(
            "post", f"/api/v1/staff/{self.manager.id}/password/", token=owner_token, data={"password": "reset-pass-1"}
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(self.ok(mgr_token))
        self.assertTrue(self.ok(owner_token))

    def test_password_hash_upgrade_does_not_revoke(self):
        token = issue_token(self.cashier).key
        user = User.objects.get(pk=self.cashier.pk)
        self.assertTrue(user.check_password(PASSWORD))  # may rehash; must not sign out
        user.save(update_fields=["role"])
        self.assertTrue(self.ok(token))

    def test_staff_devices_for_owner_and_manager(self):
        cash_token = self.login("cash", device_name="POS phone")
        owner_token = self.login("owner")
        mgr_token = self.login("mgr")
        listed = self.api("get", f"/api/v1/staff/{self.cashier.id}/devices/", token=owner_token)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([r["device_label"] for r in listed.json()["data"]], ["POS phone"])
        # Manager may not touch the owner's devices.
        res = self.api("get", f"/api/v1/staff/{self.owner.id}/devices/", token=mgr_token)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        # Cashier lacks STAFF_MANAGE.
        self.assertEqual(self.api("get", f"/api/v1/staff/{self.cashier.id}/devices/", token=cash_token).status_code, 403)
        # Manager revokes one cashier device.
        dev = listed.json()["data"][0]["id"]
        res = self.api("delete", f"/api/v1/staff/{self.cashier.id}/devices/{dev}/", token=mgr_token)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.ok(cash_token))
        self.assertTrue(AuditLog.objects.filter(action="auth.device.revoked", actor=self.manager).exists())
        # Revoke all.
        self.login("cash"), self.login("cash")
        res = self.api("delete", f"/api/v1/staff/{self.cashier.id}/devices/", token=owner_token)
        self.assertEqual(res.json()["data"], {"revoked": 2})

    def test_staff_devices_cross_tenant_user_is_404(self):
        owner_token = self.login("owner")
        res = self.api("get", f"/api/v1/staff/{self.owner_b.id}/devices/", token=owner_token)
        self.assertEqual(res.status_code, 404)
        b_token = issue_token(self.owner_b).key
        res = self.api("delete", f"/api/v1/staff/{self.owner_b.id}/devices/", token=owner_token)
        self.assertEqual(res.status_code, 404)
        self.assertTrue(self.ok(b_token, slug="platb"))
        # Token of shop A on shop B's slug → tenant_mismatch.
        res = self.api("get", f"/api/v1/staff/{self.owner_b.id}/devices/", token=owner_token, slug="platb")
        self.assertEqual(res.json()["error"]["code"], "tenant_mismatch")

    def test_expired_token_is_401_and_deleted(self):
        token = issue_token(self.cashier)
        AuthToken.objects.filter(pk=token.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        res = self.api("get", "/api/v1/auth/me/", token=token.key)
        self.assertEqual(res.status_code, 401)
        self.assertIn("expired", res.json()["error"]["message"].lower())
        self.assertFalse(AuthToken.objects.filter(pk=token.pk).exists())

    @override_settings(AUTH_TOKEN_TTL_DAYS=7)
    def test_lowering_ttl_expires_older_tokens(self):
        token = issue_token(self.cashier)
        AuthToken.objects.filter(pk=token.pk).update(
            created_at=timezone.now() - timedelta(days=8), expires_at=timezone.now() + timedelta(days=20)
        )
        self.assertEqual(self.api("get", "/api/v1/auth/me/", token=token.key).status_code, 401)

    def test_last_used_is_throttled(self):
        token = issue_token(self.cashier)
        self.assertTrue(self.ok(token.key))
        first = AuthToken.objects.get(pk=token.pk).last_used_at
        self.assertIsNotNone(first)
        self.assertTrue(self.ok(token.key))
        self.assertEqual(AuthToken.objects.get(pk=token.pk).last_used_at, first)
        AuthToken.objects.filter(pk=token.pk).update(last_used_at=timezone.now() - timedelta(minutes=10))
        self.assertTrue(self.ok(token.key))
        self.assertGreater(AuthToken.objects.get(pk=token.pk).last_used_at, first)

    @override_settings(AUTH_TOKENS_MAX_PER_USER=2)
    def test_token_cap_revokes_least_recently_used(self):
        t1 = issue_token(self.cashier).key
        t2 = issue_token(self.cashier).key
        self.assertTrue(self.ok(t2))  # t2 used; t1 never
        t3 = issue_token(self.cashier).key
        self.assertEqual(AuthToken.objects.filter(user=self.cashier).count(), 2)
        self.assertFalse(self.ok(t1))
        self.assertTrue(self.ok(t2) and self.ok(t3))

    def test_legacy_drf_token_is_upgraded_on_first_use(self):
        legacy = Token.objects.create(user=self.cashier)
        self.assertTrue(self.ok(legacy.key))
        self.assertFalse(Token.objects.filter(key=legacy.key).exists())
        row = AuthToken.objects.get(digest=token_digest(legacy.key))
        self.assertEqual(row.user_id, self.cashier.id)
        self.assertTrue(self.ok(legacy.key))  # same key keeps working

    def test_revocation_also_drops_stale_legacy_copy(self):
        """After migration 0017 both rows exist; logout must not let the legacy row resurrect."""
        from importlib import import_module

        legacy = Token.objects.create(user=self.cashier)
        import_module("apps.core.migrations.0017_authtoken").copy_legacy_tokens(django_apps, None)
        self.assertTrue(Token.objects.filter(key=legacy.key).exists())
        self.assertTrue(AuthToken.objects.filter(digest=token_digest(legacy.key)).exists())
        self.assertEqual(self.api("post", "/api/v1/auth/logout/", token=legacy.key).status_code, 200)
        self.assertFalse(Token.objects.filter(key=legacy.key).exists())
        self.assertFalse(self.ok(legacy.key))

    def test_migration_copy_keeps_ttl_and_is_rerunnable(self):
        from importlib import import_module

        copy = import_module("apps.core.migrations.0017_authtoken").copy_legacy_tokens
        legacy = Token.objects.create(user=self.manager)
        copy(django_apps, None)
        copy(django_apps, None)  # ignore_conflicts
        row = AuthToken.objects.get(digest=token_digest(legacy.key))
        self.assertEqual(row.created_at, legacy.created)
        self.assertEqual(row.expires_at, legacy.created + timedelta(days=30))

    def test_handoff_redeem_on_suspended_shop(self):
        from apps.core.handoff import issue_handoff_code

        code = issue_handoff_code(user=self.owner, surface="admin", binding="b" * 32)
        Tenant.objects.filter(pk=self.a.pk).update(status="suspended")
        res = self.api(
            "post", "/api/v1/auth/handoff/redeem/", data={"code": code, "surface": "admin", "binding": "b" * 32}
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "tenant_suspended")
        self.assertEqual(AuthToken.objects.filter(user=self.owner).count(), 0)


class TaskTests(_Shops):
    def test_expire_trials_is_audited_and_idempotent(self):
        from apps.core.tasks import expire_trials

        past = timezone.now() - timedelta(hours=1)
        Tenant.objects.filter(pk=self.a.pk).update(trial_ends_at=past)
        result = expire_trials()
        self.assertEqual(result["expired"], 1)
        self.assertEqual(result["slugs"], ["plata"])
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.assertEqual(self.a.status, "expired")
        self.assertEqual(self.b.status, "trial")
        log = AuditLog.objects.get(action="tenant.trial_expired", tenant=self.a)
        self.assertEqual(log.payload["to"], "expired")
        self.assertEqual(expire_trials()["expired"], 0)
        self.assertEqual(AuditLog.objects.filter(action="tenant.trial_expired").count(), 1)

    def test_expire_trials_ignores_active_and_suspended(self):
        from apps.core.tasks import expire_trials

        past = timezone.now() - timedelta(days=1)
        Tenant.objects.filter(pk=self.a.pk).update(status="active", trial_ends_at=past)
        Tenant.objects.filter(pk=self.b.pk).update(status="suspended", trial_ends_at=past)
        self.assertEqual(expire_trials()["expired"], 0)

    def test_purge_expired_auth_tokens(self):
        from apps.core.tasks import purge_expired_auth_tokens

        live = issue_token(self.cashier)
        dead = issue_token(self.cashier)
        AuthToken.objects.filter(pk=dead.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        old_legacy = Token.objects.create(user=self.manager)
        Token.objects.filter(pk=old_legacy.pk).update(created=timezone.now() - timedelta(days=40))
        fresh_legacy = Token.objects.create(user=self.owner)
        result = purge_expired_auth_tokens()
        self.assertEqual(result, {"auth_tokens": 1, "legacy_tokens": 1})
        self.assertTrue(AuthToken.objects.filter(pk=live.pk).exists())
        self.assertTrue(Token.objects.filter(pk=fresh_legacy.pk).exists())
        self.assertEqual(purge_expired_auth_tokens(), {"auth_tokens": 0, "legacy_tokens": 0})

    def test_purge_idempotency_records_calls_sync_service_when_present(self):
        from apps.core.tasks import purge_idempotency_records
        from apps.sync import services as sync_services

        with mock.patch.object(
            sync_services, "purge_old_idempotency_records", create=True, return_value=7
        ) as purge:
            result = purge_idempotency_records(days=10)
        purge.assert_called_once_with(10)
        self.assertEqual(result, {"skipped": False, "days": 10, "deleted": 7})
        with mock.patch.object(sync_services, "purge_old_idempotency_records", None, create=True):
            self.assertTrue(purge_idempotency_records()["skipped"])

    def test_purge_idempotency_records_real_service(self):
        from apps.core.tasks import purge_idempotency_records
        from apps.sync import services as sync_services

        if getattr(sync_services, "purge_old_idempotency_records", None) is None:
            self.skipTest("apps.sync has no purge service yet")
        result = purge_idempotency_records()
        self.assertEqual((result["skipped"], result["days"]), (False, 30))
        self.assertIsInstance(result["deleted"], int)
        self.assertTrue(purge_idempotency_records(days=-3)["skipped"])  # ValueError guarded


class PaginationTests(_Shops):
    def setUp(self):
        super().setUp()
        self.token = issue_token(self.owner).key

    def _orders(self, n):
        from apps.orders.services import create_order

        return [create_order(tenant=self.a, table_label=f"T{i}") for i in range(n)]

    def test_orders_opt_in_and_default_cap(self):
        self._orders(5)
        res = self.api("get", "/api/v1/orders/?limit=2&offset=1", token=self.token)
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertIsInstance(body["data"], list)
        self.assertEqual(len(body["data"]), 2)
        self.assertEqual(body["meta"]["pagination"], {"limit": 2, "offset": 1, "count": 5, "next_offset": 3})
        last = self.api("get", "/api/v1/orders/?limit=2&offset=4", token=self.token).json()
        self.assertIsNone(last["meta"]["pagination"]["next_offset"])
        # No params: same array shape, capped history + pagination meta.
        plain = self.api("get", "/api/v1/orders/", token=self.token).json()
        self.assertEqual(len(plain["data"]), 5)
        self.assertEqual(plain["meta"]["pagination"]["limit"], 200)
        # active=1 (POS floor) is never capped and has no pagination meta.
        active = self.api("get", "/api/v1/orders/?no_table=1&active=1", token=self.token).json()
        self.assertEqual(len(active["data"]), 5)
        self.assertNotIn("pagination", active["meta"])
        # Newest first.
        ids = [r["id"] for r in plain["data"]]
        paged = [r["id"] for r in self.api("get", "/api/v1/orders/?limit=5", token=self.token).json()["data"]]
        self.assertEqual(ids, paged)

    def test_bad_params_are_400_and_limit_is_clamped(self):
        for qs in ("limit=abc", "offset=-1", "limit=-5"):
            with self.subTest(qs=qs):
                res = self.api("get", f"/api/v1/orders/?{qs}", token=self.token)
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
        res = self.api("get", "/api/v1/inventory/movements/?limit=999", token=self.token)
        self.assertEqual(res.json()["meta"]["pagination"]["limit"], 200)

    def test_inventory_lists_carry_pagination(self):
        for path, cap in (
            ("/api/v1/inventory/movements/", 100),
            ("/api/v1/inventory/waste/", 100),
            ("/api/v1/inventory/receives/", 50),
            ("/api/v1/inventory/purchase-orders/", 50),
            ("/api/v1/inventory/transfers/", 50),
        ):
            with self.subTest(path=path):
                res = self.api("get", path, token=self.token)
                self.assertEqual(res.status_code, 200, res.content)
                self.assertIsInstance(res.json()["data"], list)
                self.assertEqual(res.json()["meta"]["pagination"]["limit"], cap)
        waste = self.api("get", "/api/v1/inventory/waste/?limit=10", token=self.token).json()["meta"]
        self.assertIn("total_cost", waste)  # summary keys kept next to pagination

    def test_invoices_keep_legacy_meta_and_add_pagination(self):
        from apps.billing.services import create_invoice

        for _ in range(3):
            create_invoice(tenant=self.a)
        meta = self.api("get", "/api/v1/billing/invoices/?limit=2", token=self.token).json()["meta"]
        self.assertEqual(meta["count"], 3)
        self.assertEqual(meta["next_offset"], 2)
        self.assertEqual(meta["pagination"], {"limit": 2, "offset": 0, "count": 3, "next_offset": 2})

    def test_audit_logs_limit_offset_and_legacy_page(self):
        for i in range(3):
            AuditLog.objects.create(tenant=self.a, action=f"test.{i}")
        meta = self.api("get", "/api/v1/audit/logs/?limit=1&offset=1&action=test", token=self.token).json()["meta"]
        self.assertEqual(meta["pagination"], {"limit": 1, "offset": 1, "count": 3, "next_offset": 2})
        self.assertEqual((meta["page"], meta["page_size"], meta["total"]), (2, 1, 3))
        legacy = self.api("get", "/api/v1/audit/logs/?page=2&page_size=2&action=test", token=self.token).json()
        self.assertEqual(len(legacy["data"]), 1)
        self.assertEqual(legacy["meta"]["pagination"]["offset"], 2)

    def test_shifts_list_pagination(self):
        res = self.api("get", "/api/v1/shifts/?mine=0&limit=5", token=self.token)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["meta"]["pagination"]["limit"], 5)
