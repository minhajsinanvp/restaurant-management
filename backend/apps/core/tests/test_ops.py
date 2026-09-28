from __future__ import annotations

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant


class OpsAdminTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="meelmate@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="meelmate",
        )

    def test_ops_login_no_slug(self):
        res = self.client.post(
            "/api/v1/ops/login/",
            {"username": "meelmate", "password": "ops-pass-12345"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["data"]["token"])

    def test_shop_owner_cannot_ops_login(self):
        provision_trial_tenant(
            slug="cafex",
            name="Cafe X",
            owner_email="owner@cafex.test",
            password="pass12345",
        )
        res = self.client.post(
            "/api/v1/ops/login/",
            {"email": "owner@cafex.test", "password": "pass12345"},
            format="json",
        )
        self.assertEqual(res.status_code, 401)

    def test_create_trial_shop_and_owner_login(self):
        token = Token.objects.create(user=self.ops)
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "Harbor Cafe",
                "slug": "harbor",
                "owner_username": "owner",
                "owner_email": "owner@harbor.test",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 201)
        login = res.data["data"]["login"]
        self.assertEqual(login["shop_code"], "harbor")
        self.assertEqual(login["subdomain"], "harbor")
        self.assertEqual(login["domain"], "meelmate.in")
        self.assertEqual(login["url"], "https://harbor.meelmate.in")
        self.assertEqual(login["username"], "owner")
        self.assertEqual(login["email"], "owner@harbor.test")
        self.assertTrue(login["password"])
        tenant = res.data["data"]["tenant"]
        self.assertTrue(tenant.get("print_agent_token"))

        rotate = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"rotate": True},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(rotate.status_code, 200)
        self.assertNotEqual(
            rotate.data["data"]["print_agent_token"],
            tenant["print_agent_token"],
        )

        confirm = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"action": "confirm"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(confirm.status_code, 200)
        self.assertTrue(confirm.data["data"]["print_agent_confirmed"])

        locked = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"action": "rotate"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(locked.status_code, 400)

        unlock = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/print-agent-token/",
            {"action": "republish"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(unlock.status_code, 200)
        self.assertFalse(unlock.data["data"]["print_agent_confirmed"])

        shop = self.client.post(
            "/api/v1/auth/login/",
            {"username": "owner", "password": login["password"]},
            format="json",
            HTTP_X_TENANT_SLUG="harbor",
        )
        self.assertEqual(shop.status_code, 200)
        by_email = self.client.post(
            "/api/v1/auth/login/",
            {"email": "owner@harbor.test", "password": login["password"]},
            format="json",
            HTTP_X_TENANT_SLUG="harbor",
        )
        self.assertEqual(by_email.status_code, 200)
        seed = res.data["data"]["seed"]
        self.assertGreaterEqual(seed["menu_items"], 15)
        self.assertGreaterEqual(seed.get("menu_variants", 0), 10)
        self.assertGreaterEqual(seed.get("categories", 0), 6)
        self.assertTrue(any(s["role"] == "kitchen" for s in seed["staff"]))

        clear = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/clear-demo/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(clear.status_code, 200)
        cleared = clear.data["data"]["cleared"]
        self.assertGreaterEqual(cleared["menu_items"], 15)
        self.assertGreaterEqual(cleared["categories"], 6)

        reseed = self.client.post(
            f"/api/v1/ops/tenants/{tenant['id']}/seed/",
            {},
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(reseed.status_code, 200)
        self.assertGreaterEqual(reseed.data["data"]["seed"]["menu_items"], 15)

        listed = self.client.get(
            "/api/v1/ops/tenants/",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        slugs = {row["slug"] for row in listed.data["data"]}
        self.assertIn("harbor", slugs)
        self.assertNotIn("platform", slugs)
        self.assertNotIn("danvelo", slugs)

    def test_reserved_slug_rejected(self):
        token = Token.objects.create(user=self.ops)
        res = self.client.post(
            "/api/v1/ops/tenants/",
            {
                "name": "API Shop",
                "slug": "api",
                "owner_username": "owner",
                "owner_email": "owner@api.test",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertIn("reserved", res.data["error"]["message"].lower())
