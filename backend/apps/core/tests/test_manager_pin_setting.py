"""Manager PIN switch — manager-approval.md § Shop setting (superadmin only since 2026-10-30).

One switch per shop, ``manager_pin_required``, set on ``ops/tenants/<id>/manager-pin/``. The
shop's ``/tenant/settings/`` only reads it (PATCH → 403 ``managed_by_support``); the old
per-action skip list (``manager_pin_skip``) is ignored; ``consume_manager_approval`` honours the
switch.
"""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APIRequestFactory

from apps.audit.models import AuditLog
from apps.core.api_errors import ManagerApprovalRequired
from apps.core.approvals import Approval, consume_manager_approval, set_manager_pin
from apps.core.authentication import issue_token
from apps.core.models import Tenant, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant

URL = "/api/v1/tenant/settings/"


class _PinShop:
    slug = "pinset"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="Pin Set", owner_email=f"owner@{self.slug}.test",
            password="Owner-pass-123",
        )
        self.owner = User.objects.get(tenant=self.tenant, email=f"owner@{self.slug}.test")
        self.cashier = User.objects.create_user(
            tenant=self.tenant, login_name=f"{self.slug}cash", password="Cash-pass-123",
            role=User.Role.CASHIER,
        )

    def client_for(self, user) -> APIClient:
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG=self.slug
        )
        return client

    def consume(self, action, user=None):
        req = APIRequestFactory().post("/x")
        req.user = user or self.cashier
        self.tenant.refresh_from_db()
        req.tenant = self.tenant
        return consume_manager_approval(req, action)

    def set_flags(self, **fields):
        Tenant.objects.filter(pk=self.tenant.pk).update(**fields)
        self.tenant.refresh_from_db()

    def settings_audit_rows(self) -> list:
        return list(
            AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update")
            .order_by("created_at")
        )


