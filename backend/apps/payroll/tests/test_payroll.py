"""Payroll — docs/v2/types/payroll.md."""
from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.describe import describe_rows
from apps.audit.models import AuditLog
from apps.biometric.models import AttendanceSettings
from apps.cashdesk import services as till
from apps.cashdesk.models import CashSession
from apps.core.authentication import issue_token
from apps.core.branch_services import ensure_default_branch
from apps.core.models import StaffShift, User
from apps.core.plan_modules import ALL_MODULE_KEYS, MODULE_BY_KEY, PRESETS, apply_toggle
from apps.core.services import provision_trial_tenant, set_tenant_features
from apps.expenses.models import Expense, StaffSalary
from apps.expenses.services import shop_today
from apps.payroll.models import PayAdjustment, PayRate, PayrollMonth
from apps.payroll.services import add_months

BASE = "/api/v1/payroll"
D = Decimal
EVERYTHING = set(ALL_MODULE_KEYS)


def ym(d: date) -> str:
    return d.strftime("%Y-%m")


class PayrollBase(TestCase):
    slug = "payshop"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="Mazak Test", owner_email=f"owner@{self.slug}.test",
            password="Owner-pass-123", preset="everything",
        )
        self.owner = User.objects.get(tenant=self.tenant, email=f"owner@{self.slug}.test")
        self.manager = User.objects.create_user(
            tenant=self.tenant, login_name="mgr", password="Pass-12345", role=User.Role.MANAGER
        )
        self.cashier = User.objects.create_user(
            tenant=self.tenant, login_name="cash1", password="Pass-12345", role=User.Role.CASHIER
        )
        # A cook with no login (staff.md § Staff with no login).
        self.cook = User.objects.create_user(
            tenant=self.tenant, login_name="ramuk", password=None, role=User.Role.STAFF,
            full_name="Ramu K", job_title="Cook", can_sign_in=False,
        )
        self.branch = ensure_default_branch(tenant=self.tenant)
        self.boss = self.client_for(self.owner)
        self.mgr = self.client_for(self.manager)
        self.today = shop_today(self.tenant)
        self.this_month = self.today.replace(day=1)
        # A finished month: every day is in the past.
        self.past = add_months(self.this_month, -2)
        self.past_days = calendar.monthrange(self.past.year, self.past.month)[1]

    def client_for(self, user, slug=None):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG=slug or self.slug)
        return c

    def features(self, keys):
        set_tenant_features(self.tenant, set(keys))
        self.tenant.refresh_from_db()

    def set_rate(self, user, pay_type, amount, effective_from, expect=(200, 201), client=None):
        res = (client or self.boss).post(
            f"{BASE}/rates/",
            {"staff_id": str(user.id), "pay_type": pay_type, "amount": amount,
             "effective_from": effective_from.isoformat() if effective_from else None},
            format="json",
        )
        if isinstance(expect, int):
            expect = (expect,)
        self.assertIn(res.status_code, expect, res.content)
        return res

    def sheet(self, month, client=None):
        res = (client or self.boss).get(f"{BASE}/sheet/", {"month": ym(month)})
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()["data"]

    def row(self, month, user):
        for r in self.sheet(month)["rows"]:
            if r["staff"]["id"] == str(user.id):
                return r
        self.fail(f"{user.login_name} not on the sheet")

    def shift(self, user, day: date, start_h: int, hours: float):
        tz = ZoneInfo(self.tenant.timezone or "Asia/Kolkata")
        start = datetime.combine(day, time(start_h, 0), tzinfo=tz)
        StaffShift.objects.create(
            tenant=self.tenant, user=user, branch=self.branch, clocked_in_at=start,
            clocked_out_at=start + timedelta(hours=hours), source=StaffShift.Source.ADMIN,
        )

    def pay(self, user, month, amount, *, kind="salary", method="cash", note="", expect=201, client=None):
        res = (client or self.boss).post(
            f"{BASE}/pay/",
            {"staff_id": str(user.id), "month": ym(month), "amount": amount, "method": method,
             "kind": kind, "note": note},
            format="json",
        )
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()


