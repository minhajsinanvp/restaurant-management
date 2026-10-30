"""Admin dashboard tiles: the Voids count and the Open orders list behind them
(reporting.md § Voids, § Open orders list; audit.md § Voids group)."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase

from apps.core.branch_services import create_branch, ensure_default_branch
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_order,
    send_to_kitchen,
    set_line_quantity,
    void_order_line,
)
from apps.orders.tests.test_quick_remove import QuickRemoveFixture
from apps.reporting.services import build_day_report
from apps.reporting.voids import void_quantity

D = Decimal
OPEN_ORDERS = "/api/v1/reporting/open-orders/"
AUDIT = "/api/v1/audit/logs/"


class VoidsTests(QuickRemoveFixture, TestCase):
    slug = "rvoid"

    def make_every_kind_of_void(self, branch=None):
        """One of each, 7 items off in all."""
        self.set_flags(manager_pin_required=False)
        # Part removal on a printed bill: 3 tea → 2 (no void line is left behind).
        order_id, inv = self.printed_bill()
        self.quick_remove(order_id, [(self.bill_line(inv, self.tea), 1)])
        # A whole line voided on a ticket: 2 puff.
        order = create_order(tenant=self.tenant, table_label="T1", branch=branch)
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("2"))
        void_order_line(tenant=self.tenant, line=line, reason="Guest left")
        # A fired line cut 3 → 1 (manager approved): 2 off.
        order = create_order(tenant=self.tenant, table_label="T2", branch=branch)
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("3"))
        send_to_kitchen(tenant=self.tenant, order=order)
        set_line_quantity(
            tenant=self.tenant, line=line, quantity=D("1"), reason="Spilt",
            actor=self.owner, approved_by=self.owner,
        )
        # An order cancelled with 1 tea + 1 puff: 2 off.
        order = create_order(tenant=self.tenant, table_label="T3", branch=branch)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.tea)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.puff)
        cancel_order(tenant=self.tenant, order=order, reason="Walked out")

    def test_every_kind_of_void_counts_once_and_matches_the_audit_log(self):
        self.make_every_kind_of_void()

        report = build_day_report(tenant=self.tenant)
        self.assertEqual(report["voids_count"], 4)
        self.assertEqual(report["voids_qty"], D("7"))

        # Admin → Audit log, Action "Voids", same dates: the same 4 rows.
        self.set_feature("reports.audit", True)
        res = self.client_for(self.owner).get(
            f"{AUDIT}?group=voids&from={report['date_from']}&to={report['date_to']}"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["meta"]["total"], 4)
        self.assertEqual(
            sorted(r["action"] for r in res.data["data"]),
            sorted(
                ["invoice.remove_items", "order.line.void", "order.line.quantity_decrease", "order.cancel"]
            ),
        )
        # The tile reads the same numbers from the day report.
        res = self.client_for(self.owner).get("/api/v1/reporting/day/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual((res.data["data"]["voids_count"], D(res.data["data"]["voids_qty"])), (4, D("7")))

    def test_group_filter_rejects_an_unknown_group_and_combines_with_action(self):
        self.make_every_kind_of_void()
        self.set_feature("reports.audit", True)
        client = self.client_for(self.owner)
        res = client.get(f"{AUDIT}?group=nope")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        res = client.get(f"{AUDIT}?group=voids&action=order")
        self.assertEqual(res.data["meta"]["total"], 3)  # the invoice.remove_items row drops out

    def test_branch_scope_follows_each_voids_order(self):
        self.set_feature("tenant.branches", True)
        main = ensure_default_branch(tenant=self.tenant)
        east = create_branch(tenant=self.tenant, code="east", name="East")
        order = create_order(tenant=self.tenant, table_label="E1", branch=east)
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("2"))
        void_order_line(tenant=self.tenant, line=line, reason="Guest left")
        order = create_order(tenant=self.tenant, table_label="M1", branch=main)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.tea)
        cancel_order(tenant=self.tenant, order=order, reason="Walked out")

        east_report = build_day_report(tenant=self.tenant, branch=east)
        main_report = build_day_report(tenant=self.tenant, branch=main)
        all_report = build_day_report(tenant=self.tenant)
        self.assertEqual((east_report["voids_count"], east_report["voids_qty"]), (1, D("2")))
        self.assertEqual((main_report["voids_count"], main_report["voids_qty"]), (1, D("1")))
        self.assertEqual((all_report["voids_count"], all_report["voids_qty"]), (2, D("3")))

    def test_void_quantity_reads_each_payload_and_survives_bad_values(self):
        self.assertEqual(void_quantity("order.line.void", {"quantity": "2.000"}), D("2"))
        self.assertEqual(void_quantity("order.line.quantity_decrease", {"voided_quantity": "1"}), D("1"))
        self.assertEqual(
            void_quantity("order.cancel", {"lines": [{"quantity": "1"}, {"quantity": "2.5"}]}), D("3.5")
        )
        self.assertEqual(
            void_quantity(
                "invoice.remove_items",
                {"lines": [{"quantity_removed": "1", "quantity_before": "3"}, {"quantity_removed": "2"}]},
            ),
            D("3"),
        )
        self.assertEqual(void_quantity("order.cancel", {"lines": "x"}), D("0"))
        self.assertEqual(void_quantity("order.line.void", {"quantity": "abc"}), D("0"))


class OpenOrdersListTests(QuickRemoveFixture, TestCase):
    slug = "ropen"

    def test_lists_the_orders_the_dashboard_counts_oldest_first(self):
        self.set_flags(manager_pin_required=False)
        # A ticket with 2 tea sent to the kitchen, taken by the waiter.
        first = create_order(tenant=self.tenant, table_label="T4", taken_by=self.waiter)
        add_order_line(tenant=self.tenant, order=first, menu_item=self.tea, quantity=D("2"))
        send_to_kitchen(tenant=self.tenant, order=first)
        # A printed bill not paid yet (3 tea + 1 puff = 67.00).
        printed_id, _inv = self.printed_bill()
        # Not open orders: an empty ticket and a cancelled one.
        create_order(tenant=self.tenant, table_label="T5")
        gone = create_order(tenant=self.tenant, table_label="T6")
        add_order_line(tenant=self.tenant, order=gone, menu_item=self.tea)
        cancel_order(tenant=self.tenant, order=gone, reason="Walked out")

        res = self.client_for(self.owner).get(OPEN_ORDERS)
        self.assertEqual(res.status_code, 200, res.content)
        rows = res.data["data"]
        day = self.client_for(self.owner).get("/api/v1/reporting/day/").data["data"]
        self.assertEqual(res.data["meta"]["count"], day["open_orders"])
        self.assertEqual(len(rows), day["open_orders"])
        self.assertEqual(rows[0]["id"], str(first.id))  # oldest first
        ticket = rows[0]
        self.assertEqual(ticket["table_label"], "T4")
        self.assertEqual(ticket["taken_by"]["username"], "qbwait")
        self.assertEqual([(i["name"], D(i["quantity"])) for i in ticket["items"]], [("QB Tea", D("2"))])
        # Not billed yet: what its bill would be now (24 + 5 % GST = 25.20, rounded to 25.00).
        self.assertEqual(ticket["amount_due"], "25.00")
        self.assertFalse(ticket["bill_printed"])
        # An unpaid printed bill keeps its order open: due = the bill's amount due.
        self.assertEqual([r["id"] for r in rows], [str(first.id), printed_id])
        self.assertEqual((rows[1]["amount_due"], rows[1]["bill_printed"]), ("67.00", True))

    def test_owner_and_manager_only_and_follows_pos_billing(self):
        self.assertEqual(self.client_for(self.cashier).get(OPEN_ORDERS).status_code, 403)
        self.set_feature("billing.pos", False)
        res = self.client_for(self.owner).get(OPEN_ORDERS)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "feature_disabled")

    def test_bad_branch_is_a_validation_error(self):
        res = self.client_for(self.owner).get(f"{OPEN_ORDERS}?branch=nowhere")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
