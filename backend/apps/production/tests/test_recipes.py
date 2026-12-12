"""Production › Recipes API — docs/v2/types/production-vs-sales.md § 1. Setup / § API."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.models import PlanFeature, User
from apps.core.services import provision_trial_tenant
from apps.inventory.services import create_stock_item
from apps.production.models import ProductionDish, ProductionRecipeLine

D = Decimal
FEATURES = {"catalog.menu", "billing.pos", "inventory.stock", "inventory.production"}


class ProductionRecipeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = t = provision_trial_tenant(
            slug="prodcafe", name="Prod Cafe", owner_email="owner@prodcafe.test",
            password="pass12345", seed_demo=False, features=FEATURES,
        )
        cls.owner = User.objects.get(tenant=t, role=User.Role.OWNER)
        cls.manager = User.objects.create_user(
            tenant=t, login_name="manny", password="pass12345", role=User.Role.MANAGER
        )
        cls.cashier = User.objects.create_user(
            tenant=t, login_name="cashy", password="pass12345", role=User.Role.CASHIER
        )
        cls.kitchen = User.objects.create_user(
            tenant=t, login_name="cook", password="pass12345", role=User.Role.KITCHEN
        )
        cls.rice = create_stock_item(tenant=t, name="Rice", unit="kg", cost_per_unit=D("80"))
        cls.chicken = create_stock_item(
            tenant=t, name="Chicken", unit="kg", cost_per_unit=D("240"), usable_pct=D("75")
        )
        cls.salt = create_stock_item(tenant=t, name="Salt", unit="kg")  # no cost
        cat = create_category(tenant=t, name="Mains")
        cls.biryani = create_menu_item(tenant=t, category=cat, name="Biryani", base_price=D("180"))
        cls.half = add_variant(
            tenant=t, item=cls.biryani, name="Half", price=D("110"), recipe_share=D("0.5")
        )
        cls.full = add_variant(tenant=t, item=cls.biryani, name="Full", price=D("180"))
        cls.burger = create_menu_item(tenant=t, category=cat, name="Burger", base_price=D("120"))

        cls.other = provision_trial_tenant(
            slug="prodother", name="Other", owner_email="owner@prodother.test",
            password="pass12345", seed_demo=False, features=FEATURES,
        )
        cls.other_stock = create_stock_item(tenant=cls.other, name="Rice", unit="kg")

    def setUp(self):
        self.client = APIClient()
        self.login(self.owner)

    def login(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG=self.tenant.slug
        )

    def url(self, item=None):
        return "/api/v1/production/recipes/" + (f"{item.id}/" if item else "")

    def biryani_body(self, **extra):
        return {
            "make_mode": "pot",
            "extra_cost_per_sale": "8.00",
            "lines": [
                {"stock_item_id": str(self.rice.id), "qty_min": "0.190", "qty_normal": "0.200",
                 "qty_max": "0.230"},
                {"stock_item_id": str(self.chicken.id), "qty_normal": "0.150"},
                # Full has its own chicken amount instead of base × 1.
                {"stock_item_id": str(self.chicken.id), "variant_id": str(self.full.id),
                 "qty_min": "0.160", "qty_normal": "0.170", "qty_max": "0.190"},
            ],
            **extra,
        }

    # --- save + read ---------------------------------------------------------------------

    def test_save_then_read_with_sizes_costs_and_usable_pct(self):
        res = self.client.put(self.url(self.biryani), self.biryani_body(), format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["make_mode"], "pot")
        self.assertEqual(data["extra_cost_per_sale"], "8.00")
        self.assertEqual(len(data["lines"]), 3)
        chicken_line = next(
            ln for ln in data["lines"] if ln["stock_item_name"] == "Chicken" and ln["variant_id"] is None
        )
        # ₹240 at 75 % usable = ₹320 a usable kg; range defaults to the normal amount.
        self.assertEqual(chicken_line["usable_cost"], "320.00")
        self.assertEqual((chicken_line["qty_min"], chicken_line["qty_max"]), ("0.150", "0.150"))

        sizes = {s["name"]: s for s in data["sizes"]}
        # Half: base × 0.5 → rice 0.1×80=8, chicken 0.075×320=24, other 8×0.5=4 → 36.
        self.assertFalse(sizes["Half"]["own_recipe"])
        self.assertEqual(sizes["Half"]["cost_normal"], "36.00")
        # Full: own chicken 0.17×320=54.40, no rice line of its own → 54.40 + other 8 = 62.40.
        self.assertTrue(sizes["Full"]["own_recipe"])
        self.assertEqual(sizes["Full"]["cost_normal"], "62.40")
        self.assertEqual(sizes["Full"]["cost_min"], "59.20")
        self.assertEqual(sizes["Full"]["cost_max"], "68.80")
        self.assertEqual(sizes["Full"]["cost_pct"], "34.7")

        listed = self.client.get(self.url()).json()["data"]
        row = next(r for r in listed if r["name"] == "Biryani")
        self.assertTrue(row["has_recipe"])
        self.assertEqual((row["make_mode"], row["line_count"]), ("pot", 3))
        burger = next(r for r in listed if r["name"] == "Burger")
        self.assertFalse(burger["has_recipe"])
        self.assertEqual(burger["sizes"][0]["variant_id"], None)
        self.assertIsNone(burger["sizes"][0]["cost_normal"])

    def test_save_replaces_and_is_audited_only_when_changed(self):
        self.client.put(self.url(self.biryani), self.biryani_body(), format="json")
        body = self.biryani_body()
        body["lines"] = body["lines"][:1]
        res = self.client.put(self.url(self.biryani), body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(ProductionRecipeLine.objects.filter(menu_item=self.biryani).count(), 1)
        self.client.put(self.url(self.biryani), body, format="json")  # same again
        rows = AuditLog.objects.filter(tenant=self.tenant, action="production.recipe.save")
        self.assertEqual(rows.count(), 2)
        last = rows.order_by("-created_at").first()
        self.assertEqual(len(last.payload["before"]), 3)
        self.assertEqual(last.payload["after"][0]["name"], "Rice")

    def test_missing_unit_cost_is_named(self):
        body = {"lines": [{"stock_item_id": str(self.salt.id), "qty_normal": "0.005"}]}
        data = self.client.put(self.url(self.burger), body, format="json").json()["data"]
        self.assertEqual(data["sizes"][0]["missing_costs"], ["Salt"])
        self.assertIsNone(data["sizes"][0]["cost_normal"])

    def test_delete(self):
        self.client.put(self.url(self.biryani), self.biryani_body(), format="json")
        res = self.client.delete(self.url(self.biryani))
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.json()["data"]["has_recipe"])
        self.assertFalse(ProductionRecipeLine.objects.filter(menu_item=self.biryani).exists())
        self.assertFalse(ProductionDish.objects.filter(menu_item=self.biryani).exists())
        self.assertTrue(
            AuditLog.objects.filter(tenant=self.tenant, action="production.recipe.delete").exists()
        )
        self.assertEqual(self.client.delete(self.url(self.biryani)).status_code, 404)

    # --- refused -------------------------------------------------------------------------

    def test_bad_input_is_refused_and_nothing_changes(self):
        self.client.put(self.url(self.biryani), self.biryani_body(), format="json")
        cases = [
            # lowest above normal
            [{"stock_item_id": str(self.rice.id), "qty_min": "0.3", "qty_normal": "0.2"}],
            # same ingredient twice in the base recipe
            [{"stock_item_id": str(self.rice.id), "qty_normal": "0.2"},
             {"stock_item_id": str(self.rice.id), "qty_normal": "0.1"}],
            # another shop's stock
            [{"stock_item_id": str(self.other_stock.id), "qty_normal": "0.2"}],
            # a size of another dish
            [{"stock_item_id": str(self.rice.id), "variant_id": str(self.burger.id),
              "qty_normal": "0.2"}],
            # zero amount
            [{"stock_item_id": str(self.rice.id), "qty_normal": "0"}],
        ]
        for lines in cases:
            with self.subTest(lines=lines):
                res = self.client.put(self.url(self.biryani), {"lines": lines}, format="json")
                self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(ProductionRecipeLine.objects.filter(menu_item=self.biryani).count(), 3)

    def test_other_shop_dish_is_not_found(self):
        ocat = create_category(tenant=self.other, name="Mains")
        odish = create_menu_item(tenant=self.other, category=ocat, name="Tea", base_price=D("15"))
        self.assertEqual(self.client.get(self.url(odish)).status_code, 404)

    def test_only_owner_and_shop_admin(self):
        self.login(self.manager)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        for user in (self.cashier, self.kitchen):
            self.login(user)
            with self.subTest(role=user.role):
                self.assertEqual(self.client.get(self.url()).status_code, 403)
                res = self.client.put(self.url(self.biryani), self.biryani_body(), format="json")
                self.assertEqual(res.status_code, 403)

    def test_module_off_refuses(self):
        PlanFeature.objects.filter(
            plan=self.tenant.plan, feature_key="inventory.production"
        ).update(enabled=False)
        res = self.client.get(self.url())
        self.assertEqual(res.status_code, 403, res.content)
        self.assertEqual(res.json()["error"]["code"], "feature_disabled")
