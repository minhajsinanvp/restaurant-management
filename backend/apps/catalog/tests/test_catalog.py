from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.core.models import User
from apps.core.services import provision_trial_tenant


def _peanuts(tenant):
    """Plain item without variants/image (Kerala seed no longer ships masala-peanuts)."""
    item = MenuItem.objects.for_tenant(tenant).filter(slug="masala-peanuts").first()
    if item is None:
        item = create_menu_item(
            tenant=tenant,
            category=Category.objects.for_tenant(tenant).get(slug="starters"),
            name="Masala Peanuts",
            slug="masala-peanuts",
            base_price=Decimal("80.00"),
        )
    return item


def _member_auth(tenant, slug):
    """Catalog reads now require a shop member token (Phase 0 tenant auth)."""
    from rest_framework.authtoken.models import Token

    owner = User.objects.filter(tenant=tenant, role=User.Role.OWNER).first()
    token, _ = Token.objects.get_or_create(user=owner)
    return {"HTTP_X_TENANT_SLUG": slug, "HTTP_AUTHORIZATION": f"Token {token.key}"}


class CatalogApiTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="cafe",
            name="Test Cafe",
            owner_email="owner@cafe.test",
            password="pass12345",
        )
        self.client = APIClient()
        self.read = _member_auth(self.tenant, "cafe")

    def test_list_categories(self):
        res = self.client.get("/api/v1/catalog/categories/", **self.read)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["ok"])
        names = {c["name"] for c in res.data["data"]}
        self.assertIn("Starters", names)
        self.assertIn("Mains", names)
        # Kerala seed attaches bundled category images by default
        starters = next(c for c in res.data["data"] if c["name"] == "Starters")
        self.assertIsNotNone(starters["image_url"])
        self.assertIn("/media/", starters["image_url"])

    def test_list_items_with_variants(self):
        res = self.client.get("/api/v1/catalog/items/", **self.read)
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

        res = self.client.get("/api/v1/catalog/items/", **_member_auth(other, "other"))
        self.assertEqual(res.status_code, 200)
        returned = {item["id"] for item in res.data["data"]}
        self.assertEqual(returned, {str(i) for i in other_ids})
        self.assertTrue(returned.isdisjoint({str(i) for i in cafe_ids}))

    def test_update_and_soft_delete(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        from apps.catalog.models import Category

        User = get_user_model()
        owner = User.objects.get(email="owner@cafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "cafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

        cat = Category.objects.for_tenant(self.tenant).get(slug="starters")
        patch_cat = self.client.patch(
            f"/api/v1/catalog/categories/{cat.id}/",
            {"name": "Starters Plus"},
            format="json",
            **auth,
        )
        self.assertEqual(patch_cat.status_code, 200)
        self.assertEqual(patch_cat.data["data"]["name"], "Starters Plus")

        item = _peanuts(self.tenant)
        patch_item = self.client.patch(
            f"/api/v1/catalog/items/{item.id}/",
            {"name": "Spicy Peanuts", "base_price": "90.00"},
            format="json",
            **auth,
        )
        self.assertEqual(patch_item.status_code, 200)
        self.assertEqual(patch_item.data["data"]["name"], "Spicy Peanuts")
        self.assertEqual(patch_item.data["data"]["base_price"], "90.00")

        delete_item = self.client.delete(
            f"/api/v1/catalog/items/{item.id}/",
            **auth,
        )
        self.assertEqual(delete_item.status_code, 200)
        self.assertFalse(delete_item.data["data"]["is_active"])
        item.refresh_from_db()
        self.assertFalse(item.is_active)

        listed = self.client.get("/api/v1/catalog/items/", **self.read)
        names = {i["name"] for i in listed.data["data"]}
        self.assertNotIn("Spicy Peanuts", names)

    def test_variant_crud(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        User = get_user_model()
        owner = User.objects.get(email="owner@cafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "cafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        peanuts = _peanuts(self.tenant)
        created = self.client.post(
            f"/api/v1/catalog/items/{peanuts.id}/variants/",
            {"name": "Large", "price": "120.00"},
            format="json",
            **auth,
        )
        self.assertEqual(created.status_code, 201)
        vid = created.data["data"]["id"]

        patched = self.client.patch(
            f"/api/v1/catalog/variants/{vid}/",
            {"price": "125.00"},
            format="json",
            **auth,
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.data["data"]["price"], "125.00")

        deleted = self.client.delete(f"/api/v1/catalog/variants/{vid}/", **auth)
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(deleted.data["data"]["is_active"])

        listed = self.client.get("/api/v1/catalog/items/", **self.read)
        row = next(i for i in listed.data["data"] if i["id"] == str(peanuts.id))
        self.assertEqual(row["variants"], [])

        # same name reactivates
        again = self.client.post(
            f"/api/v1/catalog/items/{peanuts.id}/variants/",
            {"name": "Large", "price": "130.00"},
            format="json",
            **auth,
        )
        self.assertEqual(again.status_code, 201)
        self.assertTrue(again.data["data"]["is_active"])
        self.assertEqual(again.data["data"]["price"], "130.00")

    def test_category_image_upload_and_clear(self):
        from io import BytesIO

        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from rest_framework.authtoken.models import Token

        from apps.catalog.models import Category

        User = get_user_model()
        owner = User.objects.get(email="owner@cafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "cafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        cat = Category.objects.for_tenant(self.tenant).get(slug="starters")

        listed = self.client.get("/api/v1/catalog/categories/", **self.read)
        row = next(c for c in listed.data["data"] if c["id"] == str(cat.id))
        # Kerala seed may already attach a default image
        self.assertIn("image_url", row)

        buf = BytesIO()
        Image.new("RGB", (8, 8), (220, 80, 40)).save(buf, format="PNG")
        upload = SimpleUploadedFile(
            "starters.png", buf.getvalue(), content_type="image/png"
        )
        uploaded = self.client.post(
            f"/api/v1/catalog/categories/{cat.id}/image/",
            {"image": upload},
            format="multipart",
            **auth,
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.data)
        self.assertTrue(uploaded.data["ok"])
        self.assertIsNotNone(uploaded.data["data"]["image_url"])
        self.assertIn("/media/", uploaded.data["data"]["image_url"])

        cat.refresh_from_db()
        self.assertTrue(cat.image)

        cleared = self.client.delete(
            f"/api/v1/catalog/categories/{cat.id}/image/",
            **auth,
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertIsNone(cleared.data["data"]["image_url"])
        cat.refresh_from_db()
        self.assertFalse(cat.image)

    def test_menu_item_image_upload_and_clear(self):
        from io import BytesIO

        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from rest_framework.authtoken.models import Token

        User = get_user_model()
        owner = User.objects.get(email="owner@cafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "cafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        item = _peanuts(self.tenant)
        self.assertFalse(item.image)

        buf = BytesIO()
        Image.new("RGB", (8, 8), (40, 160, 80)).save(buf, format="PNG")
        upload = SimpleUploadedFile(
            "peanuts.png", buf.getvalue(), content_type="image/png"
        )
        uploaded = self.client.post(
            f"/api/v1/catalog/items/{item.id}/image/",
            {"image": upload},
            format="multipart",
            **auth,
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.data)
        self.assertIsNotNone(uploaded.data["data"]["image_url"])
        self.assertIn("/media/", uploaded.data["data"]["image_url"])

        item.refresh_from_db()
        self.assertTrue(item.image)

        cleared = self.client.delete(
            f"/api/v1/catalog/items/{item.id}/image/",
            **auth,
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertIsNone(cleared.data["data"]["image_url"])
        item.refresh_from_db()
        self.assertFalse(item.image)
