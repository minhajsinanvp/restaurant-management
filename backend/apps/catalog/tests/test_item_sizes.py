"""Sizes on the item form — catalog.md § Sizes on the item form / § API (POST and PATCH
``variants``). A new item with sizes needs no base price (lowest size price is kept); PATCH
sends the item's whole size list."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.catalog.tests.test_short_codes import _auth, _shop


class ItemSizesCreateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant, cls.owner = _shop("sizecafe")
        cls.cat = create_category(tenant=cls.tenant, name="Rice")

    def setUp(self):
        self.client = APIClient()
        self.auth = _auth(self.owner, "sizecafe")

    def _create(self, body):
        return self.client.post(
            "/api/v1/catalog/items/", {"category_id": str(self.cat.id), **body}, format="json", **self.auth
        )

    def test_sizes_without_base_price_keep_the_lowest_size_price(self):
        res = self._create(
            {"name": "Chicken Biriyani", "variants": [{"name": "Full", "price": "180"}, {"name": "Half", "price": "100"}]}
        )
        self.assertEqual(res.status_code, 201, res.data)
        data = res.data["data"]
        self.assertEqual(data["base_price"], "100.00")
        self.assertEqual([(v["name"], v["price"], v["sort_order"]) for v in data["variants"]],
                         [("Full", "180.00", 0), ("Half", "100.00", 1)])
        # A new size gets the whole recipe and no short name (Variants tab changes them).
        self.assertEqual({v["recipe_share"] for v in data["variants"]}, {"1.000"})
        self.assertEqual({v["short_name"] for v in data["variants"]}, {""})

    def test_one_price_still_works_and_sent_base_price_wins(self):
        res = self._create({"name": "Tea", "base_price": "15"})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["base_price"], "15.00")
        self.assertEqual(res.data["data"]["variants"], [])

        res = self._create({"name": "Lime", "base_price": "30", "variants": [{"name": "Small", "price": "20"}]})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["base_price"], "30.00")

    def test_no_price_and_no_sizes_is_refused(self):
        res = self._create({"name": "Mystery"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["details"]["base_price"], ["Enter a price, or add sizes."])
        res = self._create({"name": "Mystery", "variants": []})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(MenuItem.objects.filter(tenant=self.tenant, name="Mystery").exists())

    def test_bad_rows_are_refused_and_nothing_is_saved(self):
        res = self._create({"name": "Mandhi", "variants": [{"name": "Half", "price": "100"}, {"name": "half", "price": "120"}]})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "catalog_error")
        self.assertEqual(res.data["error"]["message"], "Each size needs its own name")

        res = self._create({"name": "Mandhi", "variants": [{"name": "Half", "price": "-1"}]})
        self.assertEqual(res.status_code, 400)
        self.assertIn("variants", res.data["error"]["details"])

        res = self._create({"name": "Mandhi", "variants": [{"name": "  ", "price": "10"}]})
        self.assertEqual(res.status_code, 400)

        res = self._create({"name": "Mandhi", "variants": [{"name": f"S{i}", "price": "1"} for i in range(21)]})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(MenuItem.objects.filter(tenant=self.tenant, name="Mandhi").exists())


class ItemSizesPatchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant, cls.owner = _shop("sizepatch")
        cat = create_category(tenant=cls.tenant, name="Rice")
        cls.biriyani = create_menu_item(
            tenant=cls.tenant, category=cat, name="Biriyani", base_price=Decimal("120")
        )
        cls.half = add_variant(tenant=cls.tenant, item=cls.biriyani, name="Half", price=Decimal("100"),
                               recipe_share=Decimal("0.5"), short_name="H")
        cls.full = add_variant(tenant=cls.tenant, item=cls.biriyani, name="Full", price=Decimal("180"), sort_order=1)
        cls.tea = create_menu_item(tenant=cls.tenant, category=cat, name="Tea", base_price=Decimal("15"))
        cls.other, cls.other_owner = _shop("sizeother")
        other_cat = create_category(tenant=cls.other, name="Rice")
        other_item = create_menu_item(tenant=cls.other, category=other_cat, name="Biriyani", base_price=Decimal("1"))
        cls.other_size = add_variant(tenant=cls.other, item=other_item, name="Half", price=Decimal("1"))

    def setUp(self):
        self.client = APIClient()
        self.auth = _auth(self.owner, "sizepatch")

    def _patch(self, item, body):
        return self.client.patch(f"/api/v1/catalog/items/{item.id}/", body, format="json", **self.auth)

    def _active(self, item):
        return list(
            MenuItemVariant.objects.filter(item=item, is_active=True)
            .order_by("sort_order")
            .values_list("name", "price", "sort_order")
        )

    def test_keep_change_add_and_remove_in_one_save(self):
        res = self._patch(self.biriyani, {
            "name": "Chicken Biriyani",
            "variants": [
                {"id": str(self.full.id), "price": "190"},
                {"name": "Quarter", "price": "60"},
            ],
        })
        self.assertEqual(res.status_code, 200, res.data)
        data = res.data["data"]
        self.assertEqual(data["name"], "Chicken Biriyani")
        self.assertEqual(data["base_price"], "120.00")  # never recalculated on edit
        self.assertEqual([(v["name"], v["price"]) for v in data["variants"]], [("Full", "190.00"), ("Quarter", "60.00")])
        self.half.refresh_from_db()
        self.assertFalse(self.half.is_active)

        logs = AuditLog.objects.filter(tenant=self.tenant, action="catalog.variant.update")
        by_id = {log.object_id: log.payload for log in logs}
        self.assertEqual(by_id[str(self.full.id)]["before"]["price"], "180.00")
        self.assertEqual(by_id[str(self.full.id)]["after"]["price"], "190.00")
        self.assertEqual(by_id[str(self.half.id)]["after"]["is_active"], "False")  # snapshot = text

    def test_removed_size_added_back_keeps_its_share_and_short_name(self):
        res = self._patch(self.biriyani, {"variants": [{"id": str(self.full.id), "price": "180"}]})
        self.assertEqual(res.status_code, 200, res.data)
        res = self._patch(self.biriyani, {"variants": [{"id": str(self.full.id), "price": "180"}, {"name": "Half", "price": "110"}]})
        self.assertEqual(res.status_code, 200, res.data)
        self.half.refresh_from_db()
        self.assertTrue(self.half.is_active)
        self.assertEqual((self.half.price, self.half.recipe_share, self.half.short_name, self.half.sort_order),
                         (Decimal("110.00"), Decimal("0.500"), "H", 1))

    def test_unchanged_list_writes_no_audit_rows(self):
        res = self._patch(self.biriyani, {"variants": [
            {"id": str(self.half.id), "price": "100"}, {"id": str(self.full.id), "price": "180"},
        ]})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action="catalog.variant.update").exists())

    def test_empty_list_goes_back_to_one_price(self):
        res = self._patch(self.biriyani, {"base_price": "150", "variants": []})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["base_price"], "150.00")
        self.assertEqual(res.data["data"]["variants"], [])
        self.assertEqual(self._active(self.biriyani), [])

    def test_one_price_item_gets_sizes(self):
        res = self._patch(self.tea, {"variants": [{"name": "Small", "price": "12"}, {"name": "Large", "price": "20"}]})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self._active(self.tea), [("Small", Decimal("12.00"), 0), ("Large", Decimal("20.00"), 1)])
        self.assertEqual(res.data["data"]["base_price"], "15.00")

    def test_bad_lists_change_nothing(self):
        before = self._active(self.biriyani)
        cases = [
            # A size of another shop's item.
            {"variants": [{"id": str(self.other_size.id), "price": "5"}]},
            # The same size twice.
            {"variants": [{"id": str(self.half.id), "price": "5"}, {"id": str(self.half.id), "price": "6"}]},
            # A new row named like a kept one.
            {"variants": [{"id": str(self.half.id), "price": "5"}, {"name": "HALF", "price": "6"}]},
        ]
        for body in cases:
            res = self._patch(self.biriyani, {"name": "Renamed", **body})
            self.assertEqual(res.status_code, 400, body)
            self.assertEqual(res.data["error"]["code"], "catalog_error")
        self.biriyani.refresh_from_db()
        self.assertEqual(self.biriyani.name, "Biriyani")  # item fields roll back with the sizes
        self.assertEqual(self._active(self.biriyani), before)
        self.other_size.refresh_from_db()
        self.assertEqual(self.other_size.price, Decimal("1.00"))

        res = self._patch(self.biriyani, {"variants": [{"price": "5"}]})
        self.assertEqual(res.status_code, 400)
        self.assertIn("variants", res.data["error"]["details"])
