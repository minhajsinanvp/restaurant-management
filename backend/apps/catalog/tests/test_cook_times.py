"""Menu cooking time on / off, normal minutes and the cook times sheet (service-speed.md § 2),
superadmin only since 2026-10-29 (§ Superadmin cook times): the shop is refused."""
from __future__ import annotations

import io
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.cook_times import COLUMNS
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.core.models import User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.orders.models import OrderLine
from apps.orders.services import add_order_line, create_order

D = Decimal
# The shop's old endpoints (403 managed_by_support since 2026-10-29).
SHOP_SHEET = "/api/v1/catalog/items/cook-times.xlsx"
SHOP_UPLOAD = "/api/v1/catalog/items/cook-times/"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class CookTimesFixture:
    slug = "cooktime"

    @classmethod
    def make_shop(cls, slug: str) -> dict:
        tenant = provision_trial_tenant(
            slug=slug, name=f"{slug} cafe", owner_email=f"owner@{slug}.test",
            password="pass12345", seed_demo=False,
        )
        cat = Category.objects.create(tenant=tenant, name="Mains", slug="mains", sort_order=1)
        drinks = Category.objects.create(tenant=tenant, name="Drinks", slug="drinks", sort_order=2)
        return {
            "tenant": tenant,
            "owner": User.objects.get(email=f"owner@{slug}.test"),
            "waiter": User.objects.create_user(
                tenant=tenant, login_name=f"{slug}w", password="pass12345", role=User.Role.WAITER
            ),
            "biryani": create_menu_item(tenant=tenant, category=cat, name="Biryani",
                                        base_price=D("180")),
            "porotta": create_menu_item(tenant=tenant, category=cat, name="Porotta",
                                        base_price=D("15"), cook_minutes=6),
            "tea": create_menu_item(tenant=tenant, category=drinks, name="Tea",
                                    base_price=D("12")),
            "removed": create_menu_item(tenant=tenant, category=cat, name="Old dish",
                                        base_price=D("50")),
        }

    @classmethod
    def setUpTestData(cls):
        for key, value in cls.make_shop(cls.slug).items():
            setattr(cls, key, value)
        MenuItem.objects.filter(pk=cls.removed.pk).update(is_active=False)
        cls.ops_user = User.objects.create_superuser(
            email=f"ops@{cls.slug}.test", password="ops-pass-12345",
            tenant=ensure_platform_tenant(), login_name=f"ops{cls.slug}",
        )

    @property
    def ops(self) -> APIClient:
        client = APIClient()
        token = Token.objects.get_or_create(user=self.ops_user)[0].key
        client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        return client

    @property
    def base(self) -> str:
        return f"/api/v1/ops/tenants/{self.tenant.id}/cook-times"

    @property
    def sheet_url(self) -> str:
        return f"{self.base}.xlsx"

    @property
    def upload_url(self) -> str:
        return f"{self.base}/"

    def item_url(self, item) -> str:
        return f"{self.base}/{item.id}/"

    def client_for(self, user: User) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}",
            HTTP_X_TENANT_SLUG=user.tenant.slug,
        )
        return client

    def item(self, item) -> MenuItem:
        return MenuItem.objects.get(pk=item.pk)


