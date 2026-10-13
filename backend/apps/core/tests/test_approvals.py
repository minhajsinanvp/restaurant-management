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
