"""Edit items on a printed bill: ``POST /api/v1/orders/<id>/quick-edit/`` —
docs/v2/types/quick-bill.md § Edit items on a printed bill.

One call adds (quick-add's steps) and takes off (quick-remove's steps) on the order's one open
bill, in one transaction: a missing manager approval rolls the adds back too. New rows count as
staying, one updated pre-bill prints at the end, and each part keeps its kitchen slip and audit
row.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.test import TestCase

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, InvoiceLine
from apps.orders.models import Order, OrderLine
from apps.orders.tests.test_quick_remove import QuickRemoveFixture
from apps.printjobs.models import PrintJob

D = Decimal


class QuickEditFixture(QuickRemoveFixture):
    def quick_edit(
        self, order_id, *, add=None, remove=None, reason="Wrong item", user=None, expect=200,
        token=None, headers=None, **body,
    ):
        headers = dict(headers or {})
        if token:
            headers["HTTP_X_MANAGER_APPROVAL"] = token
        payload = dict(body)
        if add is not None:
            payload["add"] = add
        if remove is not None:
            payload["remove"] = [
                {"invoice_line_id": str(line.id), "quantity": str(qty)} for line, qty in remove
            ]
        if reason is not None:
            payload["reason"] = reason
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/orders/{order_id}/quick-edit/", payload, format="json", **headers
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def puffs(self, quantity="1") -> list:
        return [{"menu_item_id": str(self.puff.id), "quantity": quantity}]

    def edit_snapshot(self, order_id) -> tuple:
        """What a refused edit must leave untouched (both halves)."""
        return (
            self.remove_snapshot(order_id),
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.add_items").count(),
        )

    def audit(self, action) -> AuditLog:
        return AuditLog.objects.get(tenant=self.tenant, action=action)

    def assert_code(self, res, status_code, code):
        self.assertEqual(res.status_code, status_code, res.content)
        self.assertEqual(res.data["error"]["code"], code)


class QuickEditTests(QuickEditFixture, TestCase):
    slug = "qedit"

    def test_add_only_needs_no_pin_and_prints_one_updated_pre_bill(self):
        order_id, inv = self.printed_bill()  # 3 tea + 1 puff = 67.00, pre-bill printed
        res = self.quick_edit(order_id, add=self.puffs(), reason=None)
        invoice = res.data["data"]["invoice"]
        # Same open bill: 3 tea + 2 puff = 36 + 1.80 + 50 + 9.00 = 96.80 → 97.00.
        self.assertEqual((invoice["id"], invoice["status"]), (str(inv.id), Invoice.Status.OPEN))
        self.assertEqual((invoice["total"], invoice["amount_due"]), ("97.00", "97.00"))
        self.assertEqual(len(res.data["data"]["order"]["lines"]), 3)
        _first, updated = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual(updated.payload["total"], "97.00")
        self.assertIs(updated.payload["is_provisional"], True)
        self.assertEqual(res.data["meta"]["pre_bill_job_id"], str(updated.id))
        row = self.audit("invoice.add_items")
        self.assertEqual((row.payload["total_before"], row.payload["total_after"]), ("67.00", "97.00"))
        self.assertFalse(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.remove_items").exists()
        )

    def test_remove_only_cashier_needs_a_pin_and_403_saves_nothing(self):
        order_id, inv = self.printed_bill()
        puff = self.bill_line(inv, self.puff)
        before = self.edit_snapshot(order_id)
        res = self.quick_edit(order_id, remove=[(puff, 1)], expect=403)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        self.assertEqual(res.data["error"]["details"]["action"], "remove_bill_items")
        self.assertEqual(self.edit_snapshot(order_id), before)

        res = self.quick_edit(order_id, remove=[(puff, 1)], token=self.token(inv, "25.00"))
        self.assertEqual(res.data["data"]["invoice"]["total"], "38.00")
        self.assertEqual(self.jobs(PrintJob.Kind.BILL)[-1].payload["total"], "38.00")
        row = self.audit("invoice.remove_items")
        self.assertEqual(row.payload["approved_by"], str(self.owner.id))
        self.assertEqual(row.payload["removed_value"], "25.00")
        self.assertFalse(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.add_items").exists()
        )

    def test_add_and_remove_in_one_call(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        # No approval: the removal's 403 rolls the adds back too.
        before = self.edit_snapshot(order_id)
        res = self.quick_edit(order_id, add=self.puffs(), remove=[(tea, 1)], expect=403)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        self.assertEqual(self.edit_snapshot(order_id), before)

        # The token covers the removed value only (1 tea = 12.00), not the net change.
        res = self.quick_edit(
            order_id, add=self.puffs(), remove=[(tea, 1)], reason="Guest swapped",
            token=self.token(inv, "12.00"),
        )
        invoice = res.data["data"]["invoice"]
        # 2 tea + 2 puff = 24 + 1.20 + 50 + 9.00 = 84.20 → 84.00.
        self.assertEqual((invoice["id"], invoice["total"]), (str(inv.id), "84.00"))
        self.assertEqual(Invoice.objects.for_tenant(self.tenant).count(), 1)
        tea.refresh_from_db()
        self.assertEqual((tea.quantity, tea.order_line.quantity), (D("2"), D("2")))
        # One updated pre-bill with the final total.
        first, updated = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual((first.payload["total"], updated.payload["total"]), ("67.00", "84.00"))
        # Both audit rows: the add's total_after is the total before the removal.
        added = self.audit("invoice.add_items")
        self.assertEqual(
            (added.payload["total_before"], added.payload["total_after"]), ("67.00", "97.00")
        )
        removed = self.audit("invoice.remove_items")
        self.assertEqual(
            (
                removed.payload["total_before"], removed.payload["total_after"],
                removed.payload["removed_value"], removed.payload["reason"],
                removed.payload["approved_by"],
            ),
            ("97.00", "84.00", "12.00", "Guest swapped", str(self.owner.id)),
        )
        self.assertEqual((added.actor_id, removed.actor_id), (self.cashier.id, self.cashier.id))
        # Pay the returned amount due.
        settled = self.settle(inv.id, {"method": "cash", "expected_due": invoice["amount_due"]})
        self.assertEqual(settled.data["data"]["amount_paid"], "84.00")

    def test_a_manager_approves_themselves(self):
        order_id, inv = self.printed_bill()
        self.quick_edit(
            order_id, add=self.puffs(), remove=[(self.bill_line(inv, self.tea), 1)],
            user=self.owner,
        )
        self.assertEqual(self.audit("invoice.remove_items").payload["approved_by"], str(self.owner.id))

    def test_pin_switch_off_cashier_removes_without_a_token(self):
        self.set_flags(manager_pin_required=False)
        order_id, inv = self.printed_bill()
        res = self.quick_edit(order_id, remove=[(self.bill_line(inv, self.puff), 1)])
        self.assertEqual(res.data["data"]["invoice"]["total"], "38.00")
        self.assertEqual(
            self.audit("invoice.remove_items").payload["approved_by"], str(self.cashier.id)
        )

    def test_swapping_every_old_row_for_new_ones_is_allowed(self):
        order_id, inv = self.printed_bill()
        tea, puff = self.bill_line(inv, self.tea), self.bill_line(inv, self.puff)
        old_order_lines = (tea.order_line_id, puff.order_line_id)
        res = self.quick_edit(
            order_id, add=self.puffs("2"), remove=[(tea, 3), (puff, 1)], user=self.owner
        )
        invoice = res.data["data"]["invoice"]
        # Only the new row: 2 puff = 50 + 9.00 = 59.00.
        self.assertEqual(invoice["id"], str(inv.id))
        self.assertEqual(
            [(ln["name_snapshot"], ln["quantity"]) for ln in invoice["lines"]],
            [("QB Puff", "2.000")],
        )
        self.assertEqual(invoice["total"], "59.00")
        self.assertEqual(
            set(OrderLine.objects.filter(pk__in=old_order_lines).values_list("status", flat=True)),
            {OrderLine.Status.VOID},
        )
        new_line = OrderLine.objects.get(order_id=order_id, menu_item=self.puff, quantity=D("2"))
        self.assertEqual(new_line.invoice_id, inv.id)

    def test_nothing_left_is_bill_would_be_empty(self):
        order_id, inv = self.printed_bill()
        before = self.edit_snapshot(order_id)
        res = self.quick_edit(
            order_id,
            remove=[(self.bill_line(inv, self.tea), 3), (self.bill_line(inv, self.puff), 1)],
            user=self.owner,
            expect=None,
        )
        self.assert_code(res, 400, "bill_would_be_empty")
        self.assertEqual(
            res.data["error"]["message"],
            "That takes every item off the bill. To cancel the whole bill, open the ticket and "
            "cancel the order.",
        )
        self.assertEqual(self.edit_snapshot(order_id), before)

    def test_kitchen_gets_an_add_on_kot_and_a_cancel_kot(self):
        self.set_flags(print_kot_on_send=True)
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        self.assertEqual(tea.order_line.status, OrderLine.Status.PREPARING)
        self.quick_edit(
            order_id,
            add=[{"menu_item_id": str(self.puff.id), "quantity": "1", "kitchen_note": "extra hot"}],
            remove=[(tea, 2)],
            reason="Guest changed mind",
            user=self.owner,
        )
        kots = {job.payload["kot_type"]: job for job in self.jobs(PrintJob.Kind.KOT)}
        self.assertEqual(sorted(kots), ["addon", "cancel", "new"])
        self.assertEqual(
            [(ln["name"], ln["quantity"], ln["kitchen_note"]) for ln in kots["addon"].payload["lines"]],
            [("QB Puff", "1", "extra hot")],
        )
        self.assertEqual(kots["cancel"].payload["reason"], "Guest changed mind")
        self.assertEqual(
            [(ln["name"], ln["quantity"], ln["cancelled"]) for ln in kots["cancel"].payload["lines"]],
            [("QB Tea", "2", True)],
        )
        new_line = OrderLine.objects.get(order_id=order_id, menu_item=self.puff, kitchen_note="extra hot")
        self.assertEqual(new_line.status, OrderLine.Status.PREPARING)

    def test_print_pre_bill_false_prints_nothing(self):
        order_id, inv = self.printed_bill()
        res = self.quick_edit(
            order_id, add=self.puffs(), remove=[(self.bill_line(inv, self.tea), 1)],
            user=self.owner, print_pre_bill=False,
        )
        self.assertEqual(res.data["data"]["invoice"]["total"], "84.00")
        self.assertEqual(len(self.jobs(PrintJob.Kind.BILL)), 1)  # only the first pre-bill
        self.assertIsNone(res.data["meta"]["pre_bill_job_id"])
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))

    def test_idempotency_key_replay_edits_once(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        key = {"HTTP_IDEMPOTENCY_KEY": f"qe-{uuid.uuid4()}"}
        first = self.quick_edit(
            order_id, add=self.puffs(), remove=[(tea, 1)], user=self.owner, headers=key
        )
        before = self.edit_snapshot(order_id)
        again = self.quick_edit(
            order_id, add=self.puffs(), remove=[(tea, 1)], user=self.owner, headers=key
        )
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertEqual(
            again.data["data"]["invoice"]["total"], first.data["data"]["invoice"]["total"]
        )
        self.assertEqual(self.edit_snapshot(order_id), before)


class QuickEditRefusedTests(QuickEditFixture, TestCase):
    slug = "qeditno"

    def test_validation(self):
        order_id, inv = self.printed_bill()
        tea = {"invoice_line_id": str(self.bill_line(inv, self.tea).id), "quantity": "1"}
        cases = (
            ({}, "Add or take off at least one item.", None),
            ({"add": [], "remove": [], "reason": "Wrong item"}, "Add or take off at least one item.", None),
            ({"remove": [tea]}, "Say why the items come off.", "reason"),
            ({"remove": [tea], "reason": "   "}, "Say why the items come off.", "reason"),
            ({"remove": [tea], "reason": " ok "}, "Reason must be at least 3 characters.", "reason"),
            ({"remove": [tea, tea], "reason": "Wrong item"}, "Each item can be picked only once.", "remove"),
            ({"remove": [{**tea, "quantity": "0"}], "reason": "Wrong item"},
             "Quantity must be more than 0.", "remove"),
            ({"add": [{"menu_item_id": str(self.tea.id), "quantity": "0"}]},
             "Quantity must be more than 0.", "add"),
        )
        before = self.edit_snapshot(order_id)
        for body, message, key in cases:
            with self.subTest(body=body):
                res = self.client_for(self.owner).post(
                    f"/api/v1/orders/{order_id}/quick-edit/", body, format="json"
                )
                self.assert_code(res, 400, "validation_error")
                self.assertEqual(res.data["error"]["message"], message)
                if key:
                    self.assertIn(key, res.data["error"]["details"])
        self.assertEqual(self.edit_snapshot(order_id), before)

    def test_unknown_menu_item_is_404_and_saves_nothing(self):
        order_id, inv = self.printed_bill()
        before = self.edit_snapshot(order_id)
        res = self.quick_edit(
            order_id,
            add=[{"menu_item_id": str(uuid.uuid4()), "quantity": "1"}],
            remove=[(self.bill_line(inv, self.tea), 1)],
            user=self.owner,
            expect=None,
        )
        self.assert_code(res, 404, "not_found")
        self.assertEqual(self.edit_snapshot(order_id), before)

    def test_stale_row_is_bill_changed_and_rolls_back_the_adds(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        before = self.edit_snapshot(order_id)
        res = self.quick_edit(
            order_id, add=self.puffs(), remove=[(tea, 4)], user=self.owner, expect=None
        )
        self.assert_code(res, 409, "bill_changed")
        self.assertEqual(self.edit_snapshot(order_id), before)

    def test_paid_bill_is_bill_not_open(self):
        order_id, inv = self.printed_bill()
        self.settle(inv.id, {"method": "cash"})
        res = self.quick_edit(order_id, add=self.puffs(), user=self.owner, expect=None)
        self.assert_code(res, 409, "bill_not_open")

    def test_billing_rights(self):
        order_id, inv = self.printed_bill()
        self.set_flags(waiters_can_bill=False)
        res = self.quick_edit(order_id, add=self.puffs(), user=self.waiter, expect=None)
        self.assert_code(res, 403, "bill_forbidden")

    def test_other_shops_order_is_404(self):
        theirs = self.client_for(self.other["cashier"]).post(
            "/api/v1/orders/quick-sale/",
            {"action": "bill", "lines": [{"menu_item_id": str(self.other["tea"].id), "quantity": "2"}]},
            format="json",
        ).data["data"]
        their_line = InvoiceLine.objects.get(invoice_id=theirs["invoice"]["id"])
        res = self.quick_edit(
            theirs["order"]["id"], add=self.puffs(), remove=[(their_line, 1)], user=self.owner,
            expect=None,
        )
        self.assert_code(res, 404, "not_found")
        their_line.refresh_from_db()
        self.assertEqual(their_line.quantity, D("2"))
        self.assertEqual(
            OrderLine.objects.filter(order_id=theirs["order"]["id"]).count(), 1
        )
        self.assertEqual(Order.objects.get(pk=theirs["order"]["id"]).tenant_id, self.other["tenant"].id)
