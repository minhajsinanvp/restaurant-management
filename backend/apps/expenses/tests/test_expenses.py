"""Expenses book — docs/v2/types/expenses.md."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.describe import describe_rows
from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.cashdesk import services as till
from apps.cashdesk.models import CashSession, ZReport
from apps.catalog.models import MenuItem
from apps.core.authentication import issue_token
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, User
from apps.core.plan_modules import (
    ALL_MODULE_KEYS,
    MODULE_BY_KEY,
    PRESETS,
    apply_toggle,
)
from apps.core.services import ensure_platform_tenant, provision_trial_tenant, set_tenant_features
from apps.expenses.models import Expense, ExpenseSettings, ExpenseType, StaffSalary
from apps.expenses.services import shop_today
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import claim_agent_jobs, z_paper_payload

BASE = "/api/v1/expenses"
D = Decimal
EVERYTHING = set(ALL_MODULE_KEYS)


class ExpenseBase(TestCase):
    slug = "exshop"

    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug=self.slug, name="Mazak Test", owner_email=f"owner@{self.slug}.test",
            password="Owner-pass-123", preset="everything",
        )
        self.owner = User.objects.get(tenant=self.tenant, email=f"owner@{self.slug}.test")
        self.manager = self._user("mgr", User.Role.MANAGER)
        self.cashier = self._user("cash1", User.Role.CASHIER)
        self.cashier2 = self._user("cash2", User.Role.CASHIER)
        self.waiter = self._user("wait1", User.Role.WAITER)
        self.kitchen = self._user("kit1", User.Role.KITCHEN)
        self.raju = self._user("raju", User.Role.STAFF)
        self.branch = ensure_default_branch(tenant=self.tenant)
        self.item = MenuItem.objects.for_tenant(self.tenant).filter(is_active=True).first()
        self.boss = self.client_for(self.owner)
        self.mgr = self.client_for(self.manager)
        self.cash = self.client_for(self.cashier)

    def _user(self, login, role):
        return User.objects.create_user(tenant=self.tenant, login_name=login, password="Pass-12345", role=role)

    def client_for(self, user, slug=None):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG=slug or self.slug)
        return c

    def types(self, client=None):
        res = (client or self.boss).get(f"{BASE}/types/")
        self.assertEqual(res.status_code, 200, res.content)
        return {t["name"]: t for t in res.json()["data"]}

    def type_id(self, name):
        return str(ExpenseType.objects.get(tenant=self.tenant, name=name).id)

    def book(self, client=None, *, type_name="Chicken", amount="100.00", method="cash", expect=201, **extra):
        if not ExpenseType.objects.filter(tenant=self.tenant).exists():
            self.types()
        body = {"expense_type_id": self.type_id(type_name), "amount": amount, "method": method, **extra}
        res = (client or self.cash).post(f"{BASE}/", body, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()

    def bill(self, method="cash") -> Invoice:
        inv = create_invoice(tenant=self.tenant, branch=self.branch)
        add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.item, skip_stock_check=True)
        inv.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=inv, method=method, amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv, deduct_stock=False)
        inv.refresh_from_db()
        return inv

    def open_till(self, float_="500.00"):
        res = self.cash.post("/api/v1/cashdesk/sessions/open/", {"opening_float": float_}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        return CashSession.objects.get(tenant=self.tenant, status="open")

    def features(self, keys):
        set_tenant_features(self.tenant, set(keys))
        self.tenant.refresh_from_db()


class ModuleTests(ExpenseBase):
    slug = "exmod"

    def test_catalog_entry(self):
        mod = MODULE_BY_KEY["expenses.book"]
        self.assertEqual((mod.label, mod.area, mod.depends_on), ("Expenses", "business", ("billing.pos",)))
        self.assertIn("expenses.book", PRESETS["everything"])
        for preset in ("basic", "counter", "restaurant"):
            self.assertNotIn("expenses.book", PRESETS[preset])

    def test_new_restaurant_shop_has_it_off(self):
        shop = provision_trial_tenant(
            slug="exoff", name="Off", owner_email="o@exoff.test", password="Owner-pass-123"
        )
        self.assertFalse(shop.has_feature("expenses.book"))
        owner = User.objects.get(tenant=shop, email="o@exoff.test")
        res = self.client_for(owner, slug="exoff").get(f"{BASE}/settings/")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "feature_disabled")
        self.assertEqual(res.json()["error"]["details"]["module"], "expenses.book")

    def test_switch_off_gates_every_route_and_pos_off_takes_it_too(self):
        self.features(apply_toggle(EVERYTHING, "billing.pos", False))
        self.assertFalse(self.tenant.has_feature("expenses.book"))
        for path in ("/", "/settings/", "/types/", "/report/", "/salary-sheet/", "/paid-to/"):
            res = self.boss.get(f"{BASE}{path}")
            self.assertEqual(res.status_code, 403, path)
            self.assertEqual(res.json()["error"]["code"], "feature_disabled", path)

    def test_switch_off_popup_counts_entries(self):
        from apps.core.module_checks import counts_for

        self.book()
        rows = counts_for(self.tenant, ["expenses.book"])
        self.assertEqual(rows, [{"key": "expenses.book", "label": "expense entry", "count": 1}])


class TypeTests(ExpenseBase):
    slug = "extypes"

    def test_defaults_seeded_once_with_malayalam_and_salary_hidden_from_cashier(self):
        owner_view = self.types()
        self.assertEqual(
            list(owner_view),
            ["Chicken", "Beef", "Rice", "Vegetables", "Oil", "Firewood", "Gas", "Salary"],
        )
        self.assertEqual(owner_view["Chicken"]["name_ml"], "ചിക്കൻ")
        self.assertTrue(owner_view["Salary"]["is_salary"])
        self.assertNotIn("Salary", self.types(self.cash))
        self.assertNotIn("Salary", self.types(self.mgr))
        # A hidden default never comes back.
        res = self.mgr.patch(f"{BASE}/types/{owner_view['Gas']['id']}/", {"is_active": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.types()
        self.assertEqual(ExpenseType.objects.filter(tenant=self.tenant, name="Gas").count(), 1)
        self.assertNotIn("Gas", self.types())
        res = self.mgr.get(f"{BASE}/types/?include_inactive=1")
        self.assertIn("Gas", [t["name"] for t in res.json()["data"]])

    def test_create_and_rename_by_manager_audited(self):
        self.types()
        res = self.mgr.post(f"{BASE}/types/", {"name": "Pepsi crates", "name_ml": "പെപ്സി"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["data"]["sort_order"], 90)
        self.assertTrue(AuditLog.objects.filter(tenant=self.tenant, action="expense_type.create").exists())
        dup = self.mgr.post(f"{BASE}/types/", {"name": "pepsi CRATES"}, format="json")
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(dup.json()["error"]["code"], "type_exists")
        tid = res.json()["data"]["id"]
        res = self.mgr.patch(f"{BASE}/types/{tid}/", {"name": "Soft drinks"}, format="json")
        self.assertEqual(res.json()["data"]["name"], "Soft drinks")
        log = AuditLog.objects.get(tenant=self.tenant, action="expense_type.update")
        self.assertEqual(log.payload["after"], {"name": "Soft drinks"})
        # Unchanged PATCH → no second row.
        self.mgr.patch(f"{BASE}/types/{tid}/", {"name": "Soft drinks"}, format="json")
        self.assertEqual(AuditLog.objects.filter(tenant=self.tenant, action="expense_type.update").count(), 1)

    def test_cashier_cannot_change_types_and_manager_cannot_touch_salary_type(self):
        types = self.types()
        res = self.cash.post(f"{BASE}/types/", {"name": "X"}, format="json")
        self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        res = self.mgr.patch(f"{BASE}/types/{types['Salary']['id']}/", {"name": "Wages"}, format="json")
        self.assertEqual(res.status_code, 404)
        res = self.boss.patch(f"{BASE}/types/{types['Salary']['id']}/", {"name": "Wages", "is_salary": False},
                              format="json")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["data"]["is_salary"])

    def test_validation(self):
        self.types()
        self.assertEqual(self.mgr.post(f"{BASE}/types/", {"name": " "}, format="json").json()["error"]["details"],
                         {"name": "name is required"})
        res = self.mgr.post(f"{BASE}/types/", {"name": "x" * 41}, format="json")
        self.assertIn("name", res.json()["error"]["details"])


class BookTests(ExpenseBase):
    slug = "exbook"

    def test_cashier_books_with_running_voucher_numbers_and_shop_currency(self):
        first = self.book(amount="1200.00", paid_to="Rahim Chicken Centre")
        e = first["data"]["expense"]
        self.assertEqual(e["number"], "V-0001")
        self.assertEqual(e["amount"], "1200.00")
        self.assertEqual(e["currency_code"], self.tenant.currency_code)
        self.assertEqual(e["type"]["name_ml"], "ചിക്കൻ")
        self.assertEqual(e["created_by"]["name"], "Cash1")
        self.assertEqual(e["date"], shop_today(self.tenant).isoformat())
        self.assertTrue(e["can_cancel"])
        self.assertIsNone(e["till"])  # no till open
        second = self.book(type_name="Gas", method="upi")["data"]["expense"]
        self.assertEqual(second["number"], "V-0002")
        log = AuditLog.objects.get(tenant=self.tenant, action="expense.create", object_id=e["id"])
        self.assertEqual(log.payload["amount"], "1200.00")
        (plain,), _ = describe_rows([AuditLog.objects.select_related("actor").get(pk=log.pk)])
        self.assertEqual(plain["text"], "paid {m:1200.00} for Chicken to Rahim Chicken Centre")
        self.assertEqual(plain["kind"], "cash_day")

    def test_validation_errors(self):
        self.types()
        cid = self.type_id("Chicken")
        cases = [
            ({"amount": "0"}, "amount"),
            ({"amount": "-5"}, "amount"),
            ({"amount": "1000000.01"}, "amount"),
            ({"amount": "10.005"}, "amount"),
            ({"amount": "abc"}, "amount"),
            ({"method": "card"}, "method"),
            ({"paid_to": "x" * 81}, "paid_to"),
            ({"note": "x" * 201}, "note"),
            ({"staff_id": str(self.raju.id)}, "staff_id"),
            ({"expense_type_id": str(uuid.uuid4())}, "expense_type_id"),
        ]
        for patch, field in cases:
            body = {"expense_type_id": cid, "amount": "10", "method": "cash", **patch}
            res = self.cash.post(f"{BASE}/", body, format="json")
            self.assertEqual(res.status_code, 400, (patch, res.content))
            self.assertIn(field, res.json()["error"]["details"], patch)
        self.assertEqual(Expense.objects.filter(tenant=self.tenant).count(), 0)

    def test_salary_only_owner_needs_staff_and_not_owner(self):
        self.types()
        sid = self.type_id("Salary")
        body = {"expense_type_id": sid, "amount": "5000", "method": "cash", "staff_id": str(self.raju.id)}
        for client in (self.cash, self.mgr):
            res = client.post(f"{BASE}/", body, format="json")
            self.assertEqual(res.status_code, 403)
            self.assertEqual(res.json()["error"]["code"], "salary_forbidden")
        res = self.boss.post(f"{BASE}/", {**body, "staff_id": None}, format="json")
        self.assertIn("staff_id", res.json()["error"]["details"])
        res = self.boss.post(f"{BASE}/", {**body, "staff_id": str(self.owner.id)}, format="json")
        self.assertIn("staff_id", res.json()["error"]["details"])
        res = self.boss.post(f"{BASE}/", {**body, "salary_month": "2020-01"}, format="json")
        self.assertIn("salary_month", res.json()["error"]["details"])
        res = self.boss.post(f"{BASE}/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        e = res.json()["data"]["expense"]
        self.assertEqual(e["staff"]["name"], "Raju")
        self.assertEqual(e["salary_month"], shop_today(self.tenant).strftime("%Y-%m"))
        self.assertEqual(res.json()["data"]["voucher"]["title"], "SALARY VOUCHER")
        log = AuditLog.objects.get(tenant=self.tenant, action="expense.create")
        (plain,), _ = describe_rows([AuditLog.objects.select_related("actor").get(pk=log.pk)])
        self.assertEqual(plain["text"], "paid salary {m:5000.00} to Raju")

    def test_client_uuid_is_idempotent(self):
        key = str(uuid.uuid4())
        first = self.book(client_uuid=key)
        again = self.book(client_uuid=key, expect=200)
        self.assertTrue(again["meta"]["replayed"])
        self.assertEqual(again["data"]["expense"]["id"], first["data"]["expense"]["id"])
        self.assertEqual(Expense.objects.filter(tenant=self.tenant).count(), 1)
        self.assertEqual(AuditLog.objects.filter(tenant=self.tenant, action="expense.create").count(), 1)

    def test_waiter_only_while_waiters_can_bill_and_kitchen_never(self):
        self.types()
        body = {"expense_type_id": self.type_id("Gas"), "amount": "50", "method": "cash"}
        waiter = self.client_for(self.waiter)
        self.assertEqual(waiter.post(f"{BASE}/", body, format="json").status_code, 201)
        self.tenant.waiters_can_bill = False
        self.tenant.save(update_fields=["waiters_can_bill"])
        res = waiter.post(f"{BASE}/", body, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "role_forbidden")
        res = self.client_for(self.kitchen).get(f"{BASE}/settings/")
        self.assertEqual(res.json()["error"]["code"], "role_forbidden")

    def test_settings_payload(self):
        res = self.cash.get(f"{BASE}/settings/")
        data = res.json()["data"]
        self.assertEqual(data["permissions"], {"write": True, "manage": False, "salary": False})
        self.assertFalse(data["voucher_print"])
        self.assertEqual(data["day_close"], {"on": True, "till_open": False, "session_id": None})
        self.assertEqual(data["methods"], ["cash", "upi"])
        self.assertEqual(self.boss.get(f"{BASE}/settings/").json()["data"]["permissions"],
                         {"write": True, "manage": True, "salary": True})


class ListCancelTests(ExpenseBase):
    slug = "exlist"

    def _age(self, expense_id, days):
        Expense.objects.filter(pk=expense_id).update(created_at=timezone.now() - timedelta(days=days))

    def test_who_sees_what(self):
        mine = self.book(amount="100")["data"]["expense"]
        self.book(self.client_for(self.cashier2), amount="40", method="upi")
        salary = self.book(self.boss, type_name="Salary", amount="3000", staff_id=str(self.raju.id))
        old = self.book(amount="7")["data"]["expense"]
        self._age(old["id"], 5)

        res = self.cash.get(f"{BASE}/?from={(shop_today(self.tenant) - timedelta(days=10)).isoformat()}")
        body = res.json()
        self.assertTrue(body["meta"]["clamped"])
        self.assertEqual({e["amount"] for e in body["data"]}, {"100.00", "40.00"})
        self.assertEqual(body["meta"]["totals"]["total"], "140.00")
        self.assertFalse(body["meta"]["totals"]["includes_salary"])
        self.assertEqual(self.cash.get(f"{BASE}/?mine=1").json()["meta"]["totals"]["count"], 1)

        mgr = self.mgr.get(f"{BASE}/?from={(shop_today(self.tenant) - timedelta(days=10)).isoformat()}").json()
        self.assertEqual(mgr["meta"]["totals"]["total"], "147.00")
        self.assertEqual(mgr["meta"]["totals"]["by_method"], {"cash": "107.00", "upi": "40.00"})

        boss = self.boss.get(f"{BASE}/").json()
        self.assertEqual(boss["meta"]["totals"]["total"], "3140.00")
        self.assertTrue(boss["meta"]["totals"]["includes_salary"])

        sid = salary["data"]["expense"]["id"]
        self.assertEqual(self.mgr.get(f"{BASE}/{sid}/").status_code, 404)
        self.assertEqual(self.cash.get(f"{BASE}/{sid}/").status_code, 404)
        self.assertEqual(self.boss.get(f"{BASE}/{sid}/").status_code, 200)
        self.assertEqual(self.cash.get(f"{BASE}/{old['id']}/").status_code, 404)  # outside window
        self.assertEqual(self.cash.get(f"{BASE}/{mine['id']}/").status_code, 200)

    def test_cancel_rules(self):
        mine = self.book(amount="100")["data"]["expense"]
        theirs = self.book(self.client_for(self.cashier2), amount="40")["data"]["expense"]
        res = self.cash.post(f"{BASE}/{mine['id']}/cancel/", {"reason": "x"}, format="json")
        self.assertIn("reason", res.json()["error"]["details"])
        res = self.cash.post(f"{BASE}/{theirs['id']}/cancel/", {"reason": "Wrong amount"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "cancel_forbidden")
        res = self.cash.post(f"{BASE}/{mine['id']}/cancel/", {"reason": "Wrong amount"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual((data["status"], data["cancel_reason"], data["can_cancel"]), ("cancelled", "Wrong amount", False))
        self.assertEqual(data["cancelled_by"]["name"], "Cash1")
        again = self.cash.post(f"{BASE}/{mine['id']}/cancel/", {"reason": "Wrong amount"}, format="json")
        self.assertEqual(again.json()["error"]["code"], "already_cancelled")
        # Manager cancels anyone's.
        res = self.mgr.post(f"{BASE}/{theirs['id']}/cancel/", {"reason": "Duplicate"}, format="json")
        self.assertEqual(res.status_code, 200)
        # Never deleted; struck out of totals, kept in cancelled_*.
        self.assertEqual(Expense.objects.filter(tenant=self.tenant).count(), 2)
        totals = self.mgr.get(f"{BASE}/").json()["meta"]["totals"]
        self.assertEqual((totals["total"], totals["cancelled_count"], totals["cancelled_total"]), ("0.00", 2, "140.00"))
        self.assertEqual(len(self.mgr.get(f"{BASE}/?status=cancelled").json()["data"]), 2)
        log = AuditLog.objects.filter(tenant=self.tenant, action="expense.cancel").first()
        (plain,), _ = describe_rows([AuditLog.objects.select_related("actor").get(pk=log.pk)])
        self.assertIn("cancelled expense V-000", plain["text"])

    def test_paid_to_suggestions(self):
        self.book(paid_to="Rahim Chicken")
        self.book(paid_to="rahim chicken")
        self.book(paid_to="Gas Agency", type_name="Gas")
        self.book(self.boss, type_name="Salary", amount="10", staff_id=str(self.raju.id), paid_to="Secret")
        rows = self.cash.get(f"{BASE}/paid-to/").json()["data"]
        self.assertEqual([(r["name"], r["count"]) for r in rows], [("rahim chicken", 2), ("Gas Agency", 1)])
        rows = self.cash.get(f"{BASE}/paid-to/?q=gas").json()["data"]
        self.assertEqual([r["name"] for r in rows], ["Gas Agency"])
        self.assertIn("Secret", [r["name"] for r in self.boss.get(f"{BASE}/paid-to/").json()["data"]])


class DayCloseTests(ExpenseBase):
    slug = "exday"

    def test_cash_expenses_lower_expected_cash_cancel_puts_it_back(self):
        session = self.open_till("500.00")
        sale = self.bill("cash")
        self.bill("upi")
        self.cash.post("/api/v1/cashdesk/sessions/current/movements/",
                       {"kind": "pay_out", "amount": "30", "reason": "Milk"}, format="json")
        cash_exp = self.book(amount="200.00")["data"]["expense"]
        self.assertEqual(cash_exp["till"]["session_id"], str(session.id))
        upi_exp = self.book(type_name="Gas", amount="100.00", method="upi")["data"]["expense"]
        self.assertIsNone(upi_exp["till"])
        gone = self.book(amount="50.00")["data"]["expense"]
        self.cash.post(f"{BASE}/{gone['id']}/cancel/", {"reason": "Typed twice"}, format="json")

        cash = till.expected_cash(session)
        self.assertEqual(cash["expenses_cash"], "200.00")
        self.assertEqual(cash["pay_outs"], "30.00")
        self.assertEqual(D(cash["expected_cash"]), D("500.00") + sale.total - D("30") - D("200"))

        x = self.boss.get("/api/v1/cashdesk/sessions/current/x-report/").json()["data"]
        self.assertEqual(x["expenses"]["cash"], {"amount": "200.00", "count": 1})
        self.assertEqual(x["expenses"]["upi"], {"amount": "100.00", "count": 1})
        self.assertEqual(x["expenses"]["total"], "300.00")
        self.assertEqual([r["number"] for r in x["expense_rows"]], [cash_exp["number"], upi_exp["number"]])

        # Cancel puts the cash back.
        self.cash.post(f"{BASE}/{cash_exp['id']}/cancel/", {"reason": "Wrong"}, format="json")
        self.assertEqual(till.expected_cash(session)["expenses_cash"], "0.00")
        self.assertEqual(D(till.expected_cash(session)["expected_cash"]), D("500.00") + sale.total - D("30"))

    def test_close_counts_expenses_and_paper_adds_up(self):
        session = self.open_till("500.00")
        sale = self.bill("cash")
        self.book(amount="120.00")
        expected = D("500.00") + sale.total - D("120.00")
        res = self.boss.post("/api/v1/cashdesk/sessions/current/close/",
                             {"counted_cash": str(expected)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        z = ZReport.objects.get(session=session)
        self.assertEqual(z.snapshot["close"]["variance"], "0.00")
        self.assertEqual(z.snapshot["cash"]["expenses_cash"], "120.00")
        self.assertEqual(z.snapshot["cash"]["pay_outs"], "0.00")
        paper = z_paper_payload(z.snapshot)
        self.assertEqual(paper["cash"]["pay_outs"], "120.00")
        self.assertTrue(paper["cash"]["pay_outs_include_expenses"])
        self.assertEqual(paper["cash_movements"][-1]["reason"], "Expense V-0001 Chicken")
        job = PrintJob.objects.filter(tenant=self.tenant, kind="z_report").first()
        if job is not None:  # printed on paper only when a printer is set up
            self.assertEqual(job.payload["cash"]["pay_outs"], "120.00")
        # Opening + sales − pay-outs(paper) = expected on the slip.
        self.assertEqual(D(paper["cash"]["opening_float"]) + D(paper["cash"]["cash_sales"])
                         - D(paper["cash"]["pay_outs"]), D(paper["cash"]["expected_cash"]))

    def test_cashier_cannot_cancel_after_close_owner_can_without_changing_z(self):
        session = self.open_till("500.00")
        exp = self.book(amount="80.00")["data"]["expense"]
        till.close_session(tenant=self.tenant, session=session, user=self.owner,
                           counted_cash=D("420.00"), variance_approver=self.owner)
        res = self.cash.post(f"{BASE}/{exp['id']}/cancel/", {"reason": "Wrong"}, format="json")
        self.assertEqual(res.json()["error"]["code"], "cancel_forbidden")
        before = ZReport.objects.get(session=session).snapshot
        res = self.boss.post(f"{BASE}/{exp['id']}/cancel/", {"reason": "Wrong"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(ZReport.objects.get(session=session).snapshot, before)

    def test_no_link_without_till_or_with_day_close_off(self):
        e = self.book()["data"]["expense"]
        self.assertIsNone(e["till"])
        self.features(apply_toggle(EVERYTHING, "billing.day_close", False))
        session = CashSession.objects.create(
            tenant=self.tenant, branch=self.branch, business_date=shop_today(self.tenant),
            opened_by=self.owner, opened_at=timezone.now(), opening_float=D("0"),
        )
        e = self.book()["data"]["expense"]
        self.assertIsNone(e["till"])
        self.assertEqual(till.expected_cash(session)["expenses_cash"], "0.00")


class ReportTests(ExpenseBase):
    slug = "exrep"

    def test_report_math_matches_reports_net_sales(self):
        a = self.bill("cash")
        b = self.bill("upi")
        self.book(amount="300.00", paid_to="Rahim")
        self.book(type_name="Chicken", amount="200.00", method="upi", paid_to="rahim")
        self.book(type_name="Gas", amount="150.00")
        gone = self.book(type_name="Gas", amount="999.00")["data"]["expense"]
        self.mgr.post(f"{BASE}/{gone['id']}/cancel/", {"reason": "Wrong"}, format="json")
        self.book(self.boss, type_name="Salary", amount="1000.00", staff_id=str(self.raju.id))

        day = self.boss.get("/api/v1/reporting/day/").json()["data"]
        rep = self.boss.get(f"{BASE}/report/").json()["data"]
        self.assertEqual(rep["sales"]["net_sales_total"], day["net_sales_total"])
        self.assertEqual(D(rep["sales"]["net_sales_total"]), a.total + b.total)
        self.assertEqual(rep["total"], "1650.00")
        self.assertEqual(rep["count"], 4)
        self.assertEqual((rep["cancelled_count"], rep["cancelled_total"]), (1, "999.00"))
        self.assertEqual(rep["by_method"], {"cash": "1450.00", "upi": "200.00"})
        self.assertEqual([(t["name"], t["total"]) for t in rep["by_type"]],
                         [("Salary", "1000.00"), ("Chicken", "500.00"), ("Gas", "150.00")])
        # One row per name whatever the capitals, shown as last typed.
        self.assertEqual(rep["by_paid_to"][0], {"paid_to": "rahim", "count": 2, "total": "500.00"})
        self.assertEqual(rep["by_paid_to"][-1]["paid_to"], "")
        self.assertEqual(D(rep["left"]), a.total + b.total - D("1650.00"))
        self.assertEqual(rep["by_day"][-1]["total"], "1650.00")
        # Day report block (owner sees salary).
        self.assertEqual(day["expenses"]["total"], "1650.00")
        self.assertTrue(day["expenses"]["includes_salary"])

        mgr = self.mgr.get(f"{BASE}/report/").json()["data"]
        self.assertFalse(mgr["includes_salary"])
        self.assertEqual(mgr["total"], "650.00")
        self.assertNotIn("Salary", [t["name"] for t in mgr["by_type"]])
        self.assertEqual(self.mgr.get("/api/v1/reporting/day/").json()["data"]["expenses"]["total"], "650.00")
        self.assertEqual(self.cash.get(f"{BASE}/report/").json()["error"]["code"], "role_forbidden")

    def test_csv(self):
        self.book(amount="300.00", paid_to="=cmd")
        res = self.boss.get(f"{BASE}/report/?format=csv", HTTP_ACCEPT="text/csv")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res["Content-Type"].startswith("text/csv"))
        self.assertIn("attachment; filename=\"expenses-", res["Content-Disposition"])
        text = res.content.decode("utf-8")
        self.assertTrue(text.startswith("﻿Date,Time,Voucher"))
        self.assertIn("V-0001,Chicken,ചിക്കൻ,300.00", text)
        self.assertIn("'=cmd", text)

    def test_day_report_has_no_expenses_while_module_off(self):
        self.features(apply_toggle(EVERYTHING, "expenses.book", False))
        day = self.boss.get("/api/v1/reporting/day/").json()["data"]
        self.assertNotIn("expenses", day)

    def test_bad_range(self):
        res = self.boss.get(f"{BASE}/report/?from=2026-01-01&to=2026-12-31")
        self.assertEqual(res.status_code, 400)


class SalarySheetTests(ExpenseBase):
    slug = "exsal"

    def test_sheet_math_and_audit(self):
        anil = self._user("anil", User.Role.CASHIER)
        res = self.boss.put(f"{BASE}/salary-sheet/{self.raju.id}/", {"monthly_amount": "12000"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["monthly_amount"], "12000.00")
        log = AuditLog.objects.get(tenant=self.tenant, action="staff.salary_set")
        self.assertEqual((log.payload["before"], log.payload["after"]), (None, "12000.00"))
        (plain,), _ = describe_rows([AuditLog.objects.select_related("actor").get(pk=log.pk)])
        self.assertEqual(plain["text"], "set Raju's monthly salary to {m:12000.00}")
        self.boss.put(f"{BASE}/salary-sheet/{self.raju.id}/", {"monthly_amount": "12000.00"}, format="json")
        self.assertEqual(AuditLog.objects.filter(tenant=self.tenant, action="staff.salary_set").count(), 1)

        self.book(self.boss, type_name="Salary", amount="2000", staff_id=str(self.raju.id))  # advance
        self.book(self.boss, type_name="Salary", amount="3000", staff_id=str(self.raju.id), method="upi")
        gone = self.book(self.boss, type_name="Salary", amount="999", staff_id=str(self.raju.id))["data"]["expense"]
        self.boss.post(f"{BASE}/{gone['id']}/cancel/", {"reason": "Wrong"}, format="json")
        self.book(self.boss, type_name="Salary", amount="1500", staff_id=str(anil.id))
        anil.is_active = False
        anil.save(update_fields=["is_active"])
        last_month = (shop_today(self.tenant).replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        self.book(self.boss, type_name="Salary", amount="700", staff_id=str(self.raju.id), salary_month=last_month)

        sheet = self.boss.get(f"{BASE}/salary-sheet/").json()["data"]
        rows = {r["staff"]["name"]: r for r in sheet["rows"]}
        self.assertNotIn(self.owner.login_name.capitalize(), rows)
        self.assertEqual(rows["Raju"]["paid"], "5000.00")
        self.assertEqual(rows["Raju"]["payments"], 2)
        self.assertEqual(rows["Raju"]["balance"], "7000.00")
        self.assertEqual((rows["Anil"]["monthly_amount"], rows["Anil"]["paid"], rows["Anil"]["balance"]),
                         (None, "1500.00", None))
        self.assertFalse(rows["Anil"]["staff"]["is_active"])
        self.assertEqual(rows["Cash1"]["paid"], "0.00")  # active staff listed with nothing paid
        self.assertEqual(sheet["totals"], {"monthly": "12000.00", "paid": "6500.00", "balance": "7000.00"})
        prev = self.boss.get(f"{BASE}/salary-sheet/?month={last_month}").json()["data"]
        self.assertEqual({r["staff"]["name"]: r["paid"] for r in prev["rows"]}["Raju"], "700.00")

        res = self.boss.put(f"{BASE}/salary-sheet/{self.raju.id}/", {"monthly_amount": None}, format="json")
        self.assertIsNone(res.json()["data"]["monthly_amount"])
        self.assertFalse(StaffSalary.objects.filter(tenant=self.tenant).exists())

    def test_manager_sees_no_salary_rows_in_audit_log(self):
        self.boss.put(f"{BASE}/salary-sheet/{self.raju.id}/", {"monthly_amount": "9000"}, format="json")
        self.book(self.boss, type_name="Salary", amount="2000", staff_id=str(self.raju.id))
        self.book(amount="50")
        mgr = {r["action"] for r in self.mgr.get("/api/v1/audit/logs/?kind=staff").json()["data"]}
        boss = {r["action"] for r in self.boss.get("/api/v1/audit/logs/?kind=staff").json()["data"]}
        self.assertNotIn("staff.salary_set", mgr)
        self.assertIn("staff.salary_set", boss)
        mgr_rows = self.mgr.get("/api/v1/audit/logs/?action=expense.create").json()["data"]
        self.assertEqual(len(mgr_rows), 1)
        self.assertEqual(len(self.boss.get("/api/v1/audit/logs/?action=expense.create").json()["data"]), 2)

    def test_owner_only_and_validation(self):
        self.assertEqual(self.mgr.get(f"{BASE}/salary-sheet/").json()["error"]["code"], "role_forbidden")
        self.assertEqual(
            self.mgr.put(f"{BASE}/salary-sheet/{self.raju.id}/", {"monthly_amount": "1"}, format="json").status_code,
            403,
        )
        res = self.boss.put(f"{BASE}/salary-sheet/{self.raju.id}/", {"monthly_amount": "-1"}, format="json")
        self.assertIn("monthly_amount", res.json()["error"]["details"])
        res = self.boss.put(f"{BASE}/salary-sheet/{self.owner.id}/", {"monthly_amount": "1"}, format="json")
        self.assertIn("staff_id", res.json()["error"]["details"])
        res = self.boss.get(f"{BASE}/salary-sheet/?month=nope")
        self.assertIn("month", res.json()["error"]["details"])


class VoucherPrintTests(ExpenseBase):
    slug = "exvouch"

    def agent(self, version, agent_id="counter"):
        return PrintAgent.objects.create(
            tenant=self.tenant, agent_id=agent_id, agent_version=version, last_seen=timezone.now()
        )

    def switch(self, on=True):
        ExpenseSettings.objects.update_or_create(tenant=self.tenant, defaults={"voucher_print": on})

    def test_switch_off_prints_nothing(self):
        self.agent("1.2.8")
        out = self.book()["data"]
        self.assertEqual(out["voucher_print"]["status"], "off")
        self.assertEqual(out["voucher"]["title"], "EXPENSE VOUCHER")
        self.assertFalse(PrintJob.objects.filter(tenant=self.tenant, kind="expense_voucher").exists())

    def test_browser_fallbacks(self):
        self.switch()
        out = self.book(paid_to="Rahim")["data"]
        self.assertEqual(out["voucher_print"], {"status": "browser", "reason": "no_bill_printer", "job_id": None,
                                                "min_print_app": "1.2.8"})
        voucher = out["voucher"]
        self.assertEqual(voucher["number"], "V-0001")
        self.assertEqual(voucher["type"], "CHICKEN")
        self.assertIn({"label": "Paid to", "value": "Rahim"}, voucher["rows"])
        self.assertEqual(voucher["footer"][-1], "Received: ________________")
        self.agent("1.2.5")
        self.assertEqual(self.book()["data"]["voucher_print"]["reason"], "print_app_too_old")
        self.features(apply_toggle(EVERYTHING, "hardware.print", False))
        self.assertEqual(self.book()["data"]["voucher_print"]["reason"], "printers_off")
        self.assertFalse(PrintJob.objects.filter(tenant=self.tenant).exists())

    def test_queued_for_new_print_app_only_claimed_by_kinds(self):
        self.switch()
        old = self.agent("1.2.7", agent_id="old")
        new = self.agent("1.2.8", agent_id="new")
        out = self.book(amount="1200")["data"]
        self.assertEqual(out["voucher_print"]["status"], "queued")
        job = PrintJob.objects.get(tenant=self.tenant, kind="expense_voucher")
        self.assertEqual(str(job.id), out["voucher_print"]["job_id"])
        self.assertEqual(job.payload["amount"], "1200.00")
        self.assertNotIn("copies", job.payload)
        # 1.2.7 polls with its own kinds and never gets it; legacy polls neither.
        self.assertEqual(claim_agent_jobs(tenant=self.tenant, agent=old,
                                          kinds=["bill", "kot", "kot_move", "credit_note", "z_report"]), [])
        self.assertEqual(claim_agent_jobs(tenant=self.tenant, agent=None), [])
        got = claim_agent_jobs(tenant=self.tenant, agent=new, kinds=["bill", "expense_voucher"])
        self.assertEqual([j.id for j in got], [job.id])

    def test_reprint_needs_no_switch_and_marks_copy(self):
        self.agent("1.3.0")
        e = self.book()["data"]["expense"]
        res = self.cash.post(f"{BASE}/{e['id']}/print/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["data"]["voucher_print"]["status"], "queued")
        self.assertTrue(res.json()["data"]["voucher"]["is_copy"])
        self.assertTrue(PrintJob.objects.get(tenant=self.tenant, kind="expense_voucher").payload["is_copy"])
        res = self.cash.get(f"{BASE}/{e['id']}/voucher/")
        self.assertEqual(res.json()["data"]["number"], "V-0001")

    def test_managed_routing_without_bill_printer(self):
        from apps.printjobs.models import BranchPrintSettings

        self.switch()
        self.agent("1.2.8")
        BranchPrintSettings.objects.update_or_create(
            tenant=self.tenant, branch=self.branch, defaults={"routing_managed": True}
        )
        self.assertEqual(self.book()["data"]["voucher_print"]["reason"], "no_bill_printer")


class OpsSwitchTests(ExpenseBase):
    slug = "exops"

    def setUp(self):
        super().setUp()
        ops = User.objects.create_superuser(
            email="ops@exops.test", password="ops-pass-12345", tenant=ensure_platform_tenant(),
            login_name="opsexp",
        )
        self.ops = APIClient()
        self.ops.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=ops).key}")
        self.url = f"/api/v1/ops/tenants/{self.tenant.id}/expenses/"

    def test_superadmin_switch_audited(self):
        self.assertEqual(self.ops.get(self.url).json()["data"], {"expense_voucher_print": False})
        res = self.ops.patch(self.url, {"expense_voucher_print": True}, format="json")
        self.assertEqual(res.json()["data"], {"expense_voucher_print": True})
        log = AuditLog.objects.get(tenant=self.tenant, action="tenant.settings.update")
        self.assertEqual(log.payload["after"], {"expense_voucher_print": True})
        (plain,), _ = describe_rows([AuditLog.objects.select_related("actor").get(pk=log.pk)])
        self.assertEqual(plain["text"], "turned on expense voucher printing")
        self.ops.patch(self.url, {"expense_voucher_print": True}, format="json")
        self.assertEqual(AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update").count(), 1)
        self.assertEqual(self.ops.patch(self.url, {"expense_voucher_print": "yes"}, format="json").status_code, 400)
        self.assertTrue(self.cash.get(f"{BASE}/settings/").json()["data"]["voucher_print"])

    def test_shop_users_cannot(self):
        self.assertEqual(self.boss.get(self.url).status_code, 403)
        self.assertEqual(self.boss.patch(self.url, {"expense_voucher_print": True}, format="json").status_code, 403)


class TenantIsolationTests(ExpenseBase):
    slug = "exiso"

    def test_other_shop_cannot_read_or_touch(self):
        exp = self.book()["data"]["expense"]
        other = provision_trial_tenant(
            slug="exother", name="Other", owner_email="o@exother.test", password="Owner-pass-123",
            preset="everything",
        )
        other_owner = User.objects.get(tenant=other, email="o@exother.test")
        theirs = self.client_for(other_owner, slug="exother")
        # Own token, own shop: the id of shop A is simply not there.
        self.assertEqual(theirs.get(f"{BASE}/{exp['id']}/").status_code, 404)
        self.assertEqual(
            theirs.post(f"{BASE}/{exp['id']}/cancel/", {"reason": "Not mine"}, format="json").status_code, 404
        )
        self.assertEqual(theirs.get(f"{BASE}/{exp['id']}/voucher/").status_code, 404)
        self.assertEqual(theirs.get(f"{BASE}/").json()["meta"]["totals"]["count"], 0)
        tid = self.type_id("Chicken")
        self.assertEqual(theirs.patch(f"{BASE}/types/{tid}/", {"name": "Hack"}, format="json").status_code, 404)
        self.assertEqual(
            theirs.post(f"{BASE}/", {"expense_type_id": tid, "amount": "5", "method": "cash"},
                        format="json").status_code,
            400,
        )
        self.assertEqual(
            theirs.put(f"{BASE}/salary-sheet/{self.raju.id}/", {"monthly_amount": "1"}, format="json").status_code,
            404,
        )
        sheet = theirs.get(f"{BASE}/salary-sheet/").json()["data"]
        self.assertNotIn("Raju", [r["staff"]["name"] for r in sheet["rows"]])
        # Shop A's token sent to shop B.
        res = self.client_for(self.owner, slug="exother").get(f"{BASE}/")
        self.assertEqual(res.json()["error"]["code"], "tenant_mismatch")
        # A salary voucher for another shop's staff member.
        self.assertIn(
            "staff_id",
            theirs.post(
                f"{BASE}/",
                {"expense_type_id": str(ExpenseType.objects.get(tenant=other, is_salary=True).id),
                 "amount": "5", "method": "cash", "staff_id": str(self.raju.id)},
                format="json",
            ).json()["error"]["details"],
        )

    def test_branch_scoping_for_cashier(self):
        self.book()
        second = Branch.objects.create(tenant=self.tenant, code="b2", name="Second")
        res = self.cash.get(f"{BASE}/", HTTP_X_BRANCH_ID=str(second.id))
        self.assertEqual(res.json()["meta"]["totals"]["count"], 0)
        self.assertEqual(self.mgr.get(f"{BASE}/").json()["meta"]["totals"]["count"], 1)
