"""Staff with no login — docs/v2/types/staff.md § Staff with no login."""
from __future__ import annotations

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.describe import describe_rows
from apps.audit.models import AuditLog
from apps.core.authentication import issue_token
from apps.core.models import AuthToken, User
from apps.core.services import provision_trial_tenant

STAFF = "/api/v1/staff"


class NoLoginStaffTests(TestCase):
    slug = "nologin"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="No Login Shop", owner_email=f"owner@{self.slug}.test",
            password="Owner-pass-123", preset="everything",
        )
        self.owner = User.objects.get(tenant=self.tenant, email=f"owner@{self.slug}.test")
        self.manager = User.objects.create_user(
            tenant=self.tenant, login_name="mgr", password="Pass-12345", role=User.Role.MANAGER
        )
        self.boss = self.client_for(self.owner)
        self.mgr = self.client_for(self.manager)

    def client_for(self, user, slug=None):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG=slug or self.slug)
        return c

    def create_cook(self, client=None, **extra):
        body = {"can_sign_in": False, "full_name": "Ramu K", "phone": "+91 98470-12345", "job_title": "Cook",
                **extra}
        res = (client or self.boss).post(f"{STAFF}/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()["data"]

    def login(self, username, password):
        c = APIClient()
        return c.post("/api/v1/auth/login/", {"username": username, "password": password}, format="json",
                      HTTP_X_TENANT_SLUG=self.slug)

    def test_create_without_login(self):
        data = self.create_cook()
        self.assertEqual(data["full_name"], "Ramu K")
        self.assertEqual(data["phone"], "+91 98470-12345")
        self.assertEqual(data["job_title"], "Cook")
        self.assertFalse(data["can_sign_in"])
        self.assertEqual(data["display_name"], "Ramu K")
        self.assertEqual(data["role"], "staff")
        self.assertEqual(data["username"], "ramuk")
        user = User.objects.get(pk=data["id"])
        self.assertFalse(user.has_usable_password())
        # Same name again → ramuk-2; a manager may add one too.
        again = self.create_cook(client=self.mgr)
        self.assertEqual(again["username"], "ramuk-2")
        log = AuditLog.objects.filter(tenant=self.tenant, action="staff.create").order_by("created_at").first()
        self.assertIs(log.payload["can_sign_in"], False)
        (plain,), _ = describe_rows([log])
        self.assertIn("Ramu K", plain["text"])
        self.assertIn("no login", plain["text"])
        listed = self.boss.get(f"{STAFF}/").json()["data"]
        self.assertIn(data["id"], [u["id"] for u in listed])

    def test_create_validation(self):
        for body in (
            {"can_sign_in": False, "full_name": "R"},
            {"can_sign_in": False},
            {"can_sign_in": False, "full_name": "Ramu", "phone": "call me"},
            {"can_sign_in": False, "full_name": "Ramu", "job_title": "x" * 41},
            {"can_sign_in": False, "full_name": "x" * 81},
        ):
            res = self.boss.post(f"{STAFF}/", body, format="json")
            self.assertEqual(res.status_code, 400, body)

    def test_create_with_login_takes_profile(self):
        res = self.boss.post(f"{STAFF}/", {"username": "anu", "password": "Pass-12345", "role": "cashier",
                                           "full_name": "Anu Mol", "job_title": "Cashier"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()["data"]
        self.assertTrue(data["can_sign_in"])
        self.assertEqual(data["display_name"], "Anu Mol")
        self.assertEqual(self.login("anu", "Pass-12345").status_code, 200)

    def test_login_and_set_password_refused(self):
        cook = self.create_cook()
        user = User.objects.get(pk=cook["id"])
        user.set_password("Pass-12345")  # even with a usable password, no login
        user.save()
        res = self.login("ramuk", "Pass-12345")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json()["error"]["code"], "auth_failed")
        res = self.boss.post(f"{STAFF}/{cook['id']}/password/", {"password": "Pass-12345"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["message"], "Give a login first")

    def test_edit_profile_and_refuse_login_fields(self):
        cook = self.create_cook()
        res = self.boss.patch(f"{STAFF}/{cook['id']}/", {"full_name": "Ramu Kumar", "phone": "", "job_title": "Head cook"},
                              format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual((data["full_name"], data["phone"], data["job_title"]), ("Ramu Kumar", "", "Head cook"))
        log = AuditLog.objects.filter(tenant=self.tenant, action="staff.update").latest("created_at")
        self.assertEqual(log.payload["before"]["full_name"], "Ramu K")
        for body in ({"username": "ramu"}, {"role": "cashier"}):
            res = self.boss.patch(f"{STAFF}/{cook['id']}/", body, format="json")
            self.assertEqual(res.status_code, 400, body)
            self.assertEqual(res.json()["error"]["message"], "Give a login first")

    def test_give_and_remove_login(self):
        cook = self.create_cook()
        res = self.boss.post(f"{STAFF}/{cook['id']}/sign-in/", {"can_sign_in": True, "username": "ramu",
                                                                "password": "short", "role": "waiter"},
                             format="json")
        self.assertEqual(res.status_code, 400)
        res = self.mgr.post(f"{STAFF}/{cook['id']}/sign-in/", {"can_sign_in": True, "username": "ramu",
                                                               "password": "Pass-12345", "role": "manager"},
                            format="json")
        self.assertEqual(res.status_code, 400)  # a manager can't make managers
        res = self.boss.post(f"{STAFF}/{cook['id']}/sign-in/", {"can_sign_in": True, "username": "mgr",
                                                                "password": "Pass-12345", "role": "waiter"},
                             format="json")
        self.assertEqual(res.status_code, 400)  # name taken
        res = self.boss.post(f"{STAFF}/{cook['id']}/sign-in/", {"can_sign_in": True, "username": "ramu",
                                                                "password": "Pass-12345", "role": "waiter"},
                             format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertTrue(data["can_sign_in"])
        self.assertEqual((data["username"], data["role"]), ("ramu", "waiter"))
        login = self.login("ramu", "Pass-12345")
        self.assertEqual(login.status_code, 200)
        token = login.json()["data"]["token"]
        user = User.objects.get(pk=cook["id"])
        self.assertTrue(AuthToken.objects.filter(user=user).exists())

        res = self.boss.post(f"{STAFF}/{cook['id']}/sign-in/", {"can_sign_in": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertFalse(data["can_sign_in"])
        self.assertEqual(data["role"], "waiter")  # role kept
        self.assertFalse(AuthToken.objects.filter(user=user).exists())
        old = APIClient()
        old.credentials(HTTP_AUTHORIZATION=f"Token {token}", HTTP_X_TENANT_SLUG=self.slug)
        self.assertEqual(old.get("/api/v1/auth/me/").status_code, 401)
        self.assertEqual(self.login("ramu", "Pass-12345").status_code, 401)

        logs = AuditLog.objects.filter(tenant=self.tenant, action="staff.sign_in.update").order_by("created_at")
        self.assertEqual([lg.payload["can_sign_in"] for lg in logs], [True, False])
        plain, _ = describe_rows(list(logs))
        self.assertIn("gave", plain[0]["text"])
        self.assertIn("removed", plain[1]["text"])

    def test_remove_login_rules(self):
        res = self.boss.post(f"{STAFF}/{self.owner.id}/sign-in/", {"can_sign_in": False}, format="json")
        self.assertEqual(res.status_code, 400)  # never self / the owner
        other = User.objects.create_user(tenant=self.tenant, login_name="mgr2", password="Pass-12345",
                                         role=User.Role.MANAGER)
        res = self.mgr.post(f"{STAFF}/{other.id}/sign-in/", {"can_sign_in": False}, format="json")
        self.assertEqual(res.status_code, 400)  # a manager can't touch a manager
        res = self.mgr.post(f"{STAFF}/{self.manager.id}/sign-in/", {"can_sign_in": False}, format="json")
        self.assertEqual(res.status_code, 400)  # self

    def test_other_shop_cannot_touch(self):
        cook = self.create_cook()
        provision_trial_tenant(slug="nologin2", name="Other", owner_email="o@nologin2.test",
                               password="Owner-pass-123", preset="everything")
        them = self.client_for(User.objects.get(email="o@nologin2.test"), slug="nologin2")
        res = them.post(f"{STAFF}/{cook['id']}/sign-in/", {"can_sign_in": True, "username": "x",
                                                           "password": "Pass-12345", "role": "waiter"},
                        format="json")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(them.patch(f"{STAFF}/{cook['id']}/", {"full_name": "Hacked"}, format="json").status_code,
                         404)
        self.assertEqual(User.objects.get(pk=cook["id"]).full_name, "Ramu K")
