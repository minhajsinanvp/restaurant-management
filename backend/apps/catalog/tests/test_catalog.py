from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from apps.catalog.models import MenuItem
from apps.core.services import provision_trial_tenant


class CatalogApiTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="cafe",
            name="Test Cafe",
            owner_email="owner@cafe.test",
            password="pass12345",
        )
        self.client = APIClient()

    def test_list_categories(self):
        res = self.client.get(
            "/api/v1/catalog/categories/", HTTP_X_TENANT_SLUG="cafe"
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["ok"])
        names = {c["name"] for c in res.data["data"]}
        self.assertIn("Starters", names)
        self.assertIn("Mains", names)

    def test_list_items_with_variants(self):
        res = self.client.get("/api/v1/catalog/items/", HTTP_X_TENANT_SLUG="cafe")
        self.assertEqual(res.status_code, 200)
        biryani = next(i for i in res.data["data"] if i["name"] == "Chicken Biryani")
        self.assertEqual(Decimal(biryani["base_price"]), Decimal("220.00"))
        self.assertEqual(len(biryani["variants"]), 2)

    def test_tenant_isolation(self):
        other = provision_trial_tenant(
            slug="other",
            name="Other",
            owner_email="o@other.test",
            password="pass12345",
        )
        cafe_ids = set(
            MenuItem.objects.for_tenant(self.tenant).values_list("id", flat=True)
        )
        other_ids = set(MenuItem.objects.for_tenant(other).values_list("id", flat=True))
        self.assertTrue(cafe_ids)
        self.assertTrue(other_ids)
        self.assertFalse(cafe_ids & other_ids)

        res = self.client.get("/api/v1/catalog/items/", HTTP_X_TENANT_SLUG="other")
        self.assertEqual(res.status_code, 200)
        returned = {item["id"] for item in res.data["data"]}
        self.assertEqual(returned, {str(i) for i in other_ids})
        self.assertTrue(returned.isdisjoint({str(i) for i in cafe_ids}))
