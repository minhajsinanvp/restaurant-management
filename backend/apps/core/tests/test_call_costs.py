"""Database cost of the calls the shop screens repeat all day (call audit 2026-12-03,
docs/v2/design/call-audit.html, Round 1). Each test pins the query count so a later change
cannot quietly make a polled call grow with the menu, the printers or the shop's history.
Counts are written to stderr as ``COST <name> <n>`` for the before / after table."""
from __future__ import annotations

import sys
import uuid
from decimal import Decimal

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.catalog.models import Category
from apps.catalog.services import create_menu_item
from apps.core.models import TaxProfile, User
from apps.core.services import enable_tenant_feature, provision_trial_tenant
from apps.printjobs.models import PrintAgent, PrintAgentLog, PrintJob
from apps.printjobs.services import create_station
from apps.printjobs.tokens import ensure_print_agent_token


def _cost(name: str, ctx: CaptureQueriesContext) -> int:
    n = len(ctx.captured_queries)
    sys.stderr.write(f"\nCOST {name} {n}\n")
    return n


class _Shop(TestCase):
    slug = "costshop"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="Cost Shop", owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        enable_tenant_feature(self.tenant, "hardware.print")
        owner = User.objects.get(email=f"owner@{self.slug}.test")
        self.staff = {
            "HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=owner).key}",
            "HTTP_X_TENANT_SLUG": self.slug,
        }
        self.agent_auth = {"HTTP_AUTHORIZATION": f"PrintAgent {ensure_print_agent_token(self.tenant)}"}
        self.client = APIClient()

    def measure(self, name, method, url, **kw):
        with CaptureQueriesContext(connection) as ctx:
            res = getattr(self.client, method)(url, **kw)
        self.assertIn(res.status_code, (200, 201), res.content[:300])
        return _cost(name, ctx), res


class MenuListCostTests(_Shop):
    """Fix 2: the menu list looks up tax once per call, not once per dish."""

    def add_items(self, n, *, profile=None):
        cat = Category.objects.for_tenant(self.tenant).filter(is_active=True).first()
        for i in range(n):
            item = create_menu_item(
                tenant=self.tenant, category=cat, name=f"Cost dish {uuid.uuid4().hex[:6]} {i}",
                base_price=Decimal("100.00"),
            )
            if profile is not None and i % 2 == 0:
                item.tax_profile = profile
                item.save(update_fields=["tax_profile"])

    def test_menu_list_does_not_grow_with_dishes(self):
        self.measure("menu_warmup", "get", "/api/v1/catalog/items/", **self.staff)
        self.add_items(3)
        small, _ = self.measure("menu_small", "get", "/api/v1/catalog/items/", **self.staff)
        gst12 = TaxProfile.objects.create(
            tenant=self.tenant, code="gst12", name="GST 12%", rate_percent=Decimal("12.00")
        )
        off = TaxProfile.objects.create(
            tenant=self.tenant, code="old18", name="Old 18%", rate_percent=Decimal("18.00"),
            is_active=False,
        )
        self.add_items(20, profile=gst12)
        self.add_items(4, profile=off)
        big, res = self.measure("menu_big", "get", "/api/v1/catalog/items/", **self.staff)
        self.assertEqual(big, small)
        rates = {row["tax_rate"] for row in res.data["data"]}
        self.assertIn("12.00", rates)  # own active profile
        self.assertNotIn("18.00", rates)  # inactive profile → shop rate

    def test_tax_rate_matches_the_single_item_answer(self):
        from apps.core.tax_services import resolve_tax_rate

        gst12 = TaxProfile.objects.create(
            tenant=self.tenant, code="gst12", name="GST 12%", rate_percent=Decimal("12.00")
        )
        self.add_items(4, profile=gst12)
        _, res = self.measure("menu_rates", "get", "/api/v1/catalog/items/", **self.staff)
        from apps.catalog.models import MenuItem

        for row in res.data["data"]:
            item = MenuItem.objects.get(pk=row["id"])
            self.assertEqual(
                row["tax_rate"], str(resolve_tax_rate(tenant=self.tenant, menu_item=item)), row["name"]
            )


