"""Shop public page: anonymous endpoint, settings PATCH, client seed packs (shop-page.md)."""
from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.menu_item_seed_images import ALL_KERALA_MENU_SLUGS, KERALA_CATEGORY_SLUGS
from apps.core.demo_seed import clear_kerala_cafe
from apps.core.models import Tenant
from apps.core.services import provision_trial_tenant
from apps.core.shop_page import PageValidationError, clean_page_update, page_settings
from apps.core.shop_pack_seed import apply_shop_pack, pack_slugs
from apps.core.shop_packs import PACKS
from apps.tables.models import Table

User = get_user_model()
URL = "/api/v1/public/shop-page/"


def _shop(slug: str) -> Tenant:
    """Trial shop with an empty menu (provisioning may load the Kerala demo pack)."""
    tenant = provision_trial_tenant(
        slug=slug, name=slug.title(), owner_email=f"o@{slug}.test", password="pass12345"
    )
    clear_kerala_cafe(tenant)
    return tenant


class CleanPageUpdateTests(SimpleTestCase):
    def test_instagram_handle_from_url_or_at(self):
        for raw in ("_nut.mug_", "@_nut.mug_", "https://www.instagram.com/_nut.mug_/?hl=en"):
            self.assertEqual(clean_page_update({"instagram": raw})["instagram"], "_nut.mug_")

    def test_rejects_bad_values_with_keyed_errors(self):
        with self.assertRaises(PageValidationError) as ctx:
            clean_page_update(
                {
                    "instagram": "bad handle!",
                    "maps_url": "http://maps.example",
                    "accent": "brown",
                    "enabled": "yes",
                    "tagline": "x" * 121,
                    "theme": "dark",
                }
            )
        self.assertEqual(
            set(ctx.exception.errors),
            {
                "public_page.instagram",
                "public_page.maps_url",
                "public_page.accent",
                "public_page.enabled",
                "public_page.tagline",
                "public_page.theme",
            },
        )

    def test_accent_upper_and_blank_ok(self):
        self.assertEqual(clean_page_update({"accent": "#7a3e1d"})["accent"], "#7A3E1D")
        self.assertEqual(clean_page_update({"accent": "", "maps_url": None}), {"accent": "", "maps_url": ""})


class PublicShopPageTests(TestCase):
    def setUp(self):
        self.tenant = _shop("pagecafe")
        self.other = _shop("othercafe")
        snacks = create_category(tenant=self.tenant, name="Snacks", sort_order=1)
        create_category(tenant=self.tenant, name="Empty", sort_order=2)
        hidden = create_category(tenant=self.tenant, name="Hidden", sort_order=3)
        hidden.is_active = False
        hidden.save()
        create_menu_item(
            tenant=self.tenant, category=hidden, name="Secret", base_price=Decimal("5")
        )
        samosa = create_menu_item(
            tenant=self.tenant, category=snacks, name="Samosa", base_price=Decimal("10"),
            is_veg=True, sort_order=1,
        )
        add_variant(tenant=self.tenant, item=samosa, name="Veg", price=Decimal("10"), sort_order=1)
        off = add_variant(
            tenant=self.tenant, item=samosa, name="Old", price=Decimal("9"), sort_order=2
        )
        off.is_active = False
        off.save()
        gone = create_menu_item(
            tenant=self.tenant, category=snacks, name="Gone", base_price=Decimal("1"), sort_order=2
        )
        gone.is_active = False
        gone.save()
        other_cat = create_category(tenant=self.other, name="Other snacks")
        create_menu_item(
            tenant=self.other, category=other_cat, name="Other item", base_price=Decimal("3")
        )
        self.client = APIClient()

    def _enable(self, tenant, **extra):
        tenant.public_page = {"enabled": True, "tagline": "Hi", "instagram": "page.cafe", **extra}
        tenant.save()

    def test_off_by_default_and_unknown_shop(self):
        res = self.client.get(URL, HTTP_X_TENANT_SLUG="pagecafe")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.data["error"]["code"], "page_not_published")
        self.assertEqual(self.client.get(URL).status_code, 404)

    def test_published_page_lists_only_active_menu_of_this_shop(self):
        self._enable(self.tenant)
        self._enable(self.other)
        res = self.client.get(URL, HTTP_X_TENANT_SLUG="pagecafe")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Cache-Control"], "public, max-age=60")
        data = res.data["data"]
        self.assertEqual(data["name"], "Pagecafe")
        self.assertEqual(data["instagram_url"], "https://www.instagram.com/page.cafe/")
        self.assertEqual(data["currency_code"], "INR")
        self.assertTrue(data["show_prices"])
        self.assertEqual([c["name"] for c in data["categories"]], ["Snacks"])
        items = data["categories"][0]["items"]
        self.assertEqual([i["name"] for i in items], ["Samosa"])
        self.assertEqual(items[0]["price"], "10.00")
        self.assertEqual(items[0]["variants"], [{"name": "Veg", "price": "10.00"}])
        self.assertNotIn("id", items[0])
        self.assertNotIn("gstin", data)

    def test_hidden_prices_and_suspended(self):
        self._enable(self.tenant, show_prices=False)
        item = self.client.get(URL, HTTP_X_TENANT_SLUG="pagecafe").data["data"]["categories"][0][
            "items"
        ][0]
        self.assertIsNone(item["price"])
        self.assertIsNone(item["variants"][0]["price"])
        self.tenant.status = Tenant.Status.SUSPENDED
        self.tenant.save()
        self.assertEqual(self.client.get(URL, HTTP_X_TENANT_SLUG="pagecafe").status_code, 404)


