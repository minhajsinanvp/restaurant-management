from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.catalog.models import Category, MenuItem
from apps.tenants.models import Tenant


class MenuItemCreateTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tenant = Tenant.objects.create(name="Cafe A", slug="cafe-a")
        self.admin = User.objects.create_user(
            username="cafe_a_admin",
            password="pass123",
            name="Admin",
            tenant=self.tenant,
            role=Role.ADMIN,
        )
        self.category = Category.objects.create(tenant=self.tenant, name="Snacks")
        resp = self.client.post(
            "/api/auth/login",
            {"username": "cafe_a_admin", "password": "pass123"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")

    def test_create_menu_item_without_request_tenant_middleware(self):
        """JWT auth runs after middleware, so request.tenant is unset on API calls."""
        resp = self.client.post(
            "/api/menu-items/",
            {
                "name": "Vada",
                "price": 15,
                "category": str(self.category.id),
                "is_veg": True,
                "available": True,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertTrue(
            MenuItem.objects.filter(tenant=self.tenant, name="Vada", category=self.category).exists()
        )

    def test_create_menu_item_rejects_other_tenant_category(self):
        other = Tenant.objects.create(name="Cafe B", slug="cafe-b")
        other_cat = Category.objects.create(tenant=other, name="Other")
        resp = self.client.post(
            "/api/menu-items/",
            {
                "name": "Bad Item",
                "price": 10,
                "category": str(other_cat.id),
                "is_veg": True,
                "available": True,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
