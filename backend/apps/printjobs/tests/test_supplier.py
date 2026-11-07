"""Supplier (pass) printer: a copy of every KOT of the branch (print-jobs.md § Supplier printer)."""
from __future__ import annotations

from decimal import Decimal

from apps.audit.models import AuditLog
from apps.core.models import Branch
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_order,
    send_to_kitchen,
    void_order_line,
)
from apps.orders.table_moves import move_order_table
from apps.printjobs.models import BranchPrintSettings, PrintJob, PrintStation
from apps.printjobs.services import agent_prints_labels, enqueue_kot_move_jobs
from apps.printjobs.tests.test_printer_map import MapFixture
from apps.tables.services import create_table


class SupplierFixture(MapFixture):
    """Kitchen (Bills + KOT), Bar section and a supplier pass printer."""

    def setUp(self):
        super().setUp()
        self.kitchen_pc = self.make_agent("kitchen-pc", age=1)
        self.bar_pc = self.make_agent("bar-pc", age=2)
        self.pass_pc = self.make_agent("pass-pc", age=3)
        res = self.ops.post(
            f"{self.base}/kot-sections/",
            {"name": "Bar", "category_ids": [str(self.drinks.id)]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.bar = PrintStation.objects.get(tenant=self.tenant, code="bar")

    def full_map(self, **extra):
        return {
            "printers": [
                self.tick(self.kitchen_pc, bills=True, kot=True),
                self.tick(self.bar_pc, sections=[self.bar]),
                self.tick(self.pass_pc, supplier=True),
                *extra.get("more", []),
            ]
        }

    def kots(self, order):
        return list(
            PrintJob.objects.for_tenant(self.tenant)
            .filter(order=order, kind=PrintJob.Kind.KOT)
            .select_related("station")
            .order_by("created_at", "id")
        )

    def supplier_jobs(self, order):
        return [j for j in self.kots(order) if j.station and j.station.is_supplier]

    @staticmethod
    def names(job):
        return [ln["name"] for ln in job.payload["lines"]]


class SupplierPrinterTests(SupplierFixture):
    def test_tick_round_trip_station_and_audit(self):
        data = self.put_map(self.full_map()).data["data"]
        self.assertTrue(self.row(data, self.pass_pc)["supplier"])
        self.assertFalse(self.row(data, self.kitchen_pc)["supplier"])
        self.assertEqual(self.row(data, self.pass_pc)["mode"], "set")
        self.assertEqual(self.row(data, self.pass_pc)["section_ids"], [])
        station = PrintStation.objects.get(tenant=self.tenant, is_supplier=True)
        self.assertEqual((station.code, station.name), ("supplier", "Supplier"))
        self.assertEqual(list(self.pass_pc.stations.all()), [station])
        # Not a KOT section.
        self.assertEqual([s["code"] for s in data["sections"]], ["bar"])
        res = self.ops.patch(f"{self.base}/kot-sections/{station.id}/", {"name": "X"}, format="json")
        self.assertEqual(res.status_code, 404)
        audit = AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").latest("created_at")
        self.assertEqual(audit.payload["after"]["pass-pc"], ["supplier"])
        self.assertIn("supplier", audit.payload["created"])
        # GET → PUT unchanged keeps the same station.
        again = self.get_map()
        body = {"printers": [
            {k: p[k] for k in ("id", "branch_id", "bills", "kot", "cash_drawer", "section_ids", "supplier")}
            for p in again["printers"]
        ]}
        self.put_map(body)
        self.assertEqual(list(PrintStation.objects.filter(tenant=self.tenant, is_supplier=True)), [station])
        self.assertEqual(agent_prints_labels(self.pass_pc), ["Supplier"])

    def test_every_line_on_one_slip_then_new_items_only(self):
        self.put_map(self.full_map())
        order = create_order(tenant=self.tenant, table_label="T5")
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("2"))
        add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        jobs = self.kots(order)
        self.assertEqual(len(jobs), 3)
        kitchen = next(j for j in jobs if j.station.is_default_kitchen)
        bar = next(j for j in jobs if j.station == self.bar)
        (supplier,) = self.supplier_jobs(order)
        self.assertEqual(self.names(kitchen), ["Chicken Biryani"])
        self.assertEqual(self.names(bar), ["Lime Soda"])
        self.assertTrue(supplier.station.is_supplier)
        self.assertEqual(self.names(supplier), ["Chicken Biryani", "Lime Soda"])
        p = supplier.payload
        self.assertEqual(
            (p["station_name"], p["station_code"], p["kot_type"], p["kot_seq"], p["supplier"]),
            ("Supplier", "supplier", "new", 1, True),
        )
        self.assertEqual(p["table_label"], "T5")
        self.assertEqual([ln["quantity"] for ln in p["lines"]], ["2", "1"])
        # Add-on: only the new item, "Supplier - new items" + ADD-ON.
        add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        addon = self.supplier_jobs(order)[-1]
        self.assertEqual(self.names(addon), ["Lime Soda"])
        self.assertEqual(
            (addon.payload["station_name"], addon.payload["kot_type"], addon.payload["kot_seq"]),
            ("Supplier - new items", "addon", 2),
        )
        # The supplier printer claims only its own slips.
        polled = self.poll("pass-pc")
        self.assertEqual(len(polled), 2)
        self.assertTrue(all(j["payload"]["supplier"] for j in polled))
        self.assertTrue(all(not j["payload"].get("supplier") for j in self.poll("kitchen-pc")))

    def test_supplier_alone_still_gets_lines_nobody_else_prints(self):
        """Kitchen on the KDS, only a supplier printer: every line on its slip."""
        self.put_map({"printers": [self.tick(self.pass_pc, supplier=True)]})
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_kot_on_send)
        jobs = self.send(self.biryani, self.soda)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(self.names(jobs[0]), ["Chicken Biryani", "Lime Soda"])

    def test_cancel_slip(self):
        self.put_map(self.full_map())
        order = create_order(tenant=self.tenant, table_label="T2")
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        line.refresh_from_db()
        void_order_line(tenant=self.tenant, line=line, reason="Guest changed mind")
        cancel = self.supplier_jobs(order)[-1]
        self.assertEqual(
            (cancel.payload["station_name"], cancel.payload["kot_type"], cancel.payload["kot_seq"]),
            ("Supplier", "cancel", 2),
        )
        self.assertEqual(cancel.payload["reason"], "Guest changed mind")
        self.assertTrue(cancel.payload["lines"][0]["cancelled"])

    def test_table_move_slip(self):
        self.put_map(self.full_map())
        order = create_order(tenant=self.tenant, table_label="T1")
        for item in (self.biryani, self.soda):
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        jobs = enqueue_kot_move_jobs(
            tenant=self.tenant, order=order, lines=list(order.lines.all()),
            from_table="T1", to_table="T5",
        )
        self.assertEqual(len(jobs), 3)
        move = jobs[-1]
        self.assertEqual(move.kind, PrintJob.Kind.KOT_MOVE)
        self.assertTrue(move.station.is_supplier)
        self.assertEqual(sorted(self.names(move)), ["Chicken Biryani", "Lime Soda"])
        self.assertEqual((move.payload["station_name"], move.payload["supplier"]), ("Supplier", True))

    def test_two_supplier_printers_each_get_a_slip(self):
        second = self.make_agent("pass-2", age=4)
        self.put_map(self.full_map(more=[self.tick(second, supplier=True)]))
        stations = list(PrintStation.objects.filter(tenant=self.tenant, is_supplier=True).order_by("name"))
        self.assertEqual([(s.code, s.name) for s in stations], [("supplier", "Supplier"), ("supplier-2", "Supplier 2")])
        jobs = self.send(self.biryani)
        self.assertEqual(len([j for j in jobs if j.station.is_supplier]), 2)
        self.assertEqual(len(self.poll("pass-pc")), 1)
        self.assertEqual(len(self.poll("pass-2")), 1)

    def test_untick_removes_station_and_cancels_waiting_slips(self):
        self.put_map(self.full_map())
        jobs = self.send(self.biryani)
        waiting = next(j for j in jobs if j.station.is_supplier)
        self.put_map({"printers": [
            self.tick(self.kitchen_pc, bills=True, kot=True),
            self.tick(self.bar_pc, sections=[self.bar]),
            self.tick(self.pass_pc, kot=False),
        ]})
        self.assertFalse(PrintStation.objects.filter(tenant=self.tenant, is_supplier=True).exists())
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, PrintJob.Status.CANCELLED)
        self.pass_pc.refresh_from_db()
        self.assertTrue(self.pass_pc.prints_nothing)
        audit = AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").latest("created_at")
        self.assertEqual(audit.payload["removed"], ["supplier"])
        # Next send: no supplier slip.
        self.assertFalse(any(j.station.is_supplier for j in self.send(self.biryani)))

    def test_menu_codes_never_point_at_a_supplier(self):
        self.put_map(self.full_map())
        self.drinks.print_station = "supplier"
        self.drinks.save(update_fields=["print_station"])
        self.put_map(self.full_map())  # save clears it: shows (and prints) as plain KOT
        self.drinks.refresh_from_db()
        self.assertEqual(self.drinks.print_station, "")
        # A section named like it never takes the code.
        res = self.ops.post(f"{self.base}/kot-sections/", {"name": "Supplier"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["data"]["code"], "supplier-2")

    def test_supplier_must_be_true_or_false(self):
        res = self.put_map({"printers": [self.tick(self.pass_pc, supplier="yes")]}, expect=400)
        self.assertIn("printers[0].supplier", res.data["error"]["details"])
        self.assertFalse(PrintStation.objects.filter(tenant=self.tenant, is_supplier=True).exists())


class SupplierChoicesTests(SupplierFixture):
    """§ Supplier printer → Shop choices: full order again on add-ons / cancels."""

    def rows(self, job):
        return [(ln["name"], ln["quantity"], ln["cancelled"]) for ln in job.payload["lines"]]

    def test_full_order_on_add_on(self):
        data = self.put_map({**self.full_map(), "supplier_addon": "full_order"}).data["data"]
        self.assertEqual((data["supplier_addon"], data["supplier_cancel"]), ("full_order", "small"))
        audit = AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").latest("created_at")
        self.assertEqual((audit.payload["supplier_addon_before"], audit.payload["supplier_addon"]), ("new_items", "full_order"))
        order = create_order(tenant=self.tenant, table_label="T5")
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("2"))
        add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        first = self.supplier_jobs(order)[-1]
        self.assertEqual(first.payload["station_name"], "Supplier")  # the first slip is the whole order anyway
        add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        full = self.supplier_jobs(order)[-1]
        p = full.payload
        self.assertEqual(
            (p["station_name"], p["kot_type"], p["is_addon"], p["full_order"], p["kot_seq"]),
            ("Supplier - full order", "new", False, True, 2),
        )
        self.assertEqual(
            self.rows(full),
            [("Chicken Biryani", "2", False), ("Lime Soda", "1", False), ("Lime Soda (NEW)", "1", False)],
        )
        # The bar still gets its own ADD-ON with just the new soda.
        bar = [j for j in self.kots(order) if j.station == self.bar][-1]
        self.assertEqual((bar.payload["kot_type"], self.names(bar)), ("addon", ["Lime Soda"]))

    def test_full_order_on_cancel_and_small_slip_when_nothing_is_left(self):
        self.put_map({**self.full_map(), "supplier_cancel": "full_order"})
        order = create_order(tenant=self.tenant, table_label="T2")
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1"))
        soda = add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        soda.refresh_from_db()
        void_order_line(tenant=self.tenant, line=soda, reason="Guest changed mind")
        full = self.supplier_jobs(order)[-1]
        self.assertEqual(
            (full.payload["station_name"], full.payload["kot_type"], full.payload["reason"]),
            ("Supplier - full order", "new", "Guest changed mind"),
        )
        self.assertEqual(self.rows(full), [("Chicken Biryani", "1", False), ("Lime Soda", "1", True)])
        cancel_order(tenant=self.tenant, order=order, reason="Left")
        last = self.supplier_jobs(order)[-1]
        self.assertEqual((last.payload["station_name"], last.payload["kot_type"]), ("Supplier", "cancel"))
        self.assertEqual(self.rows(last), [("Chicken Biryani", "1", True)])

    def test_one_choice_for_every_branch_and_missing_is_unchanged(self):
        beach = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        self.put_map({**self.full_map(), "supplier_addon": "full_order", "supplier_cancel": "full_order"})
        rows = BranchPrintSettings.objects.filter(tenant=self.tenant)
        self.assertEqual(
            {(r.branch_id, r.supplier_addon, r.supplier_cancel) for r in rows},
            {(self.branch.id, "full_order", "full_order"), (beach.id, "full_order", "full_order")},
        )
        data = self.put_map(self.full_map()).data["data"]
        self.assertEqual((data["supplier_addon"], data["supplier_cancel"]), ("full_order", "full_order"))

    def test_bad_choice_is_refused(self):
        res = self.put_map({**self.full_map(), "supplier_addon": "everything"}, expect=400)
        self.assertIn("supplier_addon", res.data["error"]["details"])
        res = self.put_map({**self.full_map(), "supplier_cancel": None}, expect=400)
        self.assertIn("supplier_cancel", res.data["error"]["details"])
        self.assertFalse(PrintStation.objects.filter(tenant=self.tenant, is_supplier=True).exists())


