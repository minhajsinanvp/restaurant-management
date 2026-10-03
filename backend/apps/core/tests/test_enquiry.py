from __future__ import annotations

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import ShopEnquiry, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant


class ShopEnquiryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="meelmate@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="meelmate",
        )
        self.ops_token = Token.objects.create(user=self.ops)

    def test_resolve_unknown_and_known(self):
        missing = self.client.get("/api/v1/public/shops/ghostcafe/")
        self.assertEqual(missing.status_code, 200)
        self.assertFalse(missing.data["data"]["exists"])

        provision_trial_tenant(
            slug="harbor",
            name="Harbor Cafe",
            owner_email="owner@harbor.test",
            password="pass12345",
        )
        found = self.client.get("/api/v1/public/shops/harbor/")
        self.assertEqual(found.status_code, 200)
        self.assertTrue(found.data["data"]["exists"])
        self.assertEqual(found.data["data"]["name"], "Harbor Cafe")
        self.assertIn("billing.pos", found.data["data"]["features"])
        self.assertIn("orders.kds", found.data["data"]["features"])

    def test_submit_enquiry_and_ops_list(self):
        res = self.client.post(
            "/api/v1/public/enquiries/",
            {
                "requested_slug": "newcafe",
                "business_name": "New Cafe",
                "contact_name": "Ravi",
                "email": "ravi@newcafe.test",
                "phone": "9876543210",
                "message": "Want a trial",
                "source_path": "/admin/login",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["data"]["requested_slug"], "newcafe")
        self.assertEqual(ShopEnquiry.objects.count(), 1)

        listed = self.client.get(
            "/api/v1/ops/enquiries/",
            HTTP_AUTHORIZATION=f"Token {self.ops_token.key}",
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.data["data"]), 1)

        enquiry_id = listed.data["data"][0]["id"]
        patched = self.client.patch(
            f"/api/v1/ops/enquiries/{enquiry_id}/",
            {"status": "contacted"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {self.ops_token.key}",
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.data["data"]["status"], "contacted")

    def test_enquiry_rejected_when_shop_exists(self):
        provision_trial_tenant(
            slug="taken",
            name="Taken",
            owner_email="owner@taken.test",
            password="pass12345",
        )
        res = self.client.post(
            "/api/v1/public/enquiries/",
            {
                "requested_slug": "taken",
                "business_name": "Taken",
                "contact_name": "X",
                "phone": "9876543210",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 409)
