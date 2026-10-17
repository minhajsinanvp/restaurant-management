"""Modifier groups / options / item links — docs/v2/types/modifiers.md § Catalog API."""
from __future__ import annotations

from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.models import (
    MenuItem,
    MenuItemModifierGroup,
    ModifierGroup,
    ModifierOption,
)
from apps.catalog.modifier_services import create_modifier_group
from apps.core.models import User
from apps.core.services import provision_trial_tenant

BASE = "/api/v1/catalog"


def _token(tenant, role=User.Role.OWNER, login=None):
    if role == User.Role.OWNER:
        user = User.objects.filter(tenant=tenant, role=User.Role.OWNER).first()
    else:
        user = User.objects.create_user(
            tenant=tenant, login_name=login or f"u-{role}", password="pass12345", role=role
        )
    return Token.objects.get_or_create(user=user)[0].key


class _Shop(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="modcafe", name="Mod Cafe", owner_email="owner@modcafe.test", password="pass12345"
        )
        cls.other = provision_trial_tenant(
            slug="modother", name="Other", owner_email="owner@modother.test", password="pass12345"
        )
        cls.owner_token = _token(cls.tenant)
        cls.other_token = _token(cls.other)
        cls.dosa = MenuItem.objects.for_tenant(cls.tenant).get(slug="dosa")

    def setUp(self):
        self.client = APIClient()

    def api(self, method, path, data=None, *, token=None, slug="modcafe"):
        headers = {"HTTP_X_TENANT_SLUG": slug, "HTTP_AUTHORIZATION": f"Token {token or self.owner_token}"}
        return getattr(self.client, method)(f"{BASE}{path}", data or {}, format="json", **headers)

    def spice(self, **kw):
        body = {
            "name": "Spice level",
            "min_select": 1,
            "max_select": 1,
            "options": [
                {"name": "Mild spice", "price": "0"},
                {"name": "Medium spice", "price": "0"},
                {"name": "Extra spicy", "price": "0"},
            ],
        }
        body.update(kw)
        res = self.api("post", "/modifier-groups/", body)
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()["data"]


