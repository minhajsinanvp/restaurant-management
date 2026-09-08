from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import StaffShift
from apps.core.services import provision_trial_tenant
from apps.core.shift_services import clock_in, clock_out, get_open_shift

User = get_user_model()


class StaffShiftTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="shiftcafe",
            name="Shift Cafe",
            owner_email="owner@shiftcafe.test",
            password="pass12345",
        )
        self.user = User.objects.get(email="owner@shiftcafe.test")
        self.client = APIClient()
        self.token = Token.objects.create(user=self.user)

    def test_clock_in_out(self):
        shift = clock_in(tenant=self.tenant, user=self.user)
        self.assertTrue(shift.is_open)
        self.assertEqual(get_open_shift(tenant=self.tenant, user=self.user), shift)
        with self.assertRaises(ValueError):
            clock_in(tenant=self.tenant, user=self.user)
        closed = clock_out(tenant=self.tenant, user=self.user)
        self.assertIsNotNone(closed.clocked_out_at)
        self.assertIsNone(get_open_shift(tenant=self.tenant, user=self.user))

    def test_clock_api(self):
        headers = {
            "HTTP_X_TENANT_SLUG": "shiftcafe",
            "HTTP_AUTHORIZATION": f"Token {self.token.key}",
        }
        res = self.client.post("/api/v1/shifts/clock-in/", {}, format="json", **headers)
        self.assertEqual(res.status_code, 201)
        self.assertTrue(res.data["data"]["is_open"])

        me = self.client.get("/api/v1/shifts/me/", **headers)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["data"]["id"], res.data["data"]["id"])

        out = self.client.post("/api/v1/shifts/clock-out/", {}, format="json", **headers)
        self.assertEqual(out.status_code, 200)
        self.assertFalse(out.data["data"]["is_open"])
        self.assertIsNotNone(out.data["data"]["duration_seconds"])

        me2 = self.client.get("/api/v1/shifts/me/", **headers)
        self.assertIsNone(me2.data["data"])

    def test_list_open_all_as_owner(self):
        waiter = User.objects.create_user(
            email="waiter@shiftcafe.test",
            password="pass12345",
            tenant=self.tenant,
            role=User.Role.WAITER,
        )
        clock_in(tenant=self.tenant, user=waiter)
        headers = {
            "HTTP_X_TENANT_SLUG": "shiftcafe",
            "HTTP_AUTHORIZATION": f"Token {self.token.key}",
        }
        res = self.client.get("/api/v1/shifts/?mine=0&open=1", **headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data["data"]), 1)
        self.assertEqual(res.data["data"][0]["user_email"], "waiter@shiftcafe.test")
