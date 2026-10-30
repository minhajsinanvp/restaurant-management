"""bootstrap_ops_admin prints the logins it really made — docs/v2/types/ops-admin.md § Bootstrap."""
from __future__ import annotations

from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.core.models import Plan, Tenant, User


class BootstrapOpsAdminTests(TestCase):
    def _run(self, *args: str) -> str:
        out = StringIO()
        call_command("bootstrap_ops_admin", *args, stdout=out)
        return out.getvalue()

    def test_prints_real_staff_tenant_and_django_admin_username(self):
        # Prod's staff tenant is "danvelo", not "platform".
        plan, _ = Plan.objects.get_or_create(code="enterprise", defaults={"name": "Enterprise"})
        Tenant.objects.create(slug="danvelo", name="Danvelo", status=Tenant.Status.ACTIVE, plan=plan)

        out = self._run("--username", "minhaj", "--password", "ops-pass-12345")

        user = User.objects.get(username="danvelo__minhaj")
        self.assertTrue(user.is_superuser and user.is_staff)
        self.assertIn("Created ops user minhaj", out)
        self.assertIn("tenant=danvelo", out)
        self.assertIn("username=danvelo__minhaj", out)
        self.assertNotIn("tenant=platform", out)
        self.assertFalse(Tenant.objects.filter(slug="platform").exists())

    def test_rerun_updates_password_and_prints_same_logins(self):
        self._run("--username", "ops1", "--password", "first-pass-123")
        out = self._run("--username", "ops1", "--password", "second-pass-456")

        self.assertIn("Updated ops user ops1", out)
        self.assertIn("tenant=platform", out)
        self.assertIn("username=platform__ops1", out)
        self.assertEqual(User.objects.filter(login_name="ops1").count(), 1)
        self.assertTrue(User.objects.get(login_name="ops1").check_password("second-pass-456"))
