from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.cashdesk import services
from apps.cashdesk.models import CashSession, ZReport
from apps.catalog.models import MenuItem
from apps.core.approvals import set_manager_pin
from apps.core.authentication import issue_token
from apps.core.branch_services import ensure_default_branch
from apps.core.models import User
from apps.core.services import provision_trial_tenant

BASE = "/api/v1/cashdesk"


class CashdeskTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug="tillshop", name="Till Shop", owner_email="owner@till.test", password="Owner-pass-123"
        )
        self.owner = User.objects.get(tenant=self.tenant, email="owner@till.test")
        set_manager_pin(user=self.owner, pin="2468")
        self.cashier = User.objects.create_user(
            tenant=self.tenant, login_name="till1", password="Cash-pass-123", role=User.Role.CASHIER
        )
        self.branch = ensure_default_branch(tenant=self.tenant)
        self.item = MenuItem.objects.for_tenant(self.tenant).filter(is_active=True).first()
        self.cash = self._client(self.cashier)
        self.boss = self._client(self.owner)

    def _client(self, user, slug="tillshop"):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG=slug)
        return c

    def _bill(self, method="cash", close=True) -> Invoice:
        inv = create_invoice(tenant=self.tenant, branch=self.branch)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.item, skip_stock_check=True)
        inv.refresh_from_db()
        if close:
            record_payment(tenant=self.tenant, invoice=inv, method=method, amount=inv.total)
            close_invoice(tenant=self.tenant, invoice=inv, deduct_stock=False)
            inv.refresh_from_db()
        return inv

    def _open(self, client=None, float_="500.00"):
        res = (client or self.cash).post(f"{BASE}/sessions/open/", {"opening_float": float_}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()["data"]

    # --- business date ---------------------------------------------------------
    def test_business_date_cutoff(self):
        ist = ZoneInfo("Asia/Kolkata")
        late = datetime(2026, 10, 14, 1, 30, tzinfo=ist)
        morning = datetime(2026, 10, 14, 6, 0, tzinfo=ist)
        self.assertEqual(services.business_date_for(self.tenant, late).isoformat(), "2026-10-13")
        self.assertEqual(services.business_date_for(self.tenant, morning).isoformat(), "2026-10-14")

    # --- open / pay-in-out / expected cash --------------------------------------
    def test_expected_cash_maths(self):
        self._open()
        cash_bill = self._bill("cash")
        self._bill("upi")
        self.assertEqual(
            self.cash.post(f"{BASE}/sessions/current/movements/",
                           {"kind": "pay_in", "amount": "100", "reason": "Change top-up"}, format="json").status_code,
            201,
        )
        self.assertEqual(
            self.cash.post(f"{BASE}/sessions/current/movements/",
                           {"kind": "pay_out", "amount": "30.50", "reason": "Milk"}, format="json").status_code,
            201,
        )
        session = CashSession.objects.get(tenant=self.tenant, status="open")
        cash = services.expected_cash(session)
        self.assertEqual(Decimal(cash["cash_sales"]), cash_bill.total)
        self.assertEqual(
            Decimal(cash["expected_cash"]),
            Decimal("500.00") + cash_bill.total + Decimal("100") - Decimal("30.50"),
        )

    def test_cash_refunds_subtract_from_expected_cash(self):
        """Credit notes (apps.fiscal) refunded in cash reduce expected cash; UPI ones don't."""
        from apps.fiscal.services import create_credit_note

        self._open()
        a = self._bill("cash")
        b = self._bill("cash")
        create_credit_note(
            tenant=self.tenant, invoice=a, mode="full", reason_code="quality",
            refund_method="cash", created_by=self.owner, approved_by=self.owner,
        )
        create_credit_note(
            tenant=self.tenant, invoice=b, mode="full", reason_code="quality",
            refund_method="upi", created_by=self.owner, approved_by=self.owner,
        )
        session = CashSession.objects.get(tenant=self.tenant, status="open")
        cash = services.expected_cash(session)
        self.assertEqual(Decimal(cash["cash_refunds"]), a.total)
        self.assertEqual(
            Decimal(cash["expected_cash"]), Decimal("500.00") + a.total + b.total - a.total
        )
        report = self.boss.get(f"{BASE}/sessions/current/x-report/").json()["data"]
        self.assertEqual(report["currency_code"], "INR")
        self.assertEqual(Decimal(report["refunds"]["cash"]["amount"]), a.total)
        self.assertEqual(Decimal(report["refunds"]["upi"]["amount"]), b.total)
        self.assertEqual(Decimal(report["cash"]["cash_refunds"]), a.total)

    def test_second_open_refused_and_reason_required(self):
        self._open()
        res = self.cash.post(f"{BASE}/sessions/open/", {"opening_float": "0"}, format="json")
        self.assertEqual(res.status_code, 409)
        res = self.cash.post(f"{BASE}/sessions/current/movements/",
                             {"kind": "pay_out", "amount": "10", "reason": ""}, format="json")
        self.assertEqual(res.status_code, 400)

    # --- blind count -----------------------------------------------------------
    def test_blind_count_hides_expected_from_cashier(self):
        self._open()
        self._bill("cash")
        cur = self.cash.get(f"{BASE}/sessions/current/").json()["data"]["session"]
        self.assertIsNone(cur["expected_cash"])
        x = self.cash.get(f"{BASE}/sessions/current/x-report/").json()["data"]
        self.assertIsNone(x["cash"]["expected_cash"])
        self.assertTrue(x["cash_hidden"])
        self.assertEqual(x["sales"]["bills"], 1)
        x_mgr = self.boss.get(f"{BASE}/sessions/current/x-report/").json()["data"]
        self.assertIsNotNone(x_mgr["cash"]["expected_cash"])

    # --- variance approval -----------------------------------------------------
    def test_small_variance_closes_without_approval(self):
        self._open(float_="500")
        res = self.cash.post(f"{BASE}/sessions/current/close/", {"counted_cash": "490"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        close = res.json()["data"]["snapshot"]["close"]
        self.assertEqual(close["variance"], "-10.00")
        self.assertEqual(close["variance_approved_by"], "")

    def test_big_variance_needs_manager_pin(self):
        self._open(float_="500")
        res = self.cash.post(f"{BASE}/sessions/current/close/", {"counted_cash": "100"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        self.assertNotIn("500", res.json()["error"]["message"])  # still blind
        self.assertTrue(CashSession.objects.filter(tenant=self.tenant, status="open").exists())

        session_id = CashSession.objects.get(tenant=self.tenant, status="open").id

        def token(object_id):
            return self.cash.post(
                "/api/v1/auth/manager-approval/",
                {"pin": "2468", "action": "cash_variance", "object_type": "CashSession",
                 "object_id": str(object_id)},
                format="json",
            ).json()["data"]["approval_token"]

        # Unbound token and a token for another session are rejected (session stays open).
        unbound = self.cash.post("/api/v1/auth/manager-approval/", {"pin": "2468", "action": "cash_variance"},
                                 format="json").json()["data"]["approval_token"]
        import uuid

        for bad in (unbound, token(uuid.uuid4())):
            res = self.cash.post(f"{BASE}/sessions/current/close/", {"counted_cash": "100"}, format="json",
                                 HTTP_X_MANAGER_APPROVAL=bad)
            self.assertEqual(res.status_code, 403, res.content)
            self.assertTrue(CashSession.objects.filter(pk=session_id, status="open").exists())

        res = self.cash.post(f"{BASE}/sessions/current/close/", {"counted_cash": "100"}, format="json",
                             HTTP_X_MANAGER_APPROVAL=token(session_id))
        self.assertEqual(res.status_code, 201, res.content)
        session = CashSession.objects.get(tenant=self.tenant)
        self.assertEqual(session.variance, Decimal("-400.00"))
        self.assertEqual(session.variance_approved_by, self.owner)
        log = AuditLog.objects.get(tenant=self.tenant, action="cashdesk.session.close")
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))
        self.assertEqual(log.actor, self.cashier)

    def test_manager_self_approves_variance(self):
        self._open(self.boss, float_="500")
        res = self.boss.post(f"{BASE}/sessions/current/close/", {"counted_cash": "0"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)

    # --- open bills block ------------------------------------------------------
    def test_open_bills_block_close(self):
        self._open()
        open_inv = self._bill(close=False)
        res = self.cash.post(f"{BASE}/sessions/current/close/", {"counted_cash": "500"}, format="json")
        self.assertEqual(res.status_code, 409)
        body = res.json()["error"]
        self.assertEqual(body["code"], "open_bills")
        self.assertEqual(body["details"]["open_bills"][0]["id"], str(open_inv.id))

        res = self.cash.post(f"{BASE}/sessions/current/close/",
                             {"counted_cash": "500", "force": True, "force_reason": "Tab left open"}, format="json")
        self.assertEqual(res.status_code, 403)

        res = self.boss.post(f"{BASE}/sessions/current/close/",
                             {"counted_cash": "500", "force": True, "force_reason": ""}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.boss.post(f"{BASE}/sessions/current/close/",
                             {"counted_cash": "500", "force": True, "force_reason": "Tab left open"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        close = res.json()["data"]["snapshot"]["close"]
        self.assertTrue(close["force_closed"])
        self.assertEqual(res.json()["data"]["snapshot"]["open_bills_count"], 1)

    # --- Z report --------------------------------------------------------------
    def test_z_report_numbered_and_immutable(self):
        self._open()
        self._bill("cash")
        z1 = self.cash.post(f"{BASE}/sessions/current/close/",
                            {"counted_cash": "0", "denominations": {"500": 1}}, format="json")
        # Cashier with big variance needs approval; owner closes instead.
        self.assertEqual(z1.status_code, 403)
        z1 = self.boss.post(f"{BASE}/sessions/current/close/",
                            {"counted_cash": "500", "denominations": {"500": 1}}, format="json")
        self.assertEqual(z1.status_code, 201, z1.content)
        self._open()
        z2 = self.boss.post(f"{BASE}/sessions/current/close/", {"counted_cash": "500"}, format="json")
        self.assertEqual([z1.json()["data"]["number"], z2.json()["data"]["number"]], [1, 2])

        z = ZReport.objects.get(tenant=self.tenant, number=1)
        snap = z.snapshot
        self._bill("cash")  # later sales must not change a stored Z
        detail = self.boss.get(f"{BASE}/z-reports/{z.id}/").json()["data"]
        self.assertEqual(detail["snapshot"], snap)
        with self.assertRaises(ValueError):
            z.save()
        with self.assertRaises(ValueError):
            z.delete()

    def test_z_reports_list_is_manager_only_and_tenant_scoped(self):
        self._open(self.boss)
        z = self.boss.post(f"{BASE}/sessions/current/close/", {"counted_cash": "500"}, format="json").json()["data"]
        self.assertEqual(self.cash.get(f"{BASE}/z-reports/").status_code, 403)
        listing = self.boss.get(f"{BASE}/z-reports/").json()
        self.assertEqual(listing["meta"]["total"], 1)
        self.assertEqual(listing["data"][0]["currency_code"], "INR")
        self.assertEqual(z["currency_code"], "INR")
        self.assertEqual(z["snapshot"]["currency_code"], "INR")

        other = provision_trial_tenant(
            slug="othertill", name="Other", owner_email="o@other.test", password="Owner-pass-123"
        )
        other_owner = User.objects.get(tenant=other, email="o@other.test")
        oc = self._client(other_owner, slug="othertill")
        self.assertEqual(oc.get(f"{BASE}/z-reports/{z['id']}/").status_code, 404)
        self.assertEqual(oc.get(f"{BASE}/z-reports/").json()["meta"]["total"], 0)

    def test_no_session_errors(self):
        self.assertIsNone(self.cash.get(f"{BASE}/sessions/current/").json()["data"]["session"])
        self.assertEqual(self.cash.get(f"{BASE}/sessions/current/x-report/").status_code, 404)
