"""Line kitchen notes — docs/v2/types/kitchen-notes.md § Line note / Kitchen.

Add-line normalisation + 80-char cut, ``POST /orders/lines/<id>/note/`` (pending only),
KOT / ADD-ON / CANCEL / move-slip payloads.
"""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.services import close_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.models import KITCHEN_NOTE_MAX, Order, OrderLine
from apps.orders.services import (
    LINE_NOTE_FIRED_MSG,
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
    normalize_kitchen_note,
    send_to_kitchen,
    set_line_kitchen_note,
    void_order_line,
)
from apps.orders.table_moves import merge_orders, move_order_table
from apps.printjobs.models import PrintJob
from apps.tables.services import create_table

NOTE_80 = "Less spicy, No onion, No coconut, Extra spicy · for the kid at the window seat 2"
assert len(NOTE_80) == 80, len(NOTE_80)


class NormaliseTests(TestCase):
    def test_trim_collapse_and_cut(self):
        self.assertEqual(normalize_kitchen_note(None), "")
        self.assertEqual(normalize_kitchen_note("   "), "")
        self.assertEqual(
            normalize_kitchen_note("  Less spicy,\n\tNo   onion  · for kid  "),
            "Less spicy, No onion · for kid",
        )
        self.assertEqual(normalize_kitchen_note(NOTE_80), NOTE_80)
        self.assertEqual(normalize_kitchen_note(NOTE_80 + "XYZ"), NOTE_80)
        self.assertEqual(len(normalize_kitchen_note("a" * 300)), KITCHEN_NOTE_MAX)
        # a cut that lands on a space leaves no trailing blank
        self.assertEqual(normalize_kitchen_note("b" * 79 + " cdef"), "b" * 79)


class _NoteShop(TestCase):
    slug = "notesord"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug, name="Notes Ord", owner_email=f"owner@{cls.slug}.test", password="pass12345"
        )
        cls.other = provision_trial_tenant(
            slug=f"{cls.slug}2", name="Other", owner_email=f"owner@{cls.slug}2.test", password="pass12345"
        )
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        cls.token = Token.objects.get_or_create(user=cls.owner)[0].key
        cls.other_token = Token.objects.get_or_create(
            user=User.objects.get(email=f"owner@{cls.slug}2.test")
        )[0].key
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")
        cls.their_biryani = MenuItem.objects.for_tenant(cls.other).get(slug="chicken-biryani")

    def setUp(self):
        self.client = APIClient()

    def _role_token(self, role):
        user = User.objects.create_user(
            tenant=self.tenant, login_name=f"note-{role}", password="pass12345", role=role
        )
        return Token.objects.get_or_create(user=user)[0].key

    def post(self, path, body, *, token=None, slug=None, **headers):
        return self.client.post(
            f"/api/v1/orders/{path}", body, format="json",
            HTTP_X_TENANT_SLUG=slug or self.slug, HTTP_AUTHORIZATION=f"Token {token or self.token}",
            **headers,
        )

    def order_with_line(self, note="", table_label="T1"):
        order = create_order(tenant=self.tenant, table_label=table_label)
        line = add_order_line(
            tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1"),
            kitchen_note=note,
        )
        return order, line

    def note(self, line, text, **kw):
        return self.post(f"lines/{line.id}/note/", {"kitchen_note": text}, **kw)

    def kots(self):
        return list(
            PrintJob.objects.for_tenant(self.tenant)
            .filter(kind=PrintJob.Kind.KOT)
            .order_by("created_at")
        )


class AddLineNoteTests(_NoteShop):
    def test_add_line_normalises_and_cuts_at_80(self):
        order = create_order(tenant=self.tenant, table_label="T2")
        res = self.post(f"{order.id}/lines/", {
            "menu_item_id": str(self.biryani.id),
            "kitchen_note": "  Less   spicy,  No onion \n· for kid  ",
        })
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["lines"][0]["kitchen_note"], "Less spicy, No onion · for kid")
        res = self.post(f"{order.id}/lines/", {
            "menu_item_id": str(self.biryani.id), "kitchen_note": NOTE_80 + " and more words",
        })
        self.assertEqual(res.status_code, 200, res.content)  # cut, not refused (offline replays)
        self.assertEqual(res.json()["data"]["lines"][1]["kitchen_note"], NOTE_80)
        # 41..80 chars used to be refused (max 40) — now kept whole
        res = self.post(f"{order.id}/lines/", {"menu_item_id": str(self.biryani.id), "kitchen_note": "x" * 61})
        self.assertEqual(res.json()["data"]["lines"][2]["kitchen_note"], "x" * 61)
        # raw input beyond the column size is refused
        res = self.post(f"{order.id}/lines/", {"menu_item_id": str(self.biryani.id), "kitchen_note": "y" * 256})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(OrderLine.objects.filter(order=order).count(), 3)

    def test_service_cut(self):
        _, line = self.order_with_line(note="z" * 120)
        self.assertEqual(line.kitchen_note, "z" * 80)


