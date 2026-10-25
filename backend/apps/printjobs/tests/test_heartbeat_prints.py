"""Heartbeat ``prints`` (print-agent.md § Several printers): the print app shows what each
printer prints, read-only, in the same words as Superadmin → Printers / Admin → Printer."""
from __future__ import annotations

from apps.printjobs.models import PrintAgent, PrintStation
from apps.printjobs.services import PRINTS_EVERYTHING_LABEL, agent_prints_labels
from apps.printjobs.tests.test_printer_map import MapFixture

HEARTBEAT = "/api/v1/print-jobs/agent/heartbeat/"


class HeartbeatPrintsTests(MapFixture):
    slug = "printscafe"

    def heartbeat(self, agent_id):
        res = self.client.post(
            HEARTBEAT, {"agent_id": agent_id, "agent_version": "0.10.0"}, format="json",
            **self.agent_auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def section(self, name, categories):
        res = self.ops.post(
            f"{self.base}/kot-sections/",
            {"name": name, "category_ids": [str(c.id) for c in categories]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return PrintStation.objects.get(tenant=self.tenant, pk=res.data["data"]["id"])

    def test_never_set_up_printer_prints_everything(self):
        data = self.heartbeat("counter-mac")
        self.assertEqual(data["prints"], [PRINTS_EVERYTHING_LABEL])
        self.assertEqual(data["routing"], "all")

    def test_printer_map_ticks_come_back_in_superadmin_words(self):
        for agent_id in ("counter-mac", "counter-mac-kitchen", "counter-mac-bar"):
            self.heartbeat(agent_id)
        counter, kitchen, bar = (
            PrintAgent.objects.get(tenant=self.tenant, agent_id=a)
            for a in ("counter-mac", "counter-mac-kitchen", "counter-mac-bar")
        )
        bar_section = self.section("Bar", [self.drinks])
        self.put_map({"printers": [
            self.tick(counter, bills=True, cash_drawer=True),
            self.tick(kitchen, kot=True),
            self.tick(bar, sections=[bar_section]),
        ]})
        self.assertEqual(self.heartbeat("counter-mac")["prints"], ["Bills", "Cash drawer"])
        self.assertEqual(self.heartbeat("counter-mac-kitchen")["prints"], ["KOT"])
        self.assertEqual(self.heartbeat("counter-mac-bar")["prints"], ["KOT: Bar"])

        # Superadmin moves KOT to the counter and takes the drawer off: the next heartbeat says so.
        self.put_map({"printers": [
            self.tick(counter, bills=True, kot=True),
            self.tick(kitchen),
            self.tick(bar, sections=[bar_section]),
        ]})
        self.assertEqual(self.heartbeat("counter-mac")["prints"], ["Bills", "KOT"])
        kitchen_data = self.heartbeat("counter-mac-kitchen")
        self.assertEqual(kitchen_data["prints"], [])
        self.assertTrue(kitchen_data["prints_nothing"])

    def test_new_printer_in_a_managed_shop_prints_nothing(self):
        self.heartbeat("counter-mac")
        counter = PrintAgent.objects.get(tenant=self.tenant, agent_id="counter-mac")
        self.put_map({"printers": [self.tick(counter, bills=True, kot=True)]})
        self.assertEqual(self.heartbeat("counter-mac-kitchen")["prints"], [])
        self.assertEqual(agent_prints_labels(counter), ["Bills", "KOT"])
