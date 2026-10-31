"""Staff app attendance, requests and admin fixes — staff-shifts.md § Staff app attendance,
requests and admin fixes (2026-10-31)."""
from __future__ import annotations

from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.describe import describe_rows
from apps.audit.models import AuditLog
from apps.core.models import AttendanceRequest, StaffShift
from apps.core.plan_modules import features_for_preset
from apps.core.services import provision_trial_tenant
from apps.core.shift_services import AUTO_CLOSE_NOTE, clock_in, get_open_shift

User = get_user_model()
IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 10, 31, 15, 0, tzinfo=IST)  # shop today = 31 Oct, 15:00


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute, tzinfo=IST)


class AttendanceFixBase(TestCase):
    features = {"staff.shifts"}

    def setUp(self):
        patcher = mock.patch("django.utils.timezone.now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tenant = provision_trial_tenant(
            slug="fixcafe",
            name="Fix Cafe",
            owner_email="owner@fixcafe.test",
            password="pass12345",
            features=features_for_preset("restaurant") | self.features,
        )
        self.tenant.timezone = "Asia/Kolkata"
        self.tenant.staff_app_attendance = True
        self.tenant.save(update_fields=["timezone", "staff_app_attendance"])
        self.owner = User.objects.get(email="owner@fixcafe.test")
        self.waiter = User.objects.get(tenant=self.tenant, login_name="waiter")
        # The waiter joined a month ago, so last week's days are not "not joined".
        User.objects.filter(pk=self.waiter.pk).update(date_joined=NOW - timedelta(days=30))
        self.owner_api = self._api(self.owner)
        self.waiter_api = self._api(self.waiter)

    def _api(self, user) -> APIClient:
        client = APIClient()
        token = Token.objects.create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG="fixcafe")
        return client

    def shift(self, start, end=None, *, user=None, source=StaffShift.Source.BIOMETRIC, note=""):
        return StaffShift.objects.create(
            tenant=self.tenant, user=user or self.waiter, clocked_in_at=start, clocked_out_at=end,
            source=source, note=note,
        )

    def add(self, **body):
        data = {"user": str(self.waiter.id), "date": "2026-10-30", "in_time": "09:00", "out_time": "18:00",
                "reason": "Machine was off", **body}
        return self.owner_api.post("/api/v1/shifts/", data, format="json")

    def ask(self, api=None, **body):
        data = {"kind": "add", "date": "2026-10-29", "in_time": "10:00", "out_time": "19:00",
                "reason": "Forgot to punch", **body}
        return (api or self.waiter_api).post("/api/v1/shifts/requests/", data, format="json")

    def report_day(self, day="2026-10-30", user=None):
        res = self.owner_api.get(f"/api/v1/shifts/report/?date={day}&user={(user or self.waiter).id}")
        self.assertEqual(res.status_code, 200, res.data)
        return res.data["data"]["staff"][0]["days"][day]


