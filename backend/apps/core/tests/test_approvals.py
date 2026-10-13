from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient, APIRequestFactory

from apps.core.api_errors import ManagerApprovalRequired
from apps.core.approvals import Approval, consume_manager_approval, set_manager_pin
from apps.core.authentication import issue_token
from apps.core.models import User
from apps.core.services import provision_trial_tenant


class ManagerApprovalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug="pinshop", name="Pin Shop", owner_email="owner@pin.test", password="Owner-pass-123"
        )
        self.owner = User.objects.get(tenant=self.tenant, email="owner@pin.test")
        self.cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="Cash-pass-123", role=User.Role.CASHIER
        )
        set_manager_pin(user=self.owner, pin="4321")
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {issue_token(self.cashier).key}", HTTP_X_TENANT_SLUG="pinshop"
        )

    def _approve(self, pin="4321", action=Approval.VOID_LINE):
        return self.client.post("/api/v1/auth/manager-approval/", {"pin": pin, "action": action}, format="json")

    def _consume(self, token, action=Approval.VOID_LINE, user=None):
        req = APIRequestFactory().post("/x", HTTP_X_MANAGER_APPROVAL=token or "")
        req.user = user or self.cashier
        req.tenant = self.tenant
        return consume_manager_approval(req, action)

    def test_wrong_pin_rejected(self):
        self.assertEqual(self._approve(pin="0000").status_code, 403)

    def test_token_single_use_and_action_bound(self):
        res = self._approve()
        self.assertEqual(res.status_code, 200)
        token = res.json()["data"]["approval_token"]
        with self.assertRaises(ManagerApprovalRequired):
            self._consume(token, action=Approval.REFUND)
        self.assertEqual(self._consume(token), self.owner)
        with self.assertRaises(ManagerApprovalRequired):
            self._consume(token)

    def test_missing_header_requires_approval(self):
        with self.assertRaises(ManagerApprovalRequired):
            self._consume("")

    def test_manager_self_approves(self):
        self.assertEqual(self._consume("", user=self.owner), self.owner)

    def test_cashier_cannot_set_pin(self):
        with self.assertRaises(ValueError):
            set_manager_pin(user=self.cashier, pin="1111")

    def test_duplicate_pin_refused(self):
        mgr = User.objects.create_user(
            tenant=self.tenant, login_name="mgr1", password="Mgr-pass-1234", role=User.Role.MANAGER
        )
        with self.assertRaises(ValueError):
            set_manager_pin(user=mgr, pin="4321")


class ApprovalBindingTests(TestCase):
    """Tokens bound to a target object and an approved ceiling (manager-approval.md)."""

    setUp = ManagerApprovalTests.setUp

    def _bound(self, action=Approval.REFUND, **binding):
        res = self.client.post(
            "/api/v1/auth/manager-approval/",
            {"pin": "4321", "action": action, **binding},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()["data"]

    def _consume_bound(self, token, action=Approval.REFUND, **kw):
        req = APIRequestFactory().post("/x", HTTP_X_MANAGER_APPROVAL=token)
        req.user = self.cashier
        req.tenant = self.tenant
        return consume_manager_approval(req, action, **kw)

    def test_response_echoes_binding(self):
        data = self._bound(object_type="Invoice", object_id="bill-a", amount="50")
        self.assertEqual(data["object_id"], "bill-a")
        self.assertEqual(data["amount"], "50")
        self.assertEqual(data["amount_unit"], "money")

    def test_token_for_object_a_rejected_on_b_and_not_burned(self):
        token = self._bound(object_type="Invoice", object_id="bill-a")["approval_token"]
        with self.assertRaises(ManagerApprovalRequired):
            self._consume_bound(token, object_id="bill-b")
        self.assertEqual(self._consume_bound(token, object_id="bill-a"), self.owner)

    def test_unbound_token_rejected_where_binding_required(self):
        token = self._bound()["approval_token"]
        with self.assertRaises(ManagerApprovalRequired):
            self._consume_bound(token, object_id="bill-a")

    def test_amount_ceiling(self):
        token = self._bound(object_id="bill-a", amount="50.00")["approval_token"]
        with self.assertRaises(ManagerApprovalRequired):
            self._consume_bound(token, object_id="bill-a", amount="5000")
        self.assertEqual(self._consume_bound(token, object_id="bill-a", amount="49.50"), self.owner)

    def test_amount_unit_must_match(self):
        token = self._bound(
            action=Approval.DISCOUNT, object_id="bill-a", amount="10", amount_unit="money"
        )["approval_token"]
        with self.assertRaises(ManagerApprovalRequired):
            self._consume_bound(
                token, action=Approval.DISCOUNT, object_id="bill-a", amount="10",
                amount_unit="percent",
            )

    def test_token_without_amount_rejected_when_amount_required(self):
        token = self._bound(object_id="bill-a")["approval_token"]
        with self.assertRaises(ManagerApprovalRequired):
            self._consume_bound(token, object_id="bill-a", amount="1")

    def test_bad_amount_or_unit_400(self):
        for body in ({"amount": "abc"}, {"amount": "-1"}, {"amount": "5", "amount_unit": "kg"}):
            res = self.client.post(
                "/api/v1/auth/manager-approval/",
                {"pin": "4321", "action": Approval.REFUND, **body},
                format="json",
            )
            self.assertEqual(res.status_code, 400, body)

    def test_manager_self_approves_any_binding(self):
        req = APIRequestFactory().post("/x")
        req.user = self.owner
        req.tenant = self.tenant
        self.assertEqual(
            consume_manager_approval(req, Approval.REFUND, object_id="x", amount="9999"), self.owner
        )
