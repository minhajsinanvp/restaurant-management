"""Preset kitchen notes — docs/v2/types/kitchen-notes.md § Preset model / API / Demo seed."""
from __future__ import annotations

from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.kitchen_note_services import KitchenNoteError, create_kitchen_note
from apps.catalog.models import (
    KITCHEN_NOTE_MAX_ACTIVE,
    Category,
    KitchenNote,
    KitchenNoteCategory,
)
from apps.core.models import Tenant, User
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
            slug="notecafe", name="Note Cafe", owner_email="owner@notecafe.test", password="pass12345"
        )
        cls.other = provision_trial_tenant(
            slug="noteother", name="Other", owner_email="owner@noteother.test", password="pass12345"
        )
        cls.owner_token = _token(cls.tenant)
        cls.other_token = _token(cls.other)
        cats = Category.objects.for_tenant(cls.tenant)
        cls.drinks = cats.get(slug="beverages")
        cls.sweets = cats.get(slug="desserts")
        cls.their_drinks = Category.objects.for_tenant(cls.other).get(slug="beverages")

    def setUp(self):
        self.client = APIClient()

    def api(self, method, path, data=None, *, token=None, slug="notecafe"):
        headers = {"HTTP_X_TENANT_SLUG": slug, "HTTP_AUTHORIZATION": f"Token {token or self.owner_token}"}
        return getattr(self.client, method)(f"{BASE}{path}", data or {}, format="json", **headers)

    def add(self, text, **kw):
        res = self.api("post", "/kitchen-notes/", {"text": text, **kw})
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()["data"]