class SupplierTablesTests(MapFixture):
    """§ Supplier printer → Tables: all tables, or picked tables + Takeaway & counter."""

    def setUp(self):
        super().setUp()
        self.pass_pc = self.make_agent("plain-pc", age=3)  # on the map, never a supplier
        self.pass1 = self.make_agent("pass-1", age=1)
        self.pass2 = self.make_agent("pass-2", age=2)
        self.t1 = create_table(tenant=self.tenant, code="P1", branch=self.branch, sort_order=1)
        self.t2 = create_table(tenant=self.tenant, code="P2", branch=self.branch, sort_order=2)

    def picks(self, p1=None, p2=None, **extra):
        rows = []
        for agent, pick in ((self.pass1, p1), (self.pass2, p2)):
            row = self.tick(agent, supplier=True)
            if pick is not None:
                row.update(pick)
            rows.append(row)
        return {"printers": rows, **extra}

    def supplier_slips(self, table=None):
        if table is not None:
            # One open ticket per table (Q6): close the earlier test ticket on this table first.
            from apps.orders.models import Order

            Order.objects.for_tenant(self.tenant).filter(table=table).exclude(
                status=Order.Status.CANCELLED
            ).update(status=Order.Status.CANCELLED)
        order = create_order(tenant=self.tenant, table=table, table_label="" if table else "Takeaway")
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        return sorted(
            j.station.agents.get().agent_id
            for j in PrintJob.objects.for_tenant(self.tenant).filter(order=order).select_related("station")
            if j.station and j.station.is_supplier
        )

    def test_picked_tables_and_takeaway(self):
        data = self.put_map(self.picks(
            {"supplier_tables": [str(self.t1.id)], "supplier_takeaway": False},
            {"supplier_tables": [str(self.t2.id)], "supplier_takeaway": True},
        )).data["data"]
        tables = {t["name"]: t["branch_id"] for t in data["tables"]}
        self.assertEqual((tables["P1"], tables["P2"]), (str(self.branch.id), str(self.branch.id)))
        r1, r2 = self.row(data, self.pass1), self.row(data, self.pass2)
        self.assertEqual((r1["supplier_tables"], r1["supplier_takeaway"]), ([str(self.t1.id)], False))
        self.assertEqual((r2["supplier_tables"], r2["supplier_takeaway"]), ([str(self.t2.id)], True))
        self.assertEqual(self.supplier_slips(self.t1), ["pass-1"])
        self.assertEqual(self.supplier_slips(self.t2), ["pass-2"])
        self.assertEqual(self.supplier_slips(None), ["pass-2"])  # takeaway / token / Counter
        audit = AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").latest("created_at")
        self.assertEqual(audit.payload["after"]["pass-1"], ["supplier:P1"])
        self.assertEqual(audit.payload["after"]["pass-2"], ["supplier:P2,takeaway"])

    def test_missing_keeps_picks_and_null_means_all(self):
        self.put_map(self.picks({"supplier_tables": [str(self.t1.id)], "supplier_takeaway": False}))
        data = self.put_map(self.picks()).data["data"]  # no keys: unchanged
        self.assertEqual(self.row(data, self.pass1)["supplier_tables"], [str(self.t1.id)])
        self.assertFalse(self.row(data, self.pass1)["supplier_takeaway"])
        # A new supplier printer starts on all tables + takeaway.
        self.assertEqual(
            (self.row(data, self.pass2)["supplier_tables"], self.row(data, self.pass2)["supplier_takeaway"]),
            (None, True),
        )
        self.assertEqual(self.supplier_slips(self.t2), ["pass-2"])
        data = self.put_map(self.picks({"supplier_tables": None})).data["data"]
        self.assertIsNone(self.row(data, self.pass1)["supplier_tables"])
        self.assertEqual(self.supplier_slips(self.t2), ["pass-1", "pass-2"])
        # Not a supplier: neutral values.
        plain = self.row(data, self.pass_pc)
        self.assertEqual((plain["supplier"], plain["supplier_tables"], plain["supplier_takeaway"]), (False, None, True))

    def test_move_reaches_old_and_new_side(self):
        self.put_map(self.picks(
            {"supplier_tables": [str(self.t1.id)], "supplier_takeaway": False},
            {"supplier_tables": [str(self.t2.id)], "supplier_takeaway": False},
        ))
        order = create_order(tenant=self.tenant, table=self.t1)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        move_order_table(tenant=self.tenant, order=order, table=self.t2)
        moves = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT_MOVE).select_related("station")
        self.assertEqual(
            sorted(j.station.agents.get().agent_id for j in moves if j.station.is_supplier),
            ["pass-1", "pass-2"],
        )

    def test_table_validation(self):
        other = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        far = create_table(tenant=self.tenant, code="B1", branch=other)
        for pick, field in (
            ({"supplier_tables": [str(far.id)]}, "printers[0].supplier_tables"),
            ({"supplier_tables": "P1"}, "printers[0].supplier_tables"),
            ({"supplier_tables": [], "supplier_takeaway": False}, "printers[0].supplier_tables"),
            ({"supplier_takeaway": "no"}, "printers[0].supplier_takeaway"),
        ):
            res = self.put_map(self.picks(pick), expect=400)
            self.assertIn(field, res.data["error"]["details"], pick)
        self.assertFalse(PrintStation.objects.filter(tenant=self.tenant, is_supplier=True).exists())
        # Takeaway only is fine.
        data = self.put_map(self.picks({"supplier_tables": [], "supplier_takeaway": True})).data["data"]
        self.assertEqual(self.row(data, self.pass1)["supplier_tables"], [])
        self.assertEqual(self.supplier_slips(self.t1), ["pass-2"])
        self.assertEqual(self.supplier_slips(None), ["pass-1", "pass-2"])
