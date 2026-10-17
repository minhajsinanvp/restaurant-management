"""Printer status in heartbeat (agent 0.6.0) + POS KOT print status poll (``order=``).

print-jobs.md § PrintAgent › Printer status, § API, § POS print status (2026-10-17).
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.catalog.models import MenuItem
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.services import add_order_line, create_order, send_to_kitchen
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import (
    ONLINE_WINDOW_SECONDS,
    create_station,
    normalize_printer_status,
)
from apps.printjobs.tokens import ensure_print_agent_token

HEARTBEAT = "/api/v1/print-jobs/agent/heartbeat/"
AGENTS = "/api/v1/print-jobs/agents/"
JOBS = "/api/v1/print-jobs/"


class PrinterStatusFixture(TestCase):
    slug = "pstatuscafe"

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug=self.slug,
            name="Printer Status Cafe",
            owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.user = User.objects.get(email=f"owner@{self.slug}.test")
        self.token = Token.objects.create(user=self.user)
        self.agent_token = ensure_print_agent_token(self.tenant)
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.client = APIClient()
        self.auth = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"Token {self.token.key}",
        }
        self.agent_auth = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"PrintAgent {self.agent_token}",
        }

    def heartbeat(self, **body):
        res = self.client.post(
            HEARTBEAT, {"agent_id": "counter-1", **body}, format="json", **self.agent_auth
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]

    def agents(self):
        res = self.client.get(AGENTS, **self.auth)
        self.assertEqual(res.status_code, 200, res.content)
        return {row["agent_id"]: row for row in res.data["data"]}

    def kot_order(self, sends=1, table="T1"):
        """An order with ``sends`` kitchen sends (one KOT each, no stations)."""
        order = create_order(tenant=self.tenant, table_label=table)
        for _ in range(sends):
            add_order_line(
                tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1")
            )
            send_to_kitchen(tenant=self.tenant, order=order)
        return order

    def list_jobs(self, query, auth=None):
        return self.client.get(f"{JOBS}?{query}", **(auth or self.auth))


class NormalizePrinterStatusTests(TestCase):
    def test_values(self):
        cases = [
            ("online", "online"),
            ("offline", "offline"),
            ("unknown", "unknown"),
            ("ONLINE", "online"),
            ("  Offline \n", "offline"),
            ("", "online"),
            ("   ", "online"),
            (None, "online"),
            ("jammed", "unknown"),
            ("on line", "unknown"),
            (1, "unknown"),
            (True, "unknown"),
            ({"state": "offline"}, "unknown"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_printer_status(raw), expected)


class HeartbeatPrinterStatusTests(PrinterStatusFixture):
    def stored(self):
        return PrintAgent.objects.for_tenant(self.tenant).get(agent_id="counter-1").printer_status

    def test_status_normalised_and_never_rejected(self):
        cases = [
            ("online", "online"),
            ("offline", "offline"),
            ("unknown", "unknown"),
            ("OFFLINE", "offline"),
            (" Unknown ", "unknown"),
            ("", "online"),
            (None, "online"),
            ("paper-out", "unknown"),
            (42, "unknown"),
            (["offline"], "unknown"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                data = self.heartbeat(printer_status=raw)
                self.assertEqual(data["printer_status"], expected)
                self.assertEqual(self.stored(), expected)

    def test_missing_status_is_online_for_old_agents(self):
        self.heartbeat(printer_status="offline")
        data = self.heartbeat(agent_version="0.5.0")  # < 0.6.0: no printer_status key
        self.assertEqual(data["printer_status"], "online")
        self.assertEqual(self.stored(), "online")
        self.assertTrue(data["printer_online"])

    def test_response_includes_shop(self):
        data = self.heartbeat(printer_status="online")
        self.assertEqual(data["shop"], {"name": "Printer Status Cafe", "slug": self.slug})
        self.assertEqual(data["agent_id"], "counter-1")

    def test_agents_list_has_no_shop_key(self):
        self.heartbeat()
        row = self.agents()["counter-1"]
        self.assertNotIn("shop", row)
        for key in ("is_online", "printer_online", "printer_error", "printer_status", "meta"):
            self.assertIn(key, row)


class PrinterOnlineTests(PrinterStatusFixture):
    def test_online_agent_and_printer(self):
        self.heartbeat(printer_status="online", meta={"printer_name": "BlueTooth Printer"})
        row = self.agents()["counter-1"]
        self.assertTrue(row["is_online"])
        self.assertTrue(row["printer_online"])
        self.assertEqual(row["printer_error"], "")
        self.assertEqual(row["meta"]["printer_name"], "BlueTooth Printer")

    def test_printer_offline_shows_error(self):
        self.heartbeat(
            printer_status="offline",
            meta={"printer_name": "BlueTooth Printer", "printer_error": "BT link down"},
        )
        row = self.agents()["counter-1"]
        self.assertTrue(row["is_online"])
        self.assertFalse(row["printer_online"])
        self.assertEqual(row["printer_error"], "BT link down")

    def test_printer_error_truncated_to_200(self):
        self.heartbeat(printer_status="offline", meta={"printer_error": "x" * 500})
        self.assertEqual(self.agents()["counter-1"]["printer_error"], "x" * 200)

    def test_printer_error_hidden_unless_offline(self):
        for status_ in ("online", "unknown"):
            with self.subTest(status=status_):
                self.heartbeat(printer_status=status_, meta={"printer_error": "stale error"})
                row = self.agents()["counter-1"]
                self.assertEqual(row["printer_error"], "")

    def test_unknown_status_is_not_printer_online(self):
        self.heartbeat(printer_status="unknown")
        row = self.agents()["counter-1"]
        self.assertTrue(row["is_online"])
        self.assertFalse(row["printer_online"])

    def test_stale_agent_with_online_printer_is_not_printer_online(self):
        self.heartbeat(printer_status="online")
        PrintAgent.objects.for_tenant(self.tenant).filter(agent_id="counter-1").update(
            last_seen=timezone.now() - timedelta(seconds=ONLINE_WINDOW_SECONDS + 15),
            last_poll_at=None,
        )
        row = self.agents()["counter-1"]
        self.assertEqual(row["printer_status"], "online")
        self.assertFalse(row["is_online"])
        self.assertFalse(row["printer_online"])


class OrderFilterTests(PrinterStatusFixture):
    def test_returns_only_that_orders_jobs_newest_first(self):
        mine = self.kot_order(sends=2, table="T1")
        other = self.kot_order(sends=1, table="T2")
        first, second = PrintJob.objects.for_tenant(self.tenant).filter(order=mine).order_by(
            "created_at"
        )
        PrintJob.objects.filter(pk=first.pk).update(queued_at=timezone.now() - timedelta(seconds=5))

        res = self.list_jobs(f"order={mine.id}&kind=kot&limit=20")
        self.assertEqual(res.status_code, 200, res.content)
        rows = res.data["data"]
        self.assertEqual([r["id"] for r in rows], [str(second.id), str(first.id)])
        self.assertTrue(all(r["order"] == mine.id for r in rows))
        self.assertNotIn(
            str(PrintJob.objects.for_tenant(self.tenant).get(order=other).id),
            {r["id"] for r in rows},
        )

    def test_combines_with_status_and_kind(self):
        order = self.kot_order(sends=2)
        first = PrintJob.objects.for_tenant(self.tenant).filter(order=order).earliest("created_at")
        PrintJob.objects.filter(pk=first.pk).update(status=PrintJob.Status.PRINTED)
        printed = self.list_jobs(f"order={order.id}&status=printed").data["data"]
        self.assertEqual([r["id"] for r in printed], [str(first.id)])
        self.assertEqual(self.list_jobs(f"order={order.id}&kind=bill").data["data"], [])

    def test_unknown_order_is_empty(self):
        self.kot_order()
        res = self.list_jobs(f"order={uuid.uuid4()}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"], [])

    def test_other_tenant_order_is_empty(self):
        other = provision_trial_tenant(
            slug="pstatusother",
            name="Other Cafe",
            owner_email="owner@pstatusother.test",
            password="pass12345",
        )
        item = MenuItem.objects.for_tenant(other).get(slug="chicken-biryani")
        their_order = create_order(tenant=other, table_label="T1")
        add_order_line(tenant=other, order=their_order, menu_item=item, quantity=Decimal("1"))
        send_to_kitchen(tenant=other, order=their_order)
        self.assertTrue(PrintJob.objects.for_tenant(other).filter(order=their_order).exists())

        res = self.list_jobs(f"order={their_order.id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"], [])

    def test_bad_uuid_is_400(self):
        for bad in ("not-a-uuid", "123", "1' OR '1'='1"):
            with self.subTest(order=bad):
                res = self.client.get(JOBS, {"order": bad}, **self.auth)
                self.assertEqual(res.status_code, 400, res.content)
                self.assertFalse(res.data["ok"])
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn("order", res.data["error"]["details"])

    def test_blank_order_is_no_filter(self):
        self.kot_order(table="T1")
        self.kot_order(table="T2")
        res = self.client.get(JOBS, {"order": "  "}, **self.auth)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data["data"]), 2)

    def test_no_n_plus_one_on_station(self):
        create_station(tenant=self.tenant, name="Kitchen", is_default_kitchen=True)
        one = self.kot_order(sends=1, table="T1")
        many = self.kot_order(sends=4, table="T2")
        self.list_jobs(f"order={one.id}")  # warm any per-request caches
        with CaptureQueriesContext(connection) as q_one:
            r1 = self.list_jobs(f"order={one.id}&kind=kot")
        with CaptureQueriesContext(connection) as q_many:
            r4 = self.list_jobs(f"order={many.id}&kind=kot")
        self.assertEqual(len(r1.data["data"]), 1)
        self.assertEqual(len(r4.data["data"]), 4)
        self.assertTrue(all(r["station_name"] == "Kitchen" for r in r4.data["data"]))
        self.assertEqual(len(q_many), len(q_one))


class AgentCannotUseOrderFilterTests(PrinterStatusFixture):
    def test_agent_poll_ignores_order_and_claims_as_before(self):
        mine = self.kot_order(table="T1")
        other = self.kot_order(table="T2")
        res = self.list_jobs(f"status=pending&order={mine.id}", auth=self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)
        got = {r["order"] for r in res.data["data"]}
        # Agent branch unchanged: a normal claim of everything routed to it, not an order view.
        self.assertEqual(got, {mine.id, other.id})
        self.assertTrue(all(r["status"] == "printing" for r in res.data["data"]))

    def test_agent_order_without_status_is_the_poll(self):
        order = self.kot_order()
        res = self.list_jobs(f"order={order.id}", auth=self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual([r["status"] for r in res.data["data"]], ["printing"])

    def test_agent_cannot_list_staff_history_by_order(self):
        order = self.kot_order()
        PrintJob.objects.for_tenant(self.tenant).filter(order=order).update(
            status=PrintJob.Status.PRINTED
        )
        for status_ in ("printed", "failed", "printing"):
            with self.subTest(status=status_):
                res = self.list_jobs(f"status={status_}&order={order.id}", auth=self.agent_auth)
                self.assertEqual(res.status_code, 403, res.content)
                self.assertEqual(res.data["error"]["code"], "staff_required")
