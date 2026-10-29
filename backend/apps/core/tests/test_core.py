from __future__ import annotations

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import PlanFeature, User
from apps.core.services import provision_trial_tenant
from apps.sync.services import ingest_transaction

class HealthTests(TestCase):
    def test_health_envelope(self):
        client = APIClient()
        res = client.get("/health/")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["ok"])
        self.assertEqual(res.data["data"]["product"], "MeelMate")
        self.assertIn("X-Request-ID", res.headers)


class TenantFeatureTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="demo",
            name="Demo Cafe",
            owner_email="owner@demo.test",
            password="pass12345",
        )
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan,
            feature_key="billing.pos",
            defaults={"enabled": True},
        )
        self.user = User.objects.get(email="owner@demo.test")

    def test_tenant_me(self):
        client = APIClient()
        # tenant/me now requires a member token (Phase 0); anonymous → 401.
        anon = client.get("/api/v1/tenant/me/", HTTP_X_TENANT_SLUG="demo")
        self.assertEqual(anon.status_code, 401)
        token, _ = Token.objects.get_or_create(user=self.user)
        res = client.get(
            "/api/v1/tenant/me/",
            HTTP_X_TENANT_SLUG="demo",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["slug"], "demo")
        self.assertIn("billing.pos", res.data["data"]["features"])

    def test_has_feature(self):
        self.assertTrue(self.tenant.has_feature("billing.pos"))
        self.assertFalse(self.tenant.has_feature("hr.biometric"))

    def test_sync_idempotent(self):
        import uuid

        cid = uuid.uuid4()
        row1, created1 = ingest_transaction(
            tenant=self.tenant, client_uuid=cid, kind="sale", payload={"total": 100}
        )
        row2, created2 = ingest_transaction(
            tenant=self.tenant, client_uuid=cid, kind="sale", payload={"total": 100}
        )
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(row1.id, row2.id)


class AuthTokenTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="authcafe",
            name="Auth Cafe",
            owner_email="owner@authcafe.test",
            password="pass12345",
        )
        self.client = APIClient()

    def test_login_logout_me(self):
        res = self.client.post(
            "/api/v1/auth/login/",
            {"email": "owner@authcafe.test", "password": "pass12345"},
            format="json",
            HTTP_X_TENANT_SLUG="authcafe",
        )
        self.assertEqual(res.status_code, 200)
        token = res.data["data"]["token"]
        self.assertTrue(token)

        me = self.client.get(
            "/api/v1/auth/me/",
            HTTP_X_TENANT_SLUG="authcafe",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["data"]["user"]["email"], "owner@authcafe.test")

        out = self.client.post(
            "/api/v1/auth/logout/",
            HTTP_X_TENANT_SLUG="authcafe",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(out.status_code, 200)

        me2 = self.client.get(
            "/api/v1/auth/me/",
            HTTP_X_TENANT_SLUG="authcafe",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(me2.status_code, 401)

    def test_change_own_password(self):
        login = self.client.post(
            "/api/v1/auth/login/",
            {"email": "owner@authcafe.test", "password": "pass12345"},
            format="json",
            HTTP_X_TENANT_SLUG="authcafe",
        )
        self.assertEqual(login.status_code, 200)
        old_token = login.data["data"]["token"]

        bad = self.client.post(
            "/api/v1/auth/password/",
            {"current_password": "wrong", "new_password": "newpass99"},
            format="json",
            HTTP_X_TENANT_SLUG="authcafe",
            HTTP_AUTHORIZATION=f"Token {old_token}",
        )
        self.assertEqual(bad.status_code, 400)

        ok = self.client.post(
            "/api/v1/auth/password/",
            {"current_password": "pass12345", "new_password": "newpass99"},
            format="json",
            HTTP_X_TENANT_SLUG="authcafe",
            HTTP_AUTHORIZATION=f"Token {old_token}",
        )
        self.assertEqual(ok.status_code, 200)
        new_token = ok.data["data"]["token"]
        self.assertNotEqual(new_token, old_token)

        stale = self.client.get(
            "/api/v1/auth/me/",
            HTTP_X_TENANT_SLUG="authcafe",
            HTTP_AUTHORIZATION=f"Token {old_token}",
        )
        self.assertEqual(stale.status_code, 401)

        me = self.client.get(
            "/api/v1/auth/me/",
            HTTP_X_TENANT_SLUG="authcafe",
            HTTP_AUTHORIZATION=f"Token {new_token}",
        )
        self.assertEqual(me.status_code, 200)

        relogin = self.client.post(
            "/api/v1/auth/login/",
            {"email": "owner@authcafe.test", "password": "newpass99"},
            format="json",
            HTTP_X_TENANT_SLUG="authcafe",
        )
        self.assertEqual(relogin.status_code, 200)


class StaffApiTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="staffcafe",
            name="Staff Cafe",
            owner_email="owner@staffcafe.test",
            password="pass12345",
        )
        self.owner = User.objects.get(email="owner@staffcafe.test")
        from rest_framework.authtoken.models import Token

        self.token = Token.objects.create(user=self.owner)
        self.client = APIClient()
        self.auth = {
            "HTTP_X_TENANT_SLUG": "staffcafe",
            "HTTP_AUTHORIZATION": f"Token {self.token.key}",
        }

    def test_create_list_deactivate(self):
        res = self.client.post(
            "/api/v1/staff/",
            {
                "username": "ramu",
                "email": "ramu@staffcafe.test",
                "password": "pass12345",
                "role": "waiter",
            },
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 201)
        uid = res.data["data"]["id"]

        lst = self.client.get("/api/v1/staff/", **self.auth)
        self.assertEqual(lst.status_code, 200)
        names = {u["username"] for u in lst.data["data"]}
        self.assertIn("ramu", names)

        off = self.client.post(
            f"/api/v1/staff/{uid}/active/",
            {"is_active": False},
            format="json",
            **self.auth,
        )
        self.assertEqual(off.status_code, 200)
        self.assertFalse(off.data["data"]["is_active"])

        login = self.client.post(
            "/api/v1/auth/login/",
            {"username": "ramu", "password": "pass12345"},
            format="json",
            HTTP_X_TENANT_SLUG="staffcafe",
        )
        self.assertEqual(login.status_code, 401)

    def test_set_password(self):
        create = self.client.post(
            "/api/v1/staff/",
            {
                "email": "cook@staffcafe.test",
                "password": "oldpass12",
                "role": "kitchen",
            },
            format="json",
            **self.auth,
        )
        self.assertEqual(create.status_code, 201)
        uid = create.data["data"]["id"]

        from rest_framework.authtoken.models import Token

        cook = User.objects.get(pk=uid)
        old_token = Token.objects.create(user=cook)

        reset = self.client.post(
            f"/api/v1/staff/{uid}/password/",
            {"password": "newpass99"},
            format="json",
            **self.auth,
        )
        self.assertEqual(reset.status_code, 200)
        self.assertFalse(Token.objects.filter(key=old_token.key).exists())

        bad = self.client.post(
            "/api/v1/auth/login/",
            {"email": "cook@staffcafe.test", "password": "oldpass12"},
            format="json",
            HTTP_X_TENANT_SLUG="staffcafe",
        )
        self.assertEqual(bad.status_code, 401)

        good = self.client.post(
            "/api/v1/auth/login/",
            {"email": "cook@staffcafe.test", "password": "newpass99"},
            format="json",
            HTTP_X_TENANT_SLUG="staffcafe",
        )
        self.assertEqual(good.status_code, 200)

        self_pw = self.client.post(
            f"/api/v1/staff/{self.owner.id}/password/",
            {"password": "whatever1"},
            format="json",
            **self.auth,
        )
        self.assertEqual(self_pw.status_code, 400)

    def test_login_by_username_without_email(self):
        res = self.client.post(
            "/api/v1/staff/",
            {
                "username": "cashier1",
                "password": "pass12345",
                "role": "cashier",
            },
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["data"]["username"], "cashier1")
        login = self.client.post(
            "/api/v1/auth/login/",
            {"username": "cashier1", "password": "pass12345"},
            format="json",
            HTTP_X_TENANT_SLUG="staffcafe",
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["data"]["user"]["username"], "cashier1")


class OnboardingTests(TestCase):
    def setUp(self):
        from rest_framework.authtoken.models import Token

        self.tenant = provision_trial_tenant(
            slug="setupcafe",
            name="Setup Cafe",
            owner_email="owner@setupcafe.test",
            password="pass12345",
        )
        self.client = APIClient()
        self.owner = User.objects.get(email="owner@setupcafe.test")
        token = Token.objects.create(user=self.owner)
        self.auth = {
            "HTTP_X_TENANT_SLUG": "setupcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

    def test_status_and_dismiss(self):
        res = self.client.get("/api/v1/onboarding/", **self.auth)
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertTrue(data["show"])
        self.assertEqual(data["trial_status"], "trial")
        keys = {s["key"]: s for s in data["steps"]}
        # Kerala demo seed ships menu, tables and demo staff (cashier/kitchen/waiter).
        self.assertTrue(keys["review_menu"]["done"])
        self.assertTrue(keys["add_staff"]["done"])
        self.assertFalse(keys["first_sale"]["done"])
        if "add_tables" in keys:  # only when the plan has tables.floor
            self.assertTrue(keys["add_tables"]["done"])
        if "add_stock" in keys:
            self.assertTrue(keys["add_stock"]["optional"])

        dismiss = self.client.post("/api/v1/onboarding/dismiss/", {}, format="json", **self.auth)
        self.assertEqual(dismiss.status_code, 200)
        self.assertTrue(dismiss.json()["data"]["dismissed"])
        self.assertFalse(dismiss.json()["data"]["show"])

        restore = self.client.post("/api/v1/onboarding/restore/", {}, format="json", **self.auth)
        self.assertEqual(restore.status_code, 200)
        self.assertFalse(restore.json()["data"]["dismissed"])
        self.assertTrue(restore.json()["data"]["show"])

    def test_shop_profile_step_follows_its_module(self):
        """plan-modules.md § Admin page modules: no step for a page the shop can't open."""
        from apps.core.services import set_tenant_features

        def step_keys():
            res = self.client.get("/api/v1/onboarding/", **self.auth)
            return {s["key"] for s in res.json()["data"]["steps"]}

        # Shop profile is core since 2026-10-29 (on in every preset); switch it off first.
        self.assertIn("shop_profile", step_keys())
        set_tenant_features(
            self.tenant, set(self.tenant.plan.features.filter(enabled=True).values_list(
                "feature_key", flat=True)) - {"settings.shop_profile"}
        )
        self.assertNotIn("shop_profile", step_keys())
        set_tenant_features(
            self.tenant, set(self.tenant.plan.features.filter(enabled=True).values_list(
                "feature_key", flat=True)) | {"settings.shop_profile"}
        )
        self.assertIn("shop_profile", step_keys())