class ModifierGroupCrudTests(_Shop):
    def test_create_with_options_defaults_and_list(self):
        res = self.api("post", "/modifier-groups/", {"name": "  Add-ons ", "options": [
            {"name": "Extra cheese", "price": "20"}, {"name": "Egg", "price": "15.5"},
        ]})
        self.assertEqual(res.status_code, 201, res.content)
        g = res.json()["data"]
        self.assertEqual(g["name"], "Add-ons")
        self.assertEqual((g["min_select"], g["max_select"]), (0, 1))
        self.assertEqual(g["tenant_id"], str(self.tenant.id))
        # inline options keep payload order
        self.assertEqual([o["name"] for o in g["options"]], ["Extra cheese", "Egg"])
        self.assertEqual([o["price"] for o in g["options"]], ["20.00", "15.50"])
        listed = self.api("get", "/modifier-groups/").json()["data"]
        self.assertEqual([x["name"] for x in listed], ["Add-ons"])
        self.assertTrue(
            AuditLog.objects.filter(tenant=self.tenant, action="catalog.modifier.group.create").exists()
        )

    def test_name_unique_case_insensitive(self):
        self.spice()
        res = self.api("post", "/modifier-groups/", {"name": "SPICE LEVEL"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assertIn("already exists", res.json()["error"]["message"])
        # same name in another shop is fine
        res = self.api("post", "/modifier-groups/", {"name": "Spice level"}, token=self.other_token, slug="modother")
        self.assertEqual(res.status_code, 201)

    def test_select_limits(self):
        for body, bad in (
            ({"name": "A", "max_select": 0}, True),
            ({"name": "B", "max_select": 21}, True),
            ({"name": "C", "min_select": 3, "max_select": 2}, True),
            ({"name": "D", "min_select": -1}, True),
            # min_select can't exceed the active options (none here)
            ({"name": "E", "min_select": 1, "max_select": 1}, True),
            ({"name": "F", "min_select": 2, "max_select": 3,
              "options": [{"name": "x", "price": "0"}]}, True),
            ({"name": "G", "max_select": 20}, False),
        ):
            with self.subTest(body=body):
                res = self.api("post", "/modifier-groups/", body)
                self.assertEqual(res.status_code, 400 if bad else 201, res.content)
                if bad:
                    self.assertEqual(res.json()["error"]["code"], "validation_error")

    def test_option_limits(self):
        too_many = [{"name": f"Opt {i}", "price": "1"} for i in range(31)]
        self.assertEqual(self.api("post", "/modifier-groups/", {"name": "Big", "options": too_many}).status_code, 400)
        dup = [{"name": "Egg", "price": "1"}, {"name": "egg", "price": "2"}]
        self.assertEqual(self.api("post", "/modifier-groups/", {"name": "Dup", "options": dup}).status_code, 400)
        neg = [{"name": "Egg", "price": "-1"}]
        self.assertEqual(self.api("post", "/modifier-groups/", {"name": "Neg", "options": neg}).status_code, 400)
        long_name = [{"name": "x" * 65, "price": "1"}]
        self.assertEqual(self.api("post", "/modifier-groups/", {"name": "Long", "options": long_name}).status_code, 400)
        g = self.api("post", "/modifier-groups/", {"name": "Thirty", "max_select": 20, "options": too_many[:30]})
        self.assertEqual(g.status_code, 201, g.content)
        gid = g.json()["data"]["id"]
        res = self.api("post", f"/modifier-groups/{gid}/options/", {"name": "One more", "price": "1"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("30", res.json()["error"]["message"])

    def test_patch_group_and_min_vs_active_options(self):
        g = self.spice()
        res = self.api("patch", f"/modifier-groups/{g['id']}/", {"min_select": 2, "max_select": 3})
        self.assertEqual(res.status_code, 200, res.content)
        res = self.api("patch", f"/modifier-groups/{g['id']}/", {"min_select": 4, "max_select": 4})
        self.assertEqual(res.status_code, 400)  # only 3 active options
        res = self.api("patch", f"/modifier-groups/{g['id']}/", {"min_select": 3, "max_select": 2})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.api("patch", f"/modifier-groups/{g['id']}/", {}).status_code, 400)
        res = self.api("patch", f"/modifier-groups/{g['id']}/", {"name": "Heat"})
        self.assertEqual(res.json()["data"]["name"], "Heat")
        log = AuditLog.objects.filter(tenant=self.tenant, action="catalog.modifier.group.update").first()
        self.assertEqual(log.payload["after"]["name"], "Heat")
        # deactivating an option below min_select is refused
        opt = g["options"][0]["id"]
        res = self.api("delete", f"/modifier-options/{opt}/")
        self.assertEqual(res.status_code, 200)  # 3 → 2 active, min 2 OK
        opt2 = g["options"][1]["id"]
        res = self.api("delete", f"/modifier-options/{opt2}/")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Heat needs at least 2", res.json()["error"]["message"])

    def test_soft_delete_and_reactivate_group(self):
        g = self.spice()
        res = self.api("delete", f"/modifier-groups/{g['id']}/")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["data"]["is_active"])
        self.assertEqual(self.api("get", "/modifier-groups/").json()["data"], [])
        admin = self.api("get", "/modifier-groups/?include_inactive=1").json()["data"]
        self.assertEqual([x["id"] for x in admin], [g["id"]])
        # re-adding the same name reactivates the row (same id), options list wins
        res = self.api("post", "/modifier-groups/", {
            "name": "spice level", "min_select": 1, "max_select": 1,
            "options": [{"name": "Mild spice", "price": "0"}, {"name": "Hot", "price": "5"}],
        })
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()["data"]
        self.assertEqual(data["id"], g["id"])
        self.assertTrue(data["is_active"])
        self.assertEqual(data["name"], "spice level")
        self.assertEqual(sorted(o["name"] for o in data["options"]), ["Hot", "Mild spice"])
        self.assertEqual(ModifierGroup.objects.for_tenant(self.tenant).count(), 1)

    def test_option_crud_soft_delete_reactivate(self):
        g = self.api("post", "/modifier-groups/", {"name": "Add-ons", "max_select": 3}).json()["data"]
        res = self.api("post", f"/modifier-groups/{g['id']}/options/", {"name": "Extra cheese", "price": "20"})
        self.assertEqual(res.status_code, 201, res.content)
        opt = res.json()["data"]
        self.assertEqual((opt["price"], opt["group_id"]), ("20.00", g["id"]))
        egg = self.api("post", f"/modifier-groups/{g['id']}/options/", {"name": "Egg", "price": "15"}).json()["data"]
        self.assertGreater(egg["sort_order"], opt["sort_order"])  # appended
        self.assertEqual(
            self.api("post", f"/modifier-groups/{g['id']}/options/", {"name": "EGG", "price": "1"}).status_code, 400
        )
        res = self.api("patch", f"/modifier-options/{opt['id']}/", {"price": "25.00", "name": "Cheese"})
        self.assertEqual(res.status_code, 200)
        log = AuditLog.objects.get(tenant=self.tenant, action="catalog.modifier.option.update")
        self.assertEqual(log.payload["before"]["price"], "20.00")
        self.assertEqual(log.payload["after"]["price"], "25.00")
        self.assertEqual(
            self.api("patch", f"/modifier-options/{opt['id']}/", {"name": "egg"}).status_code, 400
        )
        self.assertEqual(self.api("patch", f"/modifier-options/{opt['id']}/", {"price": "-1"}).status_code, 400)
        res = self.api("delete", f"/modifier-options/{opt['id']}/")
        self.assertFalse(res.json()["data"]["is_active"])
        listed = self.api("get", "/modifier-groups/").json()["data"][0]["options"]
        self.assertEqual([o["name"] for o in listed], ["Egg"])
        admin = self.api("get", "/modifier-groups/?include_inactive=1").json()["data"][0]["options"]
        self.assertEqual(len(admin), 2)
        # re-add by name reactivates the same row with the new price
        res = self.api("post", f"/modifier-groups/{g['id']}/options/", {"name": "cheese", "price": "30"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["data"]["id"], opt["id"])
        self.assertEqual(res.json()["data"]["price"], "30.00")
        self.assertTrue(
            AuditLog.objects.filter(tenant=self.tenant, action="catalog.modifier.option.create").count() >= 3
        )

    def test_non_manager_roles_cannot_write_but_can_read(self):
        g = self.spice()
        opt = g["options"][0]["id"]
        for role in (User.Role.CASHIER, User.Role.WAITER, User.Role.KITCHEN):
            tok = _token(self.tenant, role, login=f"r{role}")
            with self.subTest(role=role):
                self.assertEqual(self.api("get", "/modifier-groups/", token=tok).status_code, 200)
                for method, path, body in (
                    ("post", "/modifier-groups/", {"name": "X"}),
                    ("patch", f"/modifier-groups/{g['id']}/", {"name": "Y"}),
                    ("delete", f"/modifier-groups/{g['id']}/", None),
                    ("post", f"/modifier-groups/{g['id']}/options/", {"name": "Z", "price": "1"}),
                    ("patch", f"/modifier-options/{opt}/", {"price": "9"}),
                    ("delete", f"/modifier-options/{opt}/", None),
                    ("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": [g["id"]]}),
                ):
                    res = self.api(method, path, body, token=tok)
                    self.assertEqual(res.status_code, 403, f"{role} {method} {path}")
                    self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        mgr = _token(self.tenant, User.Role.MANAGER, login="mgr")
        self.assertEqual(self.api("post", "/modifier-groups/", {"name": "Mgr group"}, token=mgr).status_code, 201)


class ItemModifierGroupTests(_Shop):
    def test_put_links_order_and_item_payload(self):
        spice = self.spice()
        addons = self.api("post", "/modifier-groups/", {"name": "Add-ons", "max_select": 3, "options": [
            {"name": "Extra cheese", "price": "20"}, {"name": "Egg", "price": "15"},
        ]}).json()["data"]
        empty = self.api("post", "/modifier-groups/", {"name": "Empty"}).json()["data"]
        res = self.api("put", f"/items/{self.dosa.id}/modifier-groups/",
                       {"group_ids": [addons["id"], spice["id"], empty["id"]]})
        self.assertEqual(res.status_code, 200, res.content)
        groups = res.json()["data"]["modifier_groups"]
        # link order; a group with no active options is hidden
        self.assertEqual([g["name"] for g in groups], ["Add-ons", "Spice level"])
        self.assertEqual(groups[1]["min_select"], 1)
        self.assertEqual(groups[0]["options"][0], {
            "id": addons["options"][0]["id"], "name": "Extra cheese", "price": "20.00",
        })
        self.assertEqual(set(groups[0]["options"][0]), {"id", "name", "price"})
        # reorder
        self.api("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": [spice["id"], addons["id"]]})
        detail = self.api("get", f"/items/{self.dosa.id}/").json()["data"]
        self.assertEqual([g["name"] for g in detail["modifier_groups"]], ["Spice level", "Add-ons"])
        log = AuditLog.objects.filter(tenant=self.tenant, action="catalog.modifier.item_groups").first()
        self.assertIn("group_ids", log.payload["after"])
        # inactive group: link kept, hidden from item payload
        self.api("delete", f"/modifier-groups/{addons['id']}/")
        detail = self.api("get", f"/items/{self.dosa.id}/").json()["data"]
        self.assertEqual([g["name"] for g in detail["modifier_groups"]], ["Spice level"])
        self.assertEqual(MenuItemModifierGroup.objects.for_tenant(self.tenant).filter(item=self.dosa).count(), 2)
        # clear
        res = self.api("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": []})
        self.assertEqual(res.json()["data"]["modifier_groups"], [])
        self.assertEqual(res.json()["data"]["modifier_group_ids"], [])
        listed = self.api("get", "/items/").json()["data"]
        self.assertTrue(all(i["modifier_groups"] == [] for i in listed))
        self.assertTrue(all(i["modifier_group_ids"] == [] for i in listed))

    def test_modifier_group_ids_lists_every_link_in_order(self):
        """Admin editor round-trip: inactive and empty groups stay visible in
        ``modifier_group_ids`` (``modifier_groups`` stays POS-only: active, non-empty)."""
        spice = self.spice()
        empty = self.api("post", "/modifier-groups/", {"name": "Empty"}).json()["data"]
        gone = self.api("post", "/modifier-groups/", {"name": "Gone", "options": [
            {"name": "Thing", "price": "1"},
        ]}).json()["data"]
        order = [gone["id"], spice["id"], empty["id"]]
        res = self.api("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": order})
        self.assertEqual(res.json()["data"]["modifier_group_ids"], order)
        self.api("delete", f"/modifier-groups/{gone['id']}/")
        detail = self.api("get", f"/items/{self.dosa.id}/").json()["data"]
        self.assertEqual(detail["modifier_group_ids"], order)
        self.assertEqual([g["id"] for g in detail["modifier_groups"]], [spice["id"]])
        row = next(i for i in self.api("get", "/items/").json()["data"] if i["id"] == str(self.dosa.id))
        self.assertEqual(row["modifier_group_ids"], order)
        self.assertEqual([g["id"] for g in row["modifier_groups"]], [spice["id"]])
        # PUTting the list back unchanged keeps every link (and writes no audit row)
        before = AuditLog.objects.filter(action="catalog.modifier.item_groups").count()
        self.api("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": detail["modifier_group_ids"]})
        self.assertEqual(
            MenuItemModifierGroup.objects.for_tenant(self.tenant).filter(item=self.dosa).count(), 3
        )
        self.assertEqual(AuditLog.objects.filter(action="catalog.modifier.item_groups").count(), before)

    def test_put_rejects_unknown_foreign_duplicate_and_too_many(self):
        mine = self.spice()
        theirs = create_modifier_group(tenant=self.other, name="Theirs")
        for ids in (
            [str(theirs.id)],
            [mine["id"], "00000000-0000-0000-0000-000000000001"],
            [mine["id"], mine["id"]],
        ):
            with self.subTest(ids=ids):
                res = self.api("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": ids})
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
        many = [str(create_modifier_group(tenant=self.tenant, name=f"G{i}").id) for i in range(11)]
        self.assertEqual(
            self.api("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": many}).status_code, 400
        )
        self.assertEqual(
            self.api("put", f"/items/{self.dosa.id}/modifier-groups/", {"group_ids": many[:10]}).status_code, 200
        )
        self.assertFalse(MenuItemModifierGroup.objects.filter(group=theirs).exists())

    def test_item_list_has_no_n_plus_one(self):
        spice = self.spice()
        items = list(MenuItem.objects.for_tenant(self.tenant).filter(is_active=True)[:2])
        for item in items:
            self.api("put", f"/items/{item.id}/modifier-groups/", {"group_ids": [spice["id"]]})
        with CaptureQueriesContext(connection) as few:
            self.api("get", "/items/")
        for item in MenuItem.objects.for_tenant(self.tenant).filter(is_active=True):
            self.api("put", f"/items/{item.id}/modifier-groups/", {"group_ids": [spice["id"]]})
        with CaptureQueriesContext(connection) as many:
            res = self.api("get", "/items/")
        self.assertTrue(all(i["modifier_groups"] for i in res.json()["data"]))
        self.assertTrue(all(i["modifier_group_ids"] == [spice["id"]] for i in res.json()["data"]))
        modifier_queries = [
            q["sql"] for q in many.captured_queries if "catalog_modifier" in q["sql"]
            or "catalog_menuitemmodifiergroup" in q["sql"]
        ]
        self.assertLessEqual(len(modifier_queries), 2, modifier_queries)
        few_mod = [q for q in few.captured_queries if "catalog_modifier" in q["sql"]
                   or "catalog_menuitemmodifiergroup" in q["sql"]]
        self.assertEqual(len(modifier_queries), len(few_mod))