class KitchenNoteCrudTests(_Shop):
    def test_create_defaults_list_order_and_audit(self):
        a = self.add("  Less   spicy ")
        self.assertEqual(a["text"], "Less spicy")  # trimmed, inner spaces collapsed
        self.assertEqual(a["category_ids"], [])  # [] = every item
        self.assertEqual(a["tenant_id"], str(self.tenant.id))
        self.assertTrue(a["is_active"])
        self.assertEqual(
            set(a), {"id", "tenant_id", "text", "category_ids", "sort_order", "is_active",
                     "created_at", "updated_at"},
        )
        b = self.add("No ice", category_ids=[str(self.sweets.id), str(self.drinks.id), str(self.drinks.id)])
        self.assertGreater(b["sort_order"], a["sort_order"])  # appended
        # category display order (Beverages before Desserts), duplicates dropped
        self.assertEqual(b["category_ids"], [str(self.drinks.id), str(self.sweets.id)])
        c = self.add("Parcel", sort_order=0)
        listed = self.api("get", "/kitchen-notes/").json()["data"]
        # sort_order, then text
        self.assertEqual([n["text"] for n in listed], ["Less spicy", "Parcel", "No ice"])
        self.assertEqual(c["sort_order"], 0)
        log = AuditLog.objects.get(
            tenant=self.tenant, action="catalog.kitchen_note.create", object_id=b["id"]
        )
        self.assertEqual(log.payload["text"], "No ice")
        self.assertEqual(log.payload["category_ids"], b["category_ids"])
        self.assertFalse(log.payload["reactivated"])

    def test_text_unique_case_insensitive_and_per_shop(self):
        self.add("No onion")
        res = self.api("post", "/kitchen-notes/", {"text": "NO ONION"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assertIn("already exists", res.json()["error"]["message"])
        res = self.api("post", "/kitchen-notes/", {"text": "No onion"}, token=self.other_token, slug="noteother")
        self.assertEqual(res.status_code, 201)
        # rename onto another preset's text is refused too
        other = self.add("Parcel")
        res = self.api("patch", f"/kitchen-notes/{other['id']}/", {"text": "no Onion"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("already exists", res.json()["error"]["message"])

    def test_text_limits(self):
        self.add("x" * 30)
        for body in ({"text": "y" * 31}, {"text": "   "}, {"text": ""}, {}):
            with self.subTest(body=body):
                res = self.api("post", "/kitchen-notes/", body)
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
        # 30 after collapsing inner whitespace is fine
        self.add("Less" + " " * 20 + "spicy please now")
        note = KitchenNote.objects.for_tenant(self.tenant).get(text__startswith="Less ")
        self.assertEqual(note.text, "Less spicy please now")
        res = self.api("post", "/kitchen-notes/", {"text": "z" * 31})
        self.assertIn("30 characters", res.json()["error"]["message"])

    def test_forty_active_presets_per_shop(self):
        for i in range(KITCHEN_NOTE_MAX_ACTIVE):
            create_kitchen_note(tenant=self.tenant, text=f"Note {i:02d}")
        res = self.api("post", "/kitchen-notes/", {"text": "One more"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("40", res.json()["error"]["message"])
        # removing one makes room; restoring a removed one also counts
        first = KitchenNote.objects.for_tenant(self.tenant).get(text="Note 00")
        self.assertEqual(self.api("delete", f"/kitchen-notes/{first.id}/").status_code, 200)
        self.add("One more")
        res = self.api("patch", f"/kitchen-notes/{first.id}/", {"is_active": True})
        self.assertEqual(res.status_code, 400)
        self.assertIn("40", res.json()["error"]["message"])
        res = self.api("post", "/kitchen-notes/", {"text": "note 00"})  # re-add = reactivate
        self.assertEqual(res.status_code, 400)
        # other shops are not affected
        res = self.api("post", "/kitchen-notes/", {"text": "Note 00"}, token=self.other_token, slug="noteother")
        self.assertEqual(res.status_code, 201)

    def test_category_scope_validation(self):
        bogus = "00000000-0000-0000-0000-000000000001"
        for ids in ([str(self.their_drinks.id)], [str(self.drinks.id), bogus]):
            with self.subTest(ids=ids):
                res = self.api("post", "/kitchen-notes/", {"text": "No ice", "category_ids": ids})
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
                self.assertIn("Unknown category", res.json()["error"]["message"])
        res = self.api("post", "/kitchen-notes/", {"text": "No ice", "category_ids": ["not-a-uuid"]})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(KitchenNote.objects.for_tenant(self.tenant).exists())
        note = self.add("No ice", category_ids=[str(self.drinks.id)])
        res = self.api("patch", f"/kitchen-notes/{note['id']}/", {"category_ids": [str(self.their_drinks.id)]})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(KitchenNoteCategory.objects.filter(category=self.their_drinks).exists())
        # nothing changed on the refused PATCH
        detail = self.api("get", "/kitchen-notes/").json()["data"][0]
        self.assertEqual(detail["category_ids"], [str(self.drinks.id)])

    def test_patch_fields_and_update_audit(self):
        note = self.add("No ice", category_ids=[str(self.drinks.id)])
        res = self.api("patch", f"/kitchen-notes/{note['id']}/", {
            "text": "No  ice cubes", "category_ids": [str(self.sweets.id), str(self.drinks.id)], "sort_order": 7,
        })
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual((data["text"], data["sort_order"]), ("No ice cubes", 7))
        self.assertEqual(data["category_ids"], [str(self.drinks.id), str(self.sweets.id)])
        log = AuditLog.objects.get(tenant=self.tenant, action="catalog.kitchen_note.update")
        self.assertEqual(log.payload["before"]["text"], "No ice")
        self.assertEqual(log.payload["after"]["text"], "No ice cubes")
        self.assertEqual(log.payload["before"]["category_ids"], str(self.drinks.id))
        self.assertEqual(
            log.payload["after"]["category_ids"], f"{self.drinks.id},{self.sweets.id}"
        )
        # clear scope → every item
        res = self.api("patch", f"/kitchen-notes/{note['id']}/", {"category_ids": []})
        self.assertEqual(res.json()["data"]["category_ids"], [])
        self.assertEqual(self.api("patch", f"/kitchen-notes/{note['id']}/", {}).status_code, 400)
        # an unchanged PATCH writes no audit row
        before = AuditLog.objects.filter(action="catalog.kitchen_note.update").count()
        self.api("patch", f"/kitchen-notes/{note['id']}/", {"sort_order": 7})
        self.assertEqual(AuditLog.objects.filter(action="catalog.kitchen_note.update").count(), before)
        self.assertEqual(
            self.api("patch", f"/kitchen-notes/{note['id']}/", {"sort_order": -1}).status_code, 400
        )

    def test_soft_delete_and_reactivate(self):
        note = self.add("Less sugar", category_ids=[str(self.drinks.id)])
        res = self.api("delete", f"/kitchen-notes/{note['id']}/")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["data"]["is_active"])
        self.assertEqual(self.api("get", "/kitchen-notes/").json()["data"], [])
        admin = self.api("get", "/kitchen-notes/?include_inactive=1").json()["data"]
        self.assertEqual([n["id"] for n in admin], [note["id"]])
        log = AuditLog.objects.get(tenant=self.tenant, action="catalog.kitchen_note.update")
        self.assertEqual((log.payload["before"]["is_active"], log.payload["after"]["is_active"]), ("True", "False"))
        # renaming onto a removed preset hints at restoring it
        other = self.add("Parcel")
        res = self.api("patch", f"/kitchen-notes/{other['id']}/", {"text": "less sugar"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("add it again", res.json()["error"]["message"])
        # re-adding the same text reactivates the same row with the new settings
        res = self.api("post", "/kitchen-notes/", {"text": "LESS SUGAR", "category_ids": [str(self.sweets.id)]})
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()["data"]
        self.assertEqual(data["id"], note["id"])
        self.assertTrue(data["is_active"])
        self.assertEqual(data["text"], "LESS SUGAR")
        self.assertEqual(data["category_ids"], [str(self.sweets.id)])
        self.assertEqual(KitchenNote.objects.for_tenant(self.tenant).filter(text__iexact="less sugar").count(), 1)
        log = AuditLog.objects.filter(
            tenant=self.tenant, action="catalog.kitchen_note.create", object_id=note["id"]
        ).order_by("-created_at").first()
        self.assertTrue(log.payload["reactivated"])
        # restore via PATCH works too
        self.api("delete", f"/kitchen-notes/{note['id']}/")
        res = self.api("patch", f"/kitchen-notes/{note['id']}/", {"is_active": True})
        self.assertTrue(res.json()["data"]["is_active"])

    def test_service_refuses_other_tenant_rows(self):
        theirs = create_kitchen_note(tenant=self.other, text="Theirs")
        from apps.catalog.kitchen_note_services import update_kitchen_note

        with self.assertRaises(KitchenNoteError):
            update_kitchen_note(tenant=self.tenant, note=theirs, fields={"text": "Mine"})
        with self.assertRaises(KitchenNoteError):
            create_kitchen_note(tenant=self.tenant, text="X", category_ids=[self.their_drinks.id])

    def test_list_has_no_n_plus_one(self):
        for i in range(3):
            self.add(f"Few {i}", category_ids=[str(self.drinks.id)])
        with CaptureQueriesContext(connection) as few:
            self.api("get", "/kitchen-notes/")
        for i in range(10):
            self.add(f"Many {i}", category_ids=[str(self.drinks.id), str(self.sweets.id)])
        with CaptureQueriesContext(connection) as many:
            res = self.api("get", "/kitchen-notes/")
        self.assertEqual(len(res.json()["data"]), 13)
        self.assertEqual(len(many.captured_queries), len(few.captured_queries))


class KitchenNoteRoleTests(_Shop):
    def test_floor_and_kitchen_roles_read_but_cannot_write(self):
        note = self.add("No onion")
        for role in (User.Role.CASHIER, User.Role.WAITER, User.Role.KITCHEN):
            tok = _token(self.tenant, role, login=f"n{role}")
            with self.subTest(role=role):
                res = self.api("get", "/kitchen-notes/", token=tok)
                self.assertEqual(res.status_code, 200)
                self.assertEqual([n["text"] for n in res.json()["data"]], ["No onion"])
                for method, path, body in (
                    ("post", "/kitchen-notes/", {"text": "X"}),
                    ("patch", f"/kitchen-notes/{note['id']}/", {"text": "Y"}),
                    ("delete", f"/kitchen-notes/{note['id']}/", None),
                ):
                    res = self.api(method, path, body, token=tok)
                    self.assertEqual(res.status_code, 403, f"{role} {method} {path}")
                    self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        mgr = _token(self.tenant, User.Role.MANAGER, login="nmgr")
        self.assertEqual(self.api("post", "/kitchen-notes/", {"text": "Mgr note"}, token=mgr).status_code, 201)
        self.assertEqual(
            KitchenNote.objects.for_tenant(self.tenant).filter(is_active=True).count(), 2
        )


class KitchenNoteCrossTenantTests(_Shop):
    def test_other_shops_ids_are_404_and_untouched(self):
        theirs = create_kitchen_note(tenant=self.other, text="Theirs", category_ids=[self.their_drinks.id])
        for method, path, body in (
            ("patch", f"/kitchen-notes/{theirs.id}/", {"text": "Hacked"}),
            ("delete", f"/kitchen-notes/{theirs.id}/", None),
        ):
            with self.subTest(method=method):
                res = self.api(method, path, body)
                self.assertEqual(res.status_code, 404, res.content)
        theirs.refresh_from_db()
        self.assertEqual((theirs.text, theirs.is_active), ("Theirs", True))
        self.assertEqual(self.api("get", "/kitchen-notes/?include_inactive=1").json()["data"], [])
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action__startswith="catalog.kitchen_note").exists())

    def test_token_of_other_shop_is_tenant_mismatch(self):
        res = self.api("get", "/kitchen-notes/", token=self.other_token)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "tenant_mismatch")


class DemoSeedKitchenNotesTests(TestCase):
    def test_bootstrap_pos_demo_kitchen_notes_idempotent(self):
        out = StringIO()
        call_command("bootstrap_pos_demo", stdout=out)
        self.assertIn("kitchen_notes_added=7", out.getvalue())
        tenant = Tenant.objects.get(slug="democafe")
        notes = {
            n.text: n for n in KitchenNote.objects.for_tenant(tenant).prefetch_related("categories")
        }
        self.assertEqual(
            list(KitchenNote.objects.for_tenant(tenant).order_by("sort_order").values_list("text", flat=True)),
            ["Less spicy", "Extra spicy", "No onion", "No coconut", "Parcel", "No ice", "Less sugar"],
        )
        for text in ("Less spicy", "Extra spicy", "No onion", "No coconut", "Parcel"):
            self.assertEqual(list(notes[text].categories.all()), [], text)
        for text in ("No ice", "Less sugar"):
            self.assertEqual(
                sorted(c.slug for c in notes[text].categories.all()), ["beverages", "desserts"], text
            )
        # a shop edit (removal, re-scope) survives a re-run; nothing is duplicated
        notes["Parcel"].is_active = False
        notes["Parcel"].save(update_fields=["is_active"])
        KitchenNoteCategory.objects.filter(note=notes["No ice"]).delete()
        again = StringIO()
        call_command("bootstrap_pos_demo", stdout=again)
        call_command("bootstrap_pos_demo", stdout=StringIO())
        self.assertIn("kitchen_notes_added=0", again.getvalue())
        self.assertEqual(KitchenNote.objects.for_tenant(tenant).count(), 7)
        self.assertFalse(KitchenNote.objects.for_tenant(tenant).get(text="Parcel").is_active)
        self.assertFalse(KitchenNoteCategory.objects.filter(note=notes["No ice"]).exists())

    def test_seed_matches_renamed_or_hand_made_categories(self):
        from apps.core.demo_seed import seed_demo_kitchen_notes

        tenant = provision_trial_tenant(
            slug="seednotes", name="Seed Notes", owner_email="owner@seednotes.test", password="pass12345"
        )
        # renamed category keeps its slug; a hand-made "DESSERTS" has another slug
        Category.objects.for_tenant(tenant).filter(slug="beverages").update(name="Drinks")
        Category.objects.for_tenant(tenant).filter(slug="desserts").update(slug="sweet-things", name="DESSERTS")
        self.assertEqual(seed_demo_kitchen_notes(tenant)["kitchen_notes_added"], 7)
        ice = KitchenNote.objects.for_tenant(tenant).get(text="No ice")
        self.assertEqual(sorted(c.name for c in ice.categories.all()), ["DESSERTS", "Drinks"])
        self.assertEqual(seed_demo_kitchen_notes(tenant)["kitchen_notes_added"], 0)
