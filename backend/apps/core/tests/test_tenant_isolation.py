"""Phase 0 security suite — tenant isolation, public allowlist, print-agent scope,
role matrix, throttling, token expiry, CORS.

The endpoint sweep is table-driven: it walks every URL pattern under ``/api/v1/``, so a
new endpoint is covered automatically (and fails here if it is anonymous without being
listed in ``apps.core.permissions.PUBLIC_ENDPOINTS``).
"""
from __future__ import annotations

import re
import uuid
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.test import APIClient

from apps.billing.services import create_invoice
from apps.core.models import User
from apps.core.permissions import PUBLIC_ENDPOINTS, IsPlatformSuperuser
from apps.core.roles import ROLE_MATRIX, Cap, role_has
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.inventory.models import StockItem
from apps.printjobs.tokens import ensure_print_agent_token

METHODS = ("get", "post", "put", "patch", "delete")
# The only endpoints the shop print agent may call.
PRINT_AGENT_ENDPOINTS = {
    "print-jobs-list", "print-jobs-ack", "print-agent-heartbeat", "print-agent-log",
    "print-agent-self-new-roll", "print-agent-reprint-event",
}
DENIED = (401, 403)


def _walk(patterns, prefix=""):
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _walk(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern), p


def _concrete(route: str) -> str:
    route = re.sub(r"<uuid:[^>]+>", str(uuid.uuid4()), route)
    route = re.sub(r"<slug:[^>]+>", "someshop", route)
    route = re.sub(r"<(?:str|int):[^>]+>", "1", route)
    return "/" + route


def api_endpoints():
    """[(url_name, path, view_class, methods)] for every DRF view under /api/v1/."""
    rows = []
    for route, pattern in _walk(get_resolver().url_patterns):
        if not route.startswith("api/v1/"):
            continue
        cls = getattr(pattern.callback, "cls", None)
        if cls is None:
            continue
        methods = [m for m in METHODS if hasattr(cls, m)]
        rows.append((pattern.name, _concrete(route), cls, methods))
    return rows


def _has(cls, perm) -> bool:
    return any(p is perm or (isinstance(p, type) and issubclass(p, perm)) for p in cls.permission_classes)


