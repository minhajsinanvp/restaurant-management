"""Attendance report + CSV — docs/v2/types/staff-shifts.md § Attendance report (2026-10-27)."""
from __future__ import annotations

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, StaffShift, User
from apps.core.services import provision_trial_tenant
from apps.core.shift_report import csv_cell, hours, parse_range, ReportError
from apps.core.shift_services import AUTO_CLOSE_NOTE

IST = ZoneInfo("Asia/Kolkata")
URL = "/api/v1/shifts/report/"


def at(d, h, m=0, mo=10) -> datetime:
    return datetime(2026, mo, d, h, m, tzinfo=IST)


def shop(slug: str):
    return provision_trial_tenant(slug=slug, name=slug.title(), owner_username="owner", password="pass12345", seed_demo=False)


class ShiftReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = shop("reportcafe")
        cls.branch = ensure_default_branch(tenant=cls.tenant)
        cls.b2 = Branch.objects.create(tenant=cls.tenant, code="b2", name="Branch 2")
        cls.owner = User.objects.get(tenant=cls.tenant, login_name="owner")
        cls.anu = User.objects.create_user(tenant=cls.tenant, login_name="anu", password="pass12345", role=User.Role.WAITER, biometric_ref="7")
        cls.rafi = User.objects.create_user(tenant=cls.tenant, login_name="rafi", password="pass12345", role=User.Role.KITCHEN)
        cls.old = User.objects.create_user(tenant=cls.tenant, login_name="old", password="pass12345", role=User.Role.STAFF, is_active=False)
        cls.gone = User.objects.create_user(tenant=cls.tenant, login_name="gone", password="pass12345", is_active=False)

        def add(user, start, end, source=StaffShift.Source.MANUAL, branch=None, note=""):
            return StaffShift.objects.create(
                tenant=cls.tenant, user=user, branch=branch or cls.branch, clocked_in_at=start,
                clocked_out_at=end, source=source, note=note,
            )

        bio = StaffShift.Source.BIOMETRIC
        add(cls.anu, at(30, 23, mo=9), at(1, 3))                         # belongs to 30 Sep → outside
        add(cls.anu, at(1, 9), at(1, 13))                                 # 4 h POS
        add(cls.anu, at(1, 14), at(1, 18, 30), source=bio)                # 4.5 h fingerprint
        add(cls.anu, at(2, 22), at(3, 2), source=bio, branch=cls.b2)      # night shift → 2 Oct
        add(cls.anu, at(3, 9), at(3, 9), source=bio, note=AUTO_CLOSE_NOTE)  # missed clock-out
        add(cls.anu, at(4, 8), None, source=bio)                          # still clocked in
        add(cls.owner, at(1, 0, 30), at(1, 1))                            # 1 Oct IST = 30 Sep UTC
        add(cls.old, at(2, 10), at(2, 12))                                # inactive, worked

        # Another shop with look-alike staff: must never show up.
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

    # --- JSON ------------------------------------------------------------------------------

    def test_report_rows_days_and_totals(self):
        res = self.get()
        self.assertEqual(res.status_code, 200, res.data)
        data = res.data["data"]
        self.assertEqual((data["from"], data["to"], data["timezone"]), ("2026-10-01", "2026-10-07", "Asia/Kolkata"))
        self.assertEqual(data["days"], [f"2026-10-0{d}" for d in range(1, 8)])
        # active staff (rafi absent with 0) + inactive "old" who worked; "gone" not listed; sorted
        self.assertEqual([r["username"] for r in data["staff"]], ["anu", "old", "owner", "rafi"])
        rows = self.rows(res)

        anu = rows["anu"]
        self.assertEqual(
            {k: anu[k] for k in ("role", "is_active", "device_user_id", "days_present", "worked_seconds", "open_shifts", "missed_punches")},
            {"role": "waiter", "is_active": True, "device_user_id": "7", "days_present": 4,
             "worked_seconds": 30600 + 14400, "open_shifts": 1, "missed_punches": 1},
        )
        self.assertEqual(sorted(anu["days"]), ["2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04"])
        self.assertEqual(
            anu["days"]["2026-10-01"],
            {"first_in": "09:00", "last_out": "18:30", "worked_seconds": 30600, "shifts": 2,
             "open": False, "missed_out": False, "sources": ["manual", "biometric"]},
        )
        night = anu["days"]["2026-10-02"]  # 22:00 → 02:00 counts on the first day
        self.assertEqual((night["first_in"], night["last_out"], night["worked_seconds"]), ("22:00", "02:00", 14400))
        missed = anu["days"]["2026-10-03"]
        self.assertEqual(
            (missed["missed_out"], missed["worked_seconds"], missed["last_out"], missed["open"]), (True, 0, None, False)
        )
        still = anu["days"]["2026-10-04"]
        self.assertEqual((still["open"], still["last_out"], still["worked_seconds"]), (True, None, 0))

        self.assertEqual((rows["rafi"]["days_present"], rows["rafi"]["days"]), (0, {}))
        self.assertEqual((rows["old"]["is_active"], rows["old"]["worked_seconds"]), (False, 7200))
        self.assertEqual(list(rows["owner"]["days"]), ["2026-10-01"])  # shop date, not UTC date
        self.assertEqual(
            data["totals"], {"staff_count": 4, "days_present": 4 + 1 + 1 + 0, "worked_seconds": 45000 + 7200 + 1800}
        )

    def test_branch_and_user_filters(self):
        res = self.get(f"from=2026-10-01&to=2026-10-07&branch={self.b2.id}")
        rows = self.rows(res)
        self.assertEqual(list(rows["anu"]["days"]), ["2026-10-02"])
        self.assertNotIn("old", rows)  # inactive and no shift at this branch
        self.assertEqual(rows["owner"]["days_present"], 0)  # active staff are always listed

        one = self.get(f"from=2026-10-01&to=2026-10-07&user={self.rafi.id}")
        self.assertEqual([r["username"] for r in one.data["data"]["staff"]], ["rafi"])
        gone = self.get(f"from=2026-10-01&to=2026-10-07&user={self.gone.id}")
        self.assertEqual([r["username"] for r in gone.data["data"]["staff"]], ["gone"])

    def test_tenant_isolation(self):
        rows = self.rows(self.get())
        self.assertEqual(rows["anu"]["worked_seconds"], 45000)  # the other shop's 12 h shift is not here
        # The other shop's own report sees only its shift.
        other = APIClient()
        other.force_authenticate(self.other_owner)
        theirs = other.get(f"{URL}?from=2026-10-01&to=2026-10-07", HTTP_X_TENANT_SLUG="othercafe").data["data"]
        self.assertEqual({r["username"]: r["worked_seconds"] for r in theirs["staff"]}, {"anu": 43200, "owner": 0})
        # Filters pointing at the other shop are refused, and so is its token with our slug.
        other_branch = ensure_default_branch(tenant=self.other)
        self.assertEqual(self.get(f"from=2026-10-01&to=2026-10-07&branch={other_branch.id}").status_code, 400)
        self.assertEqual(self.get(f"from=2026-10-01&to=2026-10-07&user={self.other_owner.id}").status_code, 400)
        self.assertEqual(other.get(f"{URL}?from=2026-10-01&to=2026-10-07", **self.h).status_code, 403)

    def test_validation_and_permissions(self):
        bad = [
            "", "from=2026-10-01", "to=2026-10-01", "from=2026-10-07&to=2026-10-01",
            "from=2026-10-01&to=2026-11-01",  # 32 dates
            "from=01-10-2026&to=2026-10-07", "from=2026-10-01&to=2026-10-07&user=nope",
            "from=2026-10-01&to=2026-10-07&branch=nope", "from=2026-10-01&to=2026-10-07&export=xlsx",
        ]
        for query in bad:
            with self.subTest(query=query):
                res = self.get(query)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.assertEqual(self.get("from=2026-10-01&to=2026-10-31").status_code, 200)  # 31 dates
        self.assertEqual(self.get("from=2026-10-05&to=2026-10-05").status_code, 200)

        waiter = APIClient()
        waiter.force_authenticate(self.anu)
        res = waiter.get(f"{URL}?from=2026-10-01&to=2026-10-07", **self.h)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (403, "forbidden"))
        self.assertEqual(APIClient().get(f"{URL}?from=2026-10-01&to=2026-10-07", **self.h).status_code, 401)
        token = Token.objects.create(user=self.owner).key
        ok = APIClient().get(f"{URL}?from=2026-10-01&to=2026-10-07", HTTP_AUTHORIZATION=f"Token {token}", **self.h)
        self.assertEqual(ok.status_code, 200)

    def test_parse_range_unit(self):
        self.assertEqual(str(parse_range("2026-02-01", "2026-03-03")[1]), "2026-03-03")  # 31 dates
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
        StaffShift.objects.create(tenant=self.tenant, user=self.rafi, branch=self.branch, clocked_in_at=at(5, 9), clocked_out_at=at(5, 16, 30))
        res = self.get("from=2026-10-01&to=2026-10-07&export=daily", HTTP_ACCEPT="text/csv")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Disposition"], 'attachment; filename="attendance-2026-10-01-to-2026-10-07.csv"')
        rows = self._csv(res)
        self.assertEqual(rows[0], ["Date", "Staff", "Role", "Device ID", "First in", "Last out", "Hours", "Shifts", "Notes"])
        self.assertEqual(rows[1], ["2026-10-01", "anu", "Waiter", "7", "09:00", "18:30", "8.50", "2", "Fingerprint; POS"])
        self.assertEqual(rows[2], ["2026-10-02", "anu", "Waiter", "7", "22:00", "02:00", "4.00", "1", "Fingerprint"])
        self.assertEqual(rows[3][-1], "Missed clock-out; Fingerprint")
        self.assertEqual((rows[4][5], rows[4][6], rows[4][8]), ("", "0.00", "Still clocked in; Fingerprint"))
        self.assertEqual(rows[5][:4], ["2026-10-02", "old", "Staff", ""])
        self.assertEqual(rows[6][:2], ["2026-10-01", "owner"])
        self.assertEqual(rows[7], ["2026-10-05", "rafi", "Kitchen", "'=HYPERLINK(1)", "09:00", "16:30", "7.50", "1", "POS"])
        self.assertEqual(len(rows), 8)  # absent days / people get no daily row

    def test_summary_csv_with_total_row(self):
        res = self.get("from=2026-10-01&to=2026-10-07&export=summary")
        self.assertEqual(res["Content-Disposition"], 'attachment; filename="attendance-2026-10-01-to-2026-10-07-summary.csv"')
        rows = self._csv(res)
        self.assertEqual(rows[0], ["Staff", "Role", "Device ID", "Days present", "Hours", "Open shifts", "Missed clock-outs"])
        self.assertEqual(rows[1], ["anu", "Waiter", "7", "4", "12.50", "1", "1"])
        self.assertEqual(rows[2], ["old", "Staff", "", "1", "2.00", "0", "0"])
        self.assertEqual(rows[3], ["owner", "Owner", "", "1", "0.50", "0", "0"])
        self.assertEqual(rows[4], ["rafi", "Kitchen", "", "0", "0.00", "0", "0"])
        self.assertEqual(rows[5], ["Total", "", "", "6", "15.00", "1", "1"])

    def test_csv_cell_and_hours_units(self):
        for lead in ("=", "+", "-", "@", "\t", "\r"):
            self.assertEqual(csv_cell(f"{lead}cmd"), f"'{lead}cmd")
        self.assertEqual(csv_cell("anu"), "anu")
        self.assertEqual(csv_cell(None), "")
        self.assertEqual(csv_cell(7), "7")
        self.assertEqual((hours(27000), hours(0), hours(59), hours(18)), ("7.50", "0.00", "0.02", "0.01"))