class LineNoteEndpointTests(_NoteShop):
    def test_edit_pending_line_note(self):
        order, line = self.order_with_line(note="Less spicy")
        res = self.note(line, "  Less spicy,   No onion · for kid ")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["id"], str(order.id))  # the whole order, like other line edits
        self.assertEqual(data["lines"][0]["kitchen_note"], "Less spicy, No onion · for kid")
        line.refresh_from_db()
        self.assertEqual(line.kitchen_note, "Less spicy, No onion · for kid")
        self.assertEqual(line.status, OrderLine.Status.PENDING)
        # 80 cut; "" clears
        self.assertEqual(self.note(line, NOTE_80 + "!!!").json()["data"]["lines"][0]["kitchen_note"], NOTE_80)
        self.assertEqual(self.note(line, "").json()["data"]["lines"][0]["kitchen_note"], "")
        # not audited (no money, no kitchen effect)
        self.assertFalse(
            AuditLog.objects.filter(tenant=self.tenant, object_id=str(line.id)).exists()
        )
        # no KOT until the line is sent; then the edited note is on it
        self.assertEqual(self.kots(), [])
        self.note(line, "No onion")
        send_to_kitchen(tenant=self.tenant, order=order)
        (kot,) = self.kots()
        self.assertEqual(kot.payload["lines"][0]["kitchen_note"], "No onion")

    def test_fired_line_is_refused_with_contract_message(self):
        order, line = self.order_with_line(note="Less spicy")
        send_to_kitchen(tenant=self.tenant, order=order)
        for status in (OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED):
            OrderLine.objects.filter(pk=line.pk).update(status=status)
            with self.subTest(status=status):
                res = self.note(line, "No onion")
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
                self.assertEqual(
                    res.json()["error"]["message"],
                    "Already sent to the kitchen — tell the kitchen or void and re-add.",
                )
        self.assertEqual(LINE_NOTE_FIRED_MSG, "Already sent to the kitchen — tell the kitchen or void and re-add.")
        line.refresh_from_db()
        self.assertEqual(line.kitchen_note, "Less spicy")

    def test_void_line_and_closed_orders_are_refused(self):
        order, line = self.order_with_line()
        keep = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani)
        void_order_line(tenant=self.tenant, line=line, reason="Wrong item")
        res = self.note(line, "No onion")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["message"], "This item is void.")
        # cancelled order
        cancel_order(tenant=self.tenant, order=order, reason="Guest left")
        res = self.note(keep, "No onion")
        self.assertEqual(res.status_code, 400)
        self.assertIn(f"{order.number} is cancelled", res.json()["error"]["message"])
        # billed (pay-first: bill closed before the line was sent)
        paid, pending = self.order_with_line(table_label="T3")
        create_invoice_from_order(tenant=self.tenant, order=paid)
        paid.refresh_from_db()
        inv = paid.invoice
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        paid.refresh_from_db()
        self.assertEqual(paid.status, Order.Status.BILLED)
        res = self.note(pending, "No onion")
        self.assertEqual(res.status_code, 400)
        self.assertIn(f"{paid.number} is billed", res.json()["error"]["message"])

    def test_line_merged_onto_another_ticket_follows_it(self):
        t1 = create_table(tenant=self.tenant, code="N1", name="N1", capacity=2)
        t2 = create_table(tenant=self.tenant, code="N2", name="N2", capacity=2)
        source = create_order(tenant=self.tenant, table=t1)
        line = add_order_line(tenant=self.tenant, order=source, menu_item=self.biryani)
        target = create_order(tenant=self.tenant, table=t2)
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        res = self.note(line, "Parcel")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["id"], str(target.id))
        line.refresh_from_db()
        self.assertEqual((line.order_id, line.kitchen_note), (target.id, "Parcel"))

    def test_idempotent_replay(self):
        _, line = self.order_with_line()
        key = {"HTTP_IDEMPOTENCY_KEY": "note-replay-1"}
        first = self.note(line, "No onion", **key)
        self.assertEqual(first.status_code, 200)
        # someone edits it meanwhile; the replay must not re-apply the old note
        set_line_kitchen_note(tenant=self.tenant, line=line, kitchen_note="Less spicy")
        again = self.note(line, "No onion", **key)
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["meta"]["replayed"])
        self.assertEqual(again.json()["data"], first.json()["data"])
        line.refresh_from_db()
        self.assertEqual(line.kitchen_note, "Less spicy")
        # same key, different body → conflict
        clash = self.note(line, "Parcel", **key)
        self.assertEqual(clash.status_code, 409)
        self.assertEqual(clash.json()["error"]["code"], "idempotency_conflict")

    def test_cross_tenant_line_is_404(self):
        order = create_order(tenant=self.other, table_label="T1")
        theirs = add_order_line(tenant=self.other, order=order, menu_item=self.their_biryani, kitchen_note="Secret")
        res = self.note(theirs, "Hacked")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json()["error"]["code"], "not_found")
        # own token with the other shop's slug
        res = self.note(theirs, "Hacked", slug=f"{self.slug}2")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "tenant_mismatch")
        theirs.refresh_from_db()
        self.assertEqual(theirs.kitchen_note, "Secret")
        with self.assertRaises(ValueError):
            set_line_kitchen_note(tenant=self.tenant, line=theirs, kitchen_note="Hacked")

    def test_roles_and_validation(self):
        _, line = self.order_with_line()
        for role in (User.Role.CASHIER, User.Role.WAITER, User.Role.MANAGER):
            with self.subTest(role=role):
                tok = self._role_token(role)
                self.assertEqual(self.note(line, f"by {role}", token=tok).status_code, 200)
        cook = self._role_token(User.Role.KITCHEN)
        res = self.note(line, "from kitchen", token=cook)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        res = self.post(f"lines/{line.id}/note/", {})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assertIn("kitchen_note", res.json()["error"]["message"])
        self.assertEqual(self.note(line, "q" * 256).status_code, 400)
        line.refresh_from_db()
        self.assertEqual(line.kitchen_note, f"by {User.Role.MANAGER}")


