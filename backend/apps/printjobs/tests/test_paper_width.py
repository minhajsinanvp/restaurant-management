"""Paper width chosen by superadmin (print-jobs.md § Paper width, print-agent.md § Paper from
superadmin, receipt.md § UI): printer map GET / PUT, heartbeat response, receipt ``paper_mm``."""
from __future__ import annotations

from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.receipt import build_receipt
from apps.billing.services import add_invoice_line, create_invoice
from apps.core.models import Branch, Tenant
from apps.core.services import provision_trial_tenant
from apps.printjobs.models import BranchPrintSettings, PrintAgent
from apps.printjobs.services import bill_paper_mm, create_station, set_agent_stations
from apps.printjobs.tests.test_printer_map import MapFixture

HEARTBEAT = "/api/v1/print-jobs/agent/heartbeat/"


class PaperFixture(MapFixture):
    slug = "papercafe"

    def owner_client(self) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.owner).key}",
            HTTP_X_TENANT_SLUG=self.slug,
        )
        return client

    def open_bill(self, *, branch=None):
        inv = create_invoice(tenant=self.tenant, branch=branch)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.biryani, quantity=Decimal("1"))
        inv.refresh_from_db()
        return inv

    def heartbeat(self, agent_id, **body):
        res = self.client.post(
            HEARTBEAT, {"agent_id": agent_id, **body}, format="json", **self.agent_auth
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def set_paper(self, agent, paper_mm):
        PrintAgent.objects.filter(pk=agent.pk).update(paper_mm=paper_mm)

    def set_shop_paper(self, paper_mm):
        Tenant.objects.filter(pk=self.tenant.pk).update(receipt_paper_mm=paper_mm)
        self.tenant.refresh_from_db()

    def last_audit(self):
        return AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").latest("created_at")


class PrinterMapPaperGetTests(PaperFixture):
    def test_defaults_reported_and_supports(self):
        new = self.make_agent("counter-pc", version="0.8.0")
        old = self.make_agent("kitchen-pc", version="0.7.0", age=5)
        PrintAgent.objects.filter(pk=new.pk).update(meta={"paper_mm": 58})
        data = self.get_map()
        a, b = self.row(data, new), self.row(data, old)
        self.assertEqual((a["paper_mm"], a["reported_paper_mm"], a["supports_paper"]), (None, 58, True))
        self.assertEqual((b["paper_mm"], b["reported_paper_mm"], b["supports_paper"]), (None, None, False))

    def test_reported_paper_only_58_or_80(self):
        pc = self.make_agent("counter-pc", version="0.8.0")
        for meta, want in (
            ({"paper_mm": 80}, 80),
            ({"paper_mm": "80"}, None),
            ({"paper_mm": 72}, None),
            ({"paper_mm": True}, None),
            ({"paper_mm": None}, None),
            ({}, None),
        ):
            with self.subTest(meta=meta):
                PrintAgent.objects.filter(pk=pc.pk).update(meta=meta)
                self.assertEqual(self.row(self.get_map(), pc)["reported_paper_mm"], want)

    def test_supports_paper_by_version_only(self):
        pc = self.make_agent("counter-pc", version="0.7.9")
        for version, want in (("0.8.0", True), ("v0.8.1-beta", True), ("0.10.0", True), ("1.0", True),
                              ("0.7.9", False), ("", False), ("junk", False)):
            with self.subTest(version=version):
                # A poll proves routing (0.4.0), never paper.
                PrintAgent.objects.filter(pk=pc.pk).update(agent_version=version, last_poll_at=timezone.now())
                self.assertEqual(self.row(self.get_map(), pc)["supports_paper"], want)


class PrinterMapPaperPutTests(PaperFixture):
    def test_set_keep_and_clear_with_audit(self):
        counter = self.make_agent("counter-pc", version="0.8.0", age=1)
        kitchen = self.make_agent("kitchen-pc", version="0.8.0", age=2)
        data = self.put_map({
            "printers": [
                self.tick(counter, bills=True, paper_mm=58),
                self.tick(kitchen, kot=True, paper_mm=80),
            ]
        }).data["data"]
        self.assertEqual(self.row(data, counter)["paper_mm"], 58)
        self.assertEqual(self.row(data, kitchen)["paper_mm"], 80)
        counter.refresh_from_db()
        self.assertEqual(counter.paper_mm, 58)
        audit = AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").latest("created_at")
        self.assertEqual(audit.payload["before"], {"counter-pc": ["bills", "kot"], "kitchen-pc": []})
        self.assertEqual(
            audit.payload["after"], {"counter-pc": ["bills", "paper:58"], "kitchen-pc": ["kot", "paper:80"]}
        )

        # Missing = unchanged; null = back to the app's config.
        data = self.put_map({
            "printers": [self.tick(counter, bills=True), self.tick(kitchen, kot=True, paper_mm=None)]
        }).data["data"]
        self.assertEqual(self.row(data, counter)["paper_mm"], 58)
        self.assertIsNone(self.row(data, kitchen)["paper_mm"])
        audit = AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").latest("created_at")
        self.assertEqual(audit.payload["before"]["kitchen-pc"], ["kot", "paper:80"])
        self.assertEqual(audit.payload["after"]["kitchen-pc"], ["kot"])

    def test_unlisted_printer_keeps_its_paper(self):
        listed = self.make_agent("counter-pc", version="0.8.0", age=1)
        spare = self.make_agent("spare", version="0.8.0", age=2)
        self.set_paper(spare, 58)
        self.put_map({"printers": [self.tick(listed, bills=True)]})
        spare.refresh_from_db()
        self.assertTrue(spare.prints_nothing)
        self.assertEqual(spare.paper_mm, 58)

    def test_get_put_round_trip_keeps_paper(self):
        pc = self.make_agent("counter-pc", version="0.8.0")
        self.set_paper(pc, 58)
        before = self.get_map()
        after = self.put_map({"printers": before["printers"]}).data["data"]
        self.assertEqual(self.row(after, pc)["paper_mm"], 58)

    def test_bad_paper_is_400_and_writes_nothing(self):
        a = self.make_agent("counter-pc", version="0.8.0", age=1)
        b = self.make_agent("kitchen-pc", version="0.8.0", age=2)
        self.set_paper(b, 80)
        for bad in (72, 0, "58", "80mm", True, 58.0, 80.5, [58], {"mm": 58}):
            with self.subTest(bad=bad):
                res = self.put_map(
                    {"printers": [self.tick(a, bills=True, paper_mm=58), self.tick(b, kot=True, paper_mm=bad)]},
                    expect=400,
                )
                error = res.data["error"]
                self.assertEqual(error["code"], "validation_error")
                self.assertEqual(error["details"], {"printers[1].paper_mm": ["Paper must be 58 or 80 mm"]})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.paper_mm, b.paper_mm), (None, 80))
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").exists())
        self.assertFalse(BranchPrintSettings.objects.filter(tenant=self.tenant, routing_managed=True).exists())

    def test_any_app_version_can_be_set(self):
        old = self.make_agent("counter-pc", version="0.7.0")
        data = self.put_map({"printers": [self.tick(old, bills=True, paper_mm=58)]}).data["data"]
        row = self.row(data, old)
        self.assertEqual((row["paper_mm"], row["supports_paper"]), (58, False))
        # The app keeps its config until it is updated, but browser bills use it now.
        self.assertEqual(self.heartbeat("counter-pc", agent_version="0.7.0")["paper_mm"], 58)
        inv = self.open_bill()
        res = self.owner_client().get(f"/api/v1/billing/invoices/{inv.id}/receipt/")
        self.assertEqual(res.data["data"]["paper_mm"], 58)

    def test_other_shops_printer_is_untouched(self):
        other = provision_trial_tenant(
            slug="paperother", name="Other", owner_email="owner@paperother.test", password="pass12345"
        )
        foreign = self.make_agent("foreign", tenant=other, version="0.8.0")
        res = self.put_map({"printers": [self.tick(foreign, bills=True, paper_mm=58)]}, expect=400)
        self.assertIn("printers[0].id", res.data["error"]["details"])
        foreign.refresh_from_db()
        self.assertIsNone(foreign.paper_mm)