class ModifierCrossTenantTests(_Shop):
    def test_other_shops_ids_are_404(self):
        theirs = create_modifier_group(
            tenant=self.other, name="Theirs", options=[{"name": "Secret", "price": "9"}]
        )
        opt = theirs.options.get()
        their_item = MenuItem.objects.for_tenant(self.other).get(slug="dosa")
        for method, path, body in (
            ("patch", f"/modifier-groups/{theirs.id}/", {"name": "Hacked"}),
            ("delete", f"/modifier-groups/{theirs.id}/", None),
            ("post", f"/modifier-groups/{theirs.id}/options/", {"name": "X", "price": "1"}),
            ("patch", f"/modifier-options/{opt.id}/", {"price": "0"}),
            ("delete", f"/modifier-options/{opt.id}/", None),
            ("put", f"/items/{their_item.id}/modifier-groups/", {"group_ids": []}),
        ):
            with self.subTest(method=method, path=path):
                res = self.api(method, path, body)
                self.assertEqual(res.status_code, 404, res.content)
        theirs.refresh_from_db()
        opt.refresh_from_db()
        self.assertEqual((theirs.name, theirs.is_active), ("Theirs", True))
        self.assertEqual((opt.price, opt.is_active), (Decimal("9.00"), True))
        self.assertEqual(self.api("get", "/modifier-groups/?include_inactive=1").json()["data"], [])

    def test_token_of_other_shop_is_tenant_mismatch(self):
        res = self.api("get", "/modifier-groups/", token=self.other_token)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "tenant_mismatch")


