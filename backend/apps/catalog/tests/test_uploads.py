"""Image upload validation (catalog.md "Allowed uploads"): Pillow-verified JPEG/PNG/WebP only."""
from __future__ import annotations

from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from apps.catalog.models import Category, MenuItem
from apps.core.authentication import issue_token
from apps.core.models import User
from apps.core.services import provision_trial_tenant


def _image_bytes(fmt: str, size=(8, 8)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(buf, format=fmt)
    return buf.getvalue()


SVG = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


class CatalogImageUploadValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="imgshop", name="Img Shop", owner_email="owner@img.test", password="pass12345"
        )
        cls.owner = User.objects.get(email="owner@img.test")

    def setUp(self):
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {issue_token(self.owner).key}", HTTP_X_TENANT_SLUG="imgshop"
        )
        self.cat = Category.objects.for_tenant(self.tenant).first()
        self.item = MenuItem.objects.for_tenant(self.tenant).first()

    def _post(self, path, name, content, content_type):
        upload = SimpleUploadedFile(name, content, content_type=content_type)
        return self.client.post(path, {"image": upload}, format="multipart")

    def _paths(self):
        return (
            f"/api/v1/catalog/categories/{self.cat.id}/image/",
            f"/api/v1/catalog/items/{self.item.id}/image/",
        )

    def test_jpeg_png_webp_accepted(self):
        for fmt, name, ctype in (
            ("JPEG", "a.jpg", "image/jpeg"),
            ("PNG", "a.png", "image/png"),
            ("WEBP", "a.webp", "image/webp"),
        ):
            for path in self._paths():
                with self.subTest(fmt=fmt, path=path):
                    res = self._post(path, name, _image_bytes(fmt), ctype)
                    self.assertEqual(res.status_code, 200, res.content)
                    self.assertTrue(res.json()["data"]["image_url"])

    def test_stored_with_detected_extension(self):
        res = self._post(self._paths()[1], "photo.gif", _image_bytes("PNG"), "image/gif")
        self.assertEqual(res.status_code, 200, res.content)
        self.item.refresh_from_db()
        self.assertTrue(self.item.image.name.endswith(".png"), self.item.image.name)

    def test_rejects_svg_gif_and_garbage(self):
        cases = (
            ("evil.svg", SVG, "image/svg+xml"),
            ("evil.png", SVG, "image/png"),  # SVG renamed: content type and extension lie
            ("page.png", b"<html><script>alert(1)</script></html>", "image/png"),
            ("anim.gif", _image_bytes("GIF"), "image/gif"),
            ("pic.bmp", _image_bytes("BMP"), "image/bmp"),
        )
        for name, content, ctype in cases:
            for path in self._paths():
                with self.subTest(name=name, path=path):
                    res = self._post(path, name, content, ctype)
                    self.assertEqual(res.status_code, 400, res.content)
                    err = res.json()["error"]
                    self.assertEqual(err["code"], "validation_error")
                    self.assertEqual(err["message"], "Image must be a JPEG, PNG or WebP file.")

    def test_truncated_image_rejected(self):
        data = _image_bytes("PNG", size=(64, 64))
        res = self._post(self._paths()[0], "cut.png", data[: len(data) // 2], "image/png")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")

    @override_settings(CATALOG_IMAGE_MAX_BYTES=1024)
    def test_size_limit_is_settings_driven(self):
        import os

        buf = BytesIO()
        Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3)).save(buf, format="PNG")
        big = buf.getvalue()  # noise doesn't compress
        self.assertGreater(len(big), 1024)
        res = self._post(self._paths()[0], "big.png", big, "image/png")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["message"], "Image must be 1 KB or smaller.")

    def test_default_limit_is_2mb(self):
        from apps.catalog.uploads import max_bytes

        self.assertEqual(max_bytes(), 2 * 1024 * 1024)

    @override_settings(CATALOG_IMAGE_MAX_PIXELS=100)
    def test_pixel_limit(self):
        res = self._post(self._paths()[0], "wide.png", _image_bytes("PNG", size=(20, 20)), "image/png")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["message"], "Image dimensions are too large.")

    def test_missing_file(self):
        res = self.client.post(self._paths()[0], {}, format="multipart")
        self.assertEqual(res.status_code, 400)