class ModuleAndRightsTests(PayrollBase):
    slug = "paymod"

    def test_catalog_entry_only_in_everything(self):
        mod = MODULE_BY_KEY["hr.payroll"]
        self.assertEqual((mod.label, mod.area, mod.depends_on), ("Payroll", "team", ("core.staff",)))
        self.assertIn("hr.payroll", PRESETS["everything"])
        for preset in ("basic", "counter", "restaurant"):
            self.assertNotIn("hr.payroll", PRESETS[preset])
        self.assertNotIn("hr.payroll", apply_toggle(EVERYTHING, "core.staff", False))

    def test_module_off_is_403_feature_disabled(self):
        self.features(EVERYTHING - {"hr.payroll"})
        for method, path in (("get", f"{BASE}/staff/"), ("get", f"{BASE}/sheet/"), ("post", f"{BASE}/pay/")):
            res = getattr(self.boss, method)(path, {}, format="json")
            self.assertEqual(res.status_code, 403, path)
            self.assertEqual(res.json()["error"]["code"], "feature_disabled")

    def test_manager_and_cashier_are_forbidden(self):
        for client in (self.mgr, self.client_for(self.cashier)):
            res = client.get(f"{BASE}/sheet/")
            self.assertEqual(res.status_code, 403)
            # The shop-wide role refusal code (pos-permissions.md).
            self.assertEqual(res.json()["error"]["code"], "role_forbidden")
            res = client.post(f"{BASE}/rates/", {}, format="json")
            self.assertEqual(res.status_code, 403)

    def test_staff_list_excludes_owner_has_no_login_people(self):
        self.set_rate(self.cook, "monthly", "15000", self.this_month)
        data = self.boss.get(f"{BASE}/staff/").json()["data"]
        ids = [r["staff"]["id"] for r in data["rows"]]
        self.assertNotIn(str(self.owner.id), ids)
        cook = next(r for r in data["rows"] if r["staff"]["id"] == str(self.cook.id))
        self.assertEqual(cook["staff"], {
            "id": str(self.cook.id), "name": "Ramu K", "job_title": "Cook", "can_sign_in": False,
            "role": "staff", "is_active": True,
        })
        self.assertEqual(cook["current"]["pay_type"], "monthly")
        self.assertEqual(cook["current"]["amount"], "15000.00")
        self.assertEqual(len(cook["history"]), 1)
        self.assertEqual(data["currency_code"], self.tenant.currency_code)


class RateTests(PayrollBase):
    slug = "payrate"

    def test_validation(self):
        bad = [
            ({"staff_id": str(self.owner.id), "pay_type": "monthly", "amount": "1"}, "staff_id"),
            ({"staff_id": str(self.cook.id), "pay_type": "weekly", "amount": "1"}, "pay_type"),
            ({"staff_id": str(self.cook.id), "pay_type": "daily", "amount": "-1"}, "amount"),
            ({"staff_id": str(self.cook.id), "pay_type": "daily", "amount": "10000000"}, "amount"),
            ({"staff_id": str(self.cook.id), "pay_type": "daily", "amount": "1",
              "effective_from": (self.today - timedelta(days=400)).isoformat()}, "effective_from"),
            ({"staff_id": str(self.cook.id), "pay_type": "daily", "amount": "1",
              "effective_from": (self.today + timedelta(days=40)).isoformat()}, "effective_from"),
        ]
        for body, field in bad:
            res = self.boss.post(f"{BASE}/rates/", body, format="json")
            self.assertEqual(res.status_code, 400, body)
            self.assertIn(field, res.json()["error"]["details"], body)

    def test_default_date_same_date_replaces_and_audit(self):
        res = self.boss.post(
            f"{BASE}/rates/", {"staff_id": str(self.cook.id), "pay_type": "monthly", "amount": "15000"},
            format="json",
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["data"]["effective_from"], self.this_month.isoformat())
        res = self.set_rate(self.cook, "monthly", "16000", self.this_month, expect=200)
        self.assertEqual(PayRate.objects.filter(tenant=self.tenant, user=self.cook).count(), 1)
        log = AuditLog.objects.filter(tenant=self.tenant, action="payroll.rate.set").order_by("-created_at").first()
        self.assertEqual(log.payload["before"]["amount"], "15000.00")
        text = describe_rows([log])[0][0]["text"]
        self.assertIn("Ramu K", text)

    def test_mirror_into_staff_salary_and_delete(self):
        self.set_rate(self.cook, "monthly", "15000", self.this_month)
        self.assertEqual(StaffSalary.objects.get(tenant=self.tenant, user=self.cook).monthly_amount, D("15000"))
        self.set_rate(self.cook, "daily", "600", self.today)
        self.assertFalse(StaffSalary.objects.filter(tenant=self.tenant, user=self.cook).exists())
        rate = PayRate.objects.get(tenant=self.tenant, user=self.cook, pay_type="daily")
        self.assertEqual(self.boss.delete(f"{BASE}/rates/{rate.id}/").status_code, 204)
        self.assertEqual(StaffSalary.objects.get(tenant=self.tenant, user=self.cook).monthly_amount, D("15000"))
        self.assertTrue(AuditLog.objects.filter(tenant=self.tenant, action="payroll.rate.delete").exists())


