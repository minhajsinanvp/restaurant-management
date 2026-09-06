from __future__ import annotations

from django.test import TestCase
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
        PlanFeature.objects.create(
            plan=self.tenant.plan, feature_key="billing.pos", enabled=True
        )
        self.user = User.objects.get(email="owner@demo.test")

    def test_tenant_me(self):
        client = APIClient()
        res = client.get("/api/v1/tenant/me/", HTTP_X_TENANT_SLUG="demo")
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