class KotNotePayloadTests(_NoteShop):
    def test_kot_addon_cancel_and_move_carry_80_chars(self):
        table = create_table(tenant=self.tenant, code="K1", name="K1", capacity=4)
        order = create_order(tenant=self.tenant, table=table)
        first = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, kitchen_note=NOTE_80)
        send_to_kitchen(tenant=self.tenant, order=order)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, kitchen_note="x" * 79 + "yz")
        send_to_kitchen(tenant=self.tenant, order=order)
        first.refresh_from_db()
        void_order_line(tenant=self.tenant, line=first, reason="Guest changed mind", approved_by=self.owner)
        new, addon, cancel = [j.payload for j in self.kots()]
        self.assertEqual((new["kot_type"], addon["kot_type"], cancel["kot_type"]), ("new", "addon", "cancel"))
        self.assertEqual(new["lines"][0]["kitchen_note"], NOTE_80)
        self.assertEqual(addon["lines"][0]["kitchen_note"], "x" * 79 + "y")  # cut at 80
        self.assertEqual(cancel["lines"][0]["kitchen_note"], NOTE_80)
        # table move slip names the note too (kot_move, agent 0.5.0)
        other = create_table(tenant=self.tenant, code="K2", name="K2", capacity=4)
        move_order_table(tenant=self.tenant, order=order, table=other)
        (move,) = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT_MOVE)
        self.assertEqual([ln["kitchen_note"] for ln in move.payload["lines"]], ["x" * 79 + "y"])

    def test_legacy_long_note_in_db_is_cut_on_the_kot(self):
        order, line = self.order_with_line()
        OrderLine.objects.filter(pk=line.pk).update(kitchen_note="w" * 200)  # column is 255
        send_to_kitchen(tenant=self.tenant, order=order)
        (kot,) = self.kots()
        self.assertEqual(kot.payload["lines"][0]["kitchen_note"], "w" * 80)

    def test_kds_shows_the_note(self):
        order, line = self.order_with_line(note=NOTE_80)
        send_to_kitchen(tenant=self.tenant, order=order)
        res = self.client.get(
            "/api/v1/orders/kds/", HTTP_X_TENANT_SLUG=self.slug, HTTP_AUTHORIZATION=f"Token {self.token}"
        )
        row = next(o for o in res.json()["data"] if o["id"] == str(order.id))
        self.assertEqual(row["lines"][0]["kitchen_note"], NOTE_80)