class ItemFieldsTests(CookTimesFixture, TestCase):
    def test_defaults_and_read(self):
        res = self.client_for(self.owner).get(f"/api/v1/catalog/items/{self.biryani.id}/")
        data = res.data["data"]
        self.assertEqual(
            (data["cooking_time"], data["cook_minutes"], data["normal_minutes"],
             data["normal_source"], data["learned_lines"]),
            (True, None, None, None, 0),
        )
        data = self.client_for(self.owner).get(f"/api/v1/catalog/items/{self.porotta.id}/").data["data"]
        self.assertEqual((data["cook_minutes"], data["normal_minutes"], data["normal_source"]),
                         (6, 6.0, "set"))

    def test_superadmin_patch_switch_and_minutes_audited(self):
        res = self.ops.patch(self.item_url(self.tea), {"cooking_time": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.data["data"]["cooking_time"])
        self.assertFalse(self.item(self.tea).cooking_time)

        res = self.ops.patch(self.item_url(self.biryani), {"cook_minutes": 25}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual((res.data["data"]["cook_minutes"], res.data["data"]["normal_source"]),
                         (25, "set"))
        res = self.ops.patch(self.item_url(self.biryani), {"cook_minutes": None}, format="json")
        self.assertIsNone(res.data["data"]["cook_minutes"])
        log = AuditLog.objects.filter(action="catalog.item.update", object_id=str(self.tea.id)).last()
        self.assertEqual(log.payload["changed"], ["cooking_time"])
        self.assertEqual((log.payload["before"], log.payload["after"]),
                         ({"cooking_time": "True"}, {"cooking_time": "False"}))
        self.assertEqual((log.tenant_id, log.actor_id), (self.tenant.id, self.ops_user.id))
        # the same value again writes no audit row
        before = AuditLog.objects.filter(action="catalog.item.update").count()
        self.ops.patch(self.item_url(self.tea), {"cooking_time": False}, format="json")
        self.assertEqual(AuditLog.objects.filter(action="catalog.item.update").count(), before)

    def test_minutes_range(self):
        for bad in (0, 181, 12.5, "abc"):
            res = self.ops.patch(self.item_url(self.biryani), {"cook_minutes": bad}, format="json")
            self.assertEqual(res.status_code, 400, (bad, res.content))
        for good in (1, 180):
            res = self.ops.patch(self.item_url(self.biryani), {"cook_minutes": good}, format="json")
            self.assertEqual(res.status_code, 200, res.content)
        res = self.ops.patch(self.item_url(self.biryani), {"name": "x"}, format="json")
        self.assertEqual(res.status_code, 400, res.content)  # nothing to change

    def test_db_constraint(self):
        with transaction.atomic(), self.assertRaises(IntegrityError):
            MenuItem.objects.filter(pk=self.biryani.pk).update(cook_minutes=181)

    def test_waiter_cannot_patch(self):
        res = self.client_for(self.waiter).patch(
            f"/api/v1/catalog/items/{self.tea.id}/", {"cooking_time": False}, format="json"
        )
        self.assertEqual(res.status_code, 403)

    def test_shop_cannot_change_cooking_times(self):
        owner = self.client_for(self.owner)
        url = f"/api/v1/catalog/items/{self.porotta.id}/"
        for body in ({"cooking_time": False}, {"cook_minutes": 20}, {"cook_minutes": None},
                     {"name": "Kerala porotta", "cooking_time": False}):
            with self.subTest(body=body):
                res = owner.patch(url, body, format="json")
                self.assertEqual(res.status_code, 403, res.content)
                self.assertEqual(res.data["error"]["code"], "managed_by_support")
        porotta = self.item(self.porotta)
        self.assertEqual((porotta.name, porotta.cooking_time, porotta.cook_minutes),
                         ("Porotta", True, 6))
        # An older Admin page sends the current values with every save: the rest goes through.
        res = owner.patch(url, {"name": "Kerala porotta", "cooking_time": True, "cook_minutes": 6},
                          format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.item(self.porotta).name, "Kerala porotta")

        new = {"category_id": str(self.biryani.category_id), "base_price": "40"}
        for extra in ({"cooking_time": False}, {"cook_minutes": 12}):
            with self.subTest(extra=extra):
                res = owner.post("/api/v1/catalog/items/", {**new, "name": "Ghee rice", **extra},
                                 format="json")
                self.assertEqual(res.status_code, 403, res.content)
                self.assertEqual(res.data["error"]["code"], "managed_by_support")
        res = owner.post("/api/v1/catalog/items/",
                         {**new, "name": "Ghee rice", "cooking_time": True, "cook_minutes": None},
                         format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual((res.data["data"]["cooking_time"], res.data["data"]["cook_minutes"]),
                         (True, None))

    def test_superadmin_list_and_kitchen_screen_flag(self):
        res = self.ops.get(self.upload_url)
        self.assertEqual(res.status_code, 200, res.content)
        data = res.data["data"]
        self.assertEqual(data["kitchen_screen"], self.tenant.has_feature("orders.kds"))
        self.assertEqual([i["name"] for i in data["items"]], ["Biryani", "Porotta", "Tea"])
        porotta = data["items"][1]
        self.assertEqual(
            {k: porotta[k] for k in ("id", "category_name", "cooking_time", "cook_minutes",
                                     "normal_minutes", "normal_source", "learned_minutes",
                                     "learned_lines")},
            {"id": str(self.porotta.id), "category_name": "Mains", "cooking_time": True,
             "cook_minutes": 6, "normal_minutes": 6.0, "normal_source": "set",
             "learned_minutes": None, "learned_lines": 0},
        )

    def test_superadmin_only(self):
        owner = self.client_for(self.owner)
        self.assertEqual(owner.get(self.upload_url).status_code, 403)
        self.assertEqual(owner.get(self.sheet_url).status_code, 403)
        res = owner.patch(self.item_url(self.tea), {"cooking_time": False}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertTrue(self.item(self.tea).cooking_time)

    def test_removed_or_other_shops_item_is_404(self):
        other = self.make_shop(f"{self.slug}y")
        for item in (self.removed, other["biryani"]):
            res = self.ops.patch(self.item_url(item), {"cooking_time": False}, format="json")
            self.assertEqual(res.status_code, 404, res.content)
        self.assertTrue(MenuItem.objects.get(pk=other["biryani"].pk).cooking_time)

    def test_list_normal_minutes_in_one_query(self):
        """normal_minutes for the whole list = one order-line query, whatever the item count
        (the list's other per-item costs, e.g. tax_rate, are not this feature's)."""

        def line_queries() -> int:
            with CaptureQueriesContext(connection) as ctx:
                res = self.client_for(self.owner).get("/api/v1/catalog/items/")
            self.assertEqual(res.status_code, 200)
            return sum("orders_orderline" in q["sql"] for q in ctx.captured_queries)

        self.assertEqual(line_queries(), 1)
        cat = self.biryani.category
        for i in range(5):
            create_menu_item(tenant=self.tenant, category=cat, name=f"Extra {i}", base_price=D("10"))
        self.assertEqual(line_queries(), 1)


class SheetDownloadTests(CookTimesFixture, TestCase):
    def test_columns_rows_and_filename(self):
        # Five timed sales → Biryani has a learned time.
        for minutes in (10, 11, 12, 13, 14):
            order = create_order(tenant=self.tenant, table_label="T")
            line = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani,
                                  quantity=D("1"))
            sent = timezone.now() - timedelta(hours=2)
            OrderLine.objects.filter(pk=line.pk).update(
                status="served", sent_at=sent, ready_at=sent + timedelta(minutes=minutes)
            )
        MenuItem.objects.filter(pk=self.tea.pk).update(cooking_time=False)

        res = self.ops.get(self.sheet_url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], XLSX)
        self.assertIn('filename="meelmate-cook-times-cooktime.xlsx"', res["Content-Disposition"])
        ws = load_workbook(io.BytesIO(res.content)).active
        rows = list(ws.iter_rows(values_only=True))
        self.assertEqual(rows[0], ("ID", "Item", "Category", "Cooking time", "Minutes", "Learned now"))
        self.assertEqual(COLUMNS, rows[0])
        body = {r[1]: r for r in rows[1:]}
        self.assertEqual(set(body), {"Biryani", "Porotta", "Tea"})  # removed item left out
        self.assertEqual(body["Biryani"], (str(self.biryani.id), "Biryani", "Mains", "Yes", None, 12))
        self.assertEqual(body["Porotta"][3:5], ("Yes", 6))
        self.assertEqual(body["Tea"][2:6], ("Drinks", "No", None, None))
        self.assertEqual([r[1] for r in rows[1:]], ["Biryani", "Porotta", "Tea"])  # menu order

    def test_shop_cannot_download(self):
        self.assertEqual(self.client_for(self.waiter).get(SHOP_SHEET).status_code, 403)
        res = self.client_for(self.owner).get(SHOP_SHEET)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "managed_by_support")


def xlsx_file(rows, header=COLUMNS, name="cook-times.xlsx") -> SimpleUploadedFile:
    wb = Workbook()
    ws = wb.active
    ws.title = "Cook times"
    if header is not None:
        ws.append(list(header))
    for row in rows:
        ws.append(list(row))
    out = io.BytesIO()
    wb.save(out)
    return SimpleUploadedFile(name, out.getvalue(), content_type=XLSX)


def csv_file(text: str, name="cook-times.csv") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, text.encode("utf-8-sig"), content_type="text/csv")


