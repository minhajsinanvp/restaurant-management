"""Remove items from a printed bill: ``POST /api/v1/orders/<id>/quick-remove/`` —
docs/v2/types/quick-bill.md § Remove items from a printed bill.

Rows come off the order's one open bill and its order lines in one transaction; a cashier needs
a manager approval (``remove_bill_items``, bound to the bill + removed value) unless the shop
turned the PIN off; the kitchen gets a CANCEL KOT for what it already had; an updated pre-bill
prints unless ``print_pre_bill`` is false.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, InvoiceLine
from apps.billing.services import discard_open_invoice, record_payment
from apps.core.approvals import Approval, issue_approval
from apps.orders.models import Order, OrderLine
from apps.orders.services import add_order_line, create_invoice_from_order, create_order
from apps.orders.tests.test_quick_add import QuickAddFixture
from apps.printjobs.models import PrintJob

D = Decimal


class QuickRemoveFixture(QuickAddFixture):
    def setUp(self):
        super().setUp()
        cache.clear()  # approval tokens

    def bill_line(self, inv, item) -> InvoiceLine:
        return InvoiceLine.objects.get(invoice=inv, menu_item=item)

    def token(self, inv, amount, *, action=Approval.REMOVE_BILL_ITEMS, user=None, object_id=None):
        return issue_approval(
            tenant=self.tenant,
            approver=self.owner,
            action=action,
            requested_by=user or self.cashier,
            object_type="Invoice",
            object_id=str(object_id or inv.id),
            amount=D(amount),
        )

    def quick_remove(
        self, order_id, rows, *, reason="Wrong item", user=None, expect=200, token=None,
        headers=None, **body,
    ):
        headers = dict(headers or {})
        if token:
            headers["HTTP_X_MANAGER_APPROVAL"] = token
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/orders/{order_id}/quick-remove/",
            {
                "lines": [
                    {"invoice_line_id": str(line.id), "quantity": str(qty)} for line, qty in rows
                ],
                "reason": reason,
                **body,
            },
            format="json",
            **headers,
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def remove_snapshot(self, order_id) -> tuple:
        """What a refused removal must leave untouched."""
        return (
            list(
                OrderLine.objects.for_tenant(self.tenant)
                .filter(order_id=order_id)
                .order_by("id")
                .values_list("id", "quantity", "status", "invoice_id")
            ),
            list(
                InvoiceLine.objects.for_tenant(self.tenant)
                .order_by("id")
                .values_list("id", "quantity", "line_total")
            ),
            list(Invoice.objects.for_tenant(self.tenant).values_list("id", "total", "status")),
            PrintJob.objects.for_tenant(self.tenant).count(),
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.remove_items").count(),
        )


class QuickRemoveTests(QuickRemoveFixture, TestCase):
    slug = "qrem"

    def test_cashier_removes_a_whole_row_with_a_manager_approval_then_settles(self):
        order_id, inv = self.printed_bill()  # 3 tea + 1 puff = 67.00, pre-bill printed
        puff = self.bill_line(inv, self.puff)
        puff_ol = puff.order_line

        # No approval yet: 403 and nothing changes.
        before = self.remove_snapshot(order_id)
        res = self.quick_remove(order_id, [(puff, 1)], expect=403)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")
        self.assertEqual(self.remove_snapshot(order_id), before)

        res = self.quick_remove(order_id, [(puff, 1)], token=self.token(inv, "25.00"))
        invoice = res.data["data"]["invoice"]
        # Same open bill, recalculated: 3 tea = 36 + 1.80 = 37.80 → 38.00.
        self.assertEqual(invoice["id"], str(inv.id))
        self.assertEqual(invoice["status"], Invoice.Status.OPEN)
        self.assertEqual((invoice["total"], invoice["amount_due"]), ("38.00", "38.00"))
        self.assertEqual([ln["name_snapshot"] for ln in invoice["lines"]], ["QB Tea"])
        self.assertFalse(InvoiceLine.objects.filter(pk=puff.pk).exists())
        # The order line is void, with the reason, off the bill.
        puff_ol.refresh_from_db()
        self.assertEqual(
            (puff_ol.status, puff_ol.void_reason, puff_ol.invoice_id),
            (OrderLine.Status.VOID, "Wrong item", None),
        )
        order_lines = {ln["id"]: ln for ln in res.data["data"]["order"]["lines"]}
        self.assertEqual(order_lines[str(puff_ol.id)]["status"], OrderLine.Status.VOID)
        # Updated pre-bill with the new total, marked once the print app printed it. No
        # kitchen in this shop: no KOT.
        _first, updated = self.jobs(PrintJob.Kind.BILL)
        self.assertEqual(updated.payload["total"], "38.00")
        self.assertIs(updated.payload["is_provisional"], True)
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        self.app_prints_pre_bills()
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("38.00"))
        self.assertEqual(self.jobs(PrintJob.Kind.KOT), [])
        # Audit: who, who approved, what came off.
        row = AuditLog.objects.get(tenant=self.tenant, action="invoice.remove_items")
        self.assertEqual((row.object_id, row.actor_id), (str(inv.id), self.cashier.id))
        self.assertEqual(
            row.payload,
            {
                "order_id": order_id,
                "reason": "Wrong item",
                "lines": [
                    {
                        "invoice_line_id": str(puff.id),
                        "order_line_id": str(puff_ol.id),
                        "name": "QB Puff",
                        "quantity_before": "1.000",
                        "quantity_removed": "1.000",
                        "was_status": OrderLine.Status.PENDING,
                    }
                ],
                "removed_value": "25.00",
                "total_before": "67.00",
                "total_after": "38.00",
                "approved_by": str(self.owner.id),
            },
        )
        # Pay the new amount due.
        settled = self.settle(inv.id, {"method": "cash", "expected_due": invoice["amount_due"]})
        self.assertEqual(settled.data["data"]["status"], Invoice.Status.CLOSED)
        self.assertEqual(settled.data["data"]["amount_paid"], "38.00")
        self.assertEqual(Order.objects.get(pk=order_id).status, Order.Status.BILLED)

    def test_part_of_a_row_lowers_both_lines(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        res = self.quick_remove(order_id, [(tea, 1)], token=self.token(inv, "12.00"))
        # 2 tea + 1 puff = 24 + 1.20 + 25 + 4.50 = 54.70 → 55.00.
        self.assertEqual(res.data["data"]["invoice"]["total"], "55.00")
        tea.refresh_from_db()
        self.assertEqual((tea.quantity, tea.line_subtotal), (D("2"), D("24.00")))
        tea_ol = tea.order_line
        self.assertEqual(
            (tea_ol.quantity, tea_ol.status, tea_ol.invoice_id),
            (D("2"), OrderLine.Status.PENDING, inv.id),
        )

    def test_a_manager_needs_no_token(self):
        order_id, inv = self.printed_bill()
        self.quick_remove(order_id, [(self.bill_line(inv, self.puff), 1)], user=self.owner)
        row = AuditLog.objects.get(tenant=self.tenant, action="invoice.remove_items")
        self.assertEqual(row.payload["approved_by"], str(self.owner.id))

    def test_shop_pin_switch_off_needs_no_token_and_the_old_skip_list_is_ignored(self):
        order_id, inv = self.printed_bill()
        self.set_flags(manager_pin_required=False)
        self.quick_remove(order_id, [(self.bill_line(inv, self.tea), 1)])
        res = self.quick_remove(order_id, [(self.bill_line(inv, self.tea), 1)])
        self.assertEqual(res.data["data"]["invoice"]["total"], "42.00")  # 12.60 + 29.50
        rows = AuditLog.objects.filter(tenant=self.tenant, action="invoice.remove_items")
        self.assertEqual({r.payload["approved_by"] for r in rows}, {str(self.cashier.id)})
        # Switch on: the skip list of 2026-10-25 … 29 no longer turns this action off
        # (manager-approval.md § Shop setting, 2026-10-30).
        self.set_flags(manager_pin_required=True, manager_pin_skip=["remove_bill_items"])
        res = self.quick_remove(order_id, [(self.bill_line(inv, self.tea), 1)], expect=403)
        self.assertEqual(res.data["error"]["code"], "manager_approval_required")

    def test_token_must_cover_this_bill_and_the_removed_value(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        before = self.remove_snapshot(order_id)
        for token in (
            self.token(inv, "11.99"),  # less than 1 tea
            self.token(inv, "12.00", object_id=uuid.uuid4()),  # another bill
            self.token(inv, "12.00", action=Approval.VOID_LINE),  # another action
            self.token(inv, "12.00", user=self.waiter),  # asked for by someone else
        ):
            res = self.quick_remove(order_id, [(tea, 1)], token=token, expect=403)
            self.assertEqual(res.data["error"]["code"], "manager_approval_required")
            self.assertEqual(self.remove_snapshot(order_id), before)
        token = self.token(inv, "36.00")  # a ceiling: more than needed is fine
        self.quick_remove(order_id, [(tea, 1)], token=token)
        # Single use.
        self.quick_remove(order_id, [(tea, 1)], token=token, expect=403)

    def test_refused_body_keeps_the_token_unused(self):
        order_id, inv = self.printed_bill()
        tea, puff = self.bill_line(inv, self.tea), self.bill_line(inv, self.puff)
        token = self.token(inv, "61.00")
        res = self.quick_remove(order_id, [(tea, 3), (puff, 1)], token=token, expect=400)
        self.assertEqual(res.data["error"]["code"], "bill_would_be_empty")
        self.quick_remove(order_id, [(tea, 3)], token=token)

    def test_kitchen_gets_a_cancel_kot_with_what_came_off(self):
        self.set_flags(print_kot_on_send=True)
        order_id, inv = self.printed_bill()
        tea, puff = self.bill_line(inv, self.tea), self.bill_line(inv, self.puff)
        self.assertEqual(tea.order_line.status, OrderLine.Status.PREPARING)
        self.quick_remove(
            order_id, [(tea, 2), (puff, 1)], reason="Guest changed mind",
            token=self.token(inv, "49.00"),
        )
        _new, cancel = self.jobs(PrintJob.Kind.KOT)
        self.assertEqual(cancel.payload["kot_type"], "cancel")
        self.assertEqual(cancel.payload["reason"], "Guest changed mind")
        self.assertEqual(
            sorted((ln["name"], ln["quantity"], ln["cancelled"]) for ln in cancel.payload["lines"]),
            [("QB Puff", "1", True), ("QB Tea", "2", True)],
        )
        tea.refresh_from_db()
        self.assertEqual((tea.quantity, tea.order_line.quantity), (D("1"), D("1")))
        self.assertEqual(Order.objects.get(pk=order_id).status, Order.Status.IN_KITCHEN)

    def test_pending_rows_print_no_cancel_kot(self):
        self.set_flags(print_kot_on_send=True)
        order = create_order(tenant=self.tenant, table_label="Counter", is_quick_bill=True)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("2"))
        add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("1"))
        create_invoice_from_order(tenant=self.tenant, order=order)  # billed without firing
        inv = Invoice.objects.get(pk=Order.objects.get(pk=order.pk).invoice_id)
        self.quick_remove(order.id, [(self.bill_line(inv, self.puff), 1)], user=self.owner)
        self.assertEqual(self.jobs(PrintJob.Kind.KOT), [])

    def test_print_pre_bill_false_prints_nothing_and_paying_prints_the_tax_invoice(self):
        order_id, inv = self.printed_bill()
        self.set_flags(paid_bill_print="skip_after_pre_bill")
        res = self.quick_remove(
            order_id, [(self.bill_line(inv, self.puff), 1)], user=self.owner, print_pre_bill=False
        )
        self.assertEqual(len(self.jobs(PrintJob.Kind.BILL)), 1)  # only the first pre-bill
        inv.refresh_from_db()
        self.assertEqual(inv.pre_bill_total, D("67.00"))  # the guest's slip no longer matches
        settled = self.settle(inv.id, {"method": "cash", "expected_due": "38.00"})
        self.assertIs(settled.data["meta"].get("bill_print_skipped", False), False)
        self.assertEqual(res.data["data"]["invoice"]["total"], "38.00")

    def test_parcel_bill_keeps_packing_on_what_stays(self):
        self.set_flags(packing_charge_enabled=True)
        order_id, inv = self.printed_bill(is_parcel=True)
        self.assertTrue(inv.packing_applied)
        tea = self.bill_line(inv, self.tea)
        res = self.quick_remove(order_id, [(tea, 3)], user=self.owner)
        invoice = res.data["data"]["invoice"]
        self.assertEqual([ln["name_snapshot"] for ln in invoice["lines"]], ["QB Puff"])
        # Puff 25 + packing 5, taxed like the food at 18%: 35.40 → 35.00.
        self.assertEqual(InvoiceLine.objects.get(invoice=inv).packing_amount, D("5.00"))
        self.assertEqual(invoice["total"], "35.00")

    def test_bill_discount_is_resized(self):
        order_id, inv = self.printed_bill()
        Invoice.objects.filter(pk=inv.pk).update(discount_type="fixed", discount_value=D("40.00"))
        tea = self.bill_line(inv, self.tea)
        res = self.quick_remove(order_id, [(tea, 3)], user=self.owner)
        invoice = res.data["data"]["invoice"]
        # Fixed 40 is capped at the 25.00 left: the bill is 0 + nothing to tax.
        self.assertEqual(invoice["discount_amount"], "25.00")
        self.assertEqual(invoice["total"], "0.00")

    def test_idempotency_key_replay_removes_once(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        key = {"HTTP_IDEMPOTENCY_KEY": f"qr-{uuid.uuid4()}"}
        first = self.quick_remove(order_id, [(tea, 1)], user=self.owner, headers=key)
        again = self.quick_remove(order_id, [(tea, 1)], user=self.owner, headers=key)
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertEqual(again.data["data"]["invoice"]["total"], first.data["data"]["invoice"]["total"])
        tea.refresh_from_db()
        self.assertEqual(tea.quantity, D("2"))

    def test_day_report_counts_a_whole_row_as_a_void(self):
        order_id, inv = self.printed_bill()
        self.quick_remove(order_id, [(self.bill_line(inv, self.puff), 1)], user=self.owner)
        res = self.client_for(self.owner).get("/api/v1/reporting/day/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["voids_count"], 1)


class QuickRemoveRefusedTests(QuickRemoveFixture, TestCase):
    slug = "qremno"

    def assert_code(self, res, status_code, code):
        self.assertEqual(res.status_code, status_code, res.content)
        self.assertEqual(res.data["error"]["code"], code)

    def test_every_item_off_is_bill_would_be_empty(self):
        order_id, inv = self.printed_bill()
        before = self.remove_snapshot(order_id)
        res = self.quick_remove(
            order_id,
            [(self.bill_line(inv, self.tea), 3), (self.bill_line(inv, self.puff), 1)],
            user=self.owner,
            expect=None,
        )
        self.assert_code(res, 400, "bill_would_be_empty")
        self.assertEqual(
            res.data["error"]["message"],
            "That takes every item off the bill. To cancel the whole bill, open the ticket and "
            "cancel the order.",
        )
        self.assertEqual(self.remove_snapshot(order_id), before)

    def test_stale_rows_are_bill_changed(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        _other_order, other_inv = self.printed_bill()
        before = self.remove_snapshot(order_id)
        res = self.quick_remove(order_id, [(tea, 4)], user=self.owner, expect=None)
        self.assert_code(res, 409, "bill_changed")
        self.assertEqual(res.data["error"]["details"], {"invoice_line_id": str(tea.id)})
        ghost = InvoiceLine(id=uuid.uuid4())
        res = self.quick_remove(order_id, [(ghost, 1)], user=self.owner, expect=None)
        self.assert_code(res, 409, "bill_changed")
        # A row of another bill (another order).
        res = self.quick_remove(
            order_id, [(self.bill_line(other_inv, self.tea), 1)], user=self.owner, expect=None
        )
        self.assert_code(res, 409, "bill_changed")
        self.assertEqual(self.remove_snapshot(order_id), before)

    def test_paid_or_discarded_bill_is_bill_not_open(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        self.settle(inv.id, {"method": "cash"})
        res = self.quick_remove(order_id, [(tea, 1)], user=self.owner, expect=None)
        self.assert_code(res, 409, "bill_not_open")
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        discard_open_invoice(tenant=self.tenant, invoice=inv)
        res = self.quick_remove(order_id, [(tea, 1)], user=self.owner, expect=None)
        self.assert_code(res, 409, "bill_not_open")

    def test_split_bill_is_409(self):
        order = create_order(tenant=self.tenant, table_label="T9")
        first = add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("2"))
        add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("1"))
        create_invoice_from_order(tenant=self.tenant, order=order, line_ids=[first.id])
        create_invoice_from_order(tenant=self.tenant, order=order)
        line = InvoiceLine.objects.get(order_line=first)
        res = self.quick_remove(order.id, [(line, 1)], user=self.owner, expect=None)
        self.assert_code(res, 409, "split_bill")

    def test_new_total_below_what_is_paid_is_billing_error(self):
        order_id, inv = self.printed_bill()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=D("60.00"))
        before = self.remove_snapshot(order_id)
        res = self.quick_remove(
            order_id, [(self.bill_line(inv, self.puff), 1)], user=self.owner, expect=None
        )
        self.assert_code(res, 400, "billing_error")
        self.assertIn("would be below the 60.00 already paid", res.data["error"]["message"])
        self.assertEqual(self.remove_snapshot(order_id), before)

    def test_bill_row_without_an_order_line_is_line_not_linked(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        InvoiceLine.objects.filter(pk=tea.pk).update(order_line=None)
        res = self.quick_remove(order_id, [(tea, 1)], user=self.owner, expect=None)
        self.assert_code(res, 400, "line_not_linked")

    def test_billing_rights(self):
        order_id, inv = self.printed_bill()
        self.set_flags(waiters_can_bill=False)
        res = self.quick_remove(
            order_id, [(self.bill_line(inv, self.tea), 1)], user=self.waiter, expect=None
        )
        self.assert_code(res, 403, "bill_forbidden")

    def test_other_shops_order_is_404(self):
        theirs = self.client_for(self.other["cashier"]).post(
            "/api/v1/orders/quick-sale/",
            {"action": "bill", "lines": [{"menu_item_id": str(self.other["tea"].id), "quantity": "2"}]},
            format="json",
        ).data["data"]
        their_line = InvoiceLine.objects.get(invoice_id=theirs["invoice"]["id"])
        res = self.quick_remove(theirs["order"]["id"], [(their_line, 1)], user=self.owner, expect=None)
        self.assert_code(res, 404, "not_found")
        their_line.refresh_from_db()
        self.assertEqual(their_line.quantity, D("2"))

    def test_validation(self):
        order_id, inv = self.printed_bill()
        tea = self.bill_line(inv, self.tea)
        cases = (
            ({"lines": [], "reason": "Wrong item"}, "Pick at least one item to remove."),
            ({"reason": "Wrong item"}, "Pick at least one item to remove."),
            ({"lines": [{"invoice_line_id": str(tea.id), "quantity": "0"}], "reason": "Wrong item"},
             "Quantity must be more than 0."),
            ({"lines": [{"invoice_line_id": str(tea.id), "quantity": "1"}]}, "Say why the items come off."),
            ({"lines": [{"invoice_line_id": str(tea.id), "quantity": "1"}], "reason": "  ok "},
             "Reason must be at least 3 characters."),
            ({"lines": [{"invoice_line_id": str(tea.id), "quantity": "1"}] * 2, "reason": "Wrong item"},
             "Each item can be picked only once."),
        )
        before = self.remove_snapshot(order_id)
        for body, message in cases:
            res = self.client_for(self.owner).post(
                f"/api/v1/orders/{order_id}/quick-remove/", body, format="json"
            )
            self.assertEqual(res.status_code, 400, (body, res.content))
            self.assertEqual(res.data["error"]["code"], "validation_error")
            self.assertEqual(res.data["error"]["message"], message)
        self.assertEqual(self.remove_snapshot(order_id), before)
