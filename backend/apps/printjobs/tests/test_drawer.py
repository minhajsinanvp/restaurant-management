"""Cash drawer kick: auto on live cash payment + manual "no sale" open (print-jobs.md)."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.services import add_invoice_line, create_invoice
from apps.catalog.models import MenuItem
from apps.core.branch_services import ensure_default_branch
from apps.core.models import User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import create_station, update_branch_print_settings
from apps.printjobs.tokens import ensure_print_agent_token


class DrawerTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="drawercafe", name="Drawer Cafe", owner_email="owner@drawercafe.test",
            password="pass12345",
        )
        self.owner = User.objects.get(email="owner@drawercafe.test")
        self.owner_tok = Token.objects.create(user=self.owner).key
        self.owner.manager_pin = ""
        self.cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="pass12345", role="cashier"
        )
        self.cash_tok = Token.objects.create(user=self.cashier).key
        self.agent_token = ensure_print_agent_token(self.tenant)
        self.branch = ensure_default_branch(tenant=self.tenant)
        self.item = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.client = APIClient()

    def auth(self, token):
        return {"HTTP_X_TENANT_SLUG": "drawercafe", "HTTP_AUTHORIZATION": f"Token {token}"}

    def enable(self, pin=0):
        update_branch_print_settings(tenant=self.tenant, cash_drawer_enabled=True, drawer_pin=pin)

    def kicks(self):
        return list(
            PrintJob.objects.for_tenant(self.tenant)
            .filter(kind=PrintJob.Kind.DRAWER_KICK)
            .order_by("created_at")
        )

    def pay(self, method="cash", key="", headers=None):
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.item, quantity=Decimal("1"))
        inv.refresh_from_db()
        body = {"method": method, "amount": str(inv.total)}
        if key:
            body["idempotency_key"] = key
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/payments/", body, format="json",
            **self.auth(self.cash_tok), **(headers or {}),
        )
        self.assertEqual(res.status_code, 200, res.content)
        return inv, res

    # --- auto kick ---------------------------------------------------------

    def test_cash_payment_does_not_kick_when_drawer_off(self):
        self.pay()
        self.assertEqual(self.kicks(), [])

    def test_cash_payment_kicks_receipt_station_once(self):
        self.enable(pin=1)
        counter = create_station(tenant=self.tenant, name="Counter", is_receipt=True)
        inv, res = self.pay(key="pay-1")
        (kick,) = self.kicks()
        self.assertEqual(kick.station, counter)
        self.assertEqual(kick.invoice_id, inv.id)
        self.assertEqual(kick.payload["reason"], "cash_payment")
        self.assertEqual(kick.payload["pin"], 1)
        self.assertEqual(kick.payload["amount"], str(inv.total))
        # idempotent replay of the same payment → no second kick
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/payments/",
            {"method": "cash", "amount": str(inv.total), "idempotency_key": "pay-1"},
            format="json",
            **self.auth(self.cash_tok),
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(self.kicks()), 1)

    def test_upi_payment_and_offline_replay_do_not_kick(self):
        self.enable()
        self.pay(method="upi")
        self.pay(headers={"HTTP_X_OFFLINE_REPLAY": "1"})
        self.assertEqual(self.kicks(), [])

    def test_old_agents_never_receive_drawer_kicks(self):
        self.enable()
        self.pay()
        agent = {"HTTP_X_TENANT_SLUG": "drawercafe", "HTTP_AUTHORIZATION": f"PrintAgent {self.agent_token}"}
        legacy = self.client.get("/api/v1/print-jobs/?status=pending", **agent)
        self.assertEqual(legacy.data["data"], [])
        self.assertEqual(self.kicks()[0].status, PrintJob.Status.PENDING)
        new = self.client.get(
            "/api/v1/print-jobs/?status=pending&agent_id=counter&kinds=bill,kot,drawer_kick", **agent
        )
        self.assertEqual([j["kind"] for j in new.data["data"]], ["drawer_kick"])

    # --- manual open --------------------------------------------------------

    def test_manual_open_needs_reason_and_enabled_drawer(self):
        url = "/api/v1/print-jobs/drawer/open/"
        res = self.client.post(url, {"reason": "x"}, format="json", **self.auth(self.owner_tok))
        self.assertEqual(res.status_code, 400)
        res = self.client.post(url, {"reason": "Change for guest"}, format="json", **self.auth(self.owner_tok))
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "cash_drawer_disabled")

    def test_cashier_needs_manager_approval_then_audited(self):
        self.enable()
        url = "/api/v1/print-jobs/drawer/open/"
        res = self.client.post(url, {"reason": "Change for guest"}, format="json", **self.auth(self.cash_tok))
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        self.assertEqual(self.kicks(), [])

        from apps.core.approvals import set_manager_pin

        set_manager_pin(user=self.owner, pin="4321")
        res = self.client.post(
            "/api/v1/auth/manager-approval/", {"pin": "4321", "action": "open_drawer"},
            format="json", **self.auth(self.cash_tok),
        )
        self.assertEqual(res.status_code, 200, res.content)
        token = res.data["data"]["approval_token"]
        res = self.client.post(
            url, {"reason": "Change for guest"}, format="json",
            HTTP_X_MANAGER_APPROVAL=token, **self.auth(self.cash_tok),
        )
        self.assertEqual(res.status_code, 201, res.content)
        (kick,) = self.kicks()
        self.assertEqual(kick.payload["reason"], "no_sale")
        self.assertEqual(kick.payload["note"], "Change for guest")
        self.assertEqual(kick.payload["by"], "cash1")
        log = AuditLog.objects.get(tenant=self.tenant, action="cash_drawer.open")
        self.assertEqual(log.actor, self.cashier)
        self.assertEqual(log.payload["reason"], "Change for guest")
        self.assertEqual(log.payload["print_job_id"], str(kick.id))
        self.assertEqual(log.payload.get("approved_by"), str(self.owner.id))
        # single-use token
        res = self.client.post(
            url, {"reason": "Again"}, format="json",
            HTTP_X_MANAGER_APPROVAL=token, **self.auth(self.cash_tok),
        )
        self.assertEqual(res.status_code, 403)

    def test_owner_opens_without_pin(self):
        self.enable()
        res = self.client.post(
            "/api/v1/print-jobs/drawer/open/", {"reason": "Count float"}, format="json",
            **self.auth(self.owner_tok),
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(len(self.kicks()), 1)

    def test_waiter_without_billing_cannot_open(self):
        self.enable()
        kitchen = User.objects.create_user(
            tenant=self.tenant, login_name="chef", password="pass12345", role="kitchen"
        )
        tok = Token.objects.create(user=kitchen).key
        res = self.client.post(
            "/api/v1/print-jobs/drawer/open/", {"reason": "Count float"}, format="json", **self.auth(tok)
        )
        self.assertEqual(res.status_code, 403)

    def test_settings_expose_drawer_and_superadmin_map_sets_it(self):
        res = self.client.get("/api/v1/print-jobs/settings/", **self.auth(self.cash_tok))
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["data"]["branches"][0]["cash_drawer_enabled"])
        for tok in (self.cash_tok, self.owner_tok):  # shop staff no longer change it
            res = self.client.patch(
                "/api/v1/print-jobs/settings/",
                {"cash_drawer_enabled": True, "drawer_pin": 1, "branch_id": str(self.branch.id)},
                format="json", **self.auth(tok),
            )
            self.assertEqual(res.status_code, 403)
            self.assertEqual(res.json()["error"]["code"], "managed_by_support")
        ops = User.objects.create_superuser(
            email="ops@drawercafe.test", password="ops-pass-12345",
            tenant=ensure_platform_tenant(), login_name="opsdrawer",
        )
        ops_client = APIClient()
        ops_client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        counter = PrintAgent.objects.create(tenant=self.tenant, agent_id="counter")
        url = f"/api/v1/ops/tenants/{self.tenant.id}/printer-map/"
        tick = {"id": str(counter.id), "bills": True, "kot": True, "cash_drawer": True}
        res = ops_client.put(url, {"printers": [{**tick, "drawer_pin": 3}]}, format="json")
        self.assertEqual(res.status_code, 400)
        res = ops_client.put(url, {"printers": [{**tick, "drawer_pin": 1}]}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        res = self.client.get("/api/v1/print-jobs/settings/", **self.auth(self.cash_tok))
        row = res.data["data"]["branches"][0]
        self.assertTrue(row["cash_drawer_enabled"])
        self.assertEqual(row["drawer_pin"], 1)
        self.assertTrue(row["routing_managed"])
        self.assertTrue(
            AuditLog.objects.filter(tenant=self.tenant, action="print.map.update").exists()
        )
        # A live cash payment now kicks the Bills printer's drawer.
        self.pay()
        (kick,) = self.kicks()
        self.assertEqual(kick.payload["pin"], 1)
        self.assertEqual(list(counter.stations.filter(is_receipt=True)), [kick.station])