class AdminFixTests(AttendanceFixBase):
    def test_add_shows_in_report_as_admin(self):
        res = self.add()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["source"], "admin")
        day = self.report_day()
        self.assertEqual((day["status"], day["first_in"], day["last_out"], day["worked_seconds"]),
                         ("present", "09:00", "18:00", 9 * 3600))
        self.assertEqual(day["sources"], ["admin"])
        self.assertEqual(len(day["entries"]), 1)
        self.assertEqual(day["entries"][0]["id"], res.data["data"]["id"])
        row = AuditLog.objects.get(action="staff.shift_add")
        self.assertEqual(row.object_id, str(self.waiter.id))
        text = describe_rows([row])[0][0]["text"]
        self.assertIn("added attendance for", text)
        self.assertIn("30 Oct 09:00–18:00", text)

    def test_add_night_shift_runs_to_next_day(self):
        res = self.add(date="2026-10-29", in_time="22:00", out_time="02:00")
        self.assertEqual(res.status_code, 201, res.data)
        shift = StaffShift.objects.get(pk=res.data["data"]["id"])
        self.assertEqual(shift.clocked_out_at, at(30, 2))
        entry = self.report_day("2026-10-29")["entries"][0]
        self.assertEqual((entry["out"], entry["out_next_day"]), ("02:00", True))

    def test_add_refusals(self):
        cases = [
            ({"reason": "x"}, 400, "validation_error"),
            ({"in_time": "9am"}, 400, "validation_error"),
            ({"in_time": "09:00", "out_time": "09:00"}, 400, "validation_error"),
            ({"date": "2026-10-31", "in_time": "14:00", "out_time": "16:00"}, 400, "validation_error"),  # future out
            ({"date": "2026-10-30", "out_time": None}, 400, "validation_error"),  # open only today
            ({"user": "not-a-uuid"}, 400, "validation_error"),
        ]
        for body, code, err in cases:
            with self.subTest(body=body):
                res = self.add(**body)
                self.assertEqual(res.status_code, code, res.data)
                self.assertEqual(res.data["error"]["code"], err)
        self.assertFalse(StaffShift.objects.exists())

    def test_add_overlap_409_names_the_clash(self):
        self.shift(at(30, 8), at(30, 12))
        res = self.add(in_time="11:00", out_time="15:00")
        self.assertEqual(res.status_code, 409, res.data)
        self.assertEqual(res.data["error"]["code"], "shift_overlap")
        self.assertIn("30 Oct 08:00–12:00", res.data["error"]["message"])
        # back to back is fine
        self.assertEqual(self.add(in_time="12:00", out_time="15:00").status_code, 201)

    def test_add_still_in_today(self):
        res = self.add(date="2026-10-31", in_time="10:00", out_time=None)
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(str(get_open_shift(tenant=self.tenant, user=self.waiter).pk), res.data["data"]["id"])
        # a second open shift clashes with the first
        again = self.add(date="2026-10-31", in_time="11:00", out_time=None)
        self.assertEqual(again.status_code, 409, again.data)

    def test_add_replaces_missed_clock_out(self):
        missed = self.shift(at(30, 9, 5), at(30, 9, 5), note=AUTO_CLOSE_NOTE)
        self.assertTrue(self.report_day()["missed_out"])
        res = self.add(in_time="09:05", out_time="18:00")
        self.assertEqual(res.status_code, 201, res.data)
        missed = StaffShift.all_objects.get(pk=missed.pk)
        self.assertIsNotNone(missed.removed_at)
        self.assertEqual(missed.remove_reason, "Replaced by fixed attendance")
        day = self.report_day()
        self.assertEqual((day["missed_out"], day["shifts"], day["last_out"]), (False, 1, "18:00"))

    def test_waiter_cannot_fix(self):
        target = self.shift(at(30, 9), at(30, 17))
        self.assertEqual(self.waiter_api.post("/api/v1/shifts/", {
            "user": str(self.waiter.id), "date": "2026-10-30", "in_time": "09:00", "out_time": "10:00",
            "reason": "test it",
        }, format="json").status_code, 403)
        self.assertEqual(self.waiter_api.patch(f"/api/v1/shifts/{target.id}/", {}, format="json").status_code, 403)
        self.assertEqual(self.waiter_api.post(f"/api/v1/shifts/{target.id}/remove/", {}, format="json").status_code,
                         403)
        self.assertEqual(self.waiter_api.get("/api/v1/shifts/?removed=1").status_code, 403)

    def test_edit_fixes_missed_clock_out_and_marks_edited(self):
        missed = self.shift(at(30, 9), at(30, 9), note=AUTO_CLOSE_NOTE)
        res = self.owner_api.patch(f"/api/v1/shifts/{missed.id}/", {
            "date": "2026-10-30", "in_time": "09:00", "out_time": "17:30", "reason": "Forgot to punch out",
        }, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["source"], "biometric")
        self.assertIsNotNone(res.data["data"]["edited_at"])
        missed.refresh_from_db()
        self.assertNotIn(AUTO_CLOSE_NOTE, missed.note)
        day = self.report_day()
        self.assertEqual((day["missed_out"], day["last_out"], day["worked_seconds"]), (False, "17:30", 8.5 * 3600))
        self.assertTrue(day["entries"][0]["edited"])
        row = AuditLog.objects.get(action="staff.shift_edit")
        self.assertEqual(row.payload["before"]["out"], "09:00")
        self.assertIn("→ 30 Oct 09:00–17:30", describe_rows([row])[0][0]["text"])

    def test_edit_overlap_and_not_found(self):
        first = self.shift(at(30, 9), at(30, 12))
        self.shift(at(30, 13), at(30, 17))
        res = self.owner_api.patch(f"/api/v1/shifts/{first.id}/", {
            "date": "2026-10-30", "in_time": "09:00", "out_time": "14:00", "reason": "Stayed late",
        }, format="json")
        self.assertEqual(res.status_code, 409, res.data)
        gone = self.owner_api.patch("/api/v1/shifts/00000000-0000-0000-0000-000000000000/", {
            "date": "2026-10-30", "in_time": "09:00", "out_time": "14:00", "reason": "Stayed late",
        }, format="json")
        self.assertEqual(gone.status_code, 404)

    def test_remove_hides_everywhere_and_restore_puts_back(self):
        kept = self.shift(at(30, 9), at(30, 12))
        wrong = self.shift(at(30, 12, 30), at(30, 12, 31))
        self.assertEqual(self.owner_api.post(f"/api/v1/shifts/{wrong.id}/remove/", {"reason": "x"},
                                             format="json").status_code, 400)  # reason too short
        res = self.owner_api.post(f"/api/v1/shifts/{wrong.id}/remove/", {"reason": "Tapped twice"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["data"]["remove_reason"], "Tapped twice")
        self.assertEqual(res.data["data"]["removed_by_username"], self.owner.login_name)
        # gone from the list, the report and the default manager; kept in the database
        listed = self.owner_api.get("/api/v1/shifts/?mine=0&from=2026-10-30&to=2026-10-30").data["data"]
        self.assertEqual([r["id"] for r in listed], [str(kept.id)])
        self.assertEqual(self.report_day()["shifts"], 1)
        self.assertFalse(StaffShift.objects.filter(pk=wrong.pk).exists())
        self.assertTrue(StaffShift.all_objects.filter(pk=wrong.pk).exists())
        removed = self.owner_api.get("/api/v1/shifts/?mine=0&removed=1").data["data"]
        self.assertEqual([r["id"] for r in removed], [str(wrong.id)])
        # removing twice → 404; put back → counts again
        self.assertEqual(self.owner_api.post(f"/api/v1/shifts/{wrong.id}/remove/", {"reason": "again"},
                                             format="json").status_code, 404)
        back = self.owner_api.post(f"/api/v1/shifts/{wrong.id}/restore/", {}, format="json")
        self.assertEqual(back.status_code, 200, back.data)
        self.assertIsNone(back.data["data"]["removed_at"])
        self.assertEqual(self.report_day()["shifts"], 2)
        self.assertEqual(self.owner_api.post(f"/api/v1/shifts/{wrong.id}/restore/", {}, format="json").status_code,
                         404)
        actions = list(AuditLog.objects.filter(action__startswith="staff.shift_").values_list("action", flat=True))
        self.assertCountEqual(actions, ["staff.shift_remove", "staff.shift_restore"])

    def test_restore_refused_when_it_would_clash(self):
        old = self.shift(at(30, 9), at(30, 17))
        self.owner_api.post(f"/api/v1/shifts/{old.id}/remove/", {"reason": "Wrong day"}, format="json")
        self.assertEqual(self.add(in_time="10:00", out_time="16:00").status_code, 201)
        res = self.owner_api.post(f"/api/v1/shifts/{old.id}/restore/", {}, format="json")
        self.assertEqual(res.status_code, 409, res.data)

    def test_removed_open_shift_lets_fingerprint_clock_in_again(self):
        wrong = clock_in(tenant=self.tenant, user=self.waiter, at=at(31, 8))
        self.owner_api.post(f"/api/v1/shifts/{wrong.id}/remove/", {"reason": "Wrong person"}, format="json")
        self.assertIsNone(get_open_shift(tenant=self.tenant, user=self.waiter))
        fresh = clock_in(tenant=self.tenant, user=self.waiter, at=at(31, 9))
        self.assertTrue(fresh.is_open)

    def test_csv_notes_say_added_and_edited(self):
        self.add()
        res = self.owner_api.get("/api/v1/shifts/report/?date=2026-10-30&export=daily")
        body = res.content.decode("utf-8-sig")
        self.assertIn("09:00 in (Admin)", body)
        self.assertIn("Added by admin", body)


class StaffRequestTests(AttendanceFixBase):
    def test_my_days_off_when_switch_off(self):
        self.tenant.staff_app_attendance = False
        self.tenant.save(update_fields=["staff_app_attendance"])
        res = self.waiter_api.get("/api/v1/shifts/my-days/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"], {"enabled": False})
        self.assertEqual(self.ask().status_code, 403)
        self.assertEqual(self.ask().data["error"]["code"], "feature_off")

    def test_my_days_today_first_with_entries(self):
        self.shift(at(31, 9, 2), at(31, 13, 30))
        self.shift(at(31, 14, 15))
        self.shift(at(30, 9), at(30, 18), user=self.owner)  # someone else's
        res = self.waiter_api.get("/api/v1/shifts/my-days/")
        self.assertEqual(res.status_code, 200, res.data)
        data = res.data["data"]
        self.assertEqual((data["enabled"], data["today"], data["request_from"]), (True, "2026-10-31", "2026-10-24"))
        self.assertEqual([d["date"] for d in data["days"]][:3], ["2026-10-31", "2026-10-30", "2026-10-29"])
        self.assertEqual(len(data["days"]), 8)
        today = data["days"][0]
        self.assertEqual((today["status"], today["first_in"], today["break_seconds"]), ("still_in", "09:02", 45 * 60))
        self.assertEqual([e["open"] for e in today["entries"]], [False, True])
        self.assertEqual(data["days"][1]["status"], "absent")

    def test_add_request_approved_makes_request_shift(self):
        res = self.ask()
        self.assertEqual(res.status_code, 201, res.data)
        row = res.data["data"]
        self.assertEqual((row["kind"], row["status"], row["in_time"], row["out_time"]),
                         ("add", "waiting", "10:00", "19:00"))
        self.assertFalse(StaffShift.objects.exists())  # nothing counts until approved
        waiting = self.owner_api.get("/api/v1/shifts/requests/")
        self.assertEqual([r["id"] for r in waiting.data["data"]], [row["id"]])
        self.assertEqual(waiting.data["meta"]["waiting"], 1)

        ok = self.owner_api.post(f"/api/v1/shifts/requests/{row['id']}/approve/", {"note": "fine"}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual((ok.data["data"]["status"], ok.data["data"]["decided_by_name"]),
                         ("approved", self.owner.login_name))
        shift = StaffShift.objects.get(pk=ok.data["data"]["shift_id"])
        self.assertEqual((shift.source, shift.clocked_in_at, shift.note),
                         ("request", at(29, 10), "Request: Forgot to punch"))
        self.assertEqual(self.report_day("2026-10-29")["sources"], ["request"])
        again = self.owner_api.post(f"/api/v1/shifts/requests/{row['id']}/approve/", {}, format="json")
        self.assertEqual((again.status_code, again.data["error"]["code"]), (409, "request_closed"))
        texts = [d["text"] for d in describe_rows(list(AuditLog.objects.filter(
            action__startswith="staff.attendance_request").order_by("created_at")))[0]]
        self.assertTrue(any("asked to add attendance 29 Oct 10:00–19:00" in t for t in texts), texts)
        self.assertTrue(any("approved" in t for t in texts), texts)

    def test_remove_request_approved_hides_shift(self):
        wrong = self.shift(at(30, 13, 30), at(30, 13, 31))
        res = self.ask(kind="remove", shift_id=str(wrong.id), reason="Tapped twice")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["shift_id"], str(wrong.id))
        dup = self.ask(kind="remove", shift_id=str(wrong.id), reason="Tapped twice")
        self.assertEqual(dup.status_code, 400)
        ok = self.owner_api.post(f"/api/v1/shifts/requests/{res.data['data']['id']}/approve/", {}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        wrong = StaffShift.all_objects.get(pk=wrong.pk)
        self.assertEqual((wrong.remove_reason, wrong.removed_by_id), ("Request: Tapped twice", self.owner.id))

    def test_admin_remove_closes_waiting_remove_request(self):
        wrong = self.shift(at(30, 13, 30), at(30, 13, 31))
        req = self.ask(kind="remove", shift_id=str(wrong.id), reason="Tapped twice").data["data"]
        self.owner_api.post(f"/api/v1/shifts/{wrong.id}/remove/", {"reason": "Saw it myself"}, format="json")
        self.assertEqual(AttendanceRequest.objects.get(pk=req["id"]).status, "approved")

    def test_request_refusals(self):
        other = self.shift(at(30, 9), at(30, 17), user=self.owner)
        cases = [
            ({"date": "2026-10-23"}, 400),  # 8 days back: outside the window
            ({"date": "2026-10-31", "in_time": "16:00", "out_time": "17:00"}, 400),  # future
            ({"out_time": ""}, 400),  # staff must give an out time
            ({"kind": "edit"}, 400),
            ({"reason": ""}, 400),
            ({"kind": "remove", "shift_id": str(other.id)}, 404),  # not their shift
        ]
        for body, code in cases:
            with self.subTest(body=body):
                self.assertEqual(self.ask(**body).status_code, code)
        self.assertEqual(self.ask().status_code, 201)
        same = self.ask(in_time="11:00", out_time="12:00")
        self.assertEqual((same.status_code, same.data["error"]["message"]), (400, "You already asked for these times"))
        self.shift(at(28, 9), at(28, 17))
        clash = self.ask(date="2026-10-28")
        self.assertEqual(clash.status_code, 409)
        self.assertIn("your shift", clash.data["error"]["message"])

    def test_cancel_reject_and_who_sees_what(self):
        mine = self.ask().data["data"]
        theirs = self.ask(api=self.owner_api, date="2026-10-28").data["data"]
        self.assertEqual([r["id"] for r in self.waiter_api.get("/api/v1/shifts/requests/?status=all").data["data"]],
                         [mine["id"]])
        self.assertEqual(self.waiter_api.post(f"/api/v1/shifts/requests/{mine['id']}/approve/").status_code, 403)
        self.assertEqual(self.waiter_api.post(f"/api/v1/shifts/requests/{theirs['id']}/cancel/").status_code, 404)
        cancelled = self.waiter_api.post(f"/api/v1/shifts/requests/{mine['id']}/cancel/")
        self.assertEqual((cancelled.status_code, cancelled.data["data"]["status"]), (200, "cancelled"))
        rejected = self.owner_api.post(f"/api/v1/shifts/requests/{theirs['id']}/reject/", {"note": "No"},
                                       format="json")
        self.assertEqual((rejected.data["data"]["status"], rejected.data["data"]["decision_note"]), ("rejected", "No"))
        self.assertEqual(self.owner_api.get("/api/v1/shifts/requests/").data["meta"]["waiting"], 0)
        self.assertEqual(len(self.owner_api.get("/api/v1/shifts/requests/?status=all").data["data"]), 2)
        self.assertEqual(self.owner_api.get("/api/v1/shifts/requests/?status=nope").status_code, 400)
        my_days = self.waiter_api.get("/api/v1/shifts/my-days/").data["data"]
        self.assertEqual([r["status"] for r in my_days["requests"]], ["cancelled"])

    def test_approve_rechecks_overlap(self):
        req = self.ask(date="2026-10-29").data["data"]
        self.shift(at(29, 12), at(29, 14))  # the machine's late upload landed meanwhile
        res = self.owner_api.post(f"/api/v1/shifts/requests/{req['id']}/approve/", {}, format="json")
        self.assertEqual(res.status_code, 409, res.data)
        self.assertEqual(AttendanceRequest.objects.get(pk=req["id"]).status, "waiting")


class FingerprintOnlyShopTests(AttendanceFixBase):
    """A shop with the attendance machine but no POS clock in still gets all of it."""

    features = {"hr.biometric"}

    def test_my_days_requests_and_admin_add_open(self):
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.has_feature("staff.shifts"))
        self.assertTrue(self.waiter_api.get("/api/v1/shifts/my-days/").data["data"]["enabled"])
        self.assertEqual(self.ask().status_code, 201)
        self.assertEqual(self.add().status_code, 201)
        # the POS clock in stays off
        self.assertEqual(self.waiter_api.post("/api/v1/shifts/clock-in/", {}, format="json").status_code, 403)


class NoAttendanceShopTests(AttendanceFixBase):
    features = set()

    def test_everything_closed(self):
        self.tenant.refresh_from_db()
        if self.tenant.has_feature("staff.shifts") or self.tenant.has_feature("hr.biometric"):
            self.skipTest("restaurant preset includes an attendance module")
        self.assertEqual(self.waiter_api.get("/api/v1/shifts/my-days/").status_code, 403)
        self.assertEqual(self.add().status_code, 403)