class PrinterCostTests(_Shop):
    def setUp(self):
        super().setUp()
        self.receipt = create_station(tenant=self.tenant, name="Bills", is_receipt=True)
        self.kitchen = create_station(tenant=self.tenant, name="Kitchen", is_default_kitchen=True)

    def add_agent(self, agent_id, *, station=None, logs=0):
        agent = PrintAgent.objects.create(
            tenant=self.tenant, agent_id=agent_id, device_label=agent_id.title(),
            last_seen=timezone.now(), agent_version="1.3.0",
        )
        if station is not None:
            agent.stations.add(station)
        for _ in range(logs):
            PrintAgentLog.objects.create(tenant=self.tenant, agent=agent, text="log line")
        return agent

    def test_printer_list_does_not_grow_with_printers_or_history(self):
        """Fix 4: the printer pill's list costs the same for 1 or 4 printers, and with a
        long history."""
        self.add_agent("counter", station=self.receipt)
        self.measure("agents_warmup", "get", "/api/v1/print-jobs/agents/", **self.staff)
        one, _ = self.measure("agents_1", "get", "/api/v1/print-jobs/agents/", **self.staff)
        self.add_agent("kitchen", station=self.kitchen, logs=3)
        self.add_agent("bar")  # no station assigned: declares its own
        self.add_agent("spare")
        for _ in range(30):
            PrintJob.objects.create(
                tenant=self.tenant, kind="bill", status="printed", claimed_by="counter",
                station=self.receipt,
            )
        # A new set of printers searches the history once, then it is kept.
        self.measure("agents_4_first", "get", "/api/v1/print-jobs/agents/", **self.staff)
        four, _ = self.measure("agents_4", "get", "/api/v1/print-jobs/agents/", **self.staff)
        self.assertEqual(four, one)

    def test_log_upload_tick_turns_done_at_once(self):
        """Fix 4: the kept "Log upload" tick is dropped the moment a log arrives."""
        from apps.printjobs.agent_logs import save_agent_log
        from apps.printjobs.printer_health import AgentExtras

        agent = self.add_agent("counter", station=self.receipt)

        def tick():
            steps = AgentExtras(self.tenant, [agent]).setup(agent)["steps"]
            return next(s["state"] for s in steps if s["key"] == "log_upload")

        self.assertEqual(tick(), "todo")
        self.assertEqual(tick(), "todo")  # now from the cache
        with self.captureOnCommitCallbacks(execute=True):
            save_agent_log(tenant=self.tenant, agent_id="counter", reason="requested", text="ok")
        self.assertEqual(tick(), "done")

    def test_printed_check_sweeps_old_jobs_once_per_window(self):
        """Fix 3: the Counter's "printed?" check (every 1.5 s) sweeps old jobs at most once
        every few seconds per shop, not on every call."""
        order = uuid.uuid4()
        url = f"/api/v1/print-jobs/?order={order}"
        self.measure("printed_check_first", "get", url, **self.staff)
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(url, **self.staff)
        self.assertEqual(res.status_code, 200)
        _cost("printed_check_second", ctx)
        writes = [
            q["sql"] for q in ctx.captured_queries
            if q["sql"].lstrip().upper().startswith("UPDATE") and "printjobs_printjob" in q["sql"]
        ]
        self.assertEqual(writes, [])

    def test_heartbeat_and_poll_costs_are_recorded(self):
        """Deploy B baseline (fixes 5 and 6): written to stderr, limits set when they ship."""
        self.add_agent("counter", station=self.receipt)
        body = {"agent_id": "counter", "agent_version": "1.3.0", "meta": {"paper_sensor": "ok"}}
        self.measure(
            "heartbeat", "post", "/api/v1/print-jobs/agent/heartbeat/", data=body, format="json",
            **self.agent_auth,
        )
        self.measure("poll_full", "get", "/api/v1/print-jobs/?agent_id=counter", **self.agent_auth)
        self.measure("poll_empty", "get", "/api/v1/print-jobs/?agent_id=counter", **self.agent_auth)
