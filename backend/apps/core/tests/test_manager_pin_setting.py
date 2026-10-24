"""Shop setting for the manager PIN — manager-approval.md § Shop setting.

``manager_pin_required`` (switch) + ``manager_pin_skip`` (actions that don't ask) on
``/tenant/settings/``, and ``consume_manager_approval`` honouring them.
"""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient, APIRequestFactory

from apps.audit.models import AuditLog
from apps.core.api_errors import ManagerApprovalRequired
from apps.core.approvals import Approval, consume_manager_approval
from apps.core.authentication import issue_token
from apps.core.models import Tenant, User
from apps.core.services import provision_trial_tenant

URL = "/api/v1/tenant/settings/"


class ManagerPinSettingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug="pinset", name="Pin Set", owner_email="owner@pinset.test", password="Owner-pass-123"
        )
        self.owner = User.objects.get(tenant=self.tenant, email="owner@pinset.test")
        self.cashier = User.objects.create_user(
            tenant=self.tenant, login_name="pscash", password="Cash-pass-123", role=User.Role.CASHIER
        )

    def client_for(self, user) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG="pinset"
        )
        return client

    def consume(self, action, user=None):
        req = APIRequestFactory().post("/x")
        req.user = user or self.cashier
        self.tenant.refresh_from_db()
        req.tenant = self.tenant
        return consume_manager_approval(req, action)

    def patch(self, body, *, user=None, expect=200):
        res = self.client_for(user or self.owner).patch(URL, body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def test_defaults_ask_for_every_action(self):
        data = self.client_for(self.cashier).get(URL).json()["data"]
        self.assertIs(data["manager_pin_required"], True)
        self.assertEqual(data["manager_pin_skip"], [])
        actions = [a["value"] for a in data["options"]["manager_pin_actions"]]
        self.assertEqual(actions, list(Approval.CONFIGURABLE_VALUES))
        self.assertEqual(actions[0], "remove_bill_items")
        self.assertTrue(all(a["label"] and a["help"] for a in data["options"]["manager_pin_actions"]))
        for action in Approval.CONFIGURABLE_VALUES:
            with self.assertRaises(ManagerApprovalRequired):
                self.consume(action)

    def test_switch_off_approves_the_acting_user_for_every_action(self):
        data = self.patch({"manager_pin_required": False}).json()["data"]
        self.assertIs(data["manager_pin_required"], False)
        for action in Approval.ALL:
            self.assertEqual(self.consume(action), self.cashier)
        row = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(row.payload["before"], {"manager_pin_required": "True"})
        self.assertEqual(row.payload["after"], {"manager_pin_required": "False"})

    def test_skip_list_turns_off_only_those_actions(self):
        data = self.patch({"manager_pin_skip": ["reprint", "remove_bill_items", "reprint"]}).json()[
            "data"
        ]
        # De-duplicated, in the listed order.
        self.assertEqual(data["manager_pin_skip"], ["remove_bill_items", "reprint"])
        self.assertEqual(self.consume(Approval.REPRINT), self.cashier)
        self.assertEqual(self.consume(Approval.REMOVE_BILL_ITEMS), self.cashier)
        with self.assertRaises(ManagerApprovalRequired):
            self.consume(Approval.REFUND)
        row = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(row.payload["after"], {"manager_pin_skip": "remove_bill_items,reprint"})

    def test_skip_list_is_kept_while_the_switch_is_off(self):
        self.patch({"manager_pin_skip": ["reprint"]})
        self.patch({"manager_pin_required": False})
        data = self.patch({"manager_pin_required": True}).json()["data"]
        self.assertEqual(data["manager_pin_skip"], ["reprint"])
        with self.assertRaises(ManagerApprovalRequired):
            self.consume(Approval.REFUND)
        self.assertEqual(self.consume(Approval.REPRINT), self.cashier)

    def test_managers_never_need_a_pin_either_way(self):
        self.assertEqual(self.consume(Approval.REFUND, user=self.owner), self.owner)

    def test_bad_values_are_400(self):
        for body, key in (
            ({"manager_pin_required": "no"}, None),
            ({"manager_pin_skip": "reprint"}, "manager_pin_skip"),
            ({"manager_pin_skip": ["reprint", "fly_away"]}, "manager_pin_skip"),
            ({"manager_pin_skip": [1]}, "manager_pin_skip"),
            # Not switchable: not enforced anywhere today.
            ({"manager_pin_skip": ["price_override"]}, "manager_pin_skip"),
        ):
            res = self.patch(body, expect=400)
            self.assertEqual(res.json()["error"]["code"], "validation_error")
            if key:
                self.assertIn(key, res.json()["error"]["details"])
        self.tenant.refresh_from_db()
        self.assertEqual((self.tenant.manager_pin_required, self.tenant.manager_pin_skip), (True, []))

    def test_only_owner_or_manager_can_change_it(self):
        self.patch({"manager_pin_required": False}, user=self.cashier, expect=403)
        self.assertTrue(Tenant.objects.get(pk=self.tenant.pk).manager_pin_required)

    def test_other_shops_are_not_affected(self):
        other = provision_trial_tenant(
            slug="pinset2", name="Pin Set 2", owner_email="o@pinset2.test", password="Owner-pass-123"
        )
        self.patch({"manager_pin_required": False})
        cashier2 = User.objects.create_user(
            tenant=other, login_name="pscash2", password="Cash-pass-123", role=User.Role.CASHIER
        )
        req = APIRequestFactory().post("/x")
        req.user = cashier2
        req.tenant = other
        with self.assertRaises(ManagerApprovalRequired):
            consume_manager_approval(req, Approval.REFUND)
