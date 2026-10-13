from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.services import add_invoice_line, create_invoice
from apps.catalog.models import MenuItem
from apps.core.models import TaxProfile
from apps.core.services import provision_trial_tenant
from apps.core.tax_services import resolve_tax_rate
from apps.inventory.services import create_stock_item, link_recipe_component

User = get_user_model()


class TaxProfileTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="taxcafe",
            name="Tax Cafe",
            owner_email="owner@taxcafe.test",
            password="pass12345",
        )
        self.user = User.objects.get(email="owner@taxcafe.test")
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.client = APIClient()
        self.token = Token.objects.create(user=self.user)

    def test_seed_default_gst_5(self):
        profiles = list(TaxProfile.objects.for_tenant(self.tenant))
        self.assertGreaterEqual(len(profiles), 4)
        default = TaxProfile.objects.for_tenant(self.tenant).get(is_default=True)
        self.assertEqual(default.code, "gst_5")
        self.assertEqual(default.rate_percent, Decimal("5.00"))
        self.assertEqual(
            resolve_tax_rate(tenant=self.tenant, menu_item=self.biryani),
            Decimal("5.00"),
        )

    def test_item_override_and_bill(self):
        gst18 = TaxProfile.objects.for_tenant(self.tenant).get(code="gst_18")
        self.biryani.tax_profile = gst18
        self.biryani.save(update_fields=["tax_profile", "updated_at"])

        chicken = create_stock_item(
            tenant=self.tenant,
            name="Chicken",
            unit="kg",
            qty_on_hand=Decimal("10.000"),
            reorder_level=Decimal("1.000"),
        )
        link_recipe_component(
            tenant=self.tenant,
            menu_item=self.biryani,
            stock_item=chicken,
            qty_per_sale=Decimal("0.250"),
        )

        inv = create_invoice(tenant=self.tenant)
        line = add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        self.assertEqual(line.tax_rate, Decimal("18.00"))
        inv.refresh_from_db()
        # 220 * 0.18 = 39.60; exact 259.60 → grand total 260 (round-off +0.40)
        self.assertEqual(inv.tax_amount, Decimal("39.60"))
        self.assertEqual(inv.total, Decimal("260.00"))

    def test_set_default_api(self):
        gst12 = TaxProfile.objects.for_tenant(self.tenant).get(code="gst_12")
        res = self.client.post(
            f"/api/v1/tax-profiles/{gst12.id}/default/",
            {},
            format="json",
            HTTP_X_TENANT_SLUG="taxcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["data"]["is_default"])
        gst12.refresh_from_db()
        self.assertTrue(gst12.is_default)
        self.assertEqual(
            TaxProfile.objects.for_tenant(self.tenant).filter(is_default=True).count(),
            1,
        )
        self.assertEqual(
            resolve_tax_rate(tenant=self.tenant, menu_item=self.biryani),
            Decimal("12.00"),
        )

    def test_list_api(self):
        res = self.client.get(
            "/api/v1/tax-profiles/",
            HTTP_X_TENANT_SLUG="taxcafe",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(len(res.data["data"]), 4)