class SheetUploadTests(CookTimesFixture, TestCase):
    def upload(self, file, *, expect=200):
        res = self.ops.post(self.upload_url, {"file": file}, format="multipart")
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def test_round_trip_happy_path(self):
        sheet = self.ops.get(self.sheet_url)
        wb = load_workbook(io.BytesIO(sheet.content))
        ws = wb.active
        for row in ws.iter_rows(min_row=2):
            if row[1].value == "Tea":
                row[3].value = "No"
            if row[1].value == "Biryani":
                row[4].value = 22
            if row[1].value == "Porotta":
                row[4].value = None  # clear → learn from sales
        out = io.BytesIO()
        wb.save(out)
        res = self.upload(SimpleUploadedFile("filled.xlsx", out.getvalue(), content_type=XLSX))
        self.assertEqual(res.data["data"], {"updated": 3, "unchanged": 0})
        self.assertFalse(self.item(self.tea).cooking_time)
        self.assertEqual(self.item(self.biryani).cook_minutes, 22)
        self.assertIsNone(self.item(self.porotta).cook_minutes)
        log = AuditLog.objects.get(action="catalog.cook_times_import")
        self.assertEqual((log.payload["updated"], log.payload["unchanged"]), (3, 0))
        self.assertEqual((log.tenant_id, log.actor_id), (self.tenant.id, self.ops_user.id))

        res = self.upload(SimpleUploadedFile("again.xlsx", out.getvalue(), content_type=XLSX))
        self.assertEqual(res.data["data"], {"updated": 0, "unchanged": 3})

    def test_match_by_name_case_insensitive_when_no_id(self):
        res = self.upload(xlsx_file([("", "  biryani ", "", "yes", 15, None),
                                     (None, "TEA", None, "No", None, None)]))
        self.assertEqual(res.data["data"], {"updated": 2, "unchanged": 0})
        self.assertEqual(self.item(self.biryani).cook_minutes, 15)
        self.assertFalse(self.item(self.tea).cooking_time)

    def test_blank_cooking_time_keeps_it_and_missing_column_keeps_minutes(self):
        MenuItem.objects.filter(pk=self.tea.pk).update(cooking_time=False)
        res = self.upload(xlsx_file([(str(self.tea.id), "Tea", None)],
                                    header=("ID", "Item", "Cooking time")))
        self.assertEqual(res.data["data"], {"updated": 0, "unchanged": 1})
        self.assertFalse(self.item(self.tea).cooking_time)
        res = self.upload(xlsx_file([(str(self.porotta.id), "Porotta", "No")],
                                    header=("ID", "Item", "Cooking time")))
        self.assertEqual(res.data["data"], {"updated": 1, "unchanged": 0})
        self.assertEqual(self.item(self.porotta).cook_minutes, 6)  # no Minutes column

    def test_id_wins_over_a_changed_name(self):
        self.upload(xlsx_file([(str(self.biryani.id), "Renamed in Excel", "", "Yes", 30, None)]))
        self.assertEqual(self.item(self.biryani).cook_minutes, 30)

    def test_row_errors_all_or_nothing(self):
        create_menu_item(tenant=self.tenant, category=self.biryani.category, name="TEA",
                         base_price=D("10"))  # two items called "tea"
        res = self.upload(
            xlsx_file([
                (str(self.biryani.id), "Biryani", "", "Yes", 20, None),  # fine on its own
                ("", "Tea", "", "No", None, None),  # ambiguous name
                (str(self.porotta.id), "Porotta", "", "Maybe", 0, None),  # both bad
                ("", "Unknown dish", "", "Yes", 10, None),
                (str(self.porotta.id), "Porotta", "", "Yes", 10.5, None),  # repeat + bad
                ("not-a-uuid", "", "", "Yes", 10, None),
                (str(self.removed.id), "Old dish", "", "Yes", 10, None),  # removed item
                ("", "", "", "", 181, None),
            ]),
            expect=400,
        )
        err = res.data["error"]
        self.assertEqual(err["code"], "sheet_errors")
        rows = {e["row"]: e["message"] for e in err["details"]}
        self.assertEqual(set(rows), {3, 4, 5, 6, 7, 8, 9})
        self.assertIn("2 items are called", rows[3])
        self.assertIn("Cooking time must be Yes or No", rows[4])
        self.assertIn("Minutes must be a whole number", rows[4])
        self.assertIn("No menu item called", rows[5])
        self.assertIn("already on row 4", rows[6])
        self.assertIn("ID", rows[7])
        self.assertIn("ID", rows[8])
        self.assertIn("Fill in the ID or the Item", rows[9])
        self.assertIsNone(self.item(self.biryani).cook_minutes)  # nothing saved
        self.assertFalse(AuditLog.objects.filter(action="catalog.cook_times_import").exists())

    def test_bad_minutes_values(self):
        for bad in ("12 min", -3, "0", 181, "1.5", True):
            res = self.upload(xlsx_file([(str(self.biryani.id), "Biryani", "", "Yes", bad, None)]),
                              expect=400)
            self.assertEqual(res.data["error"]["code"], "sheet_errors", bad)
        for good, saved in (("12", 12), (12.0, 12), ("  7 ", 7), (180, 180)):
            self.upload(xlsx_file([(str(self.biryani.id), "Biryani", "", "Yes", good, None)]))
            self.assertEqual(self.item(self.biryani).cook_minutes, saved)

    def test_csv_upload(self):
        text = (
            "ID,Item,Category,Cooking time,Minutes,Learned now\n"
            f"{self.biryani.id},Biryani,Mains,Yes,18,\n"
            ",tea,Drinks,No,,\n"
            ",,,,,\n"
        )
        res = self.upload(csv_file(text))
        self.assertEqual(res.data["data"], {"updated": 2, "unchanged": 0})
        self.assertEqual(self.item(self.biryani).cook_minutes, 18)
        self.assertFalse(self.item(self.tea).cooking_time)

    def test_csv_semicolons_and_errors(self):
        res = self.upload(csv_file("Item;Minutes\nPorotta;abc\n"), expect=400)
        self.assertEqual(res.data["error"]["details"], [
            {"row": 2, "message": res.data["error"]["details"][0]["message"]}
        ])
        self.upload(csv_file("Item;Minutes\nPorotta;9\n"))
        self.assertEqual(self.item(self.porotta).cook_minutes, 9)

    def test_another_shops_item_id_is_an_error_and_never_updated(self):
        other = self.make_shop(f"{self.slug}x")
        foreign = other["biryani"]
        res = self.upload(xlsx_file([(str(foreign.id), "Biryani", "", "No", 40, None)]), expect=400)
        self.assertEqual(res.data["error"]["details"][0]["row"], 2)
        foreign = MenuItem.objects.get(pk=foreign.pk)
        self.assertEqual((foreign.cooking_time, foreign.cook_minutes), (True, None))
        # By name, the other shop's item is never matched either: our own "Biryani" is.
        self.upload(xlsx_file([("", "Biryani", "", "No", None, None)]))
        self.assertFalse(self.item(self.biryani).cooking_time)
        self.assertTrue(MenuItem.objects.get(pk=other["biryani"].pk).cooking_time)

    def test_file_problems(self):
        res = self.ops.post(self.upload_url, {}, format="multipart")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        for file in (
            SimpleUploadedFile("menu.pdf", b"%PDF-1.4", content_type="application/pdf"),
            SimpleUploadedFile("broken.xlsx", b"PK\x03\x04garbage", content_type=XLSX),
            csv_file("Name,Price\nTea,10\n"),  # no ID / Item column
            csv_file("ID,Item\nx,Tea\n"),  # nothing to change
            csv_file(""),
        ):
            res = self.upload(file, expect=400)
            self.assertEqual(res.data["error"]["code"], "validation_error", file.name)

    def test_shop_cannot_upload(self):
        for user in (self.owner, self.waiter):
            res = self.client_for(user).post(
                SHOP_UPLOAD, {"file": xlsx_file([(str(self.tea.id), "Tea", "", "No", None, None)])},
                format="multipart",
            )
            self.assertEqual(res.status_code, 403, res.content)
        self.assertTrue(self.item(self.tea).cooking_time)
