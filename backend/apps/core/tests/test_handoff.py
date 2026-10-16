"""One-time login handoff codes — docs/v2/types/auth.md § Session handoff."""
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.authentication import issue_token
from apps.core.models import User
from apps.core.services import provision_trial_tenant

CREATE = "/api/v1/auth/handoff/"
REDEEM = "/api/v1/auth/handoff/redeem/"
BIND = "browser-nonce-0123456789abcdef"


class HandoffTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a = provision_trial_tenant(
            slug="hoa", name="Handoff A", owner_email="owner@hoa.test", password="Owner-pass-123"
        )
        self.b = provision_trial_tenant(
            slug="hob", name="Handoff B", owner_email="owner@hob.test", password="Owner-pass-123"
        )
        self.owner = User.objects.get(tenant=self.a, email="owner@hoa.test")
        self.cashier = User.objects.create_user(
            tenant=self.a, login_name="cash1", password="Cash-pass-123", role=User.Role.CASHIER
        )
        self.cook = User.objects.create_user(
            tenant=self.a, login_name="cook1", password="Cook-pass-123", role=User.Role.KITCHEN
        )

    def _client(self, user=None, slug="hoa"):
        c = APIClient()
        headers = {"HTTP_X_TENANT_SLUG": slug} if slug else {}
        if user is not None:
            headers["HTTP_AUTHORIZATION"] = f"Token {issue_token(user).key}"
        c.credentials(**headers)
        return c

    def _code(self, user=None, surface="pos", **extra):
        body = {"surface": surface, "binding": BIND, **extra}
        res = self._client(user or self.owner).post(CREATE, body, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual(data["expires_in"], 60)
        self.assertGreaterEqual(len(data["code"]), 22)  # ≥128 bits url-safe
        return data["code"]

    def _redeem(self, code, surface="pos", slug="hoa", binding=BIND):
        body = {"code": code, "surface": surface, "binding": binding}
        return self._client(slug=slug).post(REDEEM, body, format="json")

    def test_redeem_returns_login_payload_and_audits(self):
        code = self._code(surface="admin")
        res = self._redeem(code, surface="admin")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        # A handoff mints a new per-device token for the target surface (auth.md).
        from apps.core.authentication import token_digest
        from apps.core.models import AuthToken

        self.assertTrue(AuthToken.objects.filter(user=self.owner, digest=token_digest(data["token"])).exists())
        me = self._client(slug="hoa").get("/api/v1/auth/me/", HTTP_AUTHORIZATION=f"Token {data['token']}")
        self.assertEqual(me.status_code, 200, me.content)
        self.assertEqual(data["user"]["id"], str(self.owner.id))
        self.assertTrue(
            AuditLog.objects.filter(action="auth.handoff.redeemed", tenant=self.a, actor=self.owner).exists()
        )

    def test_code_is_single_use(self):
        code = self._code()
        self.assertEqual(self._redeem(code).status_code, 200)
        res = self._redeem(code)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "handoff_invalid")

    def test_code_expires(self):
        code = self._code()
        cache.clear()  # TTL elapsed (cache entry gone)
        self.assertEqual(self._redeem(code).status_code, 400)

    def test_code_ttl_is_60_seconds(self):
        with mock.patch("apps.core.handoff.cache.set") as cache_set:
            self._code()
        self.assertEqual(cache_set.call_args.args[2], 60)

    def test_cross_tenant_redeem_refused_and_burns_code(self):
        code = self._code()
        self.assertEqual(self._redeem(code, slug="hob").status_code, 400)
        self.assertEqual(self._redeem(code).status_code, 400)

    def test_surface_bound(self):
        code = self._code(surface="pos")
        self.assertEqual(self._redeem(code, surface="admin").status_code, 400)

    def test_code_bound_to_browser_nonce(self):
        """Login CSRF: an attacker's code is useless without the attacker's browser nonce."""
        code = self._code()
        self.assertEqual(self._redeem(code, binding="victim-nonce-fedcba9876543210").status_code, 400)
        self.assertEqual(self._redeem(code).status_code, 400)  # burned by the failed attempt
        self.assertEqual(self._redeem(self._code(), binding=None).status_code, 400)

    def test_create_requires_binding(self):
        for binding in (None, "short"):
            res = self._client(self.owner).post(CREATE, {"surface": "pos", "binding": binding}, format="json")
            self.assertEqual(res.status_code, 400)

    def test_wrong_code_and_missing_tenant(self):
        self.assertEqual(self._redeem("not-a-real-code").status_code, 400)
        self.assertEqual(self._redeem("").status_code, 400)
        self.assertEqual(self._redeem(self._code(), slug=None).status_code, 400)

    def test_anonymous_create_refused(self):
        res = self._client().post(CREATE, {"surface": "pos"}, format="json")
        self.assertIn(res.status_code, (401, 403))

    def test_foreign_shop_token_cannot_create(self):
        owner_b = User.objects.get(tenant=self.b, email="owner@hob.test")
        res = self._client(owner_b, slug="hoa").post(CREATE, {"surface": "pos", "binding": BIND}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_role_rules(self):
        for user, surface in ((self.cashier, "admin"), (self.cook, "pos"), (self.cook, "admin")):
            res = self._client(user).post(CREATE, {"surface": surface, "binding": BIND}, format="json")
            self.assertEqual(res.status_code, 403, (user.role, surface))
        self.assertEqual(self._redeem(self._code(self.cook, surface="kds"), surface="kds").status_code, 200)
        self.assertEqual(self._redeem(self._code(self.cashier, surface="pos")).status_code, 200)

    def test_demoted_user_cannot_redeem_admin_code(self):
        code = self._code(surface="admin")
        self.owner.role = User.Role.CASHIER
        self.owner.save(update_fields=["role"])
        self.assertEqual(self._redeem(code, surface="admin").status_code, 400)

    def test_branch_id_is_validated(self):
        branch = self.a.branches.first()
        code = self._code(surface="pos", branch_id=str(branch.id))
        self.assertEqual(self._redeem(code).json()["data"]["branch_id"], str(branch.id))
        foreign = self.b.branches.first()
        code = self._code(surface="pos", branch_id=str(foreign.id))
        self.assertIsNone(self._redeem(code).json()["data"]["branch_id"])
        code = self._code(surface="pos", branch_id="junk")
        self.assertIsNone(self._redeem(code).json()["data"]["branch_id"])

    def test_invalid_surface(self):
        res = self._client(self.owner).post(CREATE, {"surface": "superadmin", "binding": BIND}, format="json")
        self.assertEqual(res.status_code, 400)

    @override_settings(MEELMATE_THROTTLE_RATES={"handoff_redeem": "3/min"})
    def test_redeem_throttled(self):
        for _ in range(3):
            self.assertEqual(self._redeem("guess").status_code, 400)
        res = self._redeem("guess")
        self.assertEqual(res.status_code, 429)
        self.assertEqual(res.json()["error"]["code"], "throttled")