class HeartbeatPaperTests(PaperFixture):
    def test_response_carries_paper_and_meta_is_reported(self):
        data = self.heartbeat("counter-pc", agent_version="0.8.0", meta={"paper_mm": 80})
        self.assertIn("paper_mm", data)
        self.assertIsNone(data["paper_mm"])
        pc = PrintAgent.objects.get(tenant=self.tenant, agent_id="counter-pc")
        self.assertEqual(self.row(self.get_map(), pc)["reported_paper_mm"], 80)
        self.put_map({"printers": [self.tick(pc, bills=True, kot=True, paper_mm=58)]})
        data = self.heartbeat("counter-pc", agent_version="0.8.0", meta={"paper_mm": 58})
        self.assertEqual(data["paper_mm"], 58)
        row = self.row(self.get_map(), pc)
        self.assertEqual((row["paper_mm"], row["reported_paper_mm"]), (58, 58))


class ReceiptPaperTests(PaperFixture):
    def receipt(self, inv):
        res = self.owner_client().get(f"/api/v1/billing/invoices/{inv.id}/receipt/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def test_no_printer_is_80(self):
        self.assertEqual(self.receipt(self.open_bill())["paper_mm"], 80)

    def test_bills_printer_paper_then_reported_then_80(self):
        pc = self.make_agent("counter-pc", version="0.8.0")
        self.put_map({"printers": [self.tick(pc, bills=True, kot=True)]})
        inv = self.open_bill()
        self.assertEqual(self.receipt(inv)["paper_mm"], 80)  # nothing set, nothing reported
        PrintAgent.objects.filter(pk=pc.pk).update(meta={"paper_mm": 58})
        self.assertEqual(self.receipt(inv)["paper_mm"], 58)  # what the app reports
        self.set_paper(pc, 80)
        self.assertEqual(self.receipt(inv)["paper_mm"], 80)  # superadmin wins

    def test_only_the_bills_printer_counts(self):
        counter = self.make_agent("counter-pc", version="0.8.0", age=1)
        kitchen = self.make_agent("kitchen-pc", version="0.8.0", age=2)
        self.put_map({
            "printers": [
                self.tick(counter, bills=True, paper_mm=80),
                self.tick(kitchen, kot=True, paper_mm=58),
            ]
        })
        self.assertEqual(self.receipt(self.open_bill())["paper_mm"], 80)
        # Bills moves to the kitchen printer → its paper.
        self.put_map({"printers": [self.tick(counter), self.tick(kitchen, bills=True, kot=True)]})
        self.assertEqual(self.receipt(self.open_bill())["paper_mm"], 58)

    def test_branch_of_the_bill(self):
        beach = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        main_pc = self.make_agent("main-pc", version="0.8.0", age=1)
        beach_pc = self.make_agent("beach-pc", version="0.8.0", age=2)
        self.put_map({
            "printers": [
                self.tick(main_pc, bills=True, paper_mm=80),
                self.tick(beach_pc, bills=True, branch_id=str(beach.id), paper_mm=58),
            ]
        })
        self.assertEqual(self.receipt(self.open_bill())["paper_mm"], 80)
        self.assertEqual(self.receipt(self.open_bill(branch=beach))["paper_mm"], 58)

    def test_another_shops_printer_never_counts(self):
        other = provision_trial_tenant(
            slug="paperother2", name="Other", owner_email="owner@paperother2.test", password="pass12345"
        )
        receipt = create_station(tenant=other, name="Counter", is_receipt=True)
        foreign = self.make_agent("foreign", tenant=other, version="0.8.0")
        set_agent_stations(tenant=other, agent=foreign, station_ids=[receipt.id])
        self.set_paper(foreign, 58)
        self.assertEqual(self.receipt(self.open_bill())["paper_mm"], 80)
        self.assertEqual(bill_paper_mm(other, branch_id=receipt.branch_id), 58)

    def test_closed_bill_job_payload_and_print_endpoint(self):
        pc = self.make_agent("counter-pc", version="0.8.0")
        self.put_map({"printers": [self.tick(pc, bills=True, kot=True, paper_mm=58)]})
        inv = self.close_bill()
        (job,) = self.bills()
        self.assertEqual(job.payload["paper_mm"], 58)
        res = self.owner_client().post(f"/api/v1/billing/invoices/{inv.id}/receipt/print/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["paper_mm"], 58)

    def test_fixed_number_of_queries(self):
        inv = self.open_bill()
        build_receipt(tenant=self.tenant, invoice=inv)  # warm caches
        with CaptureQueriesContext(connection) as none:
            self.assertEqual(build_receipt(tenant=self.tenant, invoice=inv)["paper_mm"], 80)
        agents = [self.make_agent(f"pc-{n}", version="0.8.0", age=n) for n in range(4)]
        self.put_map({"printers": [self.tick(agents[0], bills=True, paper_mm=58)]
                      + [self.tick(a, kot=(i == 0)) for i, a in enumerate(agents[1:])]})
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(build_receipt(tenant=self.tenant, invoice=inv)["paper_mm"], 58)
        self.assertEqual(len(many), len(none))


class ShopReceiptPaperTests(PaperFixture):
    """``Tenant.receipt_paper_mm``: browser bills when no print app's paper is known for Bills."""

    def receipt(self, inv):
        res = self.owner_client().get(f"/api/v1/billing/invoices/{inv.id}/receipt/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def test_get_default_put_and_audit(self):
        self.assertEqual(self.get_map()["receipt_paper_mm"], 80)
        pc = self.make_agent("counter-pc", version="0.8.0")
        data = self.put_map({"printers": [self.tick(pc, bills=True)], "receipt_paper_mm": 58}).data["data"]
        self.assertEqual(data["receipt_paper_mm"], 58)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.receipt_paper_mm, 58)
        audit = self.last_audit()
        self.assertEqual((audit.payload["receipt_paper_mm"], audit.payload["receipt_paper_mm_before"]), (58, 80))
        # Missing = unchanged (and no "before" when it did not change).
        self.put_map({"printers": [self.tick(pc, bills=True)]})
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.receipt_paper_mm, 58)
        audit = self.last_audit()
        self.assertEqual(audit.payload["receipt_paper_mm"], 58)
        self.assertNotIn("receipt_paper_mm_before", audit.payload)

    def test_bad_values_are_400_and_write_nothing(self):
        pc = self.make_agent("counter-pc", version="0.8.0")
        for bad in (72, "58", None, True, 58.0):
            for body in (
                {"printers": [self.tick(pc, bills=True)], "receipt_paper_mm": bad},
                {"receipt_paper_mm": bad},
            ):
                with self.subTest(bad=bad, body=body):
                    res = self.put_map(body, expect=400)
                    self.assertEqual(
                        res.data["error"]["details"], {"receipt_paper_mm": ["Paper must be 58 or 80 mm"]}
                    )
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.receipt_paper_mm, 80)
        self.assertFalse(AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").exists())
        self.assertFalse(BranchPrintSettings.objects.filter(tenant=self.tenant, routing_managed=True).exists())

    def test_settings_only_put_leaves_routing_alone(self):
        # Browser-only shop: no print app, so no printers to send.
        data = self.put_map({"receipt_paper_mm": 58}).data["data"]
        self.assertEqual((data["receipt_paper_mm"], data["managed"], data["printers"]), (58, False, []))
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_bill_on_close)
        self.assertTrue(self.tenant.print_kot_on_send)
        self.assertFalse(BranchPrintSettings.objects.filter(tenant=self.tenant, routing_managed=True).exists())
        audit = self.last_audit()
        self.assertEqual(
            audit.payload, {"settings_only": True, "receipt_paper_mm": 58, "receipt_paper_mm_before": 80}
        )
        # A print app that shows up later still prints everything (unmanaged).
        pc = self.make_agent("counter-pc", version="0.8.0")
        self.put_map({"receipt_paper_mm": 80, "print_job_timeout_seconds": 30})
        pc.refresh_from_db()
        self.assertFalse(pc.prints_nothing)
        self.tenant.refresh_from_db()
        self.assertEqual((self.tenant.receipt_paper_mm, self.tenant.print_job_timeout_seconds), (80, 30))
        self.put_map({}, expect=400)  # neither printers nor a setting

    def test_receipt_fallback_chain(self):
        self.set_shop_paper(58)
        self.assertEqual(self.receipt(self.open_bill())["paper_mm"], 58)  # no print app
        pc = self.make_agent("counter-pc", version="0.7.0")
        self.put_map({"printers": [self.tick(pc, bills=True, kot=True)]})
        inv = self.open_bill()
        self.assertEqual(self.receipt(inv)["paper_mm"], 58)  # Bills app: nothing set or reported
        PrintAgent.objects.filter(pk=pc.pk).update(meta={"paper_mm": 80})
        self.assertEqual(self.receipt(inv)["paper_mm"], 80)  # what the app reports
        PrintAgent.objects.filter(pk=pc.pk).update(meta={})
        self.set_paper(pc, 80)
        self.assertEqual(self.receipt(inv)["paper_mm"], 80)  # superadmin's printer paper
        self.assertEqual(bill_paper_mm(self.tenant, invoice=inv), 80)

    def test_shop_paper_adds_no_query(self):
        inv = self.open_bill()
        build_receipt(tenant=self.tenant, invoice=inv)
        with CaptureQueriesContext(connection) as default:
            build_receipt(tenant=self.tenant, invoice=inv)
        self.set_shop_paper(58)
        with CaptureQueriesContext(connection) as shop:
            self.assertEqual(build_receipt(tenant=self.tenant, invoice=inv)["paper_mm"], 58)
        self.assertEqual(len(shop), len(default))
