from django.test import TestCase
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.catalog.models import Category, MenuItem
from apps.tenants.models import Tenant


class TenantIsolationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tenant_a = Tenant.objects.create(name="Cafe A", slug="cafe-a")
        self.tenant_b = Tenant.objects.create(name="Cafe B", slug="cafe-b")

        self.admin_a = User.objects.create_user(
            username="admin_a", password="pass123", name="Admin A",
            tenant=self.tenant_a, role=Role.ADMIN,
        )
        self.admin_b = User.objects.create_user(
            username="admin_b", password="pass123", name="Admin B",
            tenant=self.tenant_b, role=Role.ADMIN,
        )

        cat_a = Category.objects.create(tenant=self.tenant_a, name="Cat A")
        cat_b = Category.objects.create(tenant=self.tenant_b, name="Cat B")
        MenuItem.objects.create(tenant=self.tenant_a, category=cat_a, name="Item A", price=100)
        MenuItem.objects.create(tenant=self.tenant_b, category=cat_b, name="Item B", price=200)

    def _login(self, username, password):
        resp = self.client.post("/api/auth/login", {"username": username, "password": password})
        self.assertEqual(resp.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")

    def test_menu_items_scoped_to_tenant(self):
        self._login("admin_a", "pass123")
        resp = self.client.get("/api/menu-items/")
        names = [i["name"] for i in resp.data["results"]]
        self.assertIn("Item A", names)
        self.assertNotIn("Item B", names)

    def test_categories_scoped_to_tenant(self):
        self._login("admin_b", "pass123")
        resp = self.client.get("/api/categories/")
        names = [c["name"] for c in resp.data["results"]]
        self.assertIn("Cat B", names)
        self.assertNotIn("Cat A", names)

    def test_unauthenticated_rejected(self):
        resp = self.client.get("/api/menu-items/")
        self.assertEqual(resp.status_code, 401)
