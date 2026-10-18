"""Kitchen / bar station routing, poll claim, admin station API (print-jobs.md § Routing)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.catalog.services import create_category, create_menu_item
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_order,
    send_to_kitchen,
    void_order_line,
)
from apps.printjobs.models import PrintAgent, PrintJob, PrintStation
from apps.printjobs.services import (
    PrintConfigError,
    create_station,
    delete_station,
    set_agent_stations,
    update_station,
)
from apps.printjobs.tokens import ensure_print_agent_token


class StationFixture(TestCase):
    slug = "stationcafe"

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug=self.slug,
            name="Station Cafe",
            owner_email=f"owner@{self.slug}.test",
            password="pass12345",
        )
        self.user = User.objects.get(email=f"owner@{self.slug}.test")
        self.token = Token.objects.create(user=self.user)
        self.agent_token = ensure_print_agent_token(self.tenant)
        self.branch = ensure_default_branch(tenant=self.tenant)
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        drinks = create_category(tenant=self.tenant, name="Drinks", print_station="bar")
        self.drinks = drinks
        self.soda = create_menu_item(
            tenant=self.tenant, category=drinks, name="Lime Soda", base_price=Decimal("60.00")
        )
        self.client = APIClient()
        self.auth = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"Token {self.token.key}",
        }
        self.agent_auth = {
            "HTTP_X_TENANT_SLUG": self.slug,
            "HTTP_AUTHORIZATION": f"PrintAgent {self.agent_token}",
        }

    def stations(self, receipt=True):
        self.kitchen = create_station(
            tenant=self.tenant, name="Kitchen", is_default_kitchen=True, sort_order=1
        )
        self.bar = create_station(tenant=self.tenant, name="Bar", sort_order=2)
        self.counter = (
            create_station(tenant=self.tenant, name="Counter", is_receipt=True, sort_order=3)
            if receipt
            else None
        )

    def order_with(self, *items, table="T1"):
        order = create_order(tenant=self.tenant, table_label=table)
        lines = [
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=Decimal("1"))
            for item in items
        ]
        return order, lines

    def kots(self, order=None):
        qs = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT)
        if order is not None:
            qs = qs.filter(order=order)
        return list(qs.select_related("station").order_by("created_at"))

    def poll(self, **params):
        query = "&".join(f"{k}={v}" for k, v in {"status": "pending", **params}.items())
        res = self.client.get(f"/api/v1/print-jobs/?{query}", **self.agent_auth)
        self.assertEqual(res.status_code, 200, res.content)
        return res.data["data"]


class KotRoutingTests(StationFixture):
    def test_no_stations_keeps_single_kot(self):
        order, _ = self.order_with(self.biryani, self.soda)
        send_to_kitchen(tenant=self.tenant, order=order)
        jobs = self.kots(order)
        self.assertEqual(len(jobs), 1)
        self.assertIsNone(jobs[0].station_id)
        self.assertEqual(len(jobs[0].payload["lines"]), 2)
        self.assertEqual(jobs[0].payload["station_name"], "")

    def test_send_splits_one_kot_per_station(self):
        self.stations()
        order, _ = self.order_with(self.biryani, self.soda)
        send_to_kitchen(tenant=self.tenant, order=order)
        kitchen, bar = self.kots(order)
        self.assertEqual(kitchen.station, self.kitchen)
        self.assertEqual([ln["name"] for ln in kitchen.payload["lines"]], ["Chicken Biryani"])
        self.assertEqual(kitchen.payload["station_name"], "Kitchen")
        self.assertEqual(bar.station, self.bar)
        self.assertEqual([ln["name"] for ln in bar.payload["lines"]], ["Lime Soda"])
        self.assertEqual(bar.payload["station_code"], "bar")
        for job in (kitchen, bar):
            self.assertEqual(job.payload["kot_type"], "new")
            self.assertEqual(job.payload["kot_seq"], 1)

    def test_unknown_code_and_unassigned_fall_back_to_default_kitchen(self):
        self.stations()
        self.drinks.print_station = "juice-bar"  # no such station
        self.drinks.save(update_fields=["print_station"])
        order, _ = self.order_with(self.biryani, self.soda)
        send_to_kitchen(tenant=self.tenant, order=order)
        jobs = self.kots(order)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].station, self.kitchen)
        self.assertEqual(len(jobs[0].payload["lines"]), 2)

    def test_item_override_beats_category(self):
        self.stations()
        desserts = create_station(tenant=self.tenant, name="Desserts")
        self.soda.print_station = desserts.code
        self.soda.save(update_fields=["print_station"])
        order, _ = self.order_with(self.soda)
        send_to_kitchen(tenant=self.tenant, order=order)
        (job,) = self.kots(order)
        self.assertEqual(job.station, desserts)

    def test_addon_and_seq_are_per_station(self):
        self.stations()
        order, _ = self.order_with(self.biryani)
        send_to_kitchen(tenant=self.tenant, order=order)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=Decimal("2"))
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=Decimal("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        first, kitchen2, bar1 = self.kots(order)
        self.assertEqual(kitchen2.station, self.kitchen)
        self.assertEqual(kitchen2.payload["kot_type"], "addon")
        self.assertEqual(kitchen2.payload["kot_seq"], 2)
        self.assertEqual(bar1.station, self.bar)
        self.assertEqual(bar1.payload["kot_type"], "new")  # bar never saw this order
        self.assertEqual(bar1.payload["kot_seq"], 1)

    def test_cancel_kot_routes_per_station(self):
        self.stations()
        order, (b_line, s_line) = self.order_with(self.biryani, self.soda)
        send_to_kitchen(tenant=self.tenant, order=order)
        s_line.refresh_from_db()
        void_order_line(tenant=self.tenant, line=s_line, reason="Guest left", approved_by=self.user)
        cancel = self.kots(order)[-1]
        self.assertEqual(cancel.payload["kot_type"], "cancel")
        self.assertEqual(cancel.station, self.bar)
        self.assertEqual([ln["name"] for ln in cancel.payload["lines"]], ["Lime Soda"])

    def test_cancel_order_splits_cancel_slips(self):
        self.stations()
        order, _ = self.order_with(self.biryani, self.soda)
        send_to_kitchen(tenant=self.tenant, order=order)
        cancel_order(tenant=self.tenant, order=order, reason="Walked out", approved_by=self.user)
        cancels = [j for j in self.kots(order) if j.payload["kot_type"] == "cancel"]
        self.assertEqual({j.station_id for j in cancels}, {self.kitchen.id, self.bar.id})
        for job in cancels:
            self.assertEqual(job.payload["reason"], "Walked out")
            self.assertEqual(job.payload["kot_seq"], 2)

    def test_category_code_resolves_in_the_orders_branch(self):
        self.stations()
        branch2 = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        bar2 = create_station(tenant=self.tenant, name="Bar", branch_id=branch2.id)
        order, _ = self.order_with(self.soda)
        order.branch = branch2
        order.save(update_fields=["branch"])
        send_to_kitchen(tenant=self.tenant, order=order)
        (job,) = self.kots(order)
        self.assertEqual(job.station, bar2)

    def test_bill_routes_to_receipt_station(self):
        self.stations()
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.biryani, quantity=Decimal("1"))
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="upi", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        bill = PrintJob.objects.for_tenant(self.tenant).get(kind=PrintJob.Kind.BILL)
        self.assertEqual(bill.station, self.counter)


class PollRoutingTests(StationFixture):
    def _send(self):
        order, _ = self.order_with(self.biryani, self.soda)
        send_to_kitchen(tenant=self.tenant, order=order)
        return order

    def test_legacy_poll_claims_everything_once(self):
        self._send()
        first = self.poll()
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["status"], "printing")
        self.assertIsNotNone(first[0]["claimed_at"])
        self.assertEqual(self.poll(), [])  # claimed → never handed out twice

    def test_station_agents_get_only_their_station(self):
        self.stations()
        self._send()
        bar = self.poll(agent_id="bar-pc", stations="bar")
        self.assertEqual([j["station_code"] for j in bar], ["bar"])
        self.assertEqual(bar[0]["claimed_by"], "bar-pc")
        kitchen = self.poll(agent_id="kitchen-pc", stations="kitchen")
        self.assertEqual([j["station_code"] for j in kitchen], ["kitchen"])

    def test_admin_assignment_wins_over_declared(self):
        self.stations()
        agent = PrintAgent.objects.create(tenant=self.tenant, agent_id="pc1")
        agent.stations.set([self.kitchen])
        self._send()
        jobs = self.poll(agent_id="pc1", stations="bar")
        self.assertEqual([j["station_code"] for j in jobs], ["kitchen"])

    def test_catch_all_skips_stations_served_by_live_agents(self):
        self.stations()
        # kitchen agent polled just now → it serves the kitchen station
        self.poll(agent_id="kitchen-pc", stations="kitchen")
        self._send()
        catch_all = self.poll(agent_id="counter-pc")
        self.assertEqual([j["station_code"] for j in catch_all], ["bar"])  # bar has no agent
        self.assertEqual(
            [j["station_code"] for j in self.poll(agent_id="kitchen-pc", stations="kitchen")],
            ["kitchen"],
        )

    def test_catch_all_takes_over_when_station_agent_goes_quiet(self):
        self.stations()
        self.poll(agent_id="kitchen-pc", stations="kitchen")
        PrintAgent.objects.filter(agent_id="kitchen-pc").update(
            last_poll_at=timezone.now() - timedelta(minutes=5)
        )
        self._send()
        codes = sorted(j["station_code"] for j in self.poll())  # legacy agent, no identity
        self.assertEqual(codes, ["bar", "kitchen"])

    def test_station_agent_never_gets_unrouted_jobs(self):
        self.stations(receipt=False)
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.biryani, quantity=Decimal("1"))
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method="upi", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        self.assertEqual(self.poll(agent_id="kitchen-pc", stations="kitchen"), [])
        self.assertEqual([j["kind"] for j in self.poll(agent_id="counter")], ["bill"])

    def test_declared_codes_respect_branch(self):
        self.stations()
        branch2 = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        create_station(tenant=self.tenant, name="Bar", branch_id=branch2.id)
        self._send()  # default branch
        self.assertEqual(self.poll(agent_id="beach-bar", stations="bar", branch="beach"), [])
        self.assertEqual(len(self.poll(agent_id="main-bar", stations="bar", branch="main")), 1)

    def test_kind_filter_does_not_claim_other_kinds(self):
        self._send()
        self.assertEqual(self.poll(kind="bill"), [])
        job = PrintJob.objects.for_tenant(self.tenant).get(kind=PrintJob.Kind.KOT)
        self.assertEqual(job.status, PrintJob.Status.PENDING)

    def test_failed_ack_releases_claim_and_retry_requeues(self):
        self._send()
        (job,) = self.poll()
        res = self.client.post(
            f"/api/v1/print-jobs/{job['id']}/ack/",
            {"status": "failed", "error_message": "paper out"},
            format="json",
            **self.agent_auth,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.data["data"]["claimed_at"])
        res = self.client.post(f"/api/v1/print-jobs/{job['id']}/retry/", {}, format="json", **self.auth)
        self.assertEqual(res.data["data"]["status"], "pending")
        self.assertEqual(len(self.poll()), 1)

    def test_claimed_job_gets_grace_before_timeout(self):
        self.tenant.print_job_timeout_seconds = 15
        self.tenant.save(update_fields=["print_job_timeout_seconds"])
        self._send()
        self.poll()
        job = PrintJob.objects.for_tenant(self.tenant).get(kind=PrintJob.Kind.KOT)
        PrintJob.objects.filter(pk=job.pk).update(
            queued_at=timezone.now() - timedelta(seconds=60),
            claimed_at=timezone.now() - timedelta(seconds=60),
        )
        self.poll()  # runs expire
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.PRINTING)
        PrintJob.objects.filter(pk=job.pk).update(claimed_at=timezone.now() - timedelta(seconds=200))
        self.poll()
        job.refresh_from_db()
        self.assertEqual(job.status, PrintJob.Status.FAILED)
        self.assertIn("No reply", job.error_message)

    def test_heartbeat_records_declared_stations(self):
        res = self.client.post(
            "/api/v1/print-jobs/agent/heartbeat/",
            {"agent_id": "bar-pc", "agent_version": "0.4.0", "stations": ["Bar", "bar"], "branch": "main"},
            format="json",
            **self.agent_auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["declared_stations"], ["bar"])
        self.assertEqual(res.data["data"]["branch_code"], "main")
        self.assertEqual(res.data["data"]["routing"], "all")  # no such station yet


class StationApiTests(StationFixture):
    """Station plumbing via services (the shop API is read-only since 2026-10-18; superadmin
    sets routing with the printer map — test_printer_map.py)."""

    def test_station_services_crud_and_flags(self):
        kitchen = create_station(tenant=self.tenant, name="Kitchen", is_default_kitchen=True)
        self.assertEqual(kitchen.code, "kitchen")
        self.assertEqual(kitchen.branch_id, self.branch.id)
        hot = create_station(
            tenant=self.tenant, name="Hot line", code="hot", is_default_kitchen=True, is_receipt=True
        )
        self.assertTrue(hot.is_default_kitchen)
        kitchen.refresh_from_db()
        self.assertFalse(kitchen.is_default_kitchen)  # one default kitchen per branch
        with self.assertRaises(PrintConfigError):
            create_station(tenant=self.tenant, name="Kitchen")  # duplicate code
        update_station(tenant=self.tenant, station=hot, name="Hot Line", is_receipt=False)
        hot.refresh_from_db()
        self.assertEqual(hot.name, "Hot Line")
        self.assertFalse(hot.is_receipt)
        listing = self.client.get("/api/v1/print-jobs/stations/", **self.auth)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data["data"]), 2)
        delete_station(tenant=self.tenant, station=hot)
        self.assertFalse(PrintStation.objects.filter(pk=hot.pk).exists())

    def test_shop_station_writes_are_managed_by_support(self):
        self.stations()
        for method, url, body in (
            ("post", "/api/v1/print-jobs/stations/", {"name": "Desserts"}),
            ("patch", f"/api/v1/print-jobs/stations/{self.bar.id}/", {"name": "Pub"}),
            ("delete", f"/api/v1/print-jobs/stations/{self.bar.id}/", None),
        ):
            with self.subTest(method=method):
                res = getattr(self.client, method)(url, body, format="json", **self.auth)
                self.assertEqual(res.status_code, 403)
                self.assertEqual(res.data["error"]["code"], "managed_by_support")
        self.bar.refresh_from_db()
        self.assertEqual(self.bar.name, "Bar")
        self.assertEqual(PrintStation.objects.filter(tenant=self.tenant).count(), 3)

    def test_assigned_agent_stations_show_on_agent_list(self):
        self.stations()
        agent = PrintAgent.objects.create(tenant=self.tenant, agent_id="pc1")
        set_agent_stations(tenant=self.tenant, agent=agent, station_ids=[self.bar.id])
        res = self.client.patch(
            f"/api/v1/print-jobs/agents/{agent.id}/",
            {"station_ids": [str(self.kitchen.id)]},
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 403)  # shop can no longer reassign
        agents = self.client.get("/api/v1/print-jobs/agents/", **self.auth).data["data"]
        self.assertEqual(agents[0]["station_ids"], [str(self.bar.id)])
        self.assertEqual(agents[0]["routing"], "stations")
        self.assertFalse(agents[0]["prints_nothing"])
        self.assertEqual(agents[0]["stations"][0]["code"], "bar")
        self.assertFalse(agents[0]["stations"][0]["is_receipt"])
        self.assertFalse(agents[0]["stations"][0]["is_default_kitchen"])

    def test_cashier_reads_stations_but_cannot_configure(self):
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="pass12345", role="cashier"
        )
        tok = Token.objects.create(user=cashier).key
        auth = {"HTTP_X_TENANT_SLUG": self.slug, "HTTP_AUTHORIZATION": f"Token {tok}"}
        self.assertEqual(self.client.get("/api/v1/print-jobs/stations/", **auth).status_code, 200)
        res = self.client.post("/api/v1/print-jobs/stations/", {"name": "Bar"}, format="json", **auth)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["error"]["code"], "managed_by_support")

    def test_category_print_station_set_by_kot_section_read_by_catalog_api(self):
        res = self.client.post(
            "/api/v1/catalog/categories/",
            {"name": "Mocktails", "print_station": "bar"},
            format="json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["data"]["print_station"], "")  # input ignored
        cat_id = res.data["data"]["id"]
        ops = User.objects.create_superuser(
            email="ops@stationcafe.test", password="ops-pass-12345",
            tenant=ensure_platform_tenant(), login_name="opsstation",
        )
        ops_client = APIClient()
        ops_client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        res = ops_client.post(
            f"/api/v1/ops/tenants/{self.tenant.id}/kot-sections/",
            {"name": "Bar", "category_ids": [cat_id]},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)
        cats = {c["id"]: c for c in self.client.get("/api/v1/catalog/categories/", **self.auth).data["data"]}
        self.assertEqual(cats[cat_id]["print_station"], "bar")


class StationIsolationTests(TestCase):
    """Shop A cannot see or touch shop B's stations / agents."""

    def setUp(self):
        self.a = provision_trial_tenant(
            slug="stna", name="A", owner_email="owner@stna.test", password="pass12345"
        )
        self.b = provision_trial_tenant(
            slug="stnb", name="B", owner_email="owner@stnb.test", password="pass12345"
        )
        self.token_a = Token.objects.create(user=User.objects.get(email="owner@stna.test")).key
        self.station_b = create_station(tenant=self.b, name="Bar")
        self.agent_a = PrintAgent.objects.create(tenant=self.a, agent_id="pc")
        self.agent_b = PrintAgent.objects.create(tenant=self.b, agent_id="pc")
        self.client = APIClient()
        self.auth = {"HTTP_X_TENANT_SLUG": "stna", "HTTP_AUTHORIZATION": f"Token {self.token_a}"}

    def test_other_shops_station_and_agent_are_untouched(self):
        # Locked for every id (no existence leak); B's rows are never changed.
        url = f"/api/v1/print-jobs/stations/{self.station_b.id}/"
        self.assertEqual(self.client.patch(url, {"name": "X"}, format="json", **self.auth).status_code, 403)
        self.assertEqual(self.client.delete(url, **self.auth).status_code, 403)
        res = self.client.patch(
            f"/api/v1/print-jobs/agents/{self.agent_b.id}/", {"station_ids": []}, format="json", **self.auth
        )
        self.assertEqual(res.status_code, 403)
        self.station_b.refresh_from_db()
        self.assertEqual(self.station_b.name, "Bar")
        self.assertEqual(self.client.get("/api/v1/print-jobs/stations/", **self.auth).data["data"], [])

    def test_cannot_assign_other_shops_station(self):
        with self.assertRaises(PrintConfigError):
            set_agent_stations(tenant=self.a, agent=self.agent_a, station_ids=[self.station_b.id])
        with self.assertRaises(PrintConfigError):
            set_agent_stations(tenant=self.a, agent=self.agent_b, station_ids=[])
        self.assertEqual(self.agent_a.stations.count(), 0)

    def test_slug_b_with_token_a_is_denied(self):
        auth = {"HTTP_X_TENANT_SLUG": "stnb", "HTTP_AUTHORIZATION": f"Token {self.token_a}"}
        for method, url in (
            ("get", "/api/v1/print-jobs/stations/"),
            ("post", "/api/v1/print-jobs/stations/"),
            ("post", "/api/v1/print-jobs/drawer/open/"),
        ):
            res = getattr(self.client, method)(url, {}, format="json", **auth)
            self.assertEqual(res.status_code, 403, url)
            self.assertNotEqual(res.data["error"]["code"], "managed_by_support", url)
