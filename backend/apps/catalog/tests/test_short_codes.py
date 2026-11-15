"""Short codes, size recipe share and top sellers — quick-bill.md § Short codes and top
sellers, reporting.md § Item profit (Size share), catalog.md."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.selectors import top_sold_menu_items
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    discard_open_invoice,
    record_payment,
)
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.branch_services import create_branch, ensure_default_branch
from apps.core.models import PlanFeature, User
from apps.core.services import provision_trial_tenant

TAKEN = "Another item already uses this code"


def _shop(slug: str):
    tenant = provision_trial_tenant(
        slug=slug,
        name=slug.title(),
        owner_email=f"owner@{slug}.test",
        password="pass12345",
        seed_demo=False,
    )
    owner = User.objects.get(tenant=tenant, role=User.Role.OWNER)
    return tenant, owner


def _auth(user, slug, **extra):
    token, _ = Token.objects.get_or_create(user=user)
    return {"HTTP_X_TENANT_SLUG": slug, "HTTP_AUTHORIZATION": f"Token {token.key}", **extra}


class ShortCodeApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant, cls.owner = _shop("codecafe")
        cls.cat = create_category(tenant=cls.tenant, name="Mains")
        cls.mandhi = create_menu_item(
            tenant=cls.tenant, category=cls.cat, name="Kanthari Mandhi", base_price=Decimal("320")
        )
        cls.alfaham = create_menu_item(
            tenant=cls.tenant, category=cls.cat, name="Alfaham", base_price=Decimal("400")
        )

    def setUp(self):
        self.client = APIClient()
        self.auth = _auth(self.owner, "codecafe")

    def _create(self, name, **extra):
        return self.client.post(
            "/api/v1/catalog/items/",
            {"category_id": str(self.cat.id), "name": name, "base_price": "50.00", **extra},
            format="json",
            **self.auth,
        )

    def _patch(self, item, body):
        return self.client.patch(
            f"/api/v1/catalog/items/{item.id}/", body, format="json", **self.auth
        )

    def assertCodeError(self, res, message):
        self.assertEqual(res.status_code, 400, res.data)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertEqual(res.data["error"]["details"]["short_code"], [message])

    def test_stored_trimmed_upper_case_and_listed(self):
        res = self._create("Peri Peri Alfaham Mandhi", short_code=" pam ")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["short_code"], "PAM")
        self.assertEqual(MenuItem.objects.get(pk=res.data["data"]["id"]).short_code, "PAM")

        res = self._patch(self.mandhi, {"short_code": "km"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["short_code"], "KM")
        self.mandhi.refresh_from_db()
        self.assertEqual(self.mandhi.short_code, "KM")
        self.assertTrue(
            AuditLog.objects.filter(
                tenant=self.tenant, action="catalog.item.update", object_id=str(self.mandhi.id)
            ).exists()
        )

        # POS menu payload carries the code (offline cache too: same endpoint).
        listed = self.client.get("/api/v1/catalog/items/", **self.auth)
        by_name = {i["name"]: i for i in listed.data["data"]}
        self.assertEqual(by_name["Kanthari Mandhi"]["short_code"], "KM")
        self.assertEqual(by_name["Alfaham"]["short_code"], "")
        detail = self.client.get(f"/api/v1/catalog/items/{self.mandhi.id}/", **self.auth)
        self.assertEqual(detail.data["data"]["short_code"], "KM")

    def test_unique_per_shop_case_insensitive(self):
        self.assertEqual(self._patch(self.mandhi, {"short_code": "12"}).status_code, 200)
        self.assertCodeError(self._create("Shawai", short_code="12"), TAKEN)
        self.assertCodeError(self._patch(self.alfaham, {"short_code": "12"}), TAKEN)
        self.assertEqual(self._patch(self.mandhi, {"short_code": "km"}).status_code, 200)
        self.assertCodeError(self._patch(self.alfaham, {"short_code": "Km"}), TAKEN)
        # Saving the item with its own code is no clash.
        res = self._patch(self.mandhi, {"short_code": "KM", "name": "Kanthari Mandi"})
        self.assertEqual(res.status_code, 200, res.data)
        self.alfaham.refresh_from_db()
        self.assertEqual(self.alfaham.short_code, "")

    def test_blank_allowed_many_times_and_null_clears(self):
        for name in ("Tea", "Coffee"):
            self.assertEqual(self._create(name).data["data"]["short_code"], "")
        self.assertEqual(self._create("Juice", short_code="").status_code, 201)
        self.assertEqual(self._create("Lime", short_code="  ").data["data"]["short_code"], "")
        self._patch(self.mandhi, {"short_code": "KM"})
        res = self._patch(self.mandhi, {"short_code": None})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["short_code"], "")
        self.assertEqual(
            MenuItem.objects.for_tenant(self.tenant).filter(short_code="").count(),
            MenuItem.objects.for_tenant(self.tenant).count(),
        )

    def test_another_shop_may_reuse_the_code(self):
        self._patch(self.mandhi, {"short_code": "KM"})
        other, other_owner = _shop("codecafe2")
        cat = create_category(tenant=other, name="Mains")
        res = self.client.post(
            "/api/v1/catalog/items/",
            {"category_id": str(cat.id), "name": "Kozhi Mandhi", "base_price": "250", "short_code": "km"},
            format="json",
            **_auth(other_owner, "codecafe2"),
        )
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["short_code"], "KM")

    def test_only_letters_and_digits_up_to_8(self):
        for bad in ("K-M", "k m", "ചായ", "12.5", "A_1"):
            with self.subTest(code=bad):
                self.assertCodeError(self._create("Bad", short_code=bad), "Use letters and digits only.")
        self.assertCodeError(
            self._patch(self.mandhi, {"short_code": "ABCDEFGH9"}), "Use at most 8 letters or digits."
        )
        self.assertEqual(self._patch(self.mandhi, {"short_code": "ABCDEFG9"}).status_code, 200)
        self.assertFalse(MenuItem.objects.filter(name="Bad").exists())

    def test_removed_item_releases_its_code(self):
        self._patch(self.mandhi, {"short_code": "KM"})
        res = self.client.delete(f"/api/v1/catalog/items/{self.mandhi.id}/", **self.auth)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["data"]["is_active"])
        self.assertEqual(res.data["data"]["short_code"], "")
        self.assertEqual(self._create("Kanthari Mandhi 2", short_code="KM").status_code, 201)

    def test_race_hits_the_db_constraint_and_gets_the_same_400(self):
        self._patch(self.mandhi, {"short_code": "KM"})
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_menu_item(
                tenant=self.tenant, category=self.cat, name="Dup", base_price=Decimal("1"),
                short_code="KM",
            )
        # Both requests passed the serializer check before either saved.
        with mock.patch(
            "apps.catalog.serializers._ShortCodeMixin.validate_short_code",
            lambda self, value: (value or "").strip().upper(),
        ):
            self.assertCodeError(self._create("Dup", short_code="km"), TAKEN)
            self.assertCodeError(self._patch(self.alfaham, {"short_code": "KM"}), TAKEN)


class RecipeShareApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant, cls.owner = _shop("sharecafe")
        cat = create_category(tenant=cls.tenant, name="Grill")
        cls.alfaham = create_menu_item(
            tenant=cls.tenant, category=cat, name="Alfaham", base_price=Decimal("400")
        )

    def setUp(self):
        self.client = APIClient()
        self.auth = _auth(self.owner, "sharecafe")

    def _add(self, body):
        return self.client.post(
            f"/api/v1/catalog/items/{self.alfaham.id}/variants/", body, format="json", **self.auth
        )

    def test_create_patch_and_read(self):
        full = self._add({"name": "Full", "price": "400.00"})
        self.assertEqual(full.status_code, 201, full.data)
        self.assertEqual(full.data["data"]["recipe_share"], "1.000")
        quarter = self._add({"name": "Quarter", "price": "120.00", "recipe_share": "0.25"})
        self.assertEqual(quarter.status_code, 201, quarter.data)
        self.assertEqual(quarter.data["data"]["recipe_share"], "0.250")

        res = self.client.patch(
            f"/api/v1/catalog/variants/{quarter.data['data']['id']}/",
            {"recipe_share": "0.3"},
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["recipe_share"], "0.300")
        log = AuditLog.objects.filter(
            tenant=self.tenant, action="catalog.variant.update"
        ).latest("created_at")
        self.assertEqual(log.payload["before"]["recipe_share"], "0.250")
        self.assertEqual(log.payload["after"]["recipe_share"], "0.300")

        listed = self.client.get("/api/v1/catalog/items/", **self.auth)
        row = next(i for i in listed.data["data"] if i["id"] == str(self.alfaham.id))
        self.assertEqual(
            {v["name"]: v["recipe_share"] for v in row["variants"]},
            {"Full": "1.000", "Quarter": "0.300"},
        )

    def test_range(self):
        variant = add_variant(tenant=self.tenant, item=self.alfaham, name="Half", price=Decimal("220"))
        for bad in ("0", "0.0001", "-1", "100", "1000", "abc"):
            with self.subTest(share=bad):
                res = self.client.patch(
                    f"/api/v1/catalog/variants/{variant.id}/",
                    {"recipe_share": bad},
                    format="json",
                    **self.auth,
                )
                self.assertEqual(res.status_code, 400, res.data)
                self.assertIn("recipe_share", res.data["error"]["details"])
        self.assertEqual(self._add({"name": "Big", "price": "1", "recipe_share": "99.999"}).status_code, 201)
        self.assertEqual(self._add({"name": "Tiny", "price": "1", "recipe_share": "0.001"}).status_code, 201)
        res = self._add({"name": "Huge", "price": "1", "recipe_share": "100"})
        self.assertEqual(
            res.data["error"]["details"]["recipe_share"], ["Recipe share must be from 0.001 to 99.999."]
        )
        variant.refresh_from_db()
        self.assertEqual(variant.recipe_share, Decimal("1.000"))

    def test_re_added_size_keeps_its_share_unless_sent(self):
        quarter = add_variant(
            tenant=self.tenant, item=self.alfaham, name="Quarter", price=Decimal("120"),
            recipe_share=Decimal("0.25"),
        )
        self.client.delete(f"/api/v1/catalog/variants/{quarter.id}/", **self.auth)
        again = self._add({"name": "Quarter", "price": "130.00"})
        self.assertEqual(again.status_code, 201, again.data)
        self.assertEqual(again.data["data"]["recipe_share"], "0.250")
        self.client.delete(f"/api/v1/catalog/variants/{quarter.id}/", **self.auth)
        again = self._add({"name": "Quarter", "price": "130.00", "recipe_share": "0.2"})
        self.assertEqual(again.data["data"]["recipe_share"], "0.200")

    def test_db_default_for_rows_inserted_without_the_field(self):
        variant = MenuItemVariant.objects.create(
            tenant=self.tenant, item=self.alfaham, name="Plate", price=Decimal("400")
        )
        variant.refresh_from_db()
        self.assertEqual(variant.recipe_share, Decimal("1.000"))


class TopSellersTests(TestCase):
    """GET /catalog/items/top/ — quick-bill.md § Short codes and top sellers."""

    @classmethod
    def setUpTestData(cls):
        cls.tenant, cls.owner = _shop("topcafe")
        PlanFeature.objects.update_or_create(
            plan=cls.tenant.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        cls.main = ensure_default_branch(tenant=cls.tenant)
        cls.east = create_branch(tenant=cls.tenant, code="east", name="East")
        cls.waiter = User.objects.create_user(
            tenant=cls.tenant, login_name="wally", password="pass12345", role=User.Role.WAITER
        )
        cat = create_category(tenant=cls.tenant, name="All")
        t = cls.tenant
        cls.alfaham = create_menu_item(tenant=t, category=cat, name="Alfaham", base_price=Decimal("400"), sort_order=1)
        cls.quarter = add_variant(tenant=t, item=cls.alfaham, name="Quarter", price=Decimal("120"))
        cls.full = add_variant(tenant=t, item=cls.alfaham, name="Full", price=Decimal("400"))
        cls.tea = create_menu_item(tenant=t, category=cat, name="Tea", base_price=Decimal("20"), sort_order=2)
        cls.vada = create_menu_item(tenant=t, category=cat, name="Vada", base_price=Decimal("15"), sort_order=3)
        cls.old = create_menu_item(tenant=t, category=cat, name="Old fav", base_price=Decimal("50"), sort_order=4)
        cls.gone = create_menu_item(tenant=t, category=cat, name="Gone", base_price=Decimal("30"), sort_order=5)

        cls._bill(cls.main, [(cls.alfaham, cls.quarter, "2"), (cls.alfaham, cls.full, "3"), (cls.tea, None, "3")])
        cls._bill(cls.east, [(cls.tea, None, "4")])
        cls._bill(cls.main, [(cls.vada, None, "5")])  # ties with Alfaham (5): menu order wins
        cls._bill(cls.main, [(cls.gone, None, "20")])
        MenuItem.objects.filter(pk=cls.gone.pk).update(is_active=False)
        old = cls._bill(cls.main, [(cls.old, None, "10")])
        tz = ZoneInfo(t.timezone or "Asia/Kolkata")
        from apps.core.business_day import business_today

        cls.today = business_today(t)  # business-day.md: the day ends at 05:00
        cls.tz = tz
        Invoice.objects.filter(pk=old.pk).update(
            closed_at=datetime.combine(cls.today - timedelta(days=40), time(12), tzinfo=tz)
        )
        # Open and voided bills never count.
        open_bill = create_invoice(tenant=t, branch=cls.main)
        add_invoice_line(tenant=t, invoice=open_bill, menu_item=cls.vada, quantity=Decimal("100"))
        void_bill = create_invoice(tenant=t, branch=cls.main)
        add_invoice_line(tenant=t, invoice=void_bill, menu_item=cls.tea, quantity=Decimal("100"))
        discard_open_invoice(tenant=t, invoice=void_bill)

        # Another shop's sales never show here.
        cls.other, cls.other_owner = _shop("topcafe2")
        ocat = create_category(tenant=cls.other, name="All")
        oitem = create_menu_item(tenant=cls.other, category=ocat, name="Tea", base_price=Decimal("20"))
        cls._bill(None, [(oitem, None, "50")], tenant=cls.other)

    @classmethod
    def _bill(cls, branch, lines, tenant=None):
        t = tenant or cls.tenant
        inv = create_invoice(tenant=t, branch=branch)
        for item, variant, qty in lines:
            add_invoice_line(tenant=t, invoice=inv, menu_item=item, variant=variant, quantity=Decimal(qty))
        inv.refresh_from_db()
        record_payment(tenant=t, invoice=inv, method="cash", amount=inv.total)
        return close_invoice(tenant=t, invoice=inv)

    def setUp(self):
        self.client = APIClient()

    def _get(self, query="", user=None, **headers):
        return self.client.get(
            f"/api/v1/catalog/items/top/{query}", **_auth(user or self.owner, "topcafe", **headers)
        )

    def _rows(self, res):
        self.assertEqual(res.status_code, 200, res.data)
        return [(r["menu_item_id"], Decimal(r["quantity"])) for r in res.data["data"]]

    def test_ranking_whole_shop_sums_all_sizes(self):
        res = self._get()
        self.assertEqual(
            self._rows(res),
            [(str(self.tea.id), Decimal("7")), (str(self.alfaham.id), Decimal("5")), (str(self.vada.id), Decimal("5"))],
        )
        self.assertEqual(res.data["data"][0], {"menu_item_id": str(self.tea.id), "quantity": "7.000"})

    def test_days_window(self):
        self.assertNotIn(str(self.old.id), dict(self._rows(self._get("?days=30"))))
        rows = self._rows(self._get("?days=41"))
        self.assertEqual(rows[0], (str(self.old.id), Decimal("10")))
        self.assertNotIn(str(self.old.id), dict(self._rows(self._get("?days=40"))))
        # Day 1 = today only; the first day of the window starts at 05:00 shop time (business-day.md).
        Invoice.objects.filter(lines__menu_item=self.old).update(
            closed_at=datetime.combine(self.today - timedelta(days=1), time(5), tzinfo=self.tz)
        )
        self.assertNotIn(str(self.old.id), dict(self._rows(self._get("?days=1"))))
        self.assertIn(str(self.old.id), dict(self._rows(self._get("?days=2"))))
        Invoice.objects.filter(lines__menu_item=self.old).update(
            closed_at=datetime.combine(self.today - timedelta(days=1), time(4, 59, 59), tzinfo=self.tz)
        )
        self.assertNotIn(str(self.old.id), dict(self._rows(self._get("?days=2"))))

    def test_days_validation(self):
        for bad in ("0", "91", "-3", "abc", "1.5"):
            with self.subTest(days=bad):
                res = self._get(f"?days={bad}")
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertEqual(
                    res.data["error"]["details"]["days"], ["days must be a whole number from 1 to 90"]
                )
        self.assertEqual(self._get("?days=90").status_code, 200)
        self.assertEqual(self._get("?days=").status_code, 200)

    def test_branch_header_scopes_else_whole_shop(self):
        main = self._rows(self._get(HTTP_X_BRANCH_ID=str(self.main.id)))
        self.assertEqual(
            main,
            [(str(self.alfaham.id), Decimal("5")), (str(self.vada.id), Decimal("5")), (str(self.tea.id), Decimal("3"))],
        )
        east = self._rows(self._get(HTTP_X_BRANCH_ID=str(self.east.id)))
        self.assertEqual(east, [(str(self.tea.id), Decimal("4"))])
        self.assertEqual(self._rows(self._get(HTTP_X_BRANCH_CODE="east")), east)

    def test_inactive_items_and_other_shops_left_out(self):
        ids = dict(self._rows(self._get("?days=90")))
        self.assertNotIn(str(self.gone.id), ids)
        self.assertEqual(ids[str(self.tea.id)], Decimal("7"))  # not the open / void bill's 100

    def test_max_24_best_first(self):
        cat = self.alfaham.category
        items = [
            create_menu_item(tenant=self.tenant, category=cat, name=f"Item {n}", base_price=Decimal("1"))
            for n in range(30)
        ]
        self._bill(self.main, [(item, None, str(100 + n)) for n, item in enumerate(items)])
        rows = self._rows(self._get())
        self.assertEqual(len(rows), 24)
        self.assertEqual(rows[0], (str(items[-1].id), Decimal("129")))
        self.assertEqual([q for _, q in rows], sorted((q for _, q in rows), reverse=True))

    def test_fixed_query_count(self):
        with self.assertNumQueries(1):
            top_sold_menu_items(self.tenant, days=30)
        with CaptureQueriesContext(connection) as few:
            self._get("?days=1")
        with CaptureQueriesContext(connection) as many:
            self._get("?days=90")
        self.assertEqual(len(few), len(many))

    def test_any_menu_reader_but_members_only(self):
        self.assertEqual(self._get(user=self.waiter).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/catalog/items/top/", HTTP_X_TENANT_SLUG="topcafe").status_code, 401)
        other = self.client.get("/api/v1/catalog/items/top/", **_auth(self.other_owner, "topcafe"))
        self.assertEqual(other.status_code, 403)
        mine = self.client.get("/api/v1/catalog/items/top/", **_auth(self.other_owner, "topcafe2"))
        self.assertEqual(len(mine.data["data"]), 1)
        self.assertEqual(mine.data["data"][0]["quantity"], "50.000")

    def test_switched_off_by_superadmin_is_empty(self):
        """Tenant.pos_top_sellers off → [] (no ★ chip, screens open on All); other shops keep theirs."""
        self.assertTrue(self.tenant.pos_top_sellers)  # default on
        type(self.tenant).objects.filter(pk=self.tenant.pk).update(pos_top_sellers=False)
        self.assertEqual(self._rows(self._get()), [])
        self.assertEqual(self._rows(self._get("?days=90", HTTP_X_BRANCH_ID=str(self.main.id))), [])
        self.assertEqual(self._get("?days=0").status_code, 400)  # still validated
        other = self.client.get("/api/v1/catalog/items/top/", **_auth(self.other_owner, "topcafe2"))
        self.assertEqual(len(other.data["data"]), 1)
        type(self.tenant).objects.filter(pk=self.tenant.pk).update(pos_top_sellers=True)
        self.assertEqual(len(self._rows(self._get())), 3)


class DemoMenuClearReleasesCodesTests(TestCase):
    def test_clearing_the_demo_menu_releases_its_codes(self):
        from apps.core.demo_seed import clear_kerala_cafe

        tenant = provision_trial_tenant(
            slug="democodes", name="Demo Codes", owner_email="owner@democodes.test", password="pass12345"
        )
        biryani = MenuItem.objects.for_tenant(tenant).get(slug="chicken-biryani")
        MenuItem.objects.filter(pk=biryani.pk).update(short_code="CB")
        clear_kerala_cafe(tenant)
        biryani.refresh_from_db()
        self.assertEqual((biryani.is_active, biryani.short_code), (False, ""))
        mine = create_menu_item(
            tenant=tenant, category=biryani.category, name="Chicken Biryani (ours)",
            base_price=Decimal("230"), short_code="cb",
        )
        self.assertEqual(mine.short_code, "CB")
