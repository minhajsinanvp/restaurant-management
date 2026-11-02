"""Superadmin printer map + KOT sections + shop lockdown (print-jobs.md § Printer map)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_category, create_menu_item
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.orders.services import add_order_line, create_order, send_to_kitchen
from apps.printjobs.models import BranchPrintSettings, PrintAgent, PrintJob, PrintStation
from apps.printjobs.services import (
    ONLINE_WINDOW_SECONDS,
    create_station,
    enqueue_credit_note_if_enabled,
    enqueue_drawer_kick,
    enqueue_kot_move_jobs,
    enqueue_z_report_if_enabled,
    set_agent_stations,
    update_branch_print_settings,
)
from apps.printjobs.tokens import ensure_print_agent_token

ALL_KINDS = "bill,kot,credit_note,z_report,drawer_kick,kot_move"


class MapFixture(TestCase):
    slug = "mapcafe"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="Map Cafe", owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.owner = User.objects.get(email=f"owner@{self.slug}.test")
        self.branch = ensure_default_branch(tenant=self.tenant)
        ops = User.objects.create_superuser(
            email=f"ops@{self.slug}.test", password="ops-pass-12345",
            tenant=ensure_platform_tenant(), login_name=f"ops{self.slug}",
        )
        self.ops_user = ops
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.base = f"/api/v1/ops/tenants/{self.tenant.id}"
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.drinks = create_category(tenant=self.tenant, name="Drinks", print_station="bar")
        self.soda = create_menu_item(
            tenant=self.tenant, category=self.drinks, name="Lime Soda", base_price=Decimal("60.00")
        )
        self.agent_auth = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"PrintAgent {ensure_print_agent_token(self.tenant)}",
        }
        self.client = APIClient()

    # --- helpers -------------------------------------------------------------------

    def make_agent(self, agent_id, *, online=True, age=0, version="0.6.0", tenant=None):
        now = timezone.now()
        seen = now - timedelta(seconds=age)
        if not online:
            seen = now - timedelta(seconds=ONLINE_WINDOW_SECONDS + 60 + age)
        return PrintAgent.objects.create(
            tenant=tenant or self.tenant, agent_id=agent_id, agent_version=version,
            last_seen=seen, device_label=agent_id,
        )

    def stations(self):
        self.kitchen = create_station(
            tenant=self.tenant, name="Kitchen", is_default_kitchen=True, sort_order=1
        )
        self.bar = create_station(tenant=self.tenant, name="Bar", sort_order=2)
        self.counter = create_station(
            tenant=self.tenant, name="Counter", is_receipt=True, sort_order=3
        )

    def get_map(self):
        res = self.ops.get(f"{self.base}/printer-map/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def put_map(self, body, expect=200):
        res = self.ops.put(f"{self.base}/printer-map/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def tick(self, agent, *, bills=False, kot=False, cash_drawer=False, sections=(), **extra):
        return {
            "id": str(agent.id), "bills": bills, "kot": kot, "cash_drawer": cash_drawer,
            "section_ids": [str(s.id) for s in sections], **extra,
        }

    @staticmethod
    def row(data, agent):
        return next(p for p in data["printers"] if p["id"] == str(agent.id))

    def poll(self, agent_id, kinds=ALL_KINDS):
        res = self.client.get(
            f"/api/v1/print-jobs/?status=pending&agent_id={agent_id}&kinds={kinds}",
            **self.agent_auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def send(self, *items):
        order = create_order(tenant=self.tenant, table_label="T1")
        for item in items:
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        return list(
            PrintJob.objects.for_tenant(self.tenant)
            .filter(order=order, kind=PrintJob.Kind.KOT)
            .select_related("station")
            .order_by("created_at")
        )

    def close_bill(self):
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.biryani, quantity=Decimal("1"))
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="upi", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        return inv

    def bills(self):
        return list(PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL))


class PrinterMapGetTests(MapFixture):
    def test_single_printer_not_set_up_prints_everything(self):
        counter = self.make_agent("counter-pc")
        data = self.get_map()
        self.assertFalse(data["managed"])
        self.assertEqual(data["print_job_timeout_seconds"], 5)
        self.assertEqual(data["branches"], [{"id": str(self.branch.id), "name": self.branch.name, "is_default": True}])
        drinks = next(c for c in data["categories"] if c["id"] == str(self.drinks.id))
        self.assertEqual(drinks["print_station"], "")  # "bar" is not a section (no stations yet)
        self.assertEqual(data["sections"], [])
        row = self.row(data, counter)
        self.assertEqual(row["mode"], "default")
        self.assertEqual(row["branch_id"], str(self.branch.id))
        self.assertTrue(row["bills"] and row["kot"])
        self.assertFalse(row["cash_drawer"])
        self.assertEqual(row["section_ids"], [])
        self.assertTrue(row["supports_routing"])
        self.assertTrue(row["is_online"])
        self.assertEqual(row["agent_id"], "counter-pc")

    def test_set_modes_collisions_and_order(self):
        self.stations()
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True, drawer_pin=1)
        first = self.make_agent("counter-pc", age=1)
        second = self.make_agent("kitchen-pc", age=20)
        catch_all = self.make_agent("old-mac", online=False)
        quiet = self.make_agent("spare", age=5)
        set_agent_stations(tenant=self.tenant, agent=first, station_ids=[self.counter.id, self.kitchen.id])
        # kitchen collides with counter-pc (listed first) → kitchen-pc keeps only the bar
        set_agent_stations(tenant=self.tenant, agent=second, station_ids=[self.kitchen.id, self.bar.id])
        PrintAgent.objects.filter(pk=quiet.pk).update(prints_nothing=True)
        data = self.get_map()
        self.assertEqual(
            [p["agent_id"] for p in data["printers"]], ["counter-pc", "spare", "kitchen-pc", "old-mac"]
        )
        a, b, c, d = (self.row(data, x) for x in (first, second, catch_all, quiet))
        self.assertEqual((a["mode"], a["bills"], a["kot"], a["cash_drawer"], a["drawer_pin"]), ("set", True, True, True, 1))
        self.assertEqual((b["mode"], b["bills"], b["kot"], b["section_ids"]), ("set", False, False, [str(self.bar.id)]))
        self.assertEqual((c["mode"], c["bills"], c["kot"], c["section_ids"]), ("default", False, False, []))
        self.assertEqual((d["mode"], d["bills"], d["kot"]), ("nothing", False, False))
        self.assertEqual(
            data["sections"],
            [{"id": str(self.bar.id), "branch_id": str(self.branch.id), "code": "bar", "name": "Bar",
              "category_ids": [str(self.drinks.id)], "item_ids": []}],
        )
        drinks = next(cat for cat in data["categories"] if cat["id"] == str(self.drinks.id))
        self.assertEqual(drinks["print_station"], "bar")

    def test_catch_all_takes_what_no_other_printer_holds(self):
        self.stations()
        kitchen_pc = self.make_agent("kitchen-pc", age=1)
        counter_pc = self.make_agent("counter-pc", age=30)
        set_agent_stations(tenant=self.tenant, agent=kitchen_pc, station_ids=[self.kitchen.id])
        row = self.row(self.get_map(), counter_pc)
        self.assertEqual(row["mode"], "default")
        self.assertTrue(row["bills"])
        self.assertFalse(row["kot"])
        self.assertEqual(row["section_ids"], [str(self.bar.id)])

    def test_combined_station_is_bills_and_kot(self):
        both = create_station(tenant=self.tenant, name="Counter", is_receipt=True, is_default_kitchen=True)
        pc = self.make_agent("counter-pc")
        set_agent_stations(tenant=self.tenant, agent=pc, station_ids=[both.id])
        row = self.row(self.get_map(), pc)
        self.assertEqual((row["mode"], row["bills"], row["kot"]), ("set", True, True))

    def test_old_agent_does_not_support_routing(self):
        old = self.make_agent("old", version="0.3.2")
        self.assertFalse(self.row(self.get_map(), old)["supports_routing"])
        PrintAgent.objects.filter(pk=old.pk).update(agent_version="", last_poll_at=timezone.now())
        self.assertTrue(self.row(self.get_map(), old)["supports_routing"])

    def test_get_put_round_trip_keeps_routing(self):
        self.stations()
        first = self.make_agent("counter-pc", age=1)
        second = self.make_agent("kitchen-pc", age=20)
        catch_all = self.make_agent("old-mac", online=False)
        set_agent_stations(tenant=self.tenant, agent=first, station_ids=[self.counter.id, self.kitchen.id])
        set_agent_stations(tenant=self.tenant, agent=second, station_ids=[self.kitchen.id, self.bar.id])
        before = self.get_map()
        res = self.put_map({"printers": before["printers"]})  # GET shape goes back unchanged
        after = res.data["data"]
        self.assertTrue(after["managed"])
        for agent in (first, second, catch_all):
            b, a = self.row(before, agent), self.row(after, agent)
            self.assertEqual(
                (a["bills"], a["kot"], a["cash_drawer"], a["section_ids"]),
                (b["bills"], b["kot"], b["cash_drawer"], b["section_ids"]),
            )
        self.assertEqual(self.row(after, catch_all)["mode"], "nothing")
        self.assertEqual(self.row(after, second)["mode"], "set")
        second.refresh_from_db()
        self.assertEqual(list(second.stations.all()), [self.bar])  # kitchen collision dropped


class PrinterMapPutTests(MapFixture):
    def test_single_printer_bills_kot_and_drawer(self):
        pc = self.make_agent("counter-pc")
        res = self.put_map(
            {"printers": [self.tick(pc, bills=True, kot=True, cash_drawer=True, drawer_pin=1)]}
        )
        data = res.data["data"]
        self.assertTrue(data["managed"])
        row = self.row(data, pc)
        self.assertEqual((row["mode"], row["bills"], row["kot"], row["cash_drawer"], row["drawer_pin"]), ("set", True, True, True, 1))
        receipt = PrintStation.objects.get(tenant=self.tenant, is_receipt=True)
        kitchen = PrintStation.objects.get(tenant=self.tenant, is_default_kitchen=True)
        self.assertEqual((receipt.code, receipt.name), ("bills", "Bills"))
        self.assertEqual((kitchen.code, kitchen.name), ("kitchen", "Kitchen"))
        self.assertEqual(set(pc.stations.all()), {receipt, kitchen})
        settings = BranchPrintSettings.objects.get(tenant=self.tenant, branch=self.branch)
        self.assertTrue(settings.routing_managed)
        self.assertTrue(settings.cash_drawer_enabled)
        self.assertEqual(settings.drawer_pin, 1)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_bill_on_close)
        self.assertTrue(self.tenant.print_kot_on_send)
        audit = AuditLog.objects.get(tenant=self.tenant, action="print.map.update")
        self.assertEqual(audit.actor, self.ops_user)
        self.assertEqual(audit.payload["before"], {"counter-pc": ["bills", "kot"]})
        self.assertEqual(audit.payload["after"], {"counter-pc": ["bills", "cash_drawer", "kot"]})
        self.assertEqual(sorted(audit.payload["created"]), ["bills", "kitchen"])
        # Jobs route to it; a cash payment kicks the drawer on the same printer.
        self.close_bill()
        (bill,) = self.bills()
        self.assertEqual(bill.station, receipt)
        self.assertEqual([j["kind"] for j in self.poll("counter-pc")], ["bill"])

    def test_two_printers_split_with_a_section(self):
        self.stations()
        counter_pc = self.make_agent("counter-pc", age=1)
        kitchen_pc = self.make_agent("kitchen-pc", age=2)
        self.put_map({
            "printers": [
                self.tick(counter_pc, bills=True, cash_drawer=True),
                self.tick(kitchen_pc, kot=True, sections=[self.bar]),
            ],
            "print_job_timeout_seconds": 9999,
        })
        self.assertEqual(list(counter_pc.stations.all()), [self.counter])
        self.assertEqual(set(kitchen_pc.stations.all()), {self.kitchen, self.bar})
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.print_job_timeout_seconds, 600)  # clamped
        jobs = self.send(self.biryani, self.soda)
        self.assertEqual([j.station for j in jobs], [self.kitchen, self.bar])
        self.assertEqual(self.poll("counter-pc"), [])
        self.assertEqual(sorted(j["station_code"] for j in self.poll("kitchen-pc")), ["bar", "kitchen"])
        self.close_bill()
        self.assertEqual(self.poll("kitchen-pc"), [])  # no bills falling to the kitchen printer
        self.assertEqual([j["kind"] for j in self.poll("counter-pc")], ["bill"])

    def test_timeout_clamped_low(self):
        pc = self.make_agent("pc")
        self.put_map({"printers": [self.tick(pc, bills=True)], "print_job_timeout_seconds": 1})
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.print_job_timeout_seconds, 5)

    def test_validation_errors_write_nothing(self):
        self.stations()
        branch2 = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        bar2 = create_station(tenant=self.tenant, name="Bar", branch_id=branch2.id)
        other = provision_trial_tenant(
            slug="mapother", name="Other", owner_email="owner@mapother.test", password="pass12345"
        )
        foreign = self.make_agent("foreign", tenant=other)
        foreign_branch = ensure_default_branch(tenant=other)
        a = self.make_agent("counter-pc", age=1)
        b = self.make_agent("kitchen-pc", age=2)
        cases = [
            ({"printers": "x"}, "printers"),
            ({}, "printers"),
            ({"printers": [self.tick(foreign)]}, "printers[0].id"),
            ({"printers": [{"id": "not-a-uuid", "bills": True}]}, "printers[0].id"),
            ({"printers": [self.tick(a), self.tick(a)]}, "printers[1].id"),
            ({"printers": [self.tick(a, branch_id=str(foreign_branch.id))]}, "printers[0].branch_id"),
            ({"printers": [self.tick(a, bills=True), self.tick(b, bills=True)]}, "printers[1].bills"),
            ({"printers": [self.tick(a, kot=True), self.tick(b, kot=True)]}, "printers[1].kot"),
            ({"printers": [self.tick(a, sections=[self.bar]), self.tick(b, sections=[self.bar])]},
             "printers[1].section_ids"),
            ({"printers": [self.tick(a, cash_drawer=True)]}, "printers[0].cash_drawer"),
            ({"printers": [self.tick(a, sections=[bar2])]}, "printers[0].section_ids"),
            ({"printers": [self.tick(a, sections=[self.counter])]}, "printers[0].section_ids"),
            ({"printers": [self.tick(a, bills=True, drawer_pin=2)]}, "printers[0].drawer_pin"),
            ({"printers": [self.tick(a, bills=True, drawer_pin=True)]}, "printers[0].drawer_pin"),
            ({"printers": [self.tick(a, bills="yes")]}, "printers[0].bills"),
            ({"printers": [self.tick(a, kot=None)]}, "printers[0].kot"),
            ({"printers": [{**self.tick(a), "section_ids": "bar"}]}, "printers[0].section_ids"),
            ({"printers": [], "print_job_timeout_seconds": "20"}, "print_job_timeout_seconds"),
        ]
        for body, field in cases:
            with self.subTest(field=field, body=body):
                res = self.put_map(body, expect=400)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn(field, res.data["error"]["details"])
        res = self.put_map(
            {"printers": [self.tick(a, bills=True), self.tick(b, bills=True)]}, expect=400
        )
        self.assertEqual(
            res.data["error"]["message"],
            f"Bills can print on only one printer in {self.branch.name}. "
            "Untick it on one of: counter-pc, kitchen-pc.",
        )
        # Nothing above was written.
        self.assertFalse(BranchPrintSettings.objects.filter(tenant=self.tenant, routing_managed=True).exists())
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").exists())
        self.assertEqual(a.stations.count(), 0)

    def test_whole_map_unlisted_and_empty_print_nothing(self):
        self.stations()
        listed = self.make_agent("counter-pc", age=1)
        empty = self.make_agent("spare", age=2)
        unlisted = self.make_agent("kitchen-pc", age=3)
        set_agent_stations(tenant=self.tenant, agent=unlisted, station_ids=[self.kitchen.id])
        data = self.put_map({"printers": [self.tick(listed, bills=True), self.tick(empty)]}).data["data"]
        for agent in (empty, unlisted):
            agent.refresh_from_db()
            self.assertTrue(agent.prints_nothing)
            self.assertEqual(agent.stations.count(), 0)
            self.assertEqual(self.row(data, agent)["mode"], "nothing")
        listed.refresh_from_db()
        self.assertFalse(listed.prints_nothing)
        res = self.client.get(
            "/api/v1/print-jobs/agents/",
            HTTP_X_TENANT_SLUG=self.slug,
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.owner).key}",
        )
        rows = {r["agent_id"]: r for r in res.data["data"]}
        self.assertEqual(rows["spare"]["routing"], "none")
        self.assertTrue(rows["spare"]["prints_nothing"])
        self.assertEqual(rows["spare"]["stations"], [])
        self.assertEqual(rows["counter-pc"]["routing"], "stations")
        self.assertEqual(
            rows["counter-pc"]["stations"],
            [{"id": str(self.counter.id), "code": "counter", "name": "Counter",
              "branch_id": str(self.branch.id), "is_receipt": True, "is_default_kitchen": False,
          "is_supplier": False}],
        )
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_bill_on_close)
        self.assertFalse(self.tenant.print_kot_on_send)

    def test_split_combined_station_and_clear_its_categories(self):
        both = create_station(tenant=self.tenant, name="Counter", is_receipt=True, is_default_kitchen=True)
        # a section named "Kitchen" elsewhere owns the code "kitchen" → the split takes kitchen-2
        branch2 = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        create_station(tenant=self.tenant, name="Kitchen", branch_id=branch2.id)
        snacks = create_category(tenant=self.tenant, name="Snacks", print_station="counter")
        self.soda.print_station = "counter"
        self.soda.save(update_fields=["print_station"])
        p = self.make_agent("counter-pc", age=1)
        q = self.make_agent("kitchen-pc", age=2)
        set_agent_stations(tenant=self.tenant, agent=p, station_ids=[both.id])
        self.put_map({"printers": [self.tick(p, bills=True), self.tick(q, kot=True)]})
        both.refresh_from_db()
        self.assertTrue(both.is_receipt)
        self.assertFalse(both.is_default_kitchen)
        kitchen = PrintStation.objects.get(tenant=self.tenant, branch=self.branch, is_default_kitchen=True)
        self.assertEqual((kitchen.code, kitchen.name), ("kitchen-2", "Kitchen"))
        self.assertEqual(list(p.stations.all()), [both])
        self.assertEqual(list(q.stations.all()), [kitchen])
        snacks.refresh_from_db()
        self.soda.refresh_from_db()
        self.assertEqual(snacks.print_station, "")
        self.assertEqual(self.soda.print_station, "")
        self.drinks.refresh_from_db()
        self.assertEqual(self.drinks.print_station, "bar")  # unknown code: untouched
        audit = AuditLog.objects.get(tenant=self.tenant, action="print.map.update")
        self.assertEqual(audit.payload["split"], ["counter"])
        self.assertIn("counter", audit.payload["cleared_codes"])
        # KOTs now go to kitchen-pc only.
        jobs = self.send(self.biryani)
        self.assertEqual([j.station for j in jobs], [kitchen])

    def test_create_on_demand_only_what_is_ticked(self):
        pc = self.make_agent("counter-pc")
        self.put_map({"printers": [self.tick(pc, bills=True)]})
        self.assertTrue(PrintStation.objects.filter(tenant=self.tenant, is_receipt=True, code="bills").exists())
        self.assertFalse(PrintStation.objects.filter(tenant=self.tenant, is_default_kitchen=True).exists())
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_bill_on_close)
        self.assertFalse(self.tenant.print_kot_on_send)

    def test_section_only_turns_kot_switch_on(self):
        self.stations()
        pc = self.make_agent("bar-pc")
        self.put_map({"printers": [self.tick(pc, sections=[self.bar])]})
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.print_bill_on_close)
        self.assertTrue(self.tenant.print_kot_on_send)
        settings = BranchPrintSettings.objects.get(tenant=self.tenant, branch=self.branch)
        self.assertFalse(settings.cash_drawer_enabled)

    def test_drawer_off_when_no_bills_printer(self):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True, drawer_pin=1)
        pc = self.make_agent("kitchen-pc")
        self.put_map({"printers": [self.tick(pc, kot=True)]})
        settings = BranchPrintSettings.objects.get(tenant=self.tenant, branch=self.branch)
        self.assertFalse(settings.cash_drawer_enabled)
        self.assertEqual(settings.drawer_pin, 1)  # kept (only set when sent with Bills)

    def test_settings_get_shows_routing_managed(self):
        auth = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=self.owner).key}",
        }
        res = self.client.get("/api/v1/print-jobs/settings/", **auth)
        self.assertFalse(res.data["data"]["branches"][0]["routing_managed"])
        self.put_map({"printers": []})
        res = self.client.get("/api/v1/print-jobs/settings/", **auth)
        self.assertTrue(res.data["data"]["branches"][0]["routing_managed"])
        self.assertFalse(res.data["data"]["print_bill_on_close"])
        self.assertFalse(res.data["data"]["print_kot_on_send"])


class ManagedRoutingTests(MapFixture):
    def manage(self, *ticks):
        self.put_map({"printers": list(ticks)})
        self.tenant.refresh_from_db()

    def test_kot_unticked_and_section_ticked_prints_only_the_section(self):
        self.stations()
        bar_pc = self.make_agent("bar-pc")
        self.manage(self.tick(bar_pc, sections=[self.bar]))
        jobs = self.send(self.biryani, self.soda)  # biryani → kitchen (nobody), soda → bar
        self.assertEqual([j.station for j in jobs], [self.bar])
        self.assertEqual([ln["name"] for ln in jobs[0].payload["lines"]], ["Lime Soda"])

    def test_kot_move_skips_stations_without_printer(self):
        self.stations()
        bar_pc = self.make_agent("bar-pc")
        self.manage(self.tick(bar_pc, sections=[self.bar]))
        order = create_order(tenant=self.tenant, table_label="T1")
        for item in (self.biryani, self.soda):
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        jobs = enqueue_kot_move_jobs(
            tenant=self.tenant, order=order, lines=list(order.lines.all()),
            from_table="T1", to_table="T5",
        )
        self.assertEqual([j.station for j in jobs], [self.bar])
        self.assertEqual([ln["name"] for ln in jobs[0].payload["lines"]], ["Lime Soda"])

    def test_bill_credit_note_z_and_drawer_skip_without_bills_printer(self):
        self.stations()
        pc = self.make_agent("kitchen-pc")
        self.manage(self.tick(pc, kot=True))
        # Force the switches on to isolate the managed skip itself.
        self.tenant.print_bill_on_close = True
        self.tenant.save(update_fields=["print_bill_on_close"])
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True)
        self.close_bill()
        self.assertEqual(self.bills(), [])
        z = SimpleNamespace(snapshot={}, branch_id=self.branch.id)
        self.assertIsNone(enqueue_z_report_if_enabled(tenant=self.tenant, z_report=z))
        note = SimpleNamespace(invoice=SimpleNamespace(branch_id=self.branch.id))
        self.assertIsNone(enqueue_credit_note_if_enabled(tenant=self.tenant, note=note))
        self.assertIsNone(enqueue_drawer_kick(tenant=self.tenant, reason="no_sale"))
        res = self.client.post(
            "/api/v1/print-jobs/drawer/open/", {"reason": "Count float"}, format="json",
            HTTP_X_TENANT_SLUG=self.slug,
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.owner).key}",
        )
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data["error"]["code"], "cash_drawer_disabled")
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action="cash_drawer.open").exists())
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exclude(kind=PrintJob.Kind.KOT).exists())

    def test_removed_bills_printer_stops_bills(self):
        pc = self.make_agent("counter-pc", online=False)
        self.manage(self.tick(pc, bills=True))
        self.close_bill()
        self.assertEqual(len(self.bills()), 1)
        res = self.ops.delete(f"{self.base}/print-agents/{pc.id}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.close_bill()
        self.assertEqual(len(self.bills()), 1)  # the second bill had no printer → no job
        self.assertFalse(any(p["bills"] for p in self.get_map()["printers"]))

    def test_unmanaged_shop_keeps_jobs_for_unassigned_stations(self):
        self.stations()
        jobs = self.send(self.biryani, self.soda)
        self.assertEqual([j.station for j in jobs], [self.kitchen, self.bar])
        self.close_bill()
        self.assertEqual([j.station for j in self.bills()], [self.counter])

    def test_prints_nothing_agent_claims_nothing(self):
        self.stations()
        pc = self.make_agent("counter-pc")
        spare = self.make_agent("spare")
        self.manage(self.tick(pc, bills=True, kot=True, sections=[self.bar]))
        self.send(self.biryani)
        PrintJob.objects.create(tenant=self.tenant, kind=PrintJob.Kind.BILL)  # unrouted
        self.assertEqual(self.poll("spare"), [])
        spare.refresh_from_db()
        self.assertTrue(spare.prints_nothing)
        self.assertEqual(
            PrintJob.objects.for_tenant(self.tenant).filter(status=PrintJob.Status.PENDING).count(), 2
        )

    def test_new_print_app_in_managed_shop_prints_nothing(self):
        heartbeat = "/api/v1/print-jobs/agent/heartbeat/"
        res = self.client.post(heartbeat, {"agent_id": "before"}, format="json", **self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.data["data"]["prints_nothing"])
        self.assertEqual(res.data["data"]["routing"], "all")
        before = PrintAgent.objects.get(tenant=self.tenant, agent_id="before")
        self.manage(self.tick(before, bills=True, kot=True))
        res = self.client.post(heartbeat, {"agent_id": "new-mac"}, format="json", **self.agent_auth)
        self.assertTrue(res.data["data"]["prints_nothing"])
        self.assertEqual(res.data["data"]["routing"], "none")
        self.poll("new-win")
        self.assertTrue(PrintAgent.objects.get(tenant=self.tenant, agent_id="new-win").prints_nothing)
        # A known agent's heartbeat never flips it.
        self.client.post(heartbeat, {"agent_id": "before"}, format="json", **self.agent_auth)
        before.refresh_from_db()
        self.assertFalse(before.prints_nothing)


class KotSectionTests(MapFixture):
    def post(self, body, expect=201):
        res = self.ops.post(f"{self.base}/kot-sections/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.data.get("data") if expect < 300 else res.data

    def patch(self, section_id, body, expect=200):
        res = self.ops.patch(f"{self.base}/kot-sections/{section_id}/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.data.get("data") if expect < 300 else res.data

    def test_create_update_delete_with_category_moves(self):
        snacks = create_category(tenant=self.tenant, name="Snacks")
        bar = self.post({"name": "Bar", "category_ids": [str(self.drinks.id)]})
        self.assertEqual((bar["code"], bar["name"], bar["branch_id"]), ("bar", "Bar", str(self.branch.id)))
        self.assertEqual(bar["category_ids"], [str(self.drinks.id)])
        juice = self.post({"name": "Juice Bar"})
        self.assertEqual(juice["code"], "juice-bar")
        self.assertEqual(juice["category_ids"], [])
        # move Drinks into Juice Bar: it leaves Bar
        juice = self.patch(juice["id"], {"category_ids": [str(self.drinks.id), str(snacks.id)]})
        self.assertEqual(set(juice["category_ids"]), {str(self.drinks.id), str(snacks.id)})
        self.drinks.refresh_from_db()
        self.assertEqual(self.drinks.print_station, "juice-bar")
        sections = {s["code"]: s for s in self.get_map()["sections"]}
        self.assertEqual(sections["bar"]["category_ids"], [])
        # replace: Snacks not listed → back to ""
        juice = self.patch(juice["id"], {"name": "Juices", "category_ids": [str(self.drinks.id)]})
        self.assertEqual((juice["name"], juice["code"]), ("Juices", "juice-bar"))
        snacks.refresh_from_db()
        self.assertEqual(snacks.print_station, "")
        # in a managed branch, a printer left with no station prints nothing
        pc = self.make_agent("juice-pc")
        self.put_map({"printers": [self.tick(pc, sections=[PrintStation.objects.get(pk=juice["id"])])]})
        res = self.ops.delete(f"{self.base}/kot-sections/{juice['id']}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"id": juice["id"], "deleted": True})
        self.assertFalse(PrintStation.objects.filter(pk=juice["id"]).exists())
        self.drinks.refresh_from_db()
        self.assertEqual(self.drinks.print_station, "")
        pc.refresh_from_db()
        self.assertTrue(pc.prints_nothing)
        actions = list(
            AuditLog.objects.filter(tenant=self.tenant, action__startswith="print.section.")
            .order_by("created_at").values_list("action", flat=True)
        )
        self.assertEqual(
            actions,
            ["print.section.create", "print.section.create", "print.section.update",
             "print.section.update", "print.section.delete"],
        )
        delete_row = AuditLog.objects.get(tenant=self.tenant, action="print.section.delete")
        self.assertEqual(delete_row.actor, self.ops_user)
        self.assertEqual(delete_row.payload["agents"], ["juice-pc"])

    def test_inactive_category_keeps_its_section_on_replace(self):
        bar = self.post({"name": "Bar", "category_ids": [str(self.drinks.id)]})
        Category.objects.filter(pk=self.drinks.pk).update(is_active=False)
        self.patch(bar["id"], {"category_ids": []})
        self.drinks.refresh_from_db()
        self.assertEqual(self.drinks.print_station, "bar")

    def test_delete_keeps_categories_when_another_branch_has_the_code(self):
        branch2 = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        bar = self.post({"name": "Bar", "category_ids": [str(self.drinks.id)]})
        bar2 = self.post({"name": "Bar", "branch_id": str(branch2.id)})
        self.assertEqual(bar2["code"], "bar")  # one code, every branch's menu routes to its bar
        self.assertEqual(bar2["category_ids"], [str(self.drinks.id)])
        self.ops.delete(f"{self.base}/kot-sections/{bar['id']}/")
        self.drinks.refresh_from_db()
        self.assertEqual(self.drinks.print_station, "bar")

    def test_codes_never_collide_with_bills_or_kitchen(self):
        create_station(tenant=self.tenant, name="Bills", is_receipt=True)
        section = self.post({"name": "Bills"})
        self.assertEqual(section["code"], "bills-2")
        nameless = self.post({"name": "ബാർ"})
        self.assertEqual(nameless["code"], "section")

    def test_validation_and_not_found(self):
        receipt = create_station(tenant=self.tenant, name="Counter", is_receipt=True)
        kitchen = create_station(tenant=self.tenant, name="Kitchen", is_default_kitchen=True)
        other = provision_trial_tenant(
            slug="secother", name="Other", owner_email="owner@secother.test", password="pass12345"
        )
        foreign_cat = create_category(tenant=other, name="Theirs")
        foreign_section = create_station(tenant=other, name="Bar")
        self.post({"name": ""}, expect=400)
        self.post({"name": "x" * 65}, expect=400)
        self.post({"name": "Bar", "branch_id": str(ensure_default_branch(tenant=other).id)}, expect=400)
        err = self.post({"name": "Bar", "category_ids": [str(foreign_cat.id)]}, expect=400)
        self.assertIn("category_ids", err["error"]["details"])
        self.post({"name": "Bar", "category_ids": ["nope"]}, expect=400)
        self.assertFalse(PrintStation.objects.filter(tenant=self.tenant, code="bar").exists())
        bar = self.post({"name": "Bar"})
        self.post({"name": "bar"}, expect=400)  # same name in the branch
        self.patch(bar["id"], {"code": "x"}, expect=400)
        self.patch(bar["id"], {"branch_id": str(self.branch.id)}, expect=400)
        self.patch(bar["id"], {}, expect=400)
        self.patch(bar["id"], {"category_ids": "drinks"}, expect=400)
        for station in (receipt, kitchen, foreign_section):
            with self.subTest(station=station.code):
                self.patch(station.id, {"name": "X"}, expect=404)
                res = self.ops.delete(f"{self.base}/kot-sections/{station.id}/")
                self.assertEqual(res.status_code, 404)
        foreign_cat.refresh_from_db()
        self.assertEqual(foreign_cat.print_station, "")


class OpsPermissionTests(MapFixture):
    def urls(self, tenant_id):
        section = create_station(tenant=self.tenant, name="Bar")
        agent = self.make_agent("old", online=False)
        base = f"/api/v1/ops/tenants/{tenant_id}"
        return [
            ("get", f"{base}/printer-map/"),
            ("put", f"{base}/printer-map/"),
            ("post", f"{base}/kot-sections/"),
            ("patch", f"{base}/kot-sections/{section.id}/"),
            ("delete", f"{base}/kot-sections/{section.id}/"),
            ("delete", f"{base}/print-agents/{agent.id}/"),
        ]

    def test_shop_owner_cannot_use_ops_endpoints(self):
        owner = APIClient()
        owner.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.owner).key}",
            HTTP_X_TENANT_SLUG=self.slug,
        )
        for method, url in self.urls(self.tenant.id):
            with self.subTest(method=method, url=url):
                res = getattr(owner, method)(url, {"printers": []}, format="json")
                self.assertIn(res.status_code, (401, 403))
        self.assertEqual(PrintStation.objects.filter(tenant=self.tenant).count(), 1)
        self.assertFalse(BranchPrintSettings.objects.filter(tenant=self.tenant).exists())

    def test_platform_tenant_is_refused(self):
        platform = ensure_platform_tenant()
        for method, url in self.urls(platform.id)[:3]:
            with self.subTest(method=method):
                res = getattr(self.ops, method)(url, {"printers": [], "name": "X"}, format="json")
                self.assertEqual(res.status_code, 400, res.content)

    def test_ops_agent_delete_other_shops_agent_is_not_found(self):
        other = provision_trial_tenant(
            slug="opsdelother", name="Other", owner_email="owner@opsdelother.test", password="pass12345"
        )
        foreign = self.make_agent("theirs", online=False, tenant=other)
        res = self.ops.delete(f"{self.base}/print-agents/{foreign.id}/")
        self.assertEqual(res.status_code, 404)
        self.assertTrue(PrintAgent.objects.filter(pk=foreign.pk).exists())


class ShopLockdownTests(MapFixture):
    def setUp(self):
        super().setUp()
        self.station = create_station(tenant=self.tenant, name="Kitchen", is_default_kitchen=True)
        self.agent = self.make_agent("old", online=False)
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="pass12345", role="cashier"
        )
        kitchen = User.objects.create_user(
            tenant=self.tenant, login_name="chef", password="pass12345", role="kitchen"
        )
        self.tokens = {
            user.role: Token.objects.create(user=user).key for user in (self.owner, cashier, kitchen)
        }

    def auth(self, role):
        return {"HTTP_X_TENANT_SLUG": self.slug, "HTTP_AUTHORIZATION": f"Token {self.tokens[role]}"}

    def test_every_role_gets_managed_by_support(self):
        writes = [
            ("patch", f"/api/v1/print-jobs/agents/{self.agent.id}/", {"station_ids": []}),
            ("delete", f"/api/v1/print-jobs/agents/{self.agent.id}/", None),
            ("post", "/api/v1/print-jobs/stations/", {"name": "Bar"}),
            ("patch", f"/api/v1/print-jobs/stations/{self.station.id}/", {"name": "X"}),
            ("delete", f"/api/v1/print-jobs/stations/{self.station.id}/", None),
            ("patch", "/api/v1/print-jobs/settings/", {"print_kot_on_send": False}),
        ]
        for role in self.tokens:
            for method, url, body in writes:
                with self.subTest(role=role, method=method, url=url):
                    res = getattr(self.client, method)(url, body, format="json", **self.auth(role))
                    self.assertEqual(res.status_code, 403, res.content)
                    self.assertEqual(res.data["error"]["code"], "managed_by_support")
                    self.assertEqual(
                        res.data["error"]["message"], "Printer setup is managed by MeelMate support."
                    )
        self.assertTrue(PrintAgent.objects.filter(pk=self.agent.pk).exists())
        self.station.refresh_from_db()
        self.assertEqual(self.station.name, "Kitchen")
        self.assertEqual(PrintStation.objects.filter(tenant=self.tenant).count(), 1)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_kot_on_send)

    def test_reads_stay_open(self):
        for url in ("/api/v1/print-jobs/agents/", "/api/v1/print-jobs/stations/", "/api/v1/print-jobs/settings/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url, **self.auth("cashier")).status_code, 200)

    def test_catalog_print_station_input_is_ignored(self):
        auth = self.auth("owner")
        res = self.client.post(
            "/api/v1/catalog/categories/", {"name": "Mocktails", "print_station": "bar"},
            format="json", **auth,
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["data"]["print_station"], "")
        res = self.client.patch(
            f"/api/v1/catalog/categories/{self.drinks.id}/", {"name": "Cool Drinks", "print_station": ""},
            format="json", **auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["name"], "Cool Drinks")
        self.assertEqual(res.data["data"]["print_station"], "bar")  # still returned, unchanged
        res = self.client.patch(
            f"/api/v1/catalog/categories/{self.drinks.id}/", {"print_station": "kitchen"},
            format="json", **auth,
        )
        self.assertEqual(res.status_code, 400)  # nothing else to update
        res = self.client.patch(
            f"/api/v1/catalog/items/{self.soda.id}/", {"name": "Soda", "print_station": "bar"},
            format="json", **auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["print_station"], "")
        self.soda.refresh_from_db()
        self.drinks.refresh_from_db()
        self.assertEqual((self.soda.name, self.soda.print_station), ("Soda", ""))
        self.assertEqual(self.drinks.print_station, "bar")


class KotSectionItemTests(MapFixture):
    """KOT sections pick single menu items too (print-jobs.md § KOT sections, slice 4)."""

    def setUp(self):
        super().setUp()
        self.tea = create_menu_item(
            tenant=self.tenant, category=self.drinks, name="Masala Tea", base_price=Decimal("20.00")
        )

    def section(self, body, section_id=None, expect=None):
        if section_id:
            res = self.ops.patch(f"{self.base}/kot-sections/{section_id}/", body, format="json")
        else:
            res = self.ops.post(f"{self.base}/kot-sections/", body, format="json")
        self.assertEqual(res.status_code, expect or (200 if section_id else 201), res.content)
        return res.data["data"] if res.status_code < 300 else res.data

    def test_item_section_wins_over_its_category(self):
        juice = self.section({"name": "Juice", "category_ids": [str(self.drinks.id)]})
        tea = self.section({"name": "Tea counter", "item_ids": [str(self.tea.id)]})
        self.assertEqual((tea["code"], tea["item_ids"], tea["category_ids"]), ("tea-counter", [str(self.tea.id)], []))
        kitchen_pc, juice_pc, tea_pc = (self.make_agent(a) for a in ("kitchen-pc", "juice-pc", "tea-pc"))
        stations = {s.code: s for s in PrintStation.objects.filter(tenant=self.tenant)}
        self.put_map({"printers": [
            self.tick(kitchen_pc, kot=True),
            self.tick(juice_pc, sections=[stations["juice"]]),
            self.tick(tea_pc, sections=[stations["tea-counter"]]),
        ]})
        jobs = self.send(self.biryani, self.soda, self.tea)
        by_station = {j.station.code: [ln["name"] for ln in j.payload["lines"]] for j in jobs}
        self.assertEqual(by_station["juice"], ["Lime Soda"])
        self.assertEqual(by_station["tea-counter"], ["Masala Tea"])
        self.assertEqual(by_station["kitchen"], ["Chicken Biryani"])
        data = self.get_map()
        sections = {s["code"]: s for s in data["sections"]}
        self.assertEqual(sections["tea-counter"]["item_ids"], [str(self.tea.id)])
        self.assertEqual(sections["juice"]["item_ids"], [])
        items = {i["name"]: i for i in data["items"]}
        self.assertEqual(items["Masala Tea"]["print_station"], "tea-counter")
        self.assertEqual(items["Masala Tea"]["category_id"], str(self.drinks.id))
        self.assertEqual(items["Lime Soda"]["print_station"], "")  # follows its category
        self.assertEqual(juice["category_ids"], [str(self.drinks.id)])

    def test_ticking_moves_an_item_and_replace_unlists_it(self):
        a = self.section({"name": "Counter A", "item_ids": [str(self.tea.id)]})
        b = self.section({"name": "Counter B"})
        b = self.section({"item_ids": [str(self.tea.id), str(self.soda.id)]}, b["id"])
        self.tea.refresh_from_db()
        self.assertEqual(self.tea.print_station, "counter-b")
        self.assertEqual(self.section({"name": "Counter A"}, a["id"])["item_ids"], [])
        b = self.section({"item_ids": [str(self.soda.id)]}, b["id"])
        self.tea.refresh_from_db()
        self.assertEqual(self.tea.print_station, "")
        row = AuditLog.objects.filter(tenant=self.tenant, action="print.section.update").latest("created_at")
        self.assertEqual(
            (sorted(row.payload["before"]["item_ids"]), row.payload["after"]["item_ids"]),
            (sorted([str(self.tea.id), str(self.soda.id)]), [str(self.soda.id)]),
        )
        # Deleting the section sends its items back to their category.
        res = self.ops.delete(f"{self.base}/kot-sections/{b['id']}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.soda.refresh_from_db()
        self.assertEqual(self.soda.print_station, "")
        delete_row = AuditLog.objects.get(tenant=self.tenant, action="print.section.delete")
        self.assertEqual(delete_row.payload["item_ids"], [str(self.soda.id)])

    def test_item_validation(self):
        other = provision_trial_tenant(
            slug="othermap", name="Other", owner_email="owner@othermap.test", password="pass12345"
        )
        stranger = MenuItem.objects.for_tenant(other).first()
        for body in ({"name": "X", "item_ids": [str(stranger.id)]}, {"name": "Y", "item_ids": "tea"},
                     {"name": "Z", "item_ids": ["nope"]}):
            err = self.section(body, expect=400)
            self.assertIn("item_ids", err["error"]["details"], body)
        stranger.refresh_from_db()
        self.assertEqual(stranger.print_station, "")