class _TwoShops(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Every module on, so the sweep reaches each endpoint's own checks (module switches
        # are tested in test_module_gates).
        cls.a = provision_trial_tenant(
            slug="shopa", name="Shop A", owner_email="owner@shopa.test", password="pass12345",
            preset="everything",
        )
        cls.b = provision_trial_tenant(
            slug="shopb", name="Shop B", owner_email="owner@shopb.test", password="pass12345",
            preset="everything",
        )
        cls.owner_a = User.objects.get(email="owner@shopa.test")
        cls.owner_b = User.objects.get(email="owner@shopb.test")
        cls.token_a = Token.objects.create(user=cls.owner_a).key
        cls.token_b = Token.objects.create(user=cls.owner_b).key
        cls.agent_a = ensure_print_agent_token(cls.a)
        cls.invoice_b = create_invoice(tenant=cls.b)

    def setUp(self):
        self.client = APIClient()

    def _user(self, tenant, role, login):
        user = User.objects.filter(tenant=tenant, login_name=login).first()
        if user is None:
            user = User.objects.create_user(
                tenant=tenant, login_name=login, password="pass12345", role=role
            )
        user.role = role
        user.is_active = True
        user.save(update_fields=["role", "is_active"])
        return user, Token.objects.get_or_create(user=user)[0].key

    def call(self, method, path, *, token=None, agent=None, slug=None, data=None):
        headers = {}
        if slug:
            headers["HTTP_X_TENANT_SLUG"] = slug
        if token:
            headers["HTTP_AUTHORIZATION"] = f"Token {token}"
        if agent:
            headers["HTTP_AUTHORIZATION"] = f"PrintAgent {agent}"
        return getattr(self.client, method)(path, data or {}, format="json", **headers)


class EndpointSweepTests(_TwoShops):
    def test_public_allowlist_is_exact(self):
        anonymous = {name for name, _, cls, _ in api_endpoints() if _has(cls, AllowAny)}
        for path in ("/health/", "/health/ready/"):
            match = get_resolver().resolve(path)
            if _has(match.func.cls, AllowAny):
                anonymous.add(match.url_name)
        self.assertEqual(anonymous, set(PUBLIC_ENDPOINTS))

    def test_every_endpoint_has_explicit_or_default_protection(self):
        for name, path, cls, _ in api_endpoints():
            with self.subTest(name=name):
                self.assertTrue(cls.permission_classes, f"{name} has no permission classes")

    def test_anonymous_is_denied_everywhere_but_public(self):
        for name, path, cls, methods in api_endpoints():
            if name in PUBLIC_ENDPOINTS:
                continue
            for m in methods:
                with self.subTest(name=name, method=m):
                    res = self.call(m, path, slug="shopa")
                    self.assertIn(res.status_code, DENIED, f"{m.upper()} {path}")

    def test_token_of_shop_a_with_slug_of_shop_b_is_denied(self):
        for name, path, cls, methods in api_endpoints():
            if name in PUBLIC_ENDPOINTS:
                continue
            for m in methods:
                with self.subTest(name=name, method=m):
                    res = self.call(m, path, token=self.token_a, slug="shopb")
                    self.assertIn(res.status_code, (403, 404), f"{m.upper()} {path}")
                    body = res.json()
                    self.assertFalse(body.get("ok"))
                    self.assertIsNone(body.get("data"))

    def test_print_agent_token_only_works_on_print_agent_endpoints(self):
        for name, path, cls, methods in api_endpoints():
            if name in PUBLIC_ENDPOINTS or name in PRINT_AGENT_ENDPOINTS:
                continue
            for m in methods:
                with self.subTest(name=name, method=m):
                    res = self.call(m, path, agent=self.agent_a, slug="shopa")
                    self.assertIn(res.status_code, DENIED, f"{m.upper()} {path}")

    def test_ops_endpoints_reject_shop_users(self):
        ops = [r for r in api_endpoints() if _has(r[2], IsPlatformSuperuser)]
        self.assertTrue(ops)
        for name, path, cls, methods in ops:
            for m in methods:
                with self.subTest(name=name, method=m):
                    res = self.call(m, path, token=self.token_a)
                    self.assertEqual(res.status_code, 403, f"{m.upper()} {path}")


class RepresentativeIsolationTests(_TwoShops):
    """Concrete reads/writes per app: B's data never reaches A."""

    ENDPOINTS = [
        ("get", "/api/v1/billing/invoices/"),
        ("post", "/api/v1/billing/invoices/"),
        ("get", "/api/v1/orders/"),
        ("get", "/api/v1/orders/kds/"),
        ("get", "/api/v1/inventory/items/"),
        ("get", "/api/v1/inventory/suppliers/"),
        ("get", "/api/v1/inventory/purchase-orders/"),
        ("post", "/api/v1/catalog/categories/"),
        ("get", "/api/v1/catalog/modifier-groups/"),
        ("post", "/api/v1/catalog/modifier-groups/"),
        ("get", "/api/v1/catalog/kitchen-notes/"),
        ("post", "/api/v1/catalog/kitchen-notes/"),
        ("get", "/api/v1/tables/"),
        ("get", "/api/v1/tables/reservations/"),
        ("get", "/api/v1/reporting/day/"),
        ("get", "/api/v1/staff/"),
        ("get", "/api/v1/branches/"),
        ("get", "/api/v1/tax-profiles/"),
        ("get", "/api/v1/shifts/"),
        ("get", "/api/v1/print-jobs/"),
        ("get", "/api/v1/tenant/me/"),
    ]

    def test_cross_tenant_matrix(self):
        for method, path in self.ENDPOINTS:
            with self.subTest(path=path, method=method):
                self.assertIn(self.call(method, path, slug="shopb").status_code, DENIED)
                res = self.call(method, path, token=self.token_a, slug="shopb")
                self.assertEqual(res.status_code, 403)
                self.assertEqual(res.json()["error"]["code"], "tenant_mismatch")
                if not path.startswith("/api/v1/print-jobs/"):
                    self.assertIn(
                        self.call(method, path, agent=self.agent_a, slug="shopa").status_code,
                        DENIED,
                    )
                if method == "get":
                    ok = self.call(method, path, token=self.token_b, slug="shopb")
                    self.assertEqual(ok.status_code, 200, f"owner B on {path}")

    def test_object_of_other_shop_is_404_in_own_shop(self):
        res = self.call(
            "get", f"/api/v1/billing/invoices/{self.invoice_b.id}/", token=self.token_a, slug="shopa"
        )
        self.assertEqual(res.status_code, 404)

    def test_phase1_invoice_endpoints_404_for_other_shops_invoice(self):
        """Buyer / reprint / credit notes / receipt on shop B's bill from shop A → 404."""
        base = f"/api/v1/billing/invoices/{self.invoice_b.id}"
        for method, path, data in (
            ("post", f"{base}/buyer/", {"buyer_name": "X"}),
            ("post", f"{base}/reprint/", {}),
            ("get", f"{base}/credit-notes/", None),
            ("post", f"{base}/credit-notes/", {"mode": "full", "reason_code": "returned", "refund_method": "none"}),
            ("get", f"{base}/receipt/", None),
            ("post", f"{base}/pricing/", {"discount_type": "percent", "discount_value": "10"}),
            ("post", f"{base}/discard/", {}),
        ):
            with self.subTest(method=method, path=path):
                res = self.call(method, path, token=self.token_a, slug="shopa", data=data)
                self.assertEqual(res.status_code, 404, f"{method.upper()} {path}")
        self.invoice_b.refresh_from_db()
        self.assertEqual(self.invoice_b.buyer_name, "")
        self.assertEqual(self.invoice_b.status, "open")

    @override_settings(ALLOWED_HOSTS=[".meelmate.in", "testserver"])
    def test_host_subdomain_cannot_be_combined_with_foreign_token(self):
        res = self.client.get(
            "/api/v1/billing/invoices/",
            HTTP_HOST="shopb.meelmate.in",
            HTTP_AUTHORIZATION=f"Token {self.token_a}",
        )
        self.assertEqual(res.status_code, 403)

    def test_print_agent_on_own_endpoints_and_wrong_slug(self):
        ok = self.call("get", "/api/v1/print-jobs/", agent=self.agent_a, slug="shopa")
        self.assertEqual(ok.status_code, 200)
        bad = self.call("get", "/api/v1/print-jobs/", agent=self.agent_a, slug="shopb")
        self.assertEqual(bad.status_code, 401)
        # bill / pricing paths (bill_permission_denied_response) ignore the agent token.
        bill = self.call(
            "post", f"/api/v1/orders/{uuid.uuid4()}/bill/", agent=self.agent_a, slug="shopa"
        )
        self.assertEqual(bill.status_code, 401)

    def test_platform_superuser_cannot_use_shop_endpoints(self):
        platform = ensure_platform_tenant()
        ops = User.objects.create_superuser(
            email="ops@meelmate.in", password="ops-pass-12345", tenant=platform, login_name="ops"
        )
        token = Token.objects.create(user=ops).key
        res = self.call("get", "/api/v1/billing/invoices/", token=token, slug="shopa")
        self.assertEqual(res.status_code, 403)


class RoleMatrixTests(_TwoShops):
    def test_matrix_shape(self):
        self.assertFalse(role_has("kitchen", Cap.BILLING_WRITE))
        self.assertFalse(role_has("staff", Cap.BILLING_WRITE))
        self.assertTrue(role_has("kitchen", Cap.KDS_BUMP))
        self.assertFalse(role_has("kitchen", Cap.ORDERS_WRITE))
        self.assertFalse(role_has("cashier", Cap.CATALOG_WRITE))
        self.assertFalse(role_has("unknown-role", Cap.MENU_READ))
        self.assertFalse(role_has("owner", "no.such.cap"))
        for cap, roles in ROLE_MATRIX.items():
            self.assertTrue(roles, cap)

    def test_kitchen_cannot_price_or_bill(self):
        _, kt = self._user(self.a, User.Role.KITCHEN, "kitchen")
        inv = create_invoice(tenant=self.a)
        for path in (
            f"/api/v1/billing/invoices/{inv.id}/pricing/",
            f"/api/v1/billing/invoices/{inv.id}/payments/",
            f"/api/v1/billing/invoices/{inv.id}/close/",
            "/api/v1/billing/invoices/",
        ):
            with self.subTest(path=path):
                res = self.call("post", path, token=kt, slug="shopa", data={"discount_percent": "50"})
                self.assertEqual(res.status_code, 403)
        # KDS read + bump allowed, order list not.
        self.assertEqual(self.call("get", "/api/v1/orders/kds/", token=kt, slug="shopa").status_code, 200)
        self.assertEqual(self.call("get", "/api/v1/orders/", token=kt, slug="shopa").status_code, 403)
        self.assertEqual(self.call("get", "/api/v1/catalog/items/", token=kt, slug="shopa").status_code, 200)

    def test_staff_role_cannot_bill(self):
        _, st = self._user(self.a, User.Role.STAFF, "helper")
        res = self.call("post", "/api/v1/billing/invoices/", token=st, slug="shopa")
        self.assertEqual(res.status_code, 403)

    def test_waiter_cannot_adjust_stock_or_configure_tables(self):
        _, wt = self._user(self.a, User.Role.WAITER, "waiter")
        stock = StockItem.objects.for_tenant(self.a).first()
        res = self.call(
            "post",
            f"/api/v1/inventory/items/{stock.id}/adjust/",
            token=wt,
            slug="shopa",
            data={"qty_delta": "5", "reason": "x"},
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        res = self.call("post", "/api/v1/tables/", token=wt, slug="shopa", data={"code": "Z9"})
        self.assertEqual(res.status_code, 403)
        # Waiter still runs the floor.
        self.assertEqual(self.call("get", "/api/v1/tables/floor/", token=wt, slug="shopa").status_code, 200)
        self.assertEqual(self.call("get", "/api/v1/orders/", token=wt, slug="shopa").status_code, 200)

    def test_cashier_cannot_edit_menu_or_read_reports(self):
        _, ct = self._user(self.a, User.Role.CASHIER, "cashier")
        item = self.a.menuitems.first()
        res = self.call(
            "patch", f"/api/v1/catalog/items/{item.id}/", token=ct, slug="shopa", data={"base_price": "1.00"}
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.call("get", "/api/v1/reporting/day/", token=ct, slug="shopa").status_code, 403)
        self.assertEqual(self.call("get", "/api/v1/staff/", token=ct, slug="shopa").status_code, 403)
        self.assertEqual(
            self.call("post", "/api/v1/tax-profiles/", token=ct, slug="shopa", data={}).status_code, 403
        )
        self.assertEqual(self.call("get", "/api/v1/catalog/items/", token=ct, slug="shopa").status_code, 200)
        self.assertEqual(self.call("get", "/api/v1/billing/invoices/", token=ct, slug="shopa").status_code, 200)

    def test_manager_can_configure(self):
        _, mt = self._user(self.a, User.Role.MANAGER, "mgr")
        self.assertEqual(self.call("get", "/api/v1/inventory/items/", token=mt, slug="shopa").status_code, 200)
        self.assertEqual(self.call("get", "/api/v1/reporting/day/", token=mt, slug="shopa").status_code, 200)

    def test_inactive_user_rejected(self):
        user, tok = self._user(self.a, User.Role.CASHIER, "gone")
        user.is_active = False
        user.save(update_fields=["is_active"])
        self.assertEqual(self.call("get", "/api/v1/catalog/items/", token=tok, slug="shopa").status_code, 401)


class ThrottleTests(_TwoShops):
    def test_login_throttled_per_ip(self):
        for _ in range(10):
            res = self.call("post", "/api/v1/auth/login/", slug="shopa", data={"username": "owner", "password": "bad"})
            self.assertEqual(res.status_code, 401)
        res = self.call("post", "/api/v1/auth/login/", slug="shopa", data={"username": "owner", "password": "bad"})
        self.assertEqual(res.status_code, 429)
        self.assertEqual(res.json()["error"]["code"], "throttled")

    def test_ops_login_throttled(self):
        for _ in range(10):
            self.call("post", "/api/v1/ops/login/", data={"username": "x", "password": "y"})
        res = self.call("post", "/api/v1/ops/login/", data={"username": "x", "password": "y"})
        self.assertEqual(res.status_code, 429)

    def test_enquiry_throttled(self):
        for _ in range(5):
            self.call("post", "/api/v1/public/enquiries/", data={})
        res = self.call("post", "/api/v1/public/enquiries/", data={})
        self.assertEqual(res.status_code, 429)

    @override_settings(MEELMATE_THROTTLE_RATES={"login": "2/min"})
    def test_rate_is_settings_driven(self):
        for _ in range(2):
            self.call("post", "/api/v1/auth/login/", slug="shopa", data={"username": "a", "password": "b"})
        res = self.call("post", "/api/v1/auth/login/", slug="shopa", data={"username": "a", "password": "b"})
        self.assertEqual(res.status_code, 429)


class TokenExpiryTests(_TwoShops):
    def test_expired_token_is_401_and_deleted(self):
        Token.objects.filter(key=self.token_a).update(created=timezone.now() - timedelta(days=31))
        res = self.call("get", "/api/v1/catalog/items/", token=self.token_a, slug="shopa")
        self.assertEqual(res.status_code, 401)
        self.assertFalse(Token.objects.filter(key=self.token_a).exists())

    def test_login_rotates_expired_token(self):
        Token.objects.filter(key=self.token_a).update(created=timezone.now() - timedelta(days=31))
        res = self.call(
            "post", "/api/v1/auth/login/", slug="shopa", data={"username": "owner", "password": "pass12345"}
        )
        self.assertEqual(res.status_code, 200)
        new = res.json()["data"]["token"]
        self.assertNotEqual(new, self.token_a)
        self.assertEqual(self.call("get", "/api/v1/catalog/items/", token=new, slug="shopa").status_code, 200)

    @override_settings(AUTH_TOKEN_TTL_DAYS=0)
    def test_ttl_zero_disables_expiry(self):
        Token.objects.filter(key=self.token_a).update(created=timezone.now() - timedelta(days=400))
        res = self.call("get", "/api/v1/catalog/items/", token=self.token_a, slug="shopa")
        self.assertEqual(res.status_code, 200)


class CorsTests(TestCase):
    def _origin(self, origin):
        return self.client.get("/health/", HTTP_ORIGIN=origin).headers.get("Access-Control-Allow-Origin")

    def test_explicit_allowlist(self):
        self.assertEqual(self._origin("http://127.0.0.1:3000"), "http://127.0.0.1:3000")
        self.assertEqual(self._origin("http://localhost:3000"), "http://localhost:3000")
        self.assertEqual(self._origin("https://meelmate.in"), "https://meelmate.in")
        self.assertEqual(self._origin("https://democafe.meelmate.in"), "https://democafe.meelmate.in")
        self.assertIsNone(self._origin("https://evil.example"))
        self.assertIsNone(self._origin("http://democafe.meelmate.in"))  # https only
        self.assertIsNone(self._origin("https://meelmate.in.evil.example"))

    def test_preflight_allows_custom_headers(self):
        res = self.client.options(
            "/api/v1/orders/",
            HTTP_ORIGIN="http://127.0.0.1:3000",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization,x-tenant-slug,x-branch-id,x-branch-code,x-request-id",
        )
        allowed = res.headers.get("Access-Control-Allow-Headers", "")
        for h in ("authorization", "x-tenant-slug", "x-branch-id", "x-branch-code", "x-request-id"):
            self.assertIn(h, allowed)
        self.assertNotEqual(res.headers.get("Access-Control-Allow-Origin"), "*")


class TenantLifecycleSweepTests(_TwoShops):
    """tenant-lifecycle.md over every route: suspended → tenant_suspended, trial ended →
    read-only (writes → subscription_expired, reads pass). Shop B is untouched throughout."""

    def _shop_routes(self):
        for name, path, cls, methods in api_endpoints():
            if name in PUBLIC_ENDPOINTS or _has(cls, IsPlatformSuperuser):
                continue
            yield name, path, methods

    def _set_status(self, tenant, status, **extra):
        type(tenant).objects.filter(pk=tenant.pk).update(status=status, **extra)

    def test_suspended_blocks_everything_but_logout_and_me(self):
        from apps.core.lifecycle import SUSPENDED_ALLOWED_ENDPOINTS

        self._set_status(self.a, "suspended")
        checked = 0
        for name, path, methods in self._shop_routes():
            if name in SUSPENDED_ALLOWED_ENDPOINTS:
                continue
            for m in methods:
                with self.subTest(name=name, method=m):
                    res = self.call(m, path, token=self.token_a, slug="shopa")
                    self.assertEqual(res.status_code, 403, f"{m.upper()} {path}")
                    self.assertEqual(res.json()["error"]["code"], "tenant_suspended", f"{m.upper()} {path}")
                    checked += 1
        self.assertGreater(checked, 50)
        # Other shops are unaffected; a foreign token is still tenant_mismatch, not a lifecycle error.
        self.assertEqual(self.call("get", "/api/v1/orders/", token=self.token_b, slug="shopb").status_code, 200)
        res = self.call("get", "/api/v1/orders/", token=self.token_b, slug="shopa")
        self.assertEqual(res.json()["error"]["code"], "tenant_mismatch")

    def test_suspended_me_and_logout_still_work(self):
        self._set_status(self.a, "suspended")
        me = self.call("get", "/api/v1/auth/me/", token=self.token_a, slug="shopa")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["data"]["access"]["mode"], "suspended")
        self.assertEqual(me.json()["data"]["access"]["reason"], "suspended")
        out = self.call("post", "/api/v1/auth/logout/", token=self.token_a, slug="shopa")
        self.assertEqual(out.status_code, 200)
        self.assertEqual(self.call("get", "/api/v1/auth/me/", token=self.token_a, slug="shopa").status_code, 401)

    def test_suspended_print_agent_is_blocked(self):
        self._set_status(self.a, "suspended")
        res = self.call("get", "/api/v1/print-jobs/", agent=self.agent_a, slug="shopa")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "tenant_suspended")

    def test_expired_is_read_only(self):
        from apps.core.lifecycle import READ_ONLY_ALLOWED_WRITES

        self._set_status(self.a, "expired")
        writes = reads = 0
        for name, path, methods in self._shop_routes():
            for m in methods:
                if m == "get":
                    with self.subTest(name=name, method=m):
                        res = self.call(m, path, token=self.token_a, slug="shopa")
                        code = (res.json().get("error") or {}).get("code") if res.status_code >= 400 else None
                        self.assertNotIn(code, ("subscription_expired", "tenant_suspended"), f"GET {path}")
                        reads += 1
                    continue
                if name in READ_ONLY_ALLOWED_WRITES:
                    continue
                with self.subTest(name=name, method=m):
                    res = self.call(m, path, token=self.token_a, slug="shopa")
                    self.assertEqual(res.status_code, 403, f"{m.upper()} {path}")
                    self.assertEqual(res.json()["error"]["code"], "subscription_expired", f"{m.upper()} {path}")
                    writes += 1
        self.assertGreater(writes, 30)
        self.assertGreater(reads, 30)

    def test_trial_past_end_date_is_read_only_before_the_beat_task(self):
        self._set_status(self.a, "trial", trial_ends_at=timezone.now() - timedelta(minutes=1))
        res = self.call("post", "/api/v1/billing/invoices/", token=self.token_a, slug="shopa")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "subscription_expired")
        self.assertEqual(self.call("get", "/api/v1/billing/invoices/", token=self.token_a, slug="shopa").status_code, 200)
        me = self.call("get", "/api/v1/auth/me/", token=self.token_a, slug="shopa").json()["data"]
        self.assertEqual(me["access"], {"mode": "read_only", "reason": "trial_ended", "trial_ends_at": me["tenant"]["trial_ends_at"]})

    def test_expired_allowlist_examples(self):
        self._set_status(self.a, "expired")
        # Print agent keeps printing; staff can sign out; reprints are allowed.
        self.assertEqual(self.call("get", "/api/v1/print-jobs/", agent=self.agent_a, slug="shopa").status_code, 200)
        hb = self.call("post", "/api/v1/print-jobs/agent/heartbeat/", agent=self.agent_a, slug="shopa", data={})
        self.assertNotEqual(hb.status_code, 403, hb.content)
        out = self.call("post", "/api/v1/auth/logout/", token=self.token_a, slug="shopa")
        self.assertEqual(out.status_code, 200)

    def test_login_on_suspended_and_expired_shop(self):
        self._set_status(self.a, "suspended")
        bad = self.call("post", "/api/v1/auth/login/", slug="shopa", data={"username": "owner", "password": "nope"})
        self.assertEqual(bad.status_code, 401)  # strangers don't learn the status
        res = self.call("post", "/api/v1/auth/login/", slug="shopa", data={"username": "owner", "password": "pass12345"})
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "tenant_suspended")
        self.assertIn("suspended", res.json()["error"]["message"])
        self.assertNotIn("data", res.json())
        self._set_status(self.a, "expired")
        res = self.call("post", "/api/v1/auth/login/", slug="shopa", data={"username": "owner", "password": "pass12345"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(set(res.json()["data"]), {"token", "user"})

    def test_ops_endpoints_unaffected_by_shop_status(self):
        platform = ensure_platform_tenant()
        ops = User.objects.create_superuser(
            email="ops2@meelmate.in", password="ops-pass-12345", tenant=platform, login_name="ops2"
        )
        token = Token.objects.create(user=ops).key
        self._set_status(self.a, "suspended")
        res = self.call("get", "/api/v1/ops/tenants/", token=token)
        self.assertEqual(res.status_code, 200)
        res = self.call("patch", f"/api/v1/ops/tenants/{self.a.id}/", token=token, data={"status": "active"})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.call("get", "/api/v1/orders/", token=self.token_a, slug="shopa").status_code, 200)
