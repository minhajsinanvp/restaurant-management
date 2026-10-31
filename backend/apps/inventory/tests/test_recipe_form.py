"""One recipe form per dish — inventory.md § Recipe per dish (2026-10-31).

``PUT /inventory/recipes/<menu_item_id>/`` replaces a dish's whole recipe in one save (add,
change, unlink), ``DELETE`` removes it; both audited as ``inventory.recipe.save`` /
``inventory.recipe.delete`` with plain Activity rows.
"""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.describe import describe_rows
from apps.audit.models import AuditLog
from apps.catalog.services import create_category, create_menu_item
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.inventory.models import RecipeComponent
from apps.inventory.services import create_stock_item, deduct_for_menu_sale, link_recipe_component

D = Decimal
FEATURES = {"billing.pos", "inventory.stock"}


def _client(user: User, slug: str) -> APIClient:
    client = APIClient()
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG=slug)
    return client


class RecipeFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.shop = provision_trial_tenant(
            slug="recipeform", name="Recipe Form", owner_email="owner@recipeform.test",
            password="Owner-pass-123", features=FEATURES, seed_demo=False,
        )
        t = cls.shop
        cls.owner = User.objects.get(tenant=t, email="owner@recipeform.test")
        cls.cashier = User.objects.create_user(
            tenant=t, login_name="cash1", password="Cash-pass-123", role=User.Role.CASHIER
        )
        cat = create_category(tenant=t, name="Rice")
        cls.biriyani = create_menu_item(tenant=t, category=cat, name="Chicken Biriyani", base_price=D("180"))
        cls.ghee_rice = create_menu_item(tenant=t, category=cat, name="Ghee Rice", base_price=D("90"))
        cls.rice = create_stock_item(
            tenant=t, name="Rice", unit="kg", qty_on_hand=D("20"), cost_per_unit=D("90")
        )
        cls.chicken = create_stock_item(
            tenant=t, name="Chicken", unit="kg", qty_on_hand=D("10"), cost_per_unit=D("220")
        )
        cls.oil = create_stock_item(tenant=t, name="Oil", unit="L", qty_on_hand=D("5"))

        cls.other = provision_trial_tenant(
            slug="recipeother", name="Other", owner_email="owner@recipeother.test",
            password="Owner-pass-123", features=FEATURES, seed_demo=False,
        )
        cls.other_onion = create_stock_item(tenant=cls.other, name="Onion", unit="kg", qty_on_hand=D("3"))

    def setUp(self):
        self.api = _client(self.owner, "recipeform")

    def _url(self, item=None) -> str:
        return f"/api/v1/inventory/recipes/{(item or self.biriyani).id}/"

    def _put(self, rows, item=None):
        body = {"components": [{"stock_item_id": str(s.id), "qty_per_sale": q} for s, q in rows]}
        return self.api.put(self._url(item), body, format="json")

    def _recipe(self, item=None) -> dict[str, Decimal]:
        rows = RecipeComponent.objects.filter(menu_item=item or self.biriyani).select_related("stock_item")
        return {r.stock_item.name: r.qty_per_sale for r in rows}

    def _audits(self, action: str):
        return list(AuditLog.objects.filter(tenant=self.shop, action=action).order_by("created_at"))

    # --- save --------------------------------------------------------------------------

    def test_many_ingredients_in_one_save(self):
        res = self._put([(self.rice, "0.200"), (self.chicken, "0.150"), (self.oil, "0.030")])
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self._recipe(), {"Rice": D("0.200"), "Chicken": D("0.150"), "Oil": D("0.030")})
        rows = res.data["data"]
        self.assertEqual([r["stock_item_name"] for r in rows], ["Chicken", "Oil", "Rice"])
        rice = rows[2]
        self.assertEqual((rice["stock_item_unit"], rice["stock_item_cost_per_unit"]), ("kg", "90.00"))
        self.assertIsNone(rows[1]["stock_item_cost_per_unit"])
        self.assertTrue(rice["stock_item_is_active"])

        (row,) = self._audits("inventory.recipe.save")
        self.assertEqual((row.actor_id, row.object_type, row.object_id), (self.owner.id, "MenuItem", str(self.biriyani.id)))
        self.assertEqual(row.payload["name"], "Chicken Biriyani")
        self.assertEqual(len(row.payload["added"]), 3)
        self.assertEqual((row.payload["removed"], row.payload["updated"]), ([], []))
        (plain,), _ = describe_rows([row])
        self.assertEqual(plain["label"], "Recipe changed")
        self.assertEqual(plain["kind"], "menu")
        self.assertEqual(plain["text"], "set the recipe of Chicken Biriyani")
        self.assertEqual(plain["note"], "Chicken 0.15 kg, Oil 0.03 L, Rice 0.2 kg")

    def test_edit_adds_changes_and_unlinks_in_one_save(self):
        link_recipe_component(tenant=self.shop, menu_item=self.biriyani, stock_item=self.rice, qty_per_sale=D("0.200"))
        link_recipe_component(tenant=self.shop, menu_item=self.biriyani, stock_item=self.chicken, qty_per_sale=D("0.150"))
        link_recipe_component(tenant=self.shop, menu_item=self.ghee_rice, stock_item=self.rice, qty_per_sale=D("0.150"))

        res = self._put([(self.rice, "0.25"), (self.oil, "0.030")])
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self._recipe(), {"Rice": D("0.250"), "Oil": D("0.030")})
        self.assertEqual(self._recipe(self.ghee_rice), {"Rice": D("0.150")})  # other dish untouched

        (row,) = self._audits("inventory.recipe.save")
        p = row.payload
        self.assertEqual(p["added"], [{"name": "Oil", "qty": "0.030", "unit": "L"}])
        self.assertEqual(p["removed"], [{"name": "Chicken", "qty": "0.150", "unit": "kg"}])
        self.assertEqual(p["updated"], [{"name": "Rice", "before": "0.200", "after": "0.250", "unit": "kg"}])
        (plain,), _ = describe_rows([row])
        self.assertEqual(plain["text"], "changed the recipe of Chicken Biriyani")
        self.assertEqual(plain["note"], "added Oil 0.03 L · changed Rice 0.2 → 0.25 kg · removed Chicken")
        self.assertIn({"label": "Recipe now", "value": "Oil 0.03 L, Rice 0.25 kg"}, plain["details"])

    def test_same_recipe_again_writes_no_audit_row(self):
        rows = [(self.rice, "0.200"), (self.chicken, "0.150")]
        self.assertEqual(self._put(rows).status_code, 200)
        self.assertEqual(self._put(rows).status_code, 200)
        self.assertEqual(len(self._audits("inventory.recipe.save")), 1)

    def test_a_sale_uses_the_saved_recipe(self):
        self._put([(self.rice, "0.200"), (self.chicken, "0.150")])
        self._put([(self.rice, "0.250")])
        deduct_for_menu_sale(tenant=self.shop, menu_item=self.biriyani, quantity=D("2"))
        self.rice.refresh_from_db()
        self.chicken.refresh_from_db()
        self.assertEqual((self.rice.qty_on_hand, self.chicken.qty_on_hand), (D("19.500"), D("10.000")))

    def test_bad_rows_are_refused_and_nothing_changes(self):
        link_recipe_component(tenant=self.shop, menu_item=self.biriyani, stock_item=self.rice, qty_per_sale=D("0.200"))
        for rows in (
            [],
            [(self.chicken, "0.150"), (self.chicken, "0.100")],
            [(self.chicken, "0")],
            [(self.chicken, "-1")],
            [(self.chicken, "0.0001")],
            [(self.chicken, "100000")],
        ):
            with self.subTest(rows=rows):
                res = self._put(rows)
                self.assertEqual(res.status_code, 400, res.data)
        self.assertEqual(self._recipe(), {"Rice": D("0.200")})
        self.assertEqual(self._audits("inventory.recipe.save"), [])

    def test_other_shops_stock_and_removed_dish_are_not_found(self):
        res = self._put([(self.rice, "0.200"), (self.other_onion, "0.050")])
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self._recipe(), {})

        self.ghee_rice.is_active = False
        self.ghee_rice.save(update_fields=["is_active"])
        self.assertEqual(self._put([(self.rice, "0.100")], item=self.ghee_rice).status_code, 404)

        other_owner = User.objects.get(email="owner@recipeother.test")
        res = _client(other_owner, "recipeother").put(
            self._url(), {"components": [{"stock_item_id": str(self.other_onion.id), "qty_per_sale": "1"}]},
            format="json",
        )
        self.assertEqual(res.status_code, 404)

    def test_removed_stock_can_stay_but_not_be_newly_linked(self):
        link_recipe_component(tenant=self.shop, menu_item=self.biriyani, stock_item=self.oil, qty_per_sale=D("0.030"))
        self.oil.is_active = False
        self.oil.save(update_fields=["is_active"])

        res = self._put([(self.oil, "0.040"), (self.rice, "0.200")])
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self._recipe(), {"Oil": D("0.040"), "Rice": D("0.200")})
        self.assertFalse(next(r for r in res.data["data"] if r["stock_item_name"] == "Oil")["stock_item_is_active"])

        res = self._put([(self.oil, "0.050")], item=self.ghee_rice)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["message"], "Oil was removed from stock")
        self.assertEqual(self._recipe(self.ghee_rice), {})

    # --- delete ------------------------------------------------------------------------

    def test_delete_removes_the_whole_recipe(self):
        self._put([(self.rice, "0.200"), (self.chicken, "0.150")])
        self._put([(self.rice, "0.150")], item=self.ghee_rice)

        res = self.api.delete(self._url())
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"], {"deleted": 2})
        self.assertEqual(self._recipe(), {})
        self.assertEqual(self._recipe(self.ghee_rice), {"Rice": D("0.150")})

        (row,) = self._audits("inventory.recipe.delete")
        self.assertEqual(row.payload["lines"], [
            {"name": "Chicken", "qty": "0.150", "unit": "kg"},
            {"name": "Rice", "qty": "0.200", "unit": "kg"},
        ])
        (plain,), _ = describe_rows([row])
        self.assertEqual((plain["label"], plain["kind"]), ("Recipe removed", "menu"))
        self.assertEqual(plain["text"], "removed the recipe of Chicken Biriyani")
        self.assertEqual(plain["note"], "Chicken 0.15 kg, Rice 0.2 kg")

        self.assertEqual(self.api.delete(self._url()).status_code, 404)
        self.assertEqual(len(self._audits("inventory.recipe.delete")), 1)

    # --- who / module ------------------------------------------------------------------

    def test_cashier_cannot_change_recipes(self):
        link_recipe_component(tenant=self.shop, menu_item=self.biriyani, stock_item=self.rice, qty_per_sale=D("0.200"))
        cash = _client(self.cashier, "recipeform")
        body = {"components": [{"stock_item_id": str(self.rice.id), "qty_per_sale": "1"}]}
        self.assertEqual(cash.put(self._url(), body, format="json").status_code, 403)
        self.assertEqual(cash.delete(self._url()).status_code, 403)
        self.assertEqual(self._recipe(), {"Rice": D("0.200")})

    def test_stock_module_off_refuses_the_routes(self):
        shop = provision_trial_tenant(
            slug="recipenostock", name="No Stock", owner_email="owner@recipenostock.test",
            password="Owner-pass-123", features={"billing.pos"}, seed_demo=False,
        )
        owner = User.objects.get(email="owner@recipenostock.test")
        cat = create_category(tenant=shop, name="Tea")
        tea = create_menu_item(tenant=shop, category=cat, name="Tea", base_price=D("10"))
        res = _client(owner, "recipenostock").delete(f"/api/v1/inventory/recipes/{tea.id}/")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "feature_disabled")

    # --- the single-link POST ----------------------------------------------------------

    def test_single_link_post_is_audited_and_refuses_zero(self):
        url = "/api/v1/inventory/recipe-components/"
        body = {"menu_item_id": str(self.biriyani.id), "stock_item_id": str(self.rice.id)}
        self.assertEqual(self.api.post(url, {**body, "qty_per_sale": "0"}, format="json").status_code, 400)
        self.assertEqual(self.api.post(url, {**body, "qty_per_sale": "0.200"}, format="json").status_code, 201)
        self.assertEqual(self.api.post(url, {**body, "qty_per_sale": "0.200"}, format="json").status_code, 201)
        self.assertEqual(self.api.post(url, {**body, "qty_per_sale": "0.250"}, format="json").status_code, 201)
        first, second = self._audits("inventory.recipe.save")
        self.assertEqual(first.payload["added"], [{"name": "Rice", "qty": "0.200", "unit": "kg"}])
        self.assertEqual(second.payload["updated"], [{"name": "Rice", "before": "0.200", "after": "0.250", "unit": "kg"}])

        res = self.api.get(url)
        self.assertEqual(res.data["data"][0]["stock_item_unit"], "kg")