class MonthMathTests(PayrollBase):
    slug = "paymath"

    def test_monthly_full_month_is_the_amount(self):
        self.set_rate(self.cook, "monthly", "15000", self.past)
        row = self.row(self.past, self.cook)
        self.assertEqual(row["earned"], "15000.00")
        self.assertEqual(row["to_pay"], "15000.00")
        self.assertEqual(row["basis"]["days"], str(self.past_days))
        self.assertEqual(row["pay"]["pay_type"], "monthly")
        self.assertFalse(row["needs_attendance"])
        self.assertFalse(row["rate_changed_in_month"])

    def test_rate_from_15th_pays_the_rest_of_the_month(self):
        self.set_rate(self.cook, "monthly", "15000", self.past.replace(day=15))
        row = self.row(self.past, self.cook)
        days = self.past_days - 14
        expected = (D("15000") * days / self.past_days).quantize(D("0.01"), rounding=ROUND_HALF_UP)
        self.assertEqual(row["earned"], str(expected))
        self.assertEqual(row["basis"]["days"], str(days))

    def test_rate_change_mid_month(self):
        self.set_rate(self.cook, "monthly", "10000", add_months(self.past, -1))
        self.set_rate(self.cook, "monthly", "20000", self.past.replace(day=16))
        row = self.row(self.past, self.cook)
        n = self.past_days
        expected = D("10000") * 15 / n + D("20000") * (n - 15) / n
        self.assertEqual(row["earned"], str(expected.quantize(D("0.01"), rounding=ROUND_HALF_UP)))
        self.assertTrue(row["rate_changed_in_month"])
        self.assertEqual(row["pay"]["amount"], "20000.00")

    def test_daily_from_attendance_with_half_days(self):
        AttendanceSettings.objects.create(tenant=self.tenant, half_day_minutes=240)
        self.set_rate(self.cook, "daily", "600", add_months(self.past, -1))
        self.shift(self.cook, self.past.replace(day=3), 9, 8)
        self.shift(self.cook, self.past.replace(day=4), 9, 8)
        self.shift(self.cook, self.past.replace(day=5), 9, 2)  # half day
        row = self.row(self.past, self.cook)
        self.assertEqual(row["earned"], "1500.00")
        self.assertEqual(row["basis"]["days"], "2")
        self.assertEqual(row["basis"]["half_days"], "1")
        self.assertFalse(row["needs_attendance"])

    def test_daily_with_shifts_switch_only(self):
        self.features(EVERYTHING - {"hr.biometric"})
        self.set_rate(self.cook, "daily", "600", add_months(self.past, -1))
        self.shift(self.cook, self.past.replace(day=3), 9, 8)
        self.assertEqual(self.row(self.past, self.cook)["earned"], "600.00")

    def test_hourly(self):
        self.set_rate(self.cook, "hourly", "80", add_months(self.past, -1))
        self.shift(self.cook, self.past.replace(day=3), 9, 8)
        self.shift(self.cook, self.past.replace(day=4), 9, 2.5)
        row = self.row(self.past, self.cook)
        self.assertEqual(row["basis"]["hours"], "10.50")
        self.assertEqual(row["earned"], "840.00")

    def test_needs_attendance_when_off(self):
        self.features(EVERYTHING - {"hr.biometric", "staff.shifts"})
        self.set_rate(self.cook, "daily", "600", add_months(self.past, -1))
        self.shift(self.cook, self.past.replace(day=3), 9, 8)
        sheet = self.sheet(self.past)
        self.assertFalse(sheet["attendance_on"])
        row = next(r for r in sheet["rows"] if r["staff"]["id"] == str(self.cook.id))
        self.assertTrue(row["needs_attendance"])
        self.assertEqual(row["earned"], "0.00")

    def test_legacy_staff_salary_counts_as_monthly(self):
        StaffSalary.objects.create(tenant=self.tenant, user=self.cook, monthly_amount=D("12000"))
        row = self.row(self.past, self.cook)
        self.assertEqual(row["earned"], "12000.00")
        self.assertEqual(row["pay"], {"pay_type": "monthly", "amount": "12000.00", "effective_from": None})
        staff = self.boss.get(f"{BASE}/staff/").json()["data"]["rows"]
        cook = next(r for r in staff if r["staff"]["id"] == str(self.cook.id))
        self.assertEqual(cook["legacy_monthly"], "12000.00")
        self.assertIsNone(cook["current"])

    def test_no_rate_row_says_set_pay(self):
        row = self.row(self.past, self.cashier)
        self.assertIsNone(row["pay"])
        self.assertEqual(row["earned"], "0.00")

    def test_adjustments_and_whole_unit_to_pay(self):
        self.set_rate(self.cook, "monthly", "15000", self.past)
        res = self.boss.post(f"{BASE}/adjustments/", {"staff_id": str(self.cook.id), "month": ym(self.past),
                                                       "kind": "bonus", "amount": "500.40", "note": "Onam"},
                             format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.boss.post(f"{BASE}/adjustments/", {"staff_id": str(self.cook.id), "month": ym(self.past),
                                                 "kind": "deduction", "amount": "200", "note": "Broke a plate"},
                       format="json")
        bad = self.boss.post(f"{BASE}/adjustments/", {"staff_id": str(self.cook.id), "month": ym(self.past),
                                                       "kind": "bonus", "amount": "5", "note": "x"}, format="json")
        self.assertEqual(bad.status_code, 400)
        row = self.row(self.past, self.cook)
        self.assertEqual((row["bonus"], row["deductions"]), ("500.40", "200.00"))
        self.assertEqual(row["to_pay"], "15300.00")
        self.assertEqual(len(row["adjustments"]), 2)
        adj = PayAdjustment.objects.get(tenant=self.tenant, kind="deduction")
        self.assertEqual(self.boss.delete(f"{BASE}/adjustments/{adj.id}/").status_code, 204)
        self.assertEqual(self.row(self.past, self.cook)["to_pay"], "15500.00")
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action__startswith="payroll.adjustment.").count(), 3
        )

    def test_csv(self):
        self.set_rate(self.cook, "monthly", "15000", self.past)
        res = self.boss.get(f"{BASE}/sheet/", {"month": ym(self.past), "format": "csv"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res["Content-Type"].startswith("text/csv"))
        text = res.content.decode("utf-8-sig")
        lines = text.strip().splitlines()
        self.assertEqual(lines[0], "Staff,Job,Pay type,Rate,Days,Half days,Hours,Earned,Bonus,Cut,Paid,To pay")
        self.assertIn("Ramu K,Cook,Monthly,15000.00", text)
        self.assertTrue(lines[-1].startswith("Total,"))

    def test_month_range(self):
        res = self.boss.get(f"{BASE}/sheet/", {"month": ym(add_months(self.this_month, -30))})
        self.assertEqual(res.status_code, 400)
        res = self.boss.get(f"{BASE}/sheet/", {"month": "nov"})
        self.assertEqual(res.status_code, 400)
        default = self.boss.get(f"{BASE}/sheet/").json()["data"]
        self.assertEqual(default["month"], ym(self.this_month))


class PayTests(PayrollBase):
    slug = "paypay"

    def test_pay_with_expenses_off_creates_salary_entry_and_lowers_till(self):
        self.features(EVERYTHING - {"expenses.book"})
        self.assertFalse(self.tenant.has_feature("expenses.book"))
        cash = self.client_for(self.cashier)
        res = cash.post("/api/v1/cashdesk/sessions/open/", {"opening_float": "500.00"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        session = CashSession.objects.get(tenant=self.tenant, status="open")

        month = self.this_month
        self.set_rate(self.cook, "monthly", "15000", month)
        data = self.pay(self.cook, month, "2000", kind="advance", note="Family function")["data"]
        e = data["expense"]
        self.assertTrue(e["type"]["is_salary"])
        self.assertEqual(e["staff"], {"id": str(self.cook.id), "name": "Ramu K"})
        self.assertEqual(e["salary_month"], ym(month))
        self.assertEqual(e["note"], "Advance · Family function")
        self.assertEqual(e["till"]["session_id"], str(session.id))
        self.assertEqual(data["voucher"]["staff_name"], "Ramu K")
        self.assertIn("status", data["voucher_print"])
        row = data["row"]
        self.assertEqual(row["paid"], "2000.00")
        self.assertTrue(row["payments"][0]["is_advance"])
        self.assertEqual(till.expected_cash(session)["expenses_cash"], "2000.00")

        exp_row = Expense.objects.get(pk=e["id"])
        self.assertEqual(exp_row.staff_name, "Ramu K")
        log = AuditLog.objects.get(tenant=self.tenant, action="expense.create", object_id=e["id"])
        self.assertTrue(log.payload["is_salary"])
        self.assertIn("Ramu K", describe_rows([log])[0][0]["text"])

        upi = self.pay(self.cook, month, "1000", kind="salary", method="upi")["data"]
        self.assertFalse(upi["row"]["payments"][1]["is_advance"])
        self.assertIsNone(upi["expense"]["till"])

    def test_paid_ahead_is_negative_and_validation(self):
        self.set_rate(self.cook, "monthly", "1000", self.past)
        self.pay(self.cook, self.past, "1500")
        self.assertEqual(self.row(self.past, self.cook)["to_pay"], "-500.00")
        res = self.boss.post(f"{BASE}/pay/", {"staff_id": str(self.owner.id), "month": ym(self.past),
                                              "amount": "1", "method": "cash"}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.boss.post(f"{BASE}/pay/", {"staff_id": str(self.cook.id), "month": ym(self.past),
                                              "amount": "0", "method": "cash"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("amount", res.json()["error"]["details"])
        res = self.boss.post(f"{BASE}/pay/", {"staff_id": str(self.cook.id), "month": ym(self.past),
                                              "amount": "10", "method": "card"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_client_uuid_replay(self):
        body = {"staff_id": str(self.cook.id), "month": ym(self.past), "amount": "100", "method": "upi",
                "kind": "salary", "client_uuid": "6f1b4a52-8d4e-4c39-9a3e-1b2c3d4e5f60"}
        self.assertEqual(self.boss.post(f"{BASE}/pay/", body, format="json").status_code, 201)
        again = self.boss.post(f"{BASE}/pay/", body, format="json")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(Expense.objects.filter(tenant=self.tenant, is_salary=True).count(), 1)

    def test_lock_unlock(self):
        self.set_rate(self.cook, "monthly", "15000", self.past)
        res = self.boss.post(f"{BASE}/months/{ym(self.past)}/lock/")
        self.assertEqual(res.status_code, 200, res.content)
        sheet = res.json()["data"]
        self.assertTrue(sheet["locked"])
        self.assertTrue(PayrollMonth.objects.filter(tenant=self.tenant, month=self.past).exists())
        self.assertEqual(self.boss.post(f"{BASE}/months/{ym(self.past)}/lock/").status_code, 409)

        # The snapshot wins over a later rate change; adjustments refused; paying is allowed.
        self.set_rate(self.cook, "monthly", "30000", self.past)
        self.assertEqual(self.row(self.past, self.cook)["earned"], "15000.00")
        res = self.boss.post(f"{BASE}/adjustments/", {"staff_id": str(self.cook.id), "month": ym(self.past),
                                                       "kind": "bonus", "amount": "5", "note": "Late bonus"},
                             format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "month_locked")
        data = self.pay(self.cook, self.past, "15000")["data"]
        self.assertEqual(data["row"]["to_pay"], "0.00")

        res = self.boss.post(f"{BASE}/months/{ym(self.past)}/unlock/", {"reason": "x"}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.boss.post(f"{BASE}/months/{ym(self.past)}/unlock/", {"reason": "Wrong rate"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["data"]["locked"])
        self.assertEqual(self.row(self.past, self.cook)["earned"], "30000.00")
        res = self.boss.post(f"{BASE}/months/{ym(self.past)}/unlock/", {"reason": "Again"}, format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "month_not_locked")
        logs = AuditLog.objects.filter(tenant=self.tenant, action__startswith="payroll.month.")
        self.assertEqual({lg.action for lg in logs}, {"payroll.month.lock", "payroll.month.unlock"})
        for row in describe_rows(list(logs))[0]:
            self.assertIn("salary sheet", row["text"])

    def test_payslip(self):
        self.set_rate(self.cook, "monthly", "15000", self.past)
        self.pay(self.cook, self.past, "5000", kind="advance")
        res = self.boss.get(f"{BASE}/payslip/", {"staff_id": str(self.cook.id), "month": ym(self.past)})
        self.assertEqual(res.status_code, 200, res.content)
        slip = res.json()["data"]
        self.assertEqual(slip["shop_name"], "Mazak Test")
        self.assertEqual(slip["staff"]["name"], "Ramu K")
        self.assertEqual((slip["earned"], slip["paid"], slip["to_pay"]), ("15000.00", "5000.00", "10000.00"))
        self.assertEqual(len(slip["payments"]), 1)
        self.assertFalse(slip["locked"])
        for key in ("month_label", "currency_code", "pay", "basis", "bonus", "deductions", "adjustments",
                    "printed_at", "address"):
            self.assertIn(key, slip)

    def test_expenses_salary_sheet_shows_full_name(self):
        self.set_rate(self.cook, "monthly", "15000", self.this_month)
        res = self.boss.get("/api/v1/expenses/salary-sheet/")
        self.assertEqual(res.status_code, 200)
        cook = next(r for r in res.json()["data"]["rows"] if r["staff"]["id"] == str(self.cook.id))
        self.assertEqual(cook["staff"]["name"], "Ramu K")
        self.assertEqual(cook["monthly_amount"], "15000.00")

    def test_manager_never_sees_payroll_audit_rows(self):
        self.set_rate(self.cook, "monthly", "15000", self.this_month)
        res = self.mgr.get("/api/v1/audit/logs/")
        self.assertEqual(res.status_code, 200)
        self.assertFalse([r for r in res.json()["data"] if str(r.get("action", "")).startswith("payroll.")])


class TenantIsolationTests(PayrollBase):
    slug = "payiso"

    def test_other_shop_cannot_touch(self):
        other = provision_trial_tenant(
            slug="payother", name="Other", owner_email="o@payother.test", password="Owner-pass-123",
            preset="everything",
        )
        other_owner = User.objects.get(tenant=other, email="o@payother.test")
        them = self.client_for(other_owner, slug="payother")
        self.set_rate(self.cook, "monthly", "15000", self.this_month)
        rate = PayRate.objects.get(tenant=self.tenant, user=self.cook)

        res = them.post(f"{BASE}/rates/", {"staff_id": str(self.cook.id), "pay_type": "monthly",
                                           "amount": "1"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(them.delete(f"{BASE}/rates/{rate.id}/").status_code, 404)
        res = them.post(f"{BASE}/pay/", {"staff_id": str(self.cook.id), "month": ym(self.this_month),
                                         "amount": "1", "method": "cash"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(them.get(f"{BASE}/payslip/", {"staff_id": str(self.cook.id)}).status_code, 400)
        rows = them.get(f"{BASE}/sheet/").json()["data"]["rows"]
        self.assertNotIn(str(self.cook.id), [r["staff"]["id"] for r in rows])
        self.boss.post(f"{BASE}/adjustments/", {"staff_id": str(self.cook.id), "month": ym(self.this_month),
                                                 "kind": "bonus", "amount": "5", "note": "Good work"},
                       format="json")
        adj = PayAdjustment.objects.get(tenant=self.tenant)
        self.assertEqual(them.delete(f"{BASE}/adjustments/{adj.id}/").status_code, 404)
        # A token of this shop with the other shop's slug is refused.
        wrong = self.client_for(self.owner, slug="payother")
        self.assertIn(wrong.get(f"{BASE}/sheet/").status_code, (401, 403))