class ManagerPinSettingTests(_PinShop, TestCase):
    def test_settings_get_has_the_switch_only(self):
        data = self.client_for(self.cashier).get(URL).json()["data"]
        self.assertIs(data["manager_pin_required"], True)
        self.assertNotIn("manager_pin_skip", data)
        self.assertNotIn("manager_pin_actions", data["options"])
        for action in Approval.ALL:
            with self.assertRaises(ManagerApprovalRequired):
                self.consume(action)

    def test_switch_off_approves_the_acting_user_for_every_action(self):
        self.set_flags(manager_pin_required=False)
        self.assertIs(self.client_for(self.cashier).get(URL).json()["data"]["manager_pin_required"], False)
        for action in Approval.ALL:
            self.assertEqual(self.consume(action), self.cashier)

    def test_old_skip_list_is_ignored(self):
        # A shop that unticked actions between 2026-10-25 and 2026-10-29 is asked again.
        self.set_flags(manager_pin_skip=["remove_bill_items", "reprint", "discount"])
        for action in (Approval.REMOVE_BILL_ITEMS, Approval.REPRINT, Approval.DISCOUNT):
            with self.assertRaises(ManagerApprovalRequired):
                self.consume(action)
        self.assertIs(Approval.pin_required(self.tenant, Approval.REPRINT), True)

    def test_managers_never_need_a_pin_either_way(self):
        self.assertEqual(self.consume(Approval.REFUND, user=self.owner), self.owner)
        self.set_flags(manager_pin_required=False)
        self.assertEqual(self.consume(Approval.REFUND, user=self.owner), self.owner)

    def test_shop_patch_is_refused_and_saves_nothing(self):
        owner = self.client_for(self.owner)
        for body in (
            {"manager_pin_required": False},
            {"manager_pin_required": True},
            {"manager_pin_skip": ["reprint"]},
            {"manager_pin_skip": []},
            # A mixed body is refused whole.
            {"bill_footer": "New footer", "manager_pin_required": False},
        ):
            with self.subTest(body=body):
                res = owner.patch(URL, body, format="json")
                self.assertEqual(res.status_code, 403, res.content)
                self.assertEqual(res.json()["error"]["code"], "managed_by_support")
                self.assertEqual(
                    res.json()["error"]["message"], "Manager PIN is set by MeelMate support."
                )
        self.tenant.refresh_from_db()
        self.assertEqual((self.tenant.manager_pin_required, self.tenant.manager_pin_skip), (True, []))
        self.assertNotEqual(self.tenant.bill_footer, "New footer")
        self.assertEqual(self.settings_audit_rows(), [])
        # A cashier is refused by the role check first, as for every other setting.
        res = self.client_for(self.cashier).patch(URL, {"manager_pin_required": False}, format="json")
        self.assertEqual(res.status_code, 403, res.content)
        self.assertTrue(Tenant.objects.get(pk=self.tenant.pk).manager_pin_required)

    def test_other_settings_still_patch(self):
        res = self.client_for(self.owner).patch(URL, {"tokens_enabled": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.json()["data"]["manager_pin_required"], True)

    def test_other_shops_are_not_affected(self):
        other = provision_trial_tenant(
            slug="pinset2", name="Pin Set 2", owner_email="o@pinset2.test", password="Owner-pass-123"
        )
        self.set_flags(manager_pin_required=False)
        cashier2 = User.objects.create_user(
            tenant=other, login_name="pscash2", password="Cash-pass-123", role=User.Role.CASHIER
        )
        req = APIRequestFactory().post("/x")
        req.user = cashier2
        req.tenant = other
        with self.assertRaises(ManagerApprovalRequired):
            consume_manager_approval(req, Approval.REFUND)


class OpsManagerPinTests(_PinShop, TestCase):
    """``GET|PATCH /ops/tenants/<id>/manager-pin/`` (superadmin)."""

    slug = "pinops"

    def setUp(self):
        super().setUp()
        self.ops_user = User.objects.create_superuser(
            email="ops@pinops.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opspinops",
        )
        self.ops = APIClient()
        self.ops.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.ops_user).key}"
        )
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/manager-pin/"

    def test_get_and_patch_round_trip_with_audit_only_on_change(self):
        res = self.ops.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"manager_pin_required": True, "managers_with_pin": 0})

        res = self.ops.patch(self.url, {"manager_pin_required": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"], {"manager_pin_required": False, "managers_with_pin": 0})
        self.tenant.refresh_from_db()
        self.assertIs(self.tenant.manager_pin_required, False)
        self.assertEqual(self.consume(Approval.REMOVE_BILL_ITEMS), self.cashier)
        # The shop's settings show it (read-only).
        data = self.client_for(self.cashier).get(URL).json()["data"]
        self.assertIs(data["manager_pin_required"], False)

        (row,) = self.settings_audit_rows()
        self.assertEqual((row.actor_id, row.object_type, row.object_id),
                         (self.ops_user.id, "tenant", str(self.tenant.id)))
        self.assertEqual(
            row.payload,
            {
                "before": {"manager_pin_required": True},
                "after": {"manager_pin_required": False},
                "changed": ["manager_pin_required"],
            },
        )
        # Same value again: no audit row.
        self.ops.patch(self.url, {"manager_pin_required": False}, format="json")
        self.assertEqual(len(self.settings_audit_rows()), 1)
        self.ops.patch(self.url, {"manager_pin_required": True}, format="json")
        rows = self.settings_audit_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1].payload["after"], {"manager_pin_required": True})
        with self.assertRaises(ManagerApprovalRequired):
            self.consume(Approval.REMOVE_BILL_ITEMS)

    def test_managers_with_pin_counts_active_owners_and_managers_with_a_pin(self):
        manager = User.objects.create_user(
            tenant=self.tenant, login_name="pinopsmgr", password="Mgr-pass-123",
            role=User.Role.MANAGER,
        )
        gone = User.objects.create_user(
            tenant=self.tenant, login_name="pinopsgone", password="Mgr-pass-123",
            role=User.Role.MANAGER,
        )
        User.objects.create_user(  # a manager without a PIN does not count
            tenant=self.tenant, login_name="pinopsnopin", password="Mgr-pass-123",
            role=User.Role.MANAGER,
        )
        set_manager_pin(user=self.owner, pin="4321")
        set_manager_pin(user=manager, pin="5678")
        set_manager_pin(user=gone, pin="2468")
        gone.is_active = False
        gone.save(update_fields=["is_active"])
        # A cashier row with a PIN hash (should never happen) and another shop's manager.
        User.objects.filter(pk=self.cashier.pk).update(manager_pin="x")
        other = provision_trial_tenant(
            slug="pinopso", name="Other", owner_email="o@pinopso.test", password="Owner-pass-123"
        )
        set_manager_pin(user=User.objects.get(tenant=other, email="o@pinopso.test"), pin="1357")

        res = self.ops.get(self.url)
        self.assertEqual(res.data["data"]["managers_with_pin"], 2)
        res = self.ops.get(f"/api/v1/ops/tenants/{other.id}/manager-pin/")
        self.assertEqual(res.data["data"]["managers_with_pin"], 1)

    def test_bad_body_is_400_and_saves_nothing(self):
        message = "manager_pin_required must be true or false"
        for body in (
            {}, {"manager_pin_required": "false"}, {"manager_pin_required": 0},
            {"manager_pin_required": None}, {"manager_pin_required": [True]},
            {"manager_pin_skip": []},
        ):
            with self.subTest(body=body):
                res = self.ops.patch(self.url, body, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertEqual(res.data["error"]["details"], {"manager_pin_required": message})
        self.tenant.refresh_from_db()
        self.assertIs(self.tenant.manager_pin_required, True)
        self.assertEqual(self.settings_audit_rows(), [])

    def test_only_superadmin_and_per_shop(self):
        for user in (self.owner, self.cashier):
            with self.subTest(role=user.role):
                client = self.client_for(user)
                self.assertIn(client.get(self.url).status_code, (401, 403))
                res = client.patch(self.url, {"manager_pin_required": False}, format="json")
                self.assertIn(res.status_code, (401, 403), res.content)
        self.assertIs(Tenant.objects.get(pk=self.tenant.pk).manager_pin_required, True)
        other = provision_trial_tenant(
            slug="pinopso2", name="Other 2", owner_email="o@pinopso2.test", password="Owner-pass-123"
        )
        self.ops.patch(self.url, {"manager_pin_required": False}, format="json")
        other.refresh_from_db()
        self.assertIs(other.manager_pin_required, True)
        res = self.ops.get("/api/v1/ops/tenants/00000000-0000-0000-0000-000000000000/manager-pin/")
        self.assertEqual(res.status_code, 404, res.content)
