"""Shop print switches on PATCH /print-jobs/settings/ (print-jobs.md § API, § Triggers)."""
from __future__ import annotations

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import User
from apps.core.services import provision_trial_tenant

URL = "/api/v1/print-jobs/settings/"


class PrintSwitchesTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="switchcafe", name="Switch Cafe", owner_email="owner@switchcafe.test",
            password="pass12345",
        )
        self.owner_tok = Token.objects.create(
            user=User.objects.get(email="owner@switchcafe.test")
        ).key
        cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="pass12345", role="cashier"
        )
        self.cash_tok = Token.objects.create(user=cashier).key
        self.client = APIClient()

    def auth(self, token):
        return {"HTTP_X_TENANT_SLUG": "switchcafe", "HTTP_AUTHORIZATION": f"Token {token}"}

    def patch(self, body, token=None):
        return self.client.patch(URL, body, format="json", **self.auth(token or self.owner_tok))

    def audits(self):
        return AuditLog.objects.filter(tenant=self.tenant, action="print.settings.update")

    def test_get_exposes_both_switches_on_by_default(self):
        res = self.client.get(URL, **self.auth(self.cash_tok))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["data"]["print_bill_on_close"])
        self.assertTrue(res.data["data"]["print_kot_on_send"])

    def test_owner_turns_kot_off_bills_stay_on(self):
        res = self.patch({"print_kot_on_send": False})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.data["data"]["print_kot_on_send"])
        self.assertTrue(res.data["data"]["print_bill_on_close"])
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.print_kot_on_send)
        self.assertTrue(self.tenant.print_bill_on_close)
        row = self.audits().get()
        self.assertEqual(row.object_type, "tenant")
        self.assertIn("print_kot_on_send", str(row.payload))
        self.assertNotIn("print_bill_on_close", str(row.payload))

    def test_both_switches_and_timeout_in_one_patch(self):
        res = self.patch(
            {"print_bill_on_close": False, "print_kot_on_send": False, "print_job_timeout_seconds": 9999}
        )
        self.assertEqual(res.status_code, 200, res.content)
        data = res.data["data"]
        self.assertFalse(data["print_bill_on_close"])
        self.assertFalse(data["print_kot_on_send"])
        self.assertEqual(data["print_job_timeout_seconds"], 600)  # clamped
        self.assertEqual(self.audits().count(), 1)

    def test_unchanged_value_writes_no_audit(self):
        res = self.patch({"print_bill_on_close": True})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(self.audits().exists())

    def test_cashier_cannot_change_switches(self):
        res = self.patch({"print_kot_on_send": False}, token=self.cash_tok)
        self.assertEqual(res.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_kot_on_send)

    def test_non_boolean_rejected(self):
        res = self.patch({"print_kot_on_send": "maybe"})
        self.assertEqual(res.status_code, 400)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.print_kot_on_send)

    def test_empty_patch_rejected(self):
        self.assertEqual(self.patch({}).status_code, 400)