class PublicPageSettingsTests(TestCase):
    def setUp(self):
        self.tenant = _shop("setcafe")
        owner = User.objects.get(email="o@setcafe.test")
        cashier = User.objects.create_user(
            email="c@setcafe.test", password="pass12345", tenant=self.tenant,
            role=User.Role.CASHIER, login_name="till",
        )
        self.client = APIClient()
        self.owner_h = {
            "HTTP_X_TENANT_SLUG": "setcafe",
            "HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=owner).key}",
        }
        self.cashier_h = {
            "HTTP_X_TENANT_SLUG": "setcafe",
            "HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=cashier).key}",
        }

    def test_get_defaults_patch_merge_and_audit(self):
        res = self.client.get("/api/v1/tenant/settings/", **self.owner_h)
        self.assertEqual(res.data["data"]["public_page"]["enabled"], False)
        self.assertEqual(res.data["data"]["public_page"]["show_prices"], True)

        res = self.client.patch(
            "/api/v1/tenant/settings/",
            {"public_page": {"enabled": True, "instagram": "@set.cafe"}},
            format="json",
            **self.owner_h,
        )
        self.assertEqual(res.status_code, 200, res.data)
        page = res.data["data"]["public_page"]
        self.assertEqual((page["enabled"], page["instagram"]), (True, "set.cafe"))
        self.client.patch(
            "/api/v1/tenant/settings/",
            {"public_page": {"hours": "4 pm – 12 am"}},
            format="json",
            **self.owner_h,
        )
        self.tenant.refresh_from_db()
        self.assertEqual(
            self.tenant.public_page,
            {"enabled": True, "instagram": "set.cafe", "hours": "4 pm – 12 am"},
        )
        log = AuditLog.objects.filter(action="tenant.public_page.update").order_by("created_at")
        self.assertEqual(log.count(), 2)
        self.assertEqual(log.first().payload["changed"]["enabled"], {"from": False, "to": True})

    def test_validation_and_roles(self):
        res = self.client.patch(
            "/api/v1/tenant/settings/",
            {"public_page": {"instagram": "no spaces"}},
            format="json",
            **self.owner_h,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("public_page.instagram", res.data["error"]["details"])
        res = self.client.patch(
            "/api/v1/tenant/settings/",
            {"public_page": {"enabled": True}},
            format="json",
            **self.cashier_h,
        )
        self.assertEqual(res.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.public_page, {})


class ShopPackSeedTests(TestCase):
    def setUp(self):
        # Shops created before seeding was opt-in carry the Kerala demo pack.
        self.tenant = provision_trial_tenant(
            slug="nutmug", name="Nut Mug", owner_username="nutmug", password="pass12345"
        )

    def test_pack_slugs_never_collide_with_kerala_demo(self):
        for name, pack in PACKS.items():
            cats, items = pack_slugs(pack)
            self.assertFalse(cats & KERALA_CATEGORY_SLUGS, name)
            self.assertFalse(items & ALL_KERALA_MENU_SLUGS, name)
            count = sum(len(c["items"]) for c in pack["categories"])
            self.assertEqual(len(items), count, f"{name}: duplicate item names")
            clean_page_update(pack["page"])  # the page validates
            for cat in pack["categories"]:
                for name, price, _veg, _desc, variants in cat["items"]:
                    self.assertGreater(Decimal(price), 0, name)
                    for vname, vprice in variants or []:
                        self.assertGreater(Decimal(vprice), 0, f"{name} {vname}")
                    if variants:  # base price = one of the options (POS default)
                        self.assertIn(price, [v[1] for v in variants], name)

    def test_nutmug_pack_replaces_demo_keeps_tables_and_is_idempotent(self):
        tables = Table.objects.for_tenant(self.tenant).filter(is_active=True).count()
        self.assertGreater(tables, 0)
        summary = apply_shop_pack(self.tenant, PACKS["nutmug"])
        self.assertEqual(summary["demo_cleared"]["staff"], 3)
        self.assertEqual(summary["items_added"], len(pack_slugs(PACKS["nutmug"])[1]))
        self.assertEqual(Table.objects.for_tenant(self.tenant).filter(is_active=True).count(), tables)
        self.assertFalse(
            User.objects.filter(tenant=self.tenant, login_name="cashier", is_active=True).exists()
        )
        active = set(
            MenuItem.objects.for_tenant(self.tenant).filter(is_active=True).values_list("slug", flat=True)
        )
        self.assertEqual(active, pack_slugs(PACKS["nutmug"])[1])
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.public_page["enabled"])
        self.assertEqual(
            (self.tenant.city, self.tenant.pincode, self.tenant.phone),
            ("Valamboor", "679325", "7306809124"),
        )

        again = apply_shop_pack(self.tenant, PACKS["nutmug"])
        self.assertEqual(
            (again["items_added"], again["variants_added"], again["kitchen_notes_added"]), (0, 0, 0)
        )
        self.assertEqual(again["page_set"], [])

    def test_mazak_pack_keeps_page_off_and_prices_hidden(self):
        # Enquiry with estimated prices: nothing may go public until the owner confirms.
        summary = apply_shop_pack(self.tenant, PACKS["mazak"])
        self.assertEqual(summary["items_added"], len(pack_slugs(PACKS["mazak"])[1]))
        self.assertEqual(summary["kitchen_notes_added"], 0)
        self.tenant.refresh_from_db()
        page = page_settings(self.tenant)
        self.assertFalse(page["enabled"])
        self.assertFalse(page["show_prices"])
        self.assertEqual(self.tenant.phone, "8848821631")
        madhooth = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-madhooth")
        self.assertEqual(
            sorted(madhooth.variants.filter(is_active=True).values_list("name", flat=True)),
            ["Full", "Half", "Quarter"],
        )

    def test_owner_edits_survive_unless_update(self):
        apply_shop_pack(self.tenant, PACKS["nutmug"])
        tea = MenuItem.objects.for_tenant(self.tenant).get(slug="tea")
        tea.base_price = Decimal("14.00")
        tea.save()
        self.tenant.public_page = {**self.tenant.public_page, "tagline": "Owner's words"}
        self.tenant.city = "Kooriyad"
        self.tenant.save()

        apply_shop_pack(self.tenant, PACKS["nutmug"])
        tea.refresh_from_db()
        self.tenant.refresh_from_db()
        self.assertEqual(tea.base_price, Decimal("14.00"))
        self.assertEqual(self.tenant.public_page["tagline"], "Owner's words")
        self.assertEqual(self.tenant.city, "Kooriyad")

        summary = apply_shop_pack(self.tenant, PACKS["nutmug"], update_existing=True)
        tea.refresh_from_db()
        self.assertEqual(tea.base_price, Decimal("10.00"))
        self.assertEqual(summary["items_updated"], len(pack_slugs(PACKS["nutmug"])[1]))

    def test_command_dry_run_saves_nothing(self):
        call_command("seed_shop_pack", "nutmug", "--slug", "nutmug", "--dry-run", stdout=_Null())
        self.assertFalse(Category.objects.for_tenant(self.tenant).filter(slug="mojito").exists())
        self.assertTrue(
            User.objects.filter(tenant=self.tenant, login_name="cashier", is_active=True).exists()
        )


class _Null:
    def write(self, *_args, **_kwargs):
        pass
