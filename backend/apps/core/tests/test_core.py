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

    def _add(self, username, role="waiter"):
        res = self.client.post(
            "/api/v1/staff/",
            {"username": username, "password": "pass12345", "role": role},
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 201)
        return res.data["data"]["id"]

    def _login(self, username):
        return self.client.post(
            "/api/v1/auth/login/",
            {"username": username, "password": "pass12345"},
            format="json",
            HTTP_X_TENANT_SLUG="staffcafe",
        )

    def test_edit_rename_sign_in_name(self):
        uid = self._add("waiter1")
        self._add("anu")
        signed_in = self._login("waiter1").data["data"]["token"]

        res = self.client.patch(
            f"/api/v1/staff/{uid}/", {"username": " Raju "}, format="json", **self.auth
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["username"], "raju")
        self.assertEqual(User.objects.get(pk=uid).username, "staffcafe__raju")
        self.assertEqual(self._login("raju").status_code, 200)
        self.assertEqual(self._login("waiter1").status_code, 401)
        # A rename alone keeps the person signed in.
        me = self.client.get(
            "/api/v1/auth/me/",
            HTTP_X_TENANT_SLUG="staffcafe",
            HTTP_AUTHORIZATION=f"Token {signed_in}",
        )
        self.assertEqual(me.status_code, 200)

        from apps.audit.models import AuditLog

        row = AuditLog.objects.get(action="staff.update", object_id=uid)
        self.assertEqual(row.payload["before"], {"login_name": "waiter1"})
        self.assertEqual(row.payload["after"], {"login_name": "raju"})

        taken = self.client.patch(
            f"/api/v1/staff/{uid}/", {"username": "anu"}, format="json", **self.auth
        )
        self.assertEqual(taken.status_code, 400)
        self.assertEqual(taken.data["error"]["code"], "staff_error")
        bad = self.client.patch(
            f"/api/v1/staff/{uid}/", {"username": "raju k!"}, format="json", **self.auth
        )
        self.assertEqual(bad.status_code, 400)
        empty = self.client.patch(f"/api/v1/staff/{uid}/", {}, format="json", **self.auth)
        self.assertEqual(empty.status_code, 400)

    def test_edit_role_signs_out(self):
        uid = self._add("ammu")
        signed_in = self._login("ammu").data["data"]["token"]

        res = self.client.patch(
            f"/api/v1/staff/{uid}/", {"role": "cashier"}, format="json", **self.auth
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["role"], "cashier")
        me = self.client.get(
            "/api/v1/auth/me/",
            HTTP_X_TENANT_SLUG="staffcafe",
            HTTP_AUTHORIZATION=f"Token {signed_in}",
        )
        self.assertEqual(me.status_code, 401)

        owner_role = self.client.patch(
            f"/api/v1/staff/{uid}/", {"role": "owner"}, format="json", **self.auth
        )
        self.assertEqual(owner_role.status_code, 400)

    def test_edit_rules_owner_and_manager(self):
        waiter = self._add("binu")
        manager = self._add("mgr", role="manager")

        own = self.client.patch(
            f"/api/v1/staff/{self.owner.id}/", {"username": "boss"}, format="json", **self.auth
        )
        self.assertEqual(own.status_code, 400)

        mgr_token = self._login("mgr").data["data"]["token"]
        as_mgr = {
            "HTTP_X_TENANT_SLUG": "staffcafe",
            "HTTP_AUTHORIZATION": f"Token {mgr_token}",
        }
        promote = self.client.patch(
            f"/api/v1/staff/{waiter}/", {"role": "manager"}, format="json", **as_mgr
        )
        self.assertEqual(promote.status_code, 400)
        other_mgr = self._add("mgr2", role="manager")
        edit_mgr = self.client.patch(
            f"/api/v1/staff/{other_mgr}/", {"username": "boss2"}, format="json", **as_mgr
        )
        self.assertEqual(edit_mgr.status_code, 400)
        self_edit = self.client.patch(
            f"/api/v1/staff/{manager}/", {"username": "boss3"}, format="json", **as_mgr
        )
        self.assertEqual(self_edit.status_code, 400)
        ok = self.client.patch(
            f"/api/v1/staff/{waiter}/", {"username": "binu.k", "role": "cashier"},
            format="json", **as_mgr,
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["data"]["username"], "binu.k")
        self.assertEqual(ok.data["data"]["role"], "cashier")

        other_shop = provision_trial_tenant(
            slug="othercafe", name="Other", owner_email="o@other.test", password="pass12345"
        )
        stranger = User.objects.filter(tenant=other_shop).exclude(role="owner").first()
        cross = self.client.patch(
            f"/api/v1/staff/{stranger.id}/", {"username": "x1"}, format="json", **self.auth
        )
        self.assertEqual(cross.status_code, 404)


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
