"""Work hours (late / early / half day) — biometric.md § Work hours (2026-10-27)."""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.biometric.models import AttendanceSettings, StaffWorkHours
from apps.biometric.tests.test_biometric import make_shop
from apps.core.models import PlanFeature, StaffShift, User

IST = ZoneInfo("Asia/Kolkata")


class WorkHoursApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = make_shop("hourscafe")
        self.owner = User.objects.get(tenant=self.tenant, login_name="owner")
        self.anu = User.objects.create_user(
            tenant=self.tenant, login_name="anu", password="pass12345", role=User.Role.WAITER,
            date_joined=datetime(2026, 9, 1, tzinfo=IST),
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.h = {"HTTP_X_TENANT_SLUG": "hourscafe"}

    def patch(self, body):
        return self.client.patch("/api/v1/biometric/settings/", body, format="json", **self.h)

    def put_hours(self, user, body, client=None, **headers):
        return (client or self.client).put(
            f"/api/v1/biometric/staff/{user.id}/hours/", body, format="json", **(headers or self.h)
        )

    def staff_row(self, user):
        rows = self.client.get("/api/v1/biometric/staff/", **self.h).data["data"]
        return next(r for r in rows if r["id"] == str(user.id))

    # --- shop settings --------------------------------------------------------------------

    def test_settings_defaults_and_validation(self):
        got = self.client.get("/api/v1/biometric/settings/", **self.h).data["data"]
        self.assertEqual(
            got,
            {"double_tap_seconds": 120, "max_shift_hours": 16, "work_start": None, "work_end": None,
             "late_grace_minutes": 0, "half_day_minutes": None},
        )
        bad = [
            {"work_start": "09:00"},                       # end missing
            {"work_start": "09:00", "work_end": "09:00"},  # equal
            {"work_start": "9am", "work_end": "18:00"},
            {"work_start": "09:00:00", "work_end": "18:00"},
            {"work_start": "25:00", "work_end": "18:00"},
            {"late_grace_minutes": 121},
            {"late_grace_minutes": -1},
            {"half_day_minutes": 59},
            {"half_day_minutes": 721},
        ]
        for body in bad:
            with self.subTest(body=body):
                res = self.patch(body)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.assertEqual(AttendanceSettings.objects.get(tenant=self.tenant).work_start, None)

        ok = self.patch({"work_start": "09:00", "work_end": "18:00", "late_grace_minutes": 10, "half_day_minutes": 300})
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual(
            ok.data["data"],
            {"double_tap_seconds": 120, "max_shift_hours": 16, "work_start": "09:00", "work_end": "18:00",
             "late_grace_minutes": 10, "half_day_minutes": 300},
        )
        # PATCH checks the result: one side alone is fine while the other is set
        self.assertEqual(self.patch({"work_end": "17:30"}).data["data"]["work_end"], "17:30")
        self.assertEqual(self.patch({"work_start": None}).status_code, 400)
        self.assertEqual(self.patch({"work_end": "09:00"}).status_code, 400)  # equal to start
        night = self.patch({"work_start": "16:00", "work_end": "01:00"})  # ends next day
        self.assertEqual(night.status_code, 200)
        cleared = self.patch({"work_start": None, "work_end": None, "half_day_minutes": None})
        self.assertEqual(
            {k: cleared.data["data"][k] for k in ("work_start", "work_end", "half_day_minutes", "late_grace_minutes")},
            {"work_start": None, "work_end": None, "half_day_minutes": None, "late_grace_minutes": 10},
        )
        audit = AuditLog.objects.filter(action="biometric.settings_update").order_by("created_at")
        self.assertEqual(
            set(audit.first().payload["changed"]), {"work_start", "work_end", "late_grace_minutes", "half_day_minutes"}
        )

    def test_shop_hours_drive_the_report(self):
        self.patch({"work_start": "09:00", "work_end": "18:00", "late_grace_minutes": 5})
        StaffShift.objects.create(
            tenant=self.tenant, user=self.anu, clocked_in_at=datetime(2026, 10, 1, 9, 20, tzinfo=IST),
            clocked_out_at=datetime(2026, 10, 1, 18, 0, tzinfo=IST),
        )
        report = self.client.get("/api/v1/shifts/report/?date=2026-10-01", **self.h).data["data"]
        self.assertEqual(report["rules"]["work_start"], "09:00")
        day = report["staff"][0]["days"]["2026-10-01"]
        self.assertEqual((day["late_minutes"], day["early_minutes"]), (20, 0))

    # --- PUT staff/<id>/hours/ ------------------------------------------------------------

    def test_staff_hours_pairs_delete_and_audit(self):
        res = self.put_hours(self.anu, {"work_start": "10:00", "work_end": "19:00"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["data"]["staff"]["work_start"], res.data["data"]["staff"]["work_end"]), ("10:00", "19:00"))
        self.assertEqual(set(res.data["data"]["staff"]), {
            "id", "username", "role", "is_active", "device_user_id", "consent_at", "work_start", "work_end"})
        row = StaffWorkHours.objects.get(user=self.anu)
        self.assertEqual((row.tenant_id, row.work_start, row.work_end), (self.tenant.id, time(10), time(19)))
        self.assertEqual((self.staff_row(self.anu)["work_start"], self.staff_row(self.owner)["work_start"]), ("10:00", None))

        night = self.put_hours(self.anu, {"work_start": "22:00", "work_end": "06:00"})
        self.assertEqual(night.data["data"]["staff"]["work_end"], "06:00")
        self.assertEqual(StaffWorkHours.objects.filter(user=self.anu).count(), 1)  # updated, not added

        for body in (
            {"work_start": "10:00", "work_end": "10:00"},
            {"work_start": "10:00", "work_end": None},
            {"work_start": None, "work_end": "19:00"},
            {"work_start": "10:00"},
            {},
            {"work_start": "10", "work_end": "19:00"},
        ):
            with self.subTest(body=body):
                bad = self.put_hours(self.anu, body)
                self.assertEqual((bad.status_code, bad.data["error"]["code"]), (400, "validation_error"))
        self.assertEqual(StaffWorkHours.objects.get(user=self.anu).work_start, time(22))

        gone = self.put_hours(self.anu, {"work_start": None, "work_end": None})
        self.assertEqual(gone.status_code, 200)
        self.assertEqual((gone.data["data"]["staff"]["work_start"], gone.data["data"]["staff"]["work_end"]), (None, None))
        self.assertFalse(StaffWorkHours.objects.filter(user=self.anu).exists())
        self.put_hours(self.anu, {"work_start": None, "work_end": None})  # nothing to change → no audit row

        audits = list(
            AuditLog.objects.filter(action="biometric.staff_hours", object_id=str(self.anu.id)).order_by("created_at")
        )
        self.assertEqual(
            [(a.payload["before"], a.payload["after"]) for a in audits],
            [
                ({"work_start": "", "work_end": ""}, {"work_start": "10:00", "work_end": "19:00"}),
                ({"work_start": "10:00", "work_end": "19:00"}, {"work_start": "22:00", "work_end": "06:00"}),
                ({"work_start": "22:00", "work_end": "06:00"}, {"work_start": "", "work_end": ""}),
            ],
        )
        self.assertEqual({(a.tenant_id, a.actor_id) for a in audits}, {(self.tenant.id, self.owner.id)})

    def test_staff_hours_tenant_isolation(self):
        other = make_shop("otherhours")
        stranger = User.objects.create_user(tenant=other, login_name="raju", password="pass12345")
        self.assertEqual(self.put_hours(stranger, {"work_start": "09:00", "work_end": "18:00"}).status_code, 404)
        self.assertFalse(StaffWorkHours.objects.exists())
        # our token with the other shop's slug
        res = self.put_hours(stranger, {"work_start": "09:00", "work_end": "18:00"}, HTTP_X_TENANT_SLUG="otherhours")
        self.assertEqual(res.status_code, 403)
        # the other shop's own hours never show in our staff list
        rival = APIClient()
        rival.force_authenticate(User.objects.get(tenant=other, login_name="owner"))
        ok = self.put_hours(stranger, {"work_start": "09:00", "work_end": "18:00"}, client=rival, HTTP_X_TENANT_SLUG="otherhours")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(StaffWorkHours.objects.get().tenant_id, other.id)
        mine = self.client.get("/api/v1/biometric/staff/", **self.h).data["data"]
        self.assertTrue(all(r["work_start"] is None for r in mine))

    def test_staff_hours_need_the_module_and_staff_manage(self):
        waiter = APIClient()
        waiter.force_authenticate(self.anu)
        self.assertEqual(self.put_hours(self.anu, {"work_start": "09:00", "work_end": "18:00"}, client=waiter).status_code, 403)
        manager = User.objects.create_user(tenant=self.tenant, login_name="mgr", password="pass12345", role=User.Role.MANAGER)
        mgr = APIClient()
        mgr.force_authenticate(manager)
        self.assertEqual(self.put_hours(self.anu, {"work_start": "09:00", "work_end": "18:00"}, client=mgr).status_code, 200)

        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="hr.biometric").update(enabled=False)
        off = self.put_hours(self.anu, {"work_start": "10:00", "work_end": "18:00"})
        self.assertEqual((off.status_code, off.data["error"]["code"]), (403, "feature_disabled"))
        self.assertEqual(self.patch({"late_grace_minutes": 5}).status_code, 403)
        self.assertEqual(StaffWorkHours.objects.get(user=self.anu).work_start, time(9))
