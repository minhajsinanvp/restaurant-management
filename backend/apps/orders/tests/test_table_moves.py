"""Table moves: shift / merge / move lines — docs/v2/types/table-moves.md."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.services import close_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.catalog.services import create_category, create_menu_item
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, User
from apps.core.services import provision_trial_tenant
from apps.orders import selectors
from apps.orders.models import Order, OrderLine, OrderTable
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    set_line_status,
    void_order_line,
)
from apps.orders.table_moves import (
    TableMoveError,
    merge_orders,
    move_order_lines,
    move_order_table,
)
from apps.printjobs.models import PrintJob
from apps.printjobs.services import create_station
from apps.printjobs.tokens import ensure_print_agent_token
from apps.tables.models import Table
from apps.tables.services import (
    create_reservation,
    create_table,
    current_order_for_table,
    deactivate_table,
    set_table_status,
)


class _Floor(TestCase):
    slug = "movecafe"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug, name="Move Cafe", owner_email=f"owner@{cls.slug}.test", password="pass12345"
        )
        cls.other = provision_trial_tenant(
            slug=f"{cls.slug}2", name="Other", owner_email=f"owner@{cls.slug}2.test", password="pass12345"
        )
        cls.branch = ensure_default_branch(tenant=cls.tenant)
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        cls.token = Token.objects.get_or_create(user=cls.owner)[0].key
        cls.waiter = User.objects.create_user(
            tenant=cls.tenant, login_name="wally", password="pass12345", role=User.Role.WAITER
        )
        cls.waiter_token = Token.objects.get_or_create(user=cls.waiter)[0].key
        cls.cook = User.objects.create_user(
            tenant=cls.tenant, login_name="cook", password="pass12345", role=User.Role.KITCHEN
        )
        cls.cook_token = Token.objects.get_or_create(user=cls.cook)[0].key
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")
        drinks = create_category(tenant=cls.tenant, name="Drinks", print_station="bar")
        cls.soda = create_menu_item(
            tenant=cls.tenant, category=drinks, name="Lime Soda", base_price=Decimal("60.00")
        )

    def setUp(self):
        self.client = APIClient()
        self.t = {}
        for code in ("T3", "T4", "T5", "T6"):  # the trial seed may already have some
            table = Table.objects.for_tenant(self.tenant).filter(branch=self.branch, code=code).first()
            self.t[code] = table or create_table(tenant=self.tenant, code=code)

    # --- helpers ---------------------------------------------------------------

    def table(self, code) -> Table:
        return Table.objects.get(pk=self.t[code].pk)

    def order_at(self, code=None, *items, fire=True, seat=""):
        table = self.table(code) if code else None
        order = create_order(tenant=self.tenant, table=table, branch=self.branch)
        lines = [
            add_order_line(
                tenant=self.tenant, order=order, menu_item=item, quantity=Decimal("1"), seat=seat
            )
            for item in (items or (self.biryani,))
        ]
        if fire:
            send_to_kitchen(tenant=self.tenant, order=order)
        for line in lines:
            line.refresh_from_db()
        order.refresh_from_db()
        return order, lines

    def bump(self, line, status):
        line.refresh_from_db()
        set_line_status(tenant=self.tenant, line=line, status=status)
        line.refresh_from_db()

    def pay_and_close(self, invoice_id):
        inv = Invoice.objects.get(pk=invoice_id)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)

    def post(self, path, body, token=None, slug=None, **extra):
        return self.client.post(
            path,
            body,
            format="json",
            HTTP_X_TENANT_SLUG=slug or self.slug,
            HTTP_AUTHORIZATION=f"Token {token or self.token}",
            **extra,
        )

    def moves(self, order=None):
        qs = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT_MOVE)
        if order is not None:
            qs = qs.filter(order=order)
        return list(qs.order_by("created_at"))

    def status_of(self, code):
        return self.table(code).status

    def refused(self, fn, message_part, **kwargs):
        with self.assertRaises(TableMoveError) as ctx:
            fn(tenant=self.tenant, **kwargs)
        self.assertIn(message_part, str(ctx.exception))


class ShiftTests(_Floor):
    def test_shift_to_free_table_moves_and_releases(self):
        order, (line,) = self.order_at("T3")
        res = self.post(f"/api/v1/orders/{order.id}/move-table/", {"table_id": str(self.t["T5"].id)})
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["table"], str(self.t["T5"].id))
        self.assertEqual(data["table_label"], "T5")
        self.assertEqual(data["linked_tables"], [])
        self.assertIsNone(data["merged_into"])
        self.assertEqual(self.status_of("T3"), Table.Status.FREE)
        self.assertEqual(self.status_of("T5"), Table.Status.OCCUPIED)
        line.refresh_from_db()
        self.assertEqual(line.status, OrderLine.Status.PREPARING)  # never re-fired
        self.assertEqual(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT).count(), 1
        )
        (job,) = self.moves(order)
        self.assertEqual(job.payload["from_table"], "T3")
        self.assertEqual(job.payload["to_table"], "T5")
        self.assertEqual(job.payload["order_number"], order.number)
        log = AuditLog.objects.get(tenant=self.tenant, action="order.move_table")
        self.assertEqual(log.actor, self.owner)
        self.assertEqual(log.object_id, str(order.id))
        self.assertEqual(
            {k: log.payload[k] for k in ("number", "from_table", "to_table")},
            {"number": order.number, "from_table": "T3", "to_table": "T5"},
        )

    def test_occupied_target_is_refused_with_merge_hint(self):
        order, _ = self.order_at("T3")
        other, _ = self.order_at("T5")
        res = self.post(f"/api/v1/orders/{order.id}/move-table/", {"table_id": str(self.t["T5"].id)})
        self.assertEqual(res.status_code, 400)
        err = res.json()["error"]
        self.assertEqual(err["code"], "validation_error")
        self.assertEqual(err["message"], f"T5 has {other.number} open — use Merge.")
        order.refresh_from_db()
        self.assertEqual(order.table_id, self.t["T3"].id)

    def test_linked_table_of_another_order_counts_as_busy(self):
        a, _ = self.order_at("T4")
        b, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=a, source_ids=[b.id])
        c, _ = self.order_at("T5")
        self.refused(
            move_order_table, f"T3 has {a.number} open — use Merge.", order=c, table=self.table("T3")
        )

    def test_blocked_other_branch_inactive_and_reserved_tables_are_refused(self):
        order, _ = self.order_at("T3")
        set_table_status(tenant=self.tenant, table=self.table("T5"), status=Table.Status.BLOCKED)
        self.refused(move_order_table, "T5 is blocked.", order=order, table=self.table("T5"))

        b2 = Branch.objects.create(tenant=self.tenant, code="b2", name="Branch 2")
        far = create_table(tenant=self.tenant, code="T9", branch=b2)
        self.refused(move_order_table, "T9 is in another branch.", order=order, table=far)

        deactivate_table(tenant=self.tenant, table=self.table("T4"))
        self.refused(move_order_table, "T4 is not in use", order=order, table=self.table("T4"))

        create_reservation(
            tenant=self.tenant, guest_name="Asha", table=self.table("T6"), starts_at=timezone.now()
        )
        self.refused(move_order_table, "Table reserved for Asha", order=order, table=self.table("T6"))
        self.refused(move_order_table, f"{order.number} is already on T3.", order=order, table=self.table("T3"))
        order.refresh_from_db()
        self.assertEqual(order.table_id, self.t["T3"].id)
        self.assertEqual(self.status_of("T3"), Table.Status.OCCUPIED)

    def test_takeaway_order_can_move_to_a_table(self):
        order, (line,) = self.order_at(None)
        self.assertEqual(order.table_label, "Takeaway")
        move_order_table(tenant=self.tenant, order=order, table=self.table("T5"))
        order.refresh_from_db()
        self.assertEqual((order.table_id, order.table_label), (self.t["T5"].id, "T5"))
        self.assertEqual(self.status_of("T5"), Table.Status.OCCUPIED)
        (job,) = self.moves(order)
        self.assertEqual((job.payload["from_table"], job.payload["to_table"]), ("Takeaway", "T5"))

    def test_closed_invoice_blocks_shift_but_open_draft_bill_does_not(self):
        order, (a,) = self.order_at("T3")
        b = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani)
        create_invoice_from_order(tenant=self.tenant, order=order, line_ids=[a.id])
        order.refresh_from_db()
        # open draft bill → allowed (it reprints with the new table, it is not fiscal yet)
        move_order_table(tenant=self.tenant, order=order, table=self.table("T5"))
        order.refresh_from_db()
        self.assertEqual(order.table_label, "T5")
        a.refresh_from_db()
        self.pay_and_close(a.invoice_id)
        order.refresh_from_db()
        self.assertTrue(order.is_active)  # b still unbilled
        self.refused(
            move_order_table,
            f"Part of {order.number} is already paid — moves are blocked after a bill closes.",
            order=order,
            table=self.table("T6"),
        )
        self.assertIsNone(OrderLine.objects.get(pk=b.pk).invoice_id)

    def test_closed_orders_cannot_move(self):
        order, _ = self.order_at("T3", fire=False)
        cancel_order(tenant=self.tenant, order=order, reason="guest left")
        self.refused(move_order_table, "only open tickets can move", order=order, table=self.table("T5"))

    def test_shift_of_a_joined_order_keeps_linked_tables(self):
        a, _ = self.order_at("T4")
        b, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=a, source_ids=[b.id])
        move_order_table(tenant=self.tenant, order=a, table=self.table("T5"))
        a.refresh_from_db()
        self.assertEqual(a.table_label, "T5+T3")
        self.assertEqual(self.status_of("T4"), Table.Status.FREE)
        self.assertEqual(self.status_of("T3"), Table.Status.OCCUPIED)
        self.refused(move_order_table, f"{a.number} is already on T3.", order=a, table=self.table("T3"))


class MergeTests(_Floor):
    def test_merge_moves_every_line_and_joins_tables(self):
        target, (t_line,) = self.order_at("T4")
        source, (s_line, s_void) = self.order_at("T3", self.biryani, self.soda)
        void_order_line(tenant=self.tenant, line=s_void, reason="wrong item")
        res = self.post(f"/api/v1/orders/{target.id}/merge/", {"order_ids": [str(source.id)]})
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["table_label"], "T4+T3")
        self.assertEqual(data["linked_tables"], [{"id": str(self.t["T3"].id), "code": "T3"}])
        self.assertEqual({l["id"] for l in data["lines"]}, {str(t_line.id), str(s_line.id), str(s_void.id)})
        source.refresh_from_db()
        self.assertEqual(source.status, Order.Status.MERGED)
        self.assertEqual(source.merged_into_id, target.id)
        self.assertFalse(source.lines.exists())
        self.assertEqual(self.status_of("T3"), Table.Status.OCCUPIED)  # guests still sit there
        self.assertEqual(current_order_for_table(self.tenant, self.table("T3")), target)
        # a stale tab on the merged ticket sees where it went
        detail = self.client.get(
            f"/api/v1/orders/{source.id}/",
            HTTP_X_TENANT_SLUG=self.slug,
            HTTP_AUTHORIZATION=f"Token {self.token}",
        ).json()["data"]
        self.assertEqual(detail["status"], "merged")
        self.assertEqual(detail["merged_into"], str(target.id))
        self.assertEqual(detail["merged_into_id"], str(target.id))
        self.assertEqual(detail["merged_into_number"], target.number)
        # no kitchen slip on merge
        self.assertEqual(self.moves(), [])
        log = AuditLog.objects.get(tenant=self.tenant, action="order.merge")
        self.assertEqual(log.payload["number"], target.number)
        self.assertEqual(
            log.payload["sources"], [{"number": source.number, "table_label": "T3", "lines": 2}]
        )

    def test_floor_shows_joined_tables(self):
        target, _ = self.order_at("T4")
        source, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        res = self.client.get(
            "/api/v1/tables/floor/", HTTP_X_TENANT_SLUG=self.slug, HTTP_AUTHORIZATION=f"Token {self.token}"
        )
        rows = {r["table"]["code"]: r for r in res.json()["data"]}
        self.assertEqual(rows["T4"]["current_order_id"], str(target.id))
        self.assertEqual((rows["T4"]["joined_with"], rows["T4"]["is_linked"]), (["T3"], False))
        self.assertEqual(rows["T3"]["current_order_id"], str(target.id))
        self.assertEqual(rows["T3"]["current_order_number"], target.number)
        self.assertEqual((rows["T3"]["joined_with"], rows["T3"]["is_linked"]), (["T4"], True))
        self.assertEqual((rows["T5"]["current_order_id"], rows["T5"]["joined_with"], rows["T5"]["is_linked"]), (None, [], False))

    def test_floor_and_order_list_do_not_grow_queries_with_joins(self):
        auth = {"HTTP_X_TENANT_SLUG": self.slug, "HTTP_AUTHORIZATION": f"Token {self.token}"}

        def count(path):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(path, **auth).status_code, 200)
            return len(ctx.captured_queries)

        a, _ = self.order_at("T4")
        b, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=a, source_ids=[b.id])
        count("/api/v1/tables/floor/")  # warm up per-request caches (token, tenant, plan)
        floor, listing = count("/api/v1/tables/floor/"), count("/api/v1/orders/?active=1")
        c, _ = self.order_at("T6")
        d, _ = self.order_at("T5")
        merge_orders(tenant=self.tenant, target=c, source_ids=[d.id])
        self.order_at(None)
        for code in ("Z1", "Z2", "Z3"):
            create_table(tenant=self.tenant, code=code)
        self.assertEqual(count("/api/v1/tables/floor/"), floor)
        self.assertEqual(count("/api/v1/orders/?active=1"), listing)

    def test_target_status_is_recomputed(self):
        # open target (nothing fired) receiving fired lines → in_kitchen
        target, _ = self.order_at("T4", fire=False)
        self.assertEqual(target.status, Order.Status.OPEN)
        source, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        target.refresh_from_db()
        self.assertEqual(target.status, Order.Status.IN_KITCHEN)

        # ready target receiving pending lines → in_kitchen
        ready, (r_line,) = self.order_at("T5")
        self.bump(r_line, OrderLine.Status.READY)
        ready.refresh_from_db()
        self.assertEqual(ready.status, Order.Status.READY)
        pending, _ = self.order_at("T6", fire=False)
        merge_orders(tenant=self.tenant, target=ready, source_ids=[pending.id])
        ready.refresh_from_db()
        self.assertEqual(ready.status, Order.Status.IN_KITCHEN)

    def test_open_target_receiving_only_ready_lines_becomes_ready(self):
        target, _ = self.order_at(None, fire=False)
        target.lines.all().delete()
        source, (line,) = self.order_at("T3")
        self.bump(line, OrderLine.Status.READY)
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        target.refresh_from_db()
        self.assertEqual(target.status, Order.Status.READY)
        # takeaway target joined by a seated party: the first incoming table becomes primary
        self.assertEqual((target.table_id, target.table_label), (self.t["T3"].id, "T3"))

    def test_bills_block_merging_a_source(self):
        target, _ = self.order_at("T4")
        source, (a,) = self.order_at("T3")
        create_invoice_from_order(tenant=self.tenant, order=source)
        self.refused(
            merge_orders, f"Discard {source.number}'s open bill first.", target=target, source_ids=[source.id]
        )
        source.refresh_from_db()
        a.refresh_from_db()
        add_order_line(tenant=self.tenant, order=source, menu_item=self.biryani)
        self.pay_and_close(a.invoice_id)
        source.refresh_from_db()
        self.assertTrue(source.is_active)
        self.refused(
            merge_orders,
            f"Part of {source.number} is already paid — moves are blocked after a bill closes.",
            target=target,
            source_ids=[source.id],
        )

    def test_target_open_bill_ok_closed_bill_refused_when_label_changes(self):
        target, (a,) = self.order_at("T4")
        add_order_line(tenant=self.tenant, order=target, menu_item=self.biryani)
        create_invoice_from_order(tenant=self.tenant, order=target, line_ids=[a.id])
        s1, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=target, source_ids=[s1.id])  # open draft bill: fine
        a.refresh_from_db()
        self.pay_and_close(a.invoice_id)
        s2, _ = self.order_at("T5")
        self.refused(merge_orders, f"Part of {target.number} is already paid", target=target, source_ids=[s2.id])
        # a takeaway source does not change the label → allowed
        s3, _ = self.order_at(None)
        merge_orders(tenant=self.tenant, target=target, source_ids=[s3.id])
        target.refresh_from_db()
        self.assertEqual(target.table_label, "T4+T3")

    def test_limits_distinct_and_self(self):
        target, _ = self.order_at("T4")
        url = f"/api/v1/orders/{target.id}/merge/"
        others = [self.order_at(None)[0] for _ in range(6)]
        res = self.post(url, {"order_ids": [str(o.id) for o in others]})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["message"], "Pick 1 to 5 tickets to merge.")
        res = self.post(url, {"order_ids": []})
        self.assertEqual(res.json()["error"]["message"], "Pick 1 to 5 tickets to merge.")
        res = self.post(url, {"order_ids": [str(others[0].id), str(others[0].id)]})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["message"], "Each ticket can be merged only once.")
        res = self.post(url, {"order_ids": [str(target.id)]})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["message"], "A ticket can't be merged into itself.")
        res = self.post(url, {"order_ids": [str(o.id) for o in others[:5]]})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            Order.objects.filter(pk__in=[o.id for o in others[:5]], status=Order.Status.MERGED).count(), 5
        )

    def test_closed_or_other_branch_sources_are_refused(self):
        target, _ = self.order_at("T4")
        gone, _ = self.order_at("T3", fire=False)
        cancel_order(tenant=self.tenant, order=gone, reason="left")
        self.refused(merge_orders, "only open tickets can move", target=target, source_ids=[gone.id])
        b2 = Branch.objects.create(tenant=self.tenant, code="b2", name="Branch 2")
        far = create_order(tenant=self.tenant, table_label="X", branch=b2)
        self.refused(merge_orders, f"{far.number} is in another branch.", target=target, source_ids=[far.id])

    def test_merging_a_joined_order_carries_its_linked_tables(self):
        a, _ = self.order_at("T3")
        b, _ = self.order_at("T4")
        merge_orders(tenant=self.tenant, target=b, source_ids=[a.id])  # b = T4+T3
        c, _ = self.order_at("T5")
        merge_orders(tenant=self.tenant, target=c, source_ids=[b.id])
        c.refresh_from_db()
        self.assertEqual(c.table_label, "T5+T4+T3")
        self.assertEqual(
            list(OrderTable.objects.filter(order=c).values_list("table__code", flat=True)), ["T4", "T3"]
        )
        for code in ("T3", "T4", "T5"):
            self.assertEqual(current_order_for_table(self.tenant, self.table(code)), c)

    def test_joined_tables_are_released_when_the_order_is_billed(self):
        target, _ = self.order_at("T4")
        source, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        with self.assertRaises(ValueError):  # deactivate follows links
            deactivate_table(tenant=self.tenant, table=self.table("T3"))
        create_invoice_from_order(tenant=self.tenant, order=target)
        target.refresh_from_db()
        self.pay_and_close(target.invoice_id)
        target.refresh_from_db()
        self.assertEqual(target.status, Order.Status.BILLED)
        self.assertEqual(self.status_of("T4"), Table.Status.FREE)
        self.assertEqual(self.status_of("T3"), Table.Status.FREE)

    def test_joined_tables_are_released_when_the_order_is_cancelled(self):
        target, _ = self.order_at("T4", fire=False)
        source, _ = self.order_at("T3", fire=False)
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        cancel_order(tenant=self.tenant, order=target, reason="guests left")
        self.assertEqual(self.status_of("T4"), Table.Status.FREE)
        self.assertEqual(self.status_of("T3"), Table.Status.FREE)


class MoveLinesTests(_Floor):
    def test_move_some_lines_to_another_order(self):
        source, (fired, keep) = self.order_at("T3", self.biryani, self.biryani, seat="A")
        self.bump(keep, OrderLine.Status.READY)
        target, _ = self.order_at("T5", fire=False)
        res = self.post(
            f"/api/v1/orders/{source.id}/move-lines/",
            {"line_ids": [str(fired.id)], "to_order_id": str(target.id)},
        )
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["from_order"]["id"], str(source.id))
        self.assertEqual(data["to_order"]["id"], str(target.id))
        fired.refresh_from_db()
        self.assertEqual((fired.order_id, fired.status, fired.seat), (target.id, OrderLine.Status.PREPARING, "A"))
        source.refresh_from_db()
        target.refresh_from_db()
        self.assertEqual(source.status, Order.Status.READY)  # only the ready line is left
        self.assertEqual(target.status, Order.Status.IN_KITCHEN)  # open + a fired line
        self.assertEqual(self.status_of("T3"), Table.Status.OCCUPIED)
        (job,) = self.moves()
        self.assertEqual(job.order_id, target.id)
        self.assertEqual(job.payload["order_number"], source.number)
        self.assertEqual(job.payload["to_order_number"], target.number)
        self.assertEqual((job.payload["from_table"], job.payload["to_table"]), ("T3", "T5"))
        self.assertEqual([l["seat"] for l in job.payload["lines"]], ["A"])
        log = AuditLog.objects.get(tenant=self.tenant, action="order.move_lines")
        self.assertEqual((log.payload["from"], log.payload["to"]), (source.number, target.number))
        self.assertEqual(
            log.payload["lines"], [{"name": fired.name_snapshot, "quantity": "1.000", "status": "preparing"}]
        )

    def test_move_to_free_table_opens_an_order_there(self):
        source, (a, b) = self.order_at("T3", self.biryani, self.soda)
        res = self.post(
            f"/api/v1/orders/{source.id}/move-lines/",
            {"line_ids": [str(b.id)], "to_table_id": str(self.t["T6"].id)},
            token=self.waiter_token,
        )
        self.assertEqual(res.status_code, 200, res.content)
        new = Order.objects.get(pk=res.json()["data"]["to_order"]["id"])
        self.assertEqual((new.table_id, new.table_label, new.branch_id), (self.t["T6"].id, "T6", self.branch.id))
        self.assertEqual(new.status, Order.Status.IN_KITCHEN)
        self.assertEqual(self.status_of("T6"), Table.Status.OCCUPIED)
        self.assertEqual(list(new.lines.values_list("id", flat=True)), [b.id])
        self.assertEqual(AuditLog.objects.get(action="order.move_lines").actor, self.waiter)

    def test_refusals(self):
        source, (a, b, c) = self.order_at("T3", self.biryani, self.biryani, self.biryani)
        other, _ = self.order_at("T5")
        self.refused(
            move_order_lines, f"T5 has {other.number} open — pick that order.",
            source=source, line_ids=[a.id], to_table=self.table("T5"),
        )
        self.refused(
            move_order_lines, "Those items are already on T3.", source=source, line_ids=[a.id], to_table=self.table("T3")
        )
        void_order_line(tenant=self.tenant, line=b, reason="spilled")
        self.refused(move_order_lines, "Voided items can't move.", source=source, line_ids=[b.id], to_order=other)
        self.refused(
            move_order_lines, f"Some items are not on {source.number}.",
            source=source, line_ids=[other.lines.first().id], to_order=other,
        )
        create_invoice_from_order(tenant=self.tenant, order=source, line_ids=[c.id])
        self.refused(
            move_order_lines, f"Discard {source.number}'s open bill first.", source=source, line_ids=[c.id], to_order=other
        )
        c.refresh_from_db()
        self.pay_and_close(c.invoice_id)
        self.refused(move_order_lines, "Paid items can't move.", source=source, line_ids=[c.id], to_order=other)
        self.refused(
            move_order_lines, "Pick another ticket", source=source, line_ids=[a.id], to_order=source
        )
        url = f"/api/v1/orders/{source.id}/move-lines/"
        res = self.post(url, {"line_ids": [str(a.id)]})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(
            res.json()["error"]["message"], "Pick either a ticket or a free table to move the items to."
        )
        res = self.post(url, {"line_ids": [str(a.id)], "to_order_id": str(other.id), "to_table_id": str(self.t["T6"].id)})
        self.assertEqual(res.status_code, 400)
        res = self.post(url, {"line_ids": [], "to_order_id": str(other.id)})
        self.assertEqual(res.json()["error"]["message"], "Pick the items to move.")

    def test_moving_every_line_merges_the_source_and_frees_its_tables(self):
        target, _ = self.order_at("T4")
        joined, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=target, source_ids=[joined.id])  # T4+T3
        lines = list(target.lines.all())
        dropped = add_order_line(tenant=self.tenant, order=target, menu_item=self.soda)
        void_order_line(tenant=self.tenant, line=dropped, reason="no soda")
        source, dest = move_order_lines(
            tenant=self.tenant, source=target, line_ids=[l.id for l in lines], to_table=self.table("T6")
        )
        source.refresh_from_db()
        self.assertEqual(source.status, Order.Status.MERGED)
        self.assertEqual(source.merged_into_id, dest.id)
        self.assertEqual(list(source.lines.values_list("id", flat=True)), [dropped.id])  # void history stays
        self.assertEqual(self.status_of("T4"), Table.Status.FREE)
        self.assertEqual(self.status_of("T3"), Table.Status.FREE)
        self.assertEqual(self.status_of("T6"), Table.Status.OCCUPIED)
        self.assertEqual(len(self.moves(dest)), 1)  # T4+T3 -> T6, one unrouted slip
        self.assertEqual(self.moves(dest)[0].payload["from_table"], "T4+T3")

    def test_paid_part_left_behind_finalizes_the_source(self):
        source, (a, b) = self.order_at("T3", self.biryani, self.biryani)
        create_invoice_from_order(tenant=self.tenant, order=source, line_ids=[a.id])
        a.refresh_from_db()
        self.pay_and_close(a.invoice_id)
        source.refresh_from_db()
        self.assertTrue(source.is_active)
        move_order_lines(tenant=self.tenant, source=source, line_ids=[b.id], to_table=self.table("T5"))
        source.refresh_from_db()
        self.assertEqual(source.status, Order.Status.BILLED)
        self.assertEqual(self.status_of("T3"), Table.Status.FREE)


class ClosedStatusTests(_Floor):
    def _merged(self):
        target, _ = self.order_at("T4")
        source, _ = self.order_at("T3")
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        source.refresh_from_db()
        return source, target

    def test_merged_order_is_closed_everywhere(self):
        source, target = self._merged()
        with self.assertRaises(ValueError):
            add_order_line(tenant=self.tenant, order=source, menu_item=self.biryani)
        res = self.post(f"/api/v1/orders/{source.id}/lines/", {"menu_item_id": str(self.biryani.id)})
        self.assertEqual(res.status_code, 400)
        with self.assertRaises(ValueError):
            cancel_order(tenant=self.tenant, order=source, reason="nope")
        with self.assertRaises(ValueError):
            create_invoice_from_order(tenant=self.tenant, order=source)
        active = {o.id for o in selectors.list_orders(self.tenant, active=True)}
        self.assertIn(target.id, active)
        self.assertNotIn(source.id, active)
        res = self.client.get(
            "/api/v1/orders/?active=1", HTTP_X_TENANT_SLUG=self.slug, HTTP_AUTHORIZATION=f"Token {self.token}"
        )
        self.assertNotIn(str(source.id), {o["id"] for o in res.json()["data"]})
        kds = {o.id for o in selectors.kds_queue(self.tenant)}
        self.assertEqual(kds, {target.id})

    def test_cashdesk_cancelled_count_ignores_merged(self):
        from apps.cashdesk.selectors import open_orders_count, voids_summary

        self._merged()
        gone, _ = self.order_at("T5", fire=False)
        cancel_order(tenant=self.tenant, order=gone, reason="left")
        now = timezone.now()
        summary = voids_summary(self.tenant, self.branch, now - timedelta(hours=1), now + timedelta(hours=1))
        self.assertEqual(summary["cancelled_orders"], 1)
        self.assertEqual(open_orders_count(self.tenant, self.branch), 1)


class KotMoveTests(_Floor):
    def _stations(self):
        self.kitchen = create_station(tenant=self.tenant, name="Kitchen", is_default_kitchen=True, sort_order=1)
        self.bar = create_station(tenant=self.tenant, name="Bar", sort_order=2)

    def test_one_slip_per_station_with_only_lines_still_to_deliver(self):
        self._stations()
        order, (prep, ready, served, soda) = self.order_at(
            "T3", self.biryani, self.biryani, self.biryani, self.soda
        )
        self.bump(ready, OrderLine.Status.READY)
        self.bump(served, OrderLine.Status.SERVED)
        pending = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani)
        self.assertEqual(pending.status, OrderLine.Status.PENDING)
        move_order_table(tenant=self.tenant, order=order, table=self.table("T5"))
        jobs = {j.station_id: j for j in self.moves(order)}
        self.assertEqual(set(jobs), {self.kitchen.id, self.bar.id})
        k, b = jobs[self.kitchen.id], jobs[self.bar.id]
        self.assertEqual(len(k.payload["lines"]), 2)  # preparing + ready; never served / pending
        self.assertEqual([l["name"] for l in b.payload["lines"]], ["Lime Soda"])
        self.assertEqual((k.payload["station_code"], b.payload["station_code"]), ("kitchen", "bar"))
        for job in (k, b):
            self.assertEqual(job.status, PrintJob.Status.PENDING)
            self.assertEqual(
                set(job.payload),
                {"order_number", "from_table", "to_table", "sent_at", "sent_at_local",
                 "station_code", "station_name", "lines",
                 "token_number", "token_label",  # takeaway-tokens.md (null / "" at a table)
         "parcel_name", "parcel_phone"},  # takeaway-tokens.md § Parcel contact
            )
            self.assertEqual(
                set(job.payload["lines"][0]),
                {"name", "quantity", "seat", "kitchen_note", "modifiers"},  # note: kitchen-notes.md
            )

    def test_no_slip_when_kot_printing_is_off_or_nothing_to_deliver(self):
        order, (line,) = self.order_at("T3")
        self.bump(line, OrderLine.Status.SERVED)
        move_order_table(tenant=self.tenant, order=order, table=self.table("T5"))
        self.assertEqual(self.moves(), [])  # served → nothing to tell the kitchen
        other, _ = self.order_at("T4")
        self.tenant.print_kot_on_send = False
        self.tenant.save(update_fields=["print_kot_on_send"])
        try:
            move_order_table(tenant=self.tenant, order=other, table=self.table("T6"))
        finally:
            self.tenant.print_kot_on_send = True
            self.tenant.save(update_fields=["print_kot_on_send"])
        self.assertEqual(self.moves(), [])

    def test_only_agents_asking_for_kot_move_can_claim_it(self):
        order, _ = self.order_at("T3")
        PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT).delete()
        move_order_table(tenant=self.tenant, order=order, table=self.table("T5"))
        (job,) = self.moves()
        agent = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"PrintAgent {ensure_print_agent_token(self.tenant)}",
        }
        for query in (
            "status=pending",  # agent < 0.4.0 (no kinds)
            "status=pending&agent_id=counter",
            "status=pending&agent_id=counter&kinds=bill,kot,credit_note,z_report,drawer_kick",  # 0.4.x
            "status=pending&agent_id=counter&kind=kot",
        ):
            with self.subTest(query=query):
                res = self.client.get(f"/api/v1/print-jobs/?{query}", **agent)
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json()["data"], [])
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.PENDING)
        res = self.client.get(
            "/api/v1/print-jobs/?status=pending&agent_id=counter&kinds=bill,kot,kot_move", **agent
        )
        self.assertEqual([j["kind"] for j in res.json()["data"]], ["kot_move"])
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.PRINTING)


class ApiGuardTests(_Floor):
    def test_kitchen_role_is_forbidden(self):
        order, (line,) = self.order_at("T3")
        other, _ = self.order_at("T4")
        for path, body in (
            (f"/api/v1/orders/{order.id}/move-table/", {"table_id": str(self.t["T5"].id)}),
            (f"/api/v1/orders/{order.id}/merge/", {"order_ids": [str(other.id)]}),
            (f"/api/v1/orders/{order.id}/move-lines/", {"line_ids": [str(line.id)], "to_order_id": str(other.id)}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.post(path, body, token=self.cook_token).status_code, 403)
        order.refresh_from_db()
        self.assertEqual((order.table_id, order.status), (self.t["T3"].id, Order.Status.IN_KITCHEN))

    def test_other_shop_ids(self):
        order, (line,) = self.order_at("T3")
        foreign_table = create_table(tenant=self.other, code="X9")
        foreign = create_order(tenant=self.other, table=foreign_table)
        foreign_line = add_order_line(
            tenant=self.other, order=foreign, menu_item=MenuItem.objects.for_tenant(self.other).first()
        )
        # foreign <id> → 404
        for path, body in (
            (f"/api/v1/orders/{foreign.id}/move-table/", {"table_id": str(self.t["T5"].id)}),
            (f"/api/v1/orders/{foreign.id}/merge/", {"order_ids": [str(order.id)]}),
            (f"/api/v1/orders/{foreign.id}/move-lines/", {"line_ids": [str(foreign_line.id)], "to_order_id": str(order.id)}),
        ):
            with self.subTest(path=path):
                res = self.post(path, body)
                self.assertEqual(res.status_code, 404)
                self.assertEqual(res.json()["error"]["code"], "not_found")
        # foreign ids in the body → 400, nothing changes
        for path, body in (
            (f"/api/v1/orders/{order.id}/move-table/", {"table_id": str(foreign_table.id)}),
            (f"/api/v1/orders/{order.id}/merge/", {"order_ids": [str(foreign.id)]}),
            (f"/api/v1/orders/{order.id}/move-lines/", {"line_ids": [str(foreign_line.id)], "to_table_id": str(self.t["T5"].id)}),
            (f"/api/v1/orders/{order.id}/move-lines/", {"line_ids": [str(line.id)], "to_order_id": str(foreign.id)}),
            (f"/api/v1/orders/{order.id}/move-lines/", {"line_ids": [str(line.id)], "to_table_id": str(foreign_table.id)}),
        ):
            with self.subTest(path=path, body=body):
                res = self.post(path, body)
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
        foreign.refresh_from_db()
        foreign_line.refresh_from_db()
        self.assertEqual((foreign.status, foreign_line.order_id), (Order.Status.OPEN, foreign.id))
        self.assertEqual(Order.objects.for_tenant(self.tenant).filter(table=self.t["T5"]).count(), 0)
        # token of this shop with the other shop's slug → tenant mismatch
        res = self.post(
            f"/api/v1/orders/{foreign.id}/merge/", {"order_ids": [str(order.id)]}, slug=self.other.slug
        )
        self.assertEqual(res.status_code, 403)

    def test_idempotent_replay(self):
        order, _ = self.order_at("T3")
        url = f"/api/v1/orders/{order.id}/move-table/"
        body = {"table_id": str(self.t["T5"].id)}
        first = self.post(url, body, HTTP_IDEMPOTENCY_KEY="move-1")
        self.assertEqual(first.status_code, 200, first.content)
        again = self.post(url, body, HTTP_IDEMPOTENCY_KEY="move-1")
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["meta"].get("replayed"))
        self.assertEqual(again.json()["data"]["table_label"], "T5")
        self.assertEqual(AuditLog.objects.filter(action="order.move_table").count(), 1)
        self.assertEqual(len(self.moves()), 1)
        # a plain retry without the key is refused (already there), not applied twice
        retry = self.post(url, body)
        self.assertEqual(retry.status_code, 400)
        self.assertEqual(retry.json()["error"]["message"], f"{order.number} is already on T5.")


class StaleLineAfterMergeTests(_Floor):
    """KDS bump / void / qty on a line object fetched before a merge moved it: the service
    locks the line's *current* order (orders before lines, same as table moves) and the
    response is the target ticket, not the merged source."""

    def test_bump_follows_line_to_target(self):
        target, _ = self.order_at("T3")
        source, (line,) = self.order_at("T4")
        stale = OrderLine.objects.get(pk=line.pk)  # what the KDS view fetched
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        out = set_line_status(tenant=self.tenant, line=stale, status=OrderLine.Status.READY)
        self.assertEqual(out.order_id, target.id)
        self.assertEqual(OrderLine.objects.get(pk=line.pk).status, OrderLine.Status.READY)

    def test_bump_api_returns_target_order(self):
        target, _ = self.order_at("T3")
        source, (line,) = self.order_at("T4")
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        res = self.post(f"/api/v1/orders/lines/{line.id}/status/", {"status": "ready"}, token=self.cook_token)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["id"], str(target.id))

    def test_void_follows_line_to_target(self):
        target, _ = self.order_at("T3", fire=False)
        source, (line,) = self.order_at("T4", fire=False)
        stale = OrderLine.objects.get(pk=line.pk)
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        out = void_order_line(tenant=self.tenant, line=stale, reason="Guest left")
        self.assertEqual(out.order_id, target.id)
        self.assertEqual(OrderLine.objects.get(pk=line.pk).status, OrderLine.Status.VOID)
