"""Size short name for bills — catalog.md § MenuItemVariant / § API, receipt.md § Bill looks ›
Size short names. 0–6 characters, ends trimmed, case kept; every variant reply carries it."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.models import MenuItemVariant
from apps.catalog.services import add_variant, create_category, create_menu_item, update_variant
from apps.catalog.tests.test_short_codes import _auth, _shop

TOO_LONG = ["Short name can be up to 6 characters."]


class VariantShortNameApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant, cls.owner = _shop("snamecafe")
        cat = create_category(tenant=cls.tenant, name="Rice")
        cls.biriyani = create_menu_item(
            tenant=cls.tenant, category=cat, name="Chicken Biriyani", base_price=Decimal("220")
        )
        cls.other, cls.other_owner = _shop("snameother")

    def setUp(self):
        self.client = APIClient()
        self.auth = _auth(self.owner, "snamecafe")

    def _add(self, body):
        return self.client.post(
            f"/api/v1/catalog/items/{self.biriyani.id}/variants/", body, format="json", **self.auth
        )

    def _patch(self, variant_id, body, auth=None):
        return self.client.patch(
            f"/api/v1/catalog/variants/{variant_id}/", body, format="json", **(auth or self.auth)
        )

    def test_create_patch_and_read(self):
        half = self._add({"name": "Half", "price": "150.00", "short_name": "  Hf  "})
        self.assertEqual(half.status_code, 201, half.data)
        self.assertEqual(half.data["data"]["short_name"], "Hf")  # ends trimmed, case kept
        full = self._add({"name": "Full", "price": "220.00"})
        self.assertEqual(full.status_code, 201, full.data)
        self.assertEqual(full.data["data"]["short_name"], "")  # omitted → "" (bill uses "F")

        res = self._patch(full.data["data"]["id"], {"short_name": "FULL"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["short_name"], "FULL")
        log = AuditLog.objects.filter(
            tenant=self.tenant, action="catalog.variant.update"
        ).latest("created_at")
        self.assertEqual(log.payload["before"]["short_name"], "")
        self.assertEqual(log.payload["after"]["short_name"], "FULL")

        # "" clears it.
        res = self._patch(half.data["data"]["id"], {"short_name": ""})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["short_name"], "")

        listed = self.client.get("/api/v1/catalog/items/", **self.auth)
        row = next(i for i in listed.data["data"] if i["id"] == str(self.biriyani.id))
        self.assertEqual(
            {v["name"]: v["short_name"] for v in row["variants"]}, {"Half": "", "Full": "FULL"}
        )
        detail = self.client.get(f"/api/v1/catalog/items/{self.biriyani.id}/", **self.auth)
        self.assertEqual(
            {v["name"]: v["short_name"] for v in detail.data["data"]["variants"]},
            {"Half": "", "Full": "FULL"},
        )
        deleted = self.client.delete(f"/api/v1/catalog/variants/{half.data['data']['id']}/", **self.auth)
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertIn("short_name", deleted.data["data"])

    def test_seven_or_more_characters_are_refused(self):
        variant = add_variant(
            tenant=self.tenant, item=self.biriyani, name="Quarter", price=Decimal("90"),
            short_name="Q",
        )
        for bad in ("Quarter", "1234567", "Qtr  Plate"):
            with self.subTest(short_name=bad):
                res = self._patch(variant.id, {"short_name": bad})
                self.assertEqual(res.status_code, 400, res.data)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertEqual(res.data["error"]["details"]["short_name"], TOO_LONG)
        res = self._patch(variant.id, {"short_name": None})
        self.assertEqual(res.status_code, 400, res.data)
        res = self._add({"name": "Family", "price": "600.00", "short_name": "FamilyX"})
        self.assertEqual(res.status_code, 400, res.data)
        self.assertEqual(res.data["error"]["details"]["short_name"], TOO_LONG)
        self.assertFalse(
            MenuItemVariant.objects.for_tenant(self.tenant).filter(name="Family").exists()
        )
        # Six is fine; spaces at the ends do not count.
        self.assertEqual(self._patch(variant.id, {"short_name": " Qrt-12 "}).status_code, 200)
        variant.refresh_from_db()
        self.assertEqual(variant.short_name, "Qrt-12")

    def test_service_validates_too(self):
        variant = add_variant(tenant=self.tenant, item=self.biriyani, name="Mini", price=Decimal("80"))
        self.assertEqual(variant.short_name, "")
        with self.assertRaisesMessage(ValueError, TOO_LONG[0]):
            update_variant(tenant=self.tenant, variant=variant, fields={"short_name": "Minimum"})
        with self.assertRaisesMessage(ValueError, TOO_LONG[0]):
            add_variant(
                tenant=self.tenant, item=self.biriyani, name="Jumbo", price=Decimal("1"),
                short_name="JumboXL",
            )

    def test_re_added_size_keeps_its_short_name_unless_sent(self):
        half = add_variant(
            tenant=self.tenant, item=self.biriyani, name="Half", price=Decimal("150"),
            short_name="Hf",
        )
        self.client.delete(f"/api/v1/catalog/variants/{half.id}/", **self.auth)
        again = self._add({"name": "Half", "price": "160.00"})
        self.assertEqual(again.status_code, 201, again.data)
        self.assertEqual(again.data["data"]["short_name"], "Hf")
        self.client.delete(f"/api/v1/catalog/variants/{half.id}/", **self.auth)
        again = self._add({"name": "Half", "price": "160.00", "short_name": "h"})
        self.assertEqual(again.data["data"]["short_name"], "h")

    def test_other_shop_cannot_change_it(self):
        half = add_variant(
            tenant=self.tenant, item=self.biriyani, name="Half", price=Decimal("150"),
            short_name="H",
        )
        res = self._patch(half.id, {"short_name": "X"}, auth=_auth(self.other_owner, "snameother"))
        self.assertEqual(res.status_code, 404, res.data)
        half.refresh_from_db()
        self.assertEqual(half.short_name, "H")

    def test_db_default_for_rows_inserted_without_the_field(self):
        variant = MenuItemVariant.objects.create(
            tenant=self.tenant, item=self.biriyani, name="Plate", price=Decimal("220")
        )
        variant.refresh_from_db()
        self.assertEqual(variant.short_name, "")
