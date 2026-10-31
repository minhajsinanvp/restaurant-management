"""Attendance report / day view + CSV — docs/v2/types/staff-shifts.md § Attendance report and
§ Attendance day view (report v2), 2026-10-27."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.biometric.models import AttendanceSettings, StaffWorkHours
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, PlanFeature, StaffShift, User
from apps.core.plan_modules import features_for_preset
from apps.core.services import provision_trial_tenant
from apps.core.shift_report import (
    ReportError,
    WorkRules,
    build_day,
    build_report,
    csv_cell,
    hours,
    load_rules,
    parse_range,
)
from apps.core.shift_services import AUTO_CLOSE_NOTE

IST = ZoneInfo("Asia/Kolkata")
URL = "/api/v1/shifts/report/"
BIO = StaffShift.Source.BIOMETRIC
POS = StaffShift.Source.MANUAL


def at(d, h, m=0, mo=10) -> datetime:
    return datetime(2026, mo, d, h, m, tzinfo=IST)


def shop(slug: str):
    # Restaurant + Shifts: /shifts/report/ is gated by staff.shifts or hr.biometric (plan-modules.md).
    return provision_trial_tenant(slug=slug, name=slug.title(), owner_username="owner", password="pass12345",
                                  features=features_for_preset("restaurant") | {"staff.shifts"}, seed_demo=False)


class ShiftReportTests(TestCase):
    """Shop rules 09:00–18:00, grace 10 min, half day below 5 h; biju works 16:00–01:00."""

    @classmethod
    def setUpTestData(cls):
        cls.tenant = shop("reportcafe")
        PlanFeature.objects.update_or_create(plan=cls.tenant.plan, feature_key="hr.biometric", defaults={"enabled": True})
        cls.branch = ensure_default_branch(tenant=cls.tenant)
        cls.b2 = Branch.objects.create(tenant=cls.tenant, code="b2", name="Branch 2")
        cls.owner = User.objects.get(tenant=cls.tenant, login_name="owner")
        joined = at(1, 0, mo=9)

        def person(login, role, **kw):
            return User.objects.create_user(
                tenant=cls.tenant, login_name=login, password="pass12345", role=role, date_joined=joined, **kw
            )

        cls.anu = person("anu", User.Role.WAITER, biometric_ref="7")
        cls.biju = person("biju", User.Role.KITCHEN, biometric_ref="8")
        cls.rafi = person("rafi", User.Role.STAFF)
        cls.old = person("old", User.Role.STAFF, is_active=False)
        cls.gone = person("gone", User.Role.STAFF, is_active=False)
        cls.newbie = User.objects.create_user(
            tenant=cls.tenant, login_name="newbie", password="pass12345", role=User.Role.CASHIER, date_joined=at(4, 10)
        )
        AttendanceSettings.objects.create(
            tenant=cls.tenant, work_start=time(9, 0), work_end=time(18, 0), late_grace_minutes=10, half_day_minutes=300
        )
        StaffWorkHours.objects.create(tenant=cls.tenant, user=cls.biju, work_start=time(16, 0), work_end=time(1, 0))

        def add(user, start, end, source=POS, branch=None, note=""):
            return StaffShift.objects.create(
                tenant=cls.tenant, user=user, branch=branch or cls.branch, clocked_in_at=start,
                clocked_out_at=end, source=source, note=note,
            )

        add(cls.anu, at(30, 23, mo=9), at(1, 3))                      # belongs to 30 Sep → outside
        add(cls.anu, at(1, 9, 5), at(1, 13))                           # 1 Oct: 3h55 POS (5 min late, in grace)
        add(cls.anu, at(1, 14), at(1, 18, 30), source=BIO)             #        4h30 fingerprint, 1 h break
        add(cls.anu, at(2, 9, 25), at(2, 13), source=BIO)              # 2 Oct: 25 min late, 300 min early, half day
        add(cls.anu, at(3, 9), at(3, 9), source=BIO, note=AUTO_CLOSE_NOTE)  # 3 Oct: missed clock-out
        add(cls.anu, at(4, 9), at(4, 17, 55))                          # 4 Oct: 5 min early (in grace)
        add(cls.anu, at(6, 8), None, source=BIO)                       # 6 Oct: still clocked in
        add(cls.biju, at(1, 16, 20), at(2, 1, 10), source=BIO)         # night: 20 late, out next day after end
        add(cls.biju, at(2, 16), at(3, 0, 30), source=BIO, branch=cls.b2)  # night: 30 min early
        add(cls.old, at(2, 10), at(2, 12))                             # inactive, worked (2 h → half day)

        # Another shop with look-alike staff and shifts: never shows up.
        cls.other = shop("othercafe")
        twin = User.objects.create_user(tenant=cls.other, login_name="anu", password="pass12345", biometric_ref="7")
        StaffShift.objects.create(
            tenant=cls.other, user=twin, branch=ensure_default_branch(tenant=cls.other),
            clocked_in_at=at(1, 9), clocked_out_at=at(1, 21),
        )
        cls.other_owner = User.objects.get(tenant=cls.other, login_name="owner")

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.h = {"HTTP_X_TENANT_SLUG": "reportcafe"}

    def get(self, query="from=2026-10-01&to=2026-10-07", **kw):
        return self.client.get(f"{URL}?{query}", **{**self.h, **kw})

    def rows(self, res):
        return {r["username"]: r for r in res.data["data"]["staff"]}

    # --- report shape, staff list, rules -----------------------------------------------------

    def test_report_header_rules_staff_and_totals(self):
        res = self.get()
        self.assertEqual(res.status_code, 200, res.data)
        data = res.data["data"]
        self.assertEqual((data["from"], data["to"], data["timezone"]), ("2026-10-01", "2026-10-07", "Asia/Kolkata"))
        self.assertEqual(data["today"], timezone.now().astimezone(IST).date().isoformat())
        self.assertEqual(data["days"], [f"2026-10-0{d}" for d in range(1, 8)])
        self.assertEqual(
            data["rules"], {"work_start": "09:00", "work_end": "18:00", "late_grace_minutes": 10, "half_day_minutes": 300}
        )
        # owner (no shift, no device ID) and "gone" (inactive, no shift) are not listed
        self.assertEqual([r["username"] for r in data["staff"]], ["anu", "biju", "newbie", "old", "rafi"])
        rows = self.rows(res)
        for row in rows.values():
            self.assertEqual(list(row["days"]), data["days"])  # every date, in order
        self.assertEqual((rows["anu"]["work_start"], rows["anu"]["work_end"]), ("09:00", "18:00"))  # shop default
        self.assertEqual((rows["biju"]["work_start"], rows["biju"]["work_end"]), ("16:00", "01:00"))  # own hours

        anu = rows["anu"]
        self.assertEqual(
            {k: anu[k] for k in ("days_present", "half_days", "absent_days", "late_days", "early_days",
                                 "open_shifts", "missed_punches", "worked_seconds", "break_seconds")},
            {"days_present": 5, "half_days": 1, "absent_days": 2, "late_days": 1, "early_days": 1,
             "open_shifts": 1, "missed_punches": 1, "worked_seconds": 14100 + 16200 + 12900 + 32100,
             "break_seconds": 3600},
        )
        self.assertEqual((rows["rafi"]["days_present"], rows["rafi"]["absent_days"]), (0, 7))
        self.assertEqual((rows["newbie"]["absent_days"], rows["old"]["half_days"], rows["old"]["is_active"]), (4, 1, False))
        self.assertEqual(
            data["totals"],
            {
                "staff_count": 5,
                "days_present": 5 + 2 + 0 + 1 + 0,
                "worked_seconds": 75300 + 31800 + 30600 + 7200,
                "half_days": 2,
                "absent_days": 2 + 5 + 4 + 6 + 7,
                "late_days": 3,  # anu, biju, old (10:00–12:00 vs 09:00–18:00: 60 late, 360 early)
                "early_days": 3,
                "missed_punches": 1,
                "break_seconds": 3600,
            },
        )

    def test_owner_is_listed_only_with_a_shift_or_device_id(self):
        names = lambda: [r["username"] for r in self.get().data["data"]["staff"]]  # noqa: E731
        self.assertNotIn("owner", names())
        User.objects.filter(pk=self.owner.pk).update(biometric_ref="1")
        self.assertIn("owner", names())
        User.objects.filter(pk=self.owner.pk).update(biometric_ref="")
        StaffShift.objects.create(tenant=self.tenant, user=self.owner, branch=self.branch, clocked_in_at=at(5, 0, 30), clocked_out_at=at(5, 1))
        rows = self.rows(self.get())
        self.assertEqual(list(k for k, d in rows["owner"]["days"].items() if d["shifts"]), ["2026-10-05"])  # shop date
        # user= always returns that person
        self.assertEqual([r["username"] for r in self.get(f"from=2026-10-01&to=2026-10-02&user={self.gone.id}").data["data"]["staff"]], ["gone"])

    # --- per-day maths ------------------------------------------------------------------------

    def test_days_of_one_person(self):
        anu = self.rows(self.get())["anu"]["days"]
        entries = anu["2026-10-01"].pop("entries")  # one row per shift (staff-shifts.md § Report additions)
        self.assertEqual(
            [(e["in"], e["out"], e["source"], e["open"], e["missed_out"], e["edited"]) for e in entries],
            [("09:05", "13:00", "manual", False, False, False), ("14:00", "18:30", "biometric", False, False, False)],
        )
        self.assertEqual(
            anu["2026-10-01"],
            {
                "date": "2026-10-01", "status": "present", "first_in": "09:05", "last_out": "18:30",
                "worked_seconds": 30300, "break_seconds": 3600, "total_seconds": 33900, "shifts": 2,
                "open": False, "missed_out": False, "sources": ["manual", "biometric"],
                "punches": [
                    {"time": "09:05", "kind": "in", "source": "manual", "next_day": False},
                    {"time": "13:00", "kind": "out", "source": "manual", "next_day": False},
                    {"time": "14:00", "kind": "in", "source": "biometric", "next_day": False},
                    {"time": "18:30", "kind": "out", "source": "biometric", "next_day": False},
                ],
                "late_minutes": 0, "early_minutes": 0,  # 5 min late is inside the 10 min grace
            },
        )
        half = anu["2026-10-02"]
        self.assertEqual((half["status"], half["late_minutes"], half["early_minutes"]), ("half_day", 25, 300))
        missed = anu["2026-10-03"]
        self.assertEqual(
            (missed["status"], missed["missed_out"], missed["punches"], missed["last_out"], missed["total_seconds"],
             missed["late_minutes"], missed["early_minutes"]),
            ("present", True, [{"time": "09:00", "kind": "in", "source": "biometric", "next_day": False}], None, None, 0, None),
        )
        self.assertEqual((anu["2026-10-04"]["early_minutes"], anu["2026-10-04"]["status"]), (0, "present"))  # 5 min, grace
        self.assertEqual(anu["2026-10-05"]["status"], "absent")
        self.assertEqual(anu["2026-10-05"]["late_minutes"], None)
        still = anu["2026-10-06"]
        self.assertEqual(
            (still["status"], still["open"], still["last_out"], still["total_seconds"], still["late_minutes"], still["early_minutes"]),
            ("still_in", True, None, None, 0, None),
        )

    def test_night_shift_expected_end_is_next_day(self):
        biju = self.rows(self.get())["biju"]["days"]
        first = biju["2026-10-01"]
        self.assertEqual((first["first_in"], first["last_out"], first["worked_seconds"]), ("16:20", "01:10", 31800))
        self.assertEqual(first["punches"][-1], {"time": "01:10", "kind": "out", "source": "biometric", "next_day": True})
        self.assertEqual((first["late_minutes"], first["early_minutes"]), (20, 0))  # out after 01:00 → not early
        self.assertEqual(biju["2026-10-02"]["early_minutes"], 30)
        self.assertEqual(biju["2026-10-03"]["status"], "absent")  # the 00:30 out belongs to 2 Oct

    def test_not_joined_absent_not_in_upcoming(self):
        newbie = self.rows(self.get())["newbie"]["days"]
        self.assertEqual([d["status"] for d in newbie.values()], ["not_joined"] * 3 + ["absent"] * 4)
        today = timezone.now().astimezone(IST).date()
        span = f"from={today - timedelta(days=1)}&to={today + timedelta(days=1)}&user={self.rafi.id}"
        rafi = self.get(span).data["data"]["staff"][0]
        self.assertEqual([d["status"] for d in rafi["days"].values()], ["absent", "not_in", "upcoming"])
        self.assertEqual(rafi["absent_days"], 1)  # not_in / upcoming are not absences

    def test_first_shift_before_the_account_counts_as_joined(self):
        """Punches replayed when a device ID is linked can predate the account."""
        StaffShift.objects.create(tenant=self.tenant, user=self.newbie, branch=self.branch, clocked_in_at=at(2, 9), clocked_out_at=at(2, 17))
        newbie = self.rows(self.get())["newbie"]["days"]
        self.assertEqual([d["status"] for d in newbie.values()][:4], ["not_joined", "present", "absent", "absent"])

    def test_build_day_edge_cases(self):
        rules = WorkRules(work_start=time(9), work_end=time(18), late_grace_minutes=0, half_day_minutes=None)
        kw = {"tz": IST, "hours": (time(9), time(18)), "rules": rules, "today": date(2026, 12, 1), "joined": date(2026, 1, 1)}

        def shift(start, end, note="", source=POS):
            return StaffShift(clocked_in_at=start, clocked_out_at=end, note=note, source=source)

        # missed clock-out, then a real shift: no break after the auto-closed one; punches in order
        day = build_day(date(2026, 10, 10), [shift(at(10, 9), at(10, 9), AUTO_CLOSE_NOTE), shift(at(10, 10), at(10, 18))], **kw)
        self.assertEqual([(p["time"], p["kind"]) for p in day["punches"]], [("09:00", "in"), ("10:00", "in"), ("18:00", "out")])
        self.assertEqual((day["break_seconds"], day["total_seconds"], day["missed_out"], day["status"]), (0, 9 * 3600, True, "present"))
        # overlapping shifts: negative gap is no break; out and next in at the same minute: out first
        day = build_day(date(2026, 10, 11), [shift(at(11, 9), at(11, 13)), shift(at(11, 12), at(11, 14)), shift(at(11, 14), at(11, 15))], **kw)
        self.assertEqual(day["break_seconds"], 0)
        self.assertEqual([(p["time"], p["kind"]) for p in day["punches"]][3:5], [("14:00", "out"), ("14:00", "in")])
        # no shift times → no late / early; half-day rule works on its own
        bare = build_day(date(2026, 10, 12), [shift(at(12, 11), at(12, 12))], **{**kw, "hours": (None, None),
                         "rules": WorkRules(half_day_minutes=240)})
        self.assertEqual((bare["late_minutes"], bare["early_minutes"], bare["status"]), (None, None, "half_day"))
        # half day never for a missed clock-out day
        missed = build_day(date(2026, 10, 13), [shift(at(13, 9), at(13, 9), AUTO_CLOSE_NOTE)], **{**kw, "rules": WorkRules(half_day_minutes=240)})
        self.assertEqual(missed["status"], "present")
        # whole minutes: 9:10:59 is 10 min late (not > 10 grace → 0); 9:11:00 → 11
        graced = WorkRules(late_grace_minutes=10)
        self.assertEqual(build_day(date(2026, 10, 14), [shift(at(14, 9, 10) + timedelta(seconds=59), None)], **{**kw, "rules": graced})["late_minutes"], 0)
        self.assertEqual(build_day(date(2026, 10, 14), [shift(at(14, 9, 11), None)], **{**kw, "rules": graced})["late_minutes"], 11)

    def test_per_staff_override_beats_shop_default_and_rules_without_settings(self):
        rules = load_rules(self.tenant)
        self.assertEqual(rules.hours_for(self.biju.id), (time(16), time(1)))
        self.assertEqual(rules.hours_for(self.anu.id), (time(9), time(18)))
        before = AttendanceSettings.objects.count()
        empty = load_rules(self.other)
        self.assertEqual((empty.as_dict(), AttendanceSettings.objects.count()), (
            {"work_start": None, "work_end": None, "late_grace_minutes": 0, "half_day_minutes": None}, before))
        report = build_report(tenant=self.other, date_from=date(2026, 10, 1), date_to=date(2026, 10, 1))
        self.assertEqual(report["staff"][0]["days"]["2026-10-01"]["late_minutes"], None)
        self.assertFalse(AttendanceSettings.objects.filter(tenant=self.other).exists())  # GET never creates rows

    def test_rules_are_ignored_while_the_module_is_off(self):
        PlanFeature.objects.filter(plan=self.tenant.plan, feature_key="hr.biometric").update(enabled=False)
        data = self.get("date=2026-10-02").data["data"]
        self.assertEqual(data["rules"], {"work_start": None, "work_end": None, "late_grace_minutes": 0, "half_day_minutes": None})
        anu = self.rows(self.get("date=2026-10-02"))["anu"]
        self.assertEqual((anu["work_start"], anu["days"]["2026-10-02"]["status"], anu["days"]["2026-10-02"]["late_minutes"]),
                         (None, "present", None))  # no half day / late marks without the module

    def test_branch_user_and_date_filters(self):
        rows = self.rows(self.get(f"from=2026-10-01&to=2026-10-07&branch={self.b2.id}"))
        self.assertEqual([k for k, d in rows["biju"]["days"].items() if d["shifts"]], ["2026-10-02"])
        self.assertNotIn("old", rows)  # inactive and no shift at this branch
        self.assertEqual(rows["anu"]["days_present"], 0)  # active staff are always listed

        one = self.get(f"from=2026-10-01&to=2026-10-07&user={self.rafi.id}")
        self.assertEqual([r["username"] for r in one.data["data"]["staff"]], ["rafi"])

        day = self.get("date=2026-10-02").data["data"]
        self.assertEqual((day["from"], day["to"], day["days"]), ("2026-10-02", "2026-10-02", ["2026-10-02"]))
        self.assertEqual(self.rows(self.get("date=2026-10-02"))["anu"]["days"]["2026-10-02"]["status"], "half_day")
        self.assertEqual(self.get("date=2026-10-02&from=2026-10-01&to=2026-10-31").data["data"]["days"], ["2026-10-02"])

    def test_tenant_isolation(self):
        rows = self.rows(self.get())
        self.assertEqual(rows["anu"]["days"]["2026-10-01"]["worked_seconds"], 30300)  # not the other shop's 12 h
        other = APIClient()
        other.force_authenticate(self.other_owner)
        theirs = other.get(f"{URL}?from=2026-10-01&to=2026-10-07", HTTP_X_TENANT_SLUG="othercafe").data["data"]
        self.assertEqual({r["username"]: r["worked_seconds"] for r in theirs["staff"]}, {"anu": 43200})
        self.assertEqual(theirs["rules"]["work_start"], None)  # our rules don't leak either
        other_branch = ensure_default_branch(tenant=self.other)
        self.assertEqual(self.get(f"from=2026-10-01&to=2026-10-07&branch={other_branch.id}").status_code, 400)
        self.assertEqual(self.get(f"from=2026-10-01&to=2026-10-07&user={self.other_owner.id}").status_code, 400)
        self.assertEqual(other.get(f"{URL}?from=2026-10-01&to=2026-10-07", **self.h).status_code, 403)

    def test_validation_and_permissions(self):
        bad = [
            "", "from=2026-10-01", "to=2026-10-01", "from=2026-10-07&to=2026-10-01",
            "from=2026-10-01&to=2026-11-01",  # 32 dates
            "from=01-10-2026&to=2026-10-07", "date=2026-13-01", "from=2026-10-01&to=2026-10-07&user=nope",
            "from=2026-10-01&to=2026-10-07&branch=nope", "from=2026-10-01&to=2026-10-07&export=xlsx",
        ]
        for query in bad:
            with self.subTest(query=query):
                res = self.get(query)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.assertEqual(self.get("from=2026-10-01&to=2026-10-31").status_code, 200)  # 31 dates

        waiter = APIClient()
        waiter.force_authenticate(self.anu)
        res = waiter.get(f"{URL}?date=2026-10-01", **self.h)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (403, "forbidden"))
        self.assertEqual(APIClient().get(f"{URL}?date=2026-10-01", **self.h).status_code, 401)
        token = Token.objects.create(user=self.owner).key
        ok = APIClient().get(f"{URL}?date=2026-10-01", HTTP_AUTHORIZATION=f"Token {token}", **self.h)
        self.assertEqual(ok.status_code, 200)

    def test_parse_range_unit(self):
        self.assertEqual(str(parse_range("2026-02-01", "2026-03-03")[1]), "2026-03-03")  # 31 dates
        self.assertEqual(parse_range(None, None, "2026-02-05"), (date(2026, 2, 5), date(2026, 2, 5)))
        with self.assertRaises(ReportError):
            parse_range("2026-02-01", "2026-03-04")

    # --- CSV -------------------------------------------------------------------------------

    def _csv(self, res):
        self.assertEqual(res["Content-Type"], "text/csv; charset=utf-8")
        body = res.content
        self.assertTrue(body.startswith(b"\xef\xbb\xbf"))
        return list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))

    def test_daily_csv(self):
        User.objects.filter(pk=self.rafi.pk).update(biometric_ref="=HYPERLINK(1)")
        res = self.get("from=2026-10-01&to=2026-10-07&export=daily", HTTP_ACCEPT="text/csv")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Disposition"], 'attachment; filename="attendance-2026-10-01-to-2026-10-07.csv"')
        rows = self._csv(res)
        self.assertEqual(
            rows[0],
            ["Date", "Staff", "Role", "Device ID", "Status", "Shift", "First in", "Last out", "Working hours",
             "Break hours", "Total hours", "Late by (min)", "Early by (min)", "Punches", "Notes"],
        )
        by = {(r[0], r[1]): r for r in rows[1:]}
        self.assertEqual(
            by[("2026-10-01", "anu")],
            ["2026-10-01", "anu", "Waiter", "7", "Present", "09:00-18:00", "09:05", "18:30", "8.42", "1.00", "9.42",
             "0", "0", "09:05 in (POS); 13:00 out (POS); 14:00 in (Fingerprint); 18:30 out (Fingerprint)", "Fingerprint; POS"],
        )
        self.assertEqual(by[("2026-10-02", "anu")][4:13], ["Half day", "09:00-18:00", "09:25", "13:00", "3.58", "0.00", "3.58", "25", "300"])
        self.assertEqual(by[("2026-10-03", "anu")][10:], ["", "0", "", "09:00 in (Fingerprint)", "Missed clock-out; Fingerprint"])
        self.assertEqual(by[("2026-10-05", "anu")][4:], ["Absent", "09:00-18:00", "", "", "0.00", "0.00", "", "", "", "", ""])
        self.assertEqual(by[("2026-10-06", "anu")][4], "Still in")
        self.assertEqual(by[("2026-10-01", "biju")][5], "16:00-01:00")
        self.assertEqual(by[("2026-10-01", "biju")][13], "16:20 in (Fingerprint); 01:10 out (Fingerprint, next day)")
        self.assertEqual(by[("2026-10-01", "rafi")][3], "'=HYPERLINK(1)")  # CSV injection escaped
        # not_joined / upcoming dates have no row; absent ones do
        self.assertEqual(sorted(d for d, name in by if name == "newbie"), ["2026-10-04", "2026-10-05", "2026-10-06", "2026-10-07"])
        self.assertEqual(len(rows) - 1, 7 * 4 + 4)  # anu, biju, old, rafi: 7 each; newbie 4
        self.assertNotIn("owner", {name for _, name in by})

        today = timezone.now().astimezone(IST).date()
        res = self.get(f"from={today}&to={today + timedelta(days=2)}&user={self.rafi.id}&export=daily")
        self.assertEqual([r[4] for r in self._csv(res)[1:]], ["Not in yet"])  # upcoming days skipped

    def test_summary_csv_with_total_row(self):
        res = self.get("from=2026-10-01&to=2026-10-07&export=summary")
        self.assertEqual(res["Content-Disposition"], 'attachment; filename="attendance-2026-10-01-to-2026-10-07-summary.csv"')
        rows = self._csv(res)
        self.assertEqual(
            rows[0],
            ["Staff", "Role", "Device ID", "Shift", "Days present", "Half days", "Absent", "Late days", "Early days",
             "Working hours", "Break hours", "Open shifts", "Missed clock-outs"],
        )
        self.assertEqual(rows[1], ["anu", "Waiter", "7", "09:00-18:00", "5", "1", "2", "1", "1", "20.92", "1.00", "1", "1"])
        self.assertEqual(rows[2], ["biju", "Kitchen", "8", "16:00-01:00", "2", "0", "5", "1", "1", "17.33", "0.00", "0", "0"])
        self.assertEqual(rows[3], ["newbie", "Cashier", "", "09:00-18:00", "0", "0", "4", "0", "0", "0.00", "0.00", "0", "0"])
        self.assertEqual(rows[4], ["old", "Staff", "", "09:00-18:00", "1", "1", "6", "1", "1", "2.00", "0.00", "0", "0"])
        self.assertEqual(rows[5], ["rafi", "Staff", "", "09:00-18:00", "0", "0", "7", "0", "0", "0.00", "0.00", "0", "0"])
        self.assertEqual(rows[6], ["Total", "", "", "", "8", "2", "24", "3", "3", "40.25", "1.00", "1", "1"])

    def test_csv_cell_and_hours_units(self):
        for lead in ("=", "+", "-", "@", "\t", "\r"):
            self.assertEqual(csv_cell(f"{lead}cmd"), f"'{lead}cmd")
        self.assertEqual((csv_cell("anu"), csv_cell(None), csv_cell(7)), ("anu", "", "7"))
        self.assertEqual((hours(27000), hours(0), hours(59), hours(18)), ("7.50", "0.00", "0.02", "0.01"))
