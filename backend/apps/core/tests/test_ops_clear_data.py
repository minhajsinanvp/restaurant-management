"""Superadmin "Clear data": soft-clear a shop module by module + restore — ops-admin.md § Clear shop data."""
from __future__ import annotations

from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.catalog.kitchen_note_services import create_kitchen_note
from apps.catalog.models import KITCHEN_NOTE_MAX_ACTIVE, Category, KitchenNote, MenuItem
from apps.core.authentication import issue_token
from apps.core.demo_seed import clear_kerala_cafe, seed_kerala_cafe
from apps.core.models import AuthToken, Branch, ShopDataClear, TaxProfile, Tenant, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.core.shop_delete import delete_order
from apps.inventory.models import RecipeComponent, StockItem
from apps.orders.services import create_order
from apps.tables.models import Table


class OpsClearDataTests(TestCase):
    def setUp(self):
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="meelmate@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="meelmate",
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.ops).key}")
        self.shop = self._shop("clearcafe")
        self.other = self._shop("othercafe")

    # --- helpers -----------------------------------------------------------------

    def _shop(self, slug: str) -> Tenant:
        return provision_trial_tenant(
            slug=slug,
            name=f"{slug} cafe",
            owner_email=f"owner@{slug}.test",
            password="pass12345",
            # Tables on: table tickets need the switch (plan-modules.md).
            features={"billing.pos", "inventory.stock", "tables.floor"},
            seed_demo=True,
        )

    def _url(self, tenant: Tenant | None = None) -> str:
        return f"/api/v1/ops/tenants/{(tenant or self.shop).id}/clear-data/"

    def _clear(self, modules, tenant: Tenant | None = None, confirm: str | None = None):
        tenant = tenant or self.shop
        return self.client.post(
            self._url(tenant),
            {"modules": modules, "confirm_slug": tenant.slug if confirm is None else confirm},
            format="json",
        )

    def _restore(self, clear_id, tenant: Tenant | None = None):
        return self.client.post(f"{self._url(tenant)}{clear_id}/restore/", {}, format="json")

    def _active(self, model, tenant: Tenant | None = None) -> int:
        return model._default_manager.filter(tenant=tenant or self.shop, is_active=True).count()

    def _snapshot(self, tenant: Tenant) -> dict:
        return {
            m.__name__: self._active(m, tenant)
            for m in (Category, MenuItem, KitchenNote, Table, StockItem, User, Branch, TaxProfile)
        } | {"recipes": RecipeComponent.objects.filter(tenant=tenant).count()}

    # --- overview ----------------------------------------------------------------

    def test_overview_lists_every_module_with_what_it_would_hide(self):
        Branch.objects.create(tenant=self.shop, code="town", name="Town")
        res = self.client.get(self._url())
        self.assertEqual(res.status_code, 200, res.content)
        data = res.data["data"]
        by_key = {m["key"]: m for m in data["modules"]}
        self.assertEqual(
            list(by_key),
            ["menu", "addons", "kitchen_notes", "tables", "stock", "suppliers", "staff", "branches", "tax_rates"],
        )
        self.assertEqual(
            by_key["menu"]["count"], self._active(Category) + self._active(MenuItem)
        )
        self.assertIn("categories", by_key["menu"]["summary"])
        self.assertEqual(by_key["tables"]["count"], self._active(Table))
        # Owner never counted; default branch never counted.
        staff = User.objects.filter(tenant=self.shop, is_active=True).exclude(role=User.Role.OWNER)
        self.assertEqual(by_key["staff"]["count"], staff.count())
        self.assertEqual(by_key["branches"]["count"], 1)
        self.assertEqual(by_key["branches"]["summary"], "1 branch")
        self.assertEqual(data["open_table_tickets"], 0)
        self.assertEqual(data["history"], [])

    # --- clear + restore round trip ------------------------------------------------

    def test_clear_hides_rows_and_restore_brings_back_exactly_them(self):
        item = MenuItem.objects.filter(tenant=self.shop, is_active=True).order_by("name").first()
        item.short_code = "7"
        item.save(update_fields=["short_code"])
        recipes_before = RecipeComponent.objects.filter(tenant=self.shop).count()
        self.assertGreater(recipes_before, 0)
        cashier = User.objects.get(tenant=self.shop, login_name="cashier")
        issue_token(cashier)
        before = self._snapshot(self.shop)
        other_before = self._snapshot(self.other)

        res = self._clear(["stock", "menu", "tables", "staff"])
        self.assertEqual(res.status_code, 201, res.content)
        clear = res.data["data"]["clear"]
        self.assertEqual(clear["modules"], ["menu", "tables", "stock", "staff"])  # run order
        self.assertEqual(clear["counts"]["menu"], before["Category"] + before["MenuItem"])
        self.assertEqual(clear["counts"]["tables"], before["Table"])
        self.assertEqual(clear["cleared_by"], "meelmate")
        self.assertIsNone(clear["restored_at"])

        self.assertEqual(self._active(MenuItem), 0)
        self.assertEqual(self._active(Category), 0)
        self.assertEqual(self._active(Table), 0)
        self.assertEqual(self._active(StockItem), 0)
        item.refresh_from_db()
        self.assertEqual(item.short_code, "")  # released, like Remove
        # Recipe links of the hidden stock were set aside, not left gating sales.
        self.assertEqual(RecipeComponent.objects.filter(tenant=self.shop).count(), 0)
        # Owner stays; demo staff are off and signed out.
        owner = User.objects.get(tenant=self.shop, role=User.Role.OWNER)
        self.assertTrue(owner.is_active)
        cashier.refresh_from_db()
        self.assertFalse(cashier.is_active)
        self.assertFalse(AuthToken.objects.filter(user=cashier).exists())
        # Other shop untouched.
        self.assertEqual(self._snapshot(self.other), other_before)
        self.assertTrue(
            AuditLog.objects.filter(
                tenant=self.shop, action="tenant.data.clear", object_id=clear["id"]
            ).exists()
        )

        res = self._restore(clear["id"])
        self.assertEqual(res.status_code, 200, res.content)
        restored = res.data["data"]["clear"]
        self.assertIsNotNone(restored["restored_at"])
        self.assertEqual(restored["restored_by"], "meelmate")
        self.assertEqual(restored["restore_counts"], clear["counts"])
        self.assertEqual(restored["restore_notes"], [])
        self.assertEqual(self._snapshot(self.shop), before)
        item.refresh_from_db()
        self.assertEqual(item.short_code, "7")
        self.assertTrue(
            AuditLog.objects.filter(tenant=self.shop, action="tenant.data.restore").exists()
        )

        again = self._restore(clear["id"])
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.data["error"]["code"], "already_restored")

        history = self.client.get(self._url()).data["data"]["history"]
        self.assertEqual([h["id"] for h in history], [clear["id"]])

    def test_restore_skips_rows_the_owner_already_brought_back_and_taken_codes(self):
        item = MenuItem.objects.filter(tenant=self.shop, is_active=True).order_by("name").first()
        item.short_code = "KM"
        item.save(update_fields=["short_code"])
        clear = self._clear(["menu"]).data["data"]["clear"]

        # Meanwhile the owner puts one item back and gives another item the old code.
        other_item = MenuItem.objects.filter(tenant=self.shop).exclude(pk=item.pk).order_by("name").first()
        MenuItem.objects.filter(pk=other_item.pk).update(is_active=True, short_code="KM")

        res = self._restore(clear["id"])
        self.assertEqual(res.status_code, 200, res.content)
        restored = res.data["data"]["clear"]
        self.assertEqual(restored["restore_counts"]["menu"], clear["counts"]["menu"] - 1)
        item.refresh_from_db()
        self.assertTrue(item.is_active)
        self.assertEqual(item.short_code, "")
        self.assertEqual(len(restored["restore_notes"]), 1)
        self.assertIn("KM", restored["restore_notes"][0])
        self.assertIn(other_item.name, restored["restore_notes"][0])

    def test_kitchen_note_restore_stops_at_the_active_limit(self):
        for i in range(3):
            create_kitchen_note(tenant=self.shop, text=f"Note {i}")
        clear = self._clear(["kitchen_notes"]).data["data"]["clear"]
        self.assertEqual(clear["counts"]["kitchen_notes"], self._count_notes())
        for i in range(KITCHEN_NOTE_MAX_ACTIVE - 1):
            create_kitchen_note(tenant=self.shop, text=f"New {i}")
        restored = self._restore(clear["id"]).data["data"]["clear"]
        self.assertEqual(restored["restore_counts"]["kitchen_notes"], 1)
        self.assertEqual(self._active(KitchenNote), KITCHEN_NOTE_MAX_ACTIVE)
        self.assertEqual(len(restored["restore_notes"]), 1)

    def _count_notes(self) -> int:
        return KitchenNote.objects.filter(tenant=self.shop).count()

    # --- module rules ----------------------------------------------------------------

    def test_tables_refused_while_a_table_ticket_is_open_and_nothing_changes(self):
        table = Table.objects.filter(tenant=self.shop, is_active=True).first()
        create_order(tenant=self.shop, table=table)
        before = self._snapshot(self.shop)
        self.assertEqual(self.client.get(self._url()).data["data"]["open_table_tickets"], 1)

        res = self._clear(["menu", "tables"])
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "tables_in_use")
        self.assertEqual(self._snapshot(self.shop), before)
        self.assertFalse(ShopDataClear.objects.filter(tenant=self.shop).exists())
        # Menu alone is fine: lines already on the ticket stay billable.
        self.assertEqual(self._clear(["menu"]).status_code, 201)

    def test_branches_keep_the_default_and_tax_rates_keep_default_and_used(self):
        Branch.objects.create(tenant=self.shop, code="town", name="Town")
        default_rate = TaxProfile.objects.get(tenant=self.shop, is_default=True)
        used = set(
            MenuItem.objects.filter(tenant=self.shop, is_active=True)
            .exclude(tax_profile=None)
            .values_list("tax_profile_id", flat=True)
        )
        clear = self._clear(["branches", "tax_rates"]).data["data"]["clear"]
        self.assertEqual(clear["counts"]["branches"], 1)
        self.assertTrue(Branch.objects.get(tenant=self.shop, is_default=True).is_active)
        default_rate.refresh_from_db()
        self.assertTrue(default_rate.is_active)
        for pk in used:
            self.assertTrue(TaxProfile.objects.get(pk=pk).is_active)

        # With the menu cleared in the same run, rates only hidden items used are freed too.
        self._restore(clear["id"])
        both = self._clear(["menu", "tax_rates"]).data["data"]["clear"]
        self.assertEqual(
            set(TaxProfile.objects.filter(tenant=self.shop, is_active=True).values_list("pk", flat=True)),
            {default_rate.pk},
        )
        self.assertGreaterEqual(both["counts"]["tax_rates"], clear["counts"]["tax_rates"])

    # --- validation / access ---------------------------------------------------------

    def test_validation_errors(self):
        for modules, confirm in (([], None), (["menu", "orders"], None), ("menu", None), (["menu"], "nope")):
            res = self._clear(modules, confirm=confirm)
            self.assertEqual(res.status_code, 400, (modules, res.content))
            self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertEqual(self._active(MenuItem) > 0, True)

        platform = self.client.get(self._url(self.platform))
        self.assertEqual(platform.status_code, 400)

    def test_owner_token_cannot_use_ops_clear(self):
        owner = User.objects.get(tenant=self.shop, role=User.Role.OWNER)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=owner).key}")
        res = client.post(self._url(), {"modules": ["menu"], "confirm_slug": self.shop.slug}, format="json")
        self.assertIn(res.status_code, (401, 403))
        self.assertGreater(self._active(MenuItem), 0)

    def test_restore_of_another_shops_clear_is_not_found(self):
        clear = self._clear(["menu"], tenant=self.other).data["data"]["clear"]
        res = self._restore(clear["id"], tenant=self.shop)
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self._active(MenuItem, self.other), 0)

    def test_shop_with_a_clear_can_still_be_deleted(self):
        self._clear(["menu", "stock"])
        self.assertIn(ShopDataClear, {m for m, _ in delete_order()})
        self.client.patch(f"/api/v1/ops/tenants/{self.shop.id}/", {"status": "suspended"}, format="json")
        res = self.client.delete(
            f"/api/v1/ops/tenants/{self.shop.id}/", {"confirm_slug": self.shop.slug}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(ShopDataClear.objects.filter(tenant_id=self.shop.id).exists())


class ClearDemoKeepsRecipesTests(TestCase):
    def setUp(self):
        self.shop = provision_trial_tenant(
            slug="democlear",
            name="Demo clear",
            owner_email="owner@democlear.test",
            password="pass12345",
            features={"billing.pos", "inventory.stock"},
            seed_demo=True,
        )
        self.owner = User.objects.get(tenant=self.shop, role=User.Role.OWNER)
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.owner).key}",
            HTTP_X_TENANT_SLUG=self.shop.slug,
        )

    def _listed_recipes(self) -> int:
        res = self.client.get("/api/v1/inventory/recipe-components/")
        self.assertEqual(res.status_code, 200, res.content)
        return len(res.data["data"])

    def test_clear_demo_keeps_recipe_links_hidden_and_load_demo_shows_them_again(self):
        links = RecipeComponent.objects.filter(tenant=self.shop).count()
        self.assertGreater(links, 0)
        self.assertEqual(self._listed_recipes(), links)
        cashier = User.objects.get(tenant=self.shop, login_name="cashier")
        issue_token(cashier)

        cleared = clear_kerala_cafe(self.shop)
        self.assertNotIn("recipe_components", cleared)
        self.assertEqual(RecipeComponent.objects.filter(tenant=self.shop).count(), links)
        self.assertEqual(self._listed_recipes(), 0)  # links of removed items are not listed
        self.assertFalse(AuthToken.objects.filter(user=cashier).exists())  # demo staff signed out

        seed_kerala_cafe(self.shop)
        self.assertEqual(RecipeComponent.objects.filter(tenant=self.shop).count(), links)
        self.assertEqual(self._listed_recipes(), links)