class DemoSeedModifiersTests(TestCase):
    def test_bootstrap_pos_demo_modifiers_idempotent(self):
        from io import StringIO

        from django.core.management import call_command

        from apps.core.models import Tenant

        call_command("bootstrap_pos_demo", stdout=StringIO())
        tenant = Tenant.objects.get(slug="democafe")
        counts = (
            ModifierGroup.objects.for_tenant(tenant).count(),
            ModifierOption.objects.for_tenant(tenant).count(),
            MenuItemModifierGroup.objects.for_tenant(tenant).count(),
        )
        self.assertEqual(counts, (2, 6, 5))
        spice = ModifierGroup.objects.for_tenant(tenant).get(name="Spice level")
        self.assertEqual((spice.min_select, spice.max_select), (1, 1))
        addons = ModifierGroup.objects.for_tenant(tenant).get(name="Add-ons")
        self.assertEqual((addons.min_select, addons.max_select), (0, 3))
        self.assertEqual(
            {o.name: o.price for o in addons.options.all()},
            {"Extra cheese": Decimal("20.00"), "Egg": Decimal("15.00"), "Extra chutney": Decimal("0.00")},
        )
        self.assertEqual(
            [o.name for o in spice.options.order_by("sort_order")],
            ["Mild spice", "Medium spice", "Extra spicy"],
        )
        dosa = MenuItem.objects.for_tenant(tenant).get(slug="dosa")
        self.assertEqual(
            list(dosa.modifier_group_links.order_by("sort_order").values_list("group__name", flat=True)),
            ["Spice level", "Add-ons"],
        )
        out = StringIO()
        call_command("bootstrap_pos_demo", stdout=out)
        call_command("bootstrap_pos_demo", stdout=StringIO())
        self.assertIn("modifier_groups_added=0", out.getvalue())
        self.assertEqual(
            (
                ModifierGroup.objects.for_tenant(tenant).count(),
                ModifierOption.objects.for_tenant(tenant).count(),
                MenuItemModifierGroup.objects.for_tenant(tenant).count(),
            ),
            counts,
        )
        # Single-size items (the e2e smoke's pick) carry no required group.
        for link in MenuItemModifierGroup.objects.for_tenant(tenant).select_related("item"):
            self.assertGreater(link.item.variants.filter(is_active=True).count(), 1)
