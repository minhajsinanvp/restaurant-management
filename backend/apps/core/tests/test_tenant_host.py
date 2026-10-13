from __future__ import annotations

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.services import provision_trial_tenant
from apps.core.tenant_host import is_reserved_slug, slug_from_host


class SlugFromHostTests(SimpleTestCase):
    def test_tenant_subdomain(self):
        self.assertEqual(slug_from_host("cafeshop.meelmate.in"), "cafeshop")
        self.assertEqual(slug_from_host("CafeShop.meelmate.in:443"), "cafeshop")

    def test_apex_and_reserved(self):
        self.assertIsNone(slug_from_host("meelmate.in"))
        self.assertIsNone(slug_from_host("www.meelmate.in"))
        self.assertIsNone(slug_from_host("api.meelmate.in"))
        self.assertIsNone(slug_from_host("pos.meelmate.in"))
        self.assertIsNone(slug_from_host("admin.meelmate.in"))
        self.assertIsNone(slug_from_host("kds.meelmate.in"))
        self.assertIsNone(slug_from_host("platform.meelmate.in"))

    def test_localhost(self):
        self.assertIsNone(slug_from_host("localhost:3000"))
        self.assertIsNone(slug_from_host("127.0.0.1"))

    def test_reserved_slug_helper(self):
        self.assertTrue(is_reserved_slug("api"))
        self.assertFalse(is_reserved_slug("cafeshop"))


@override_settings(TENANT_BASE_DOMAIN="meelmate.in", ALLOWED_HOSTS=[".meelmate.in", "testserver"])
class TenantHostMiddlewareTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="hostcafe",
            name="Host Cafe",
            owner_email="owner@hostcafe.test",
            password="pass12345",
            owner_username="owner",
        )
        self.client = APIClient()

    def test_login_via_host_only(self):
        res = self.client.post(
            "/api/v1/auth/login/",
            {"username": "owner", "password": "pass12345"},
            format="json",
            HTTP_HOST="hostcafe.meelmate.in",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["data"]["token"])

    def test_login_via_header_only(self):
        res = self.client.post(
            "/api/v1/auth/login/",
            {"username": "owner", "password": "pass12345"},
            format="json",
            HTTP_X_TENANT_SLUG="hostcafe",
        )
        self.assertEqual(res.status_code, 200)

    def test_reserved_host_does_not_bind_tenant(self):
        res = self.client.post(
            "/api/v1/auth/login/",
            {"username": "owner", "password": "pass12345"},
            format="json",
            HTTP_HOST="api.meelmate.in",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "tenant_required")

    def test_host_wins_over_mismatched_header(self):
        other = provision_trial_tenant(
            slug="othercafe",
            name="Other",
            owner_email="owner@othercafe.test",
            password="otherpass12",
            owner_username="owner",
        )
        # Header points at other cafe; Host is hostcafe — credentials are for hostcafe owner
        res = self.client.post(
            "/api/v1/auth/login/",
            {"username": "owner", "password": "pass12345"},
            format="json",
            HTTP_HOST="hostcafe.meelmate.in",
            HTTP_X_TENANT_SLUG=other.slug,
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["user"]["email"], "owner@hostcafe.test")

    def test_tenant_me_via_host(self):
        # tenant/me requires a member token (Phase 0); host still selects the shop.
        anon = self.client.get("/api/v1/tenant/me/", HTTP_HOST="hostcafe.meelmate.in")
        self.assertEqual(anon.status_code, 401)
        from rest_framework.authtoken.models import Token

        from apps.core.models import User

        owner = User.objects.get(tenant__slug="hostcafe", role=User.Role.OWNER)
        token, _ = Token.objects.get_or_create(user=owner)
        res = self.client.get(
            "/api/v1/tenant/me/",
            HTTP_HOST="hostcafe.meelmate.in",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["slug"], "hostcafe")
