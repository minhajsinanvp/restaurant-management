"""Complimentary (NC) and item discounts — docs/v2/types/line-discounts.md.

Item endpoint ``POST /orders/lines/<id>/discount/``, whole bill ``POST
/billing/invoices/<id>/no-charge/``, receipt payload, credit notes, day-close summary.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, InvoiceLine
from apps.billing.services import (
    close_invoice,
    discard_open_invoice,
    record_payment,
    set_invoice_pricing,
)
from apps.cashdesk import selectors as cash_selectors
from apps.catalog.models import MenuItem
from apps.catalog.services import create_menu_item
from apps.core.approvals import Approval, issue_approval, set_manager_pin
from apps.core.authentication import issue_token
from apps.core.branch_services import ensure_default_branch
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.models import OrderLine
from apps.orders.services import (
    add_order_line,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    set_line_quantity,
    void_order_line,
)
from apps.orders.table_moves import move_order_lines
from apps.tables.services import create_table

D = Decimal


class _Shop(TestCase):
    slug = "ldcafe"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug, name="LD Cafe", owner_email=f"owner@{cls.slug}.test", password="Owner-pass-123"
        )
        cls.other = provision_trial_tenant(
            slug=f"{cls.slug}2", name="Other", owner_email=f"owner@{cls.slug}2.test", password="Owner-pass-123"
        )
        cls.branch = ensure_default_branch(tenant=cls.tenant)
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        set_manager_pin(user=cls.owner, pin="1357")
        cls.other_owner = User.objects.get(email=f"owner@{cls.slug}2.test")
        cls.cashier = User.objects.create_user(
            tenant=cls.tenant, login_name="ldcash", password="Cash-pass-123", role=User.Role.CASHIER
        )
        cls.waiter = User.objects.create_user(
            tenant=cls.tenant, login_name="ldwait", password="Wait-pass-123", role=User.Role.WAITER
        )
        cls.cook = User.objects.create_user(
            tenant=cls.tenant, login_name="ldcook", password="Cook-pass-123", role=User.Role.KITCHEN
        )
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")  # 220 @ 5 %
        cls.peanuts = create_menu_item(  # 80 @ the shop's default 5 %
            tenant=cls.tenant, category=cls.biryani.category, name="Peanut Masala", base_price=D("80.00")
        )

    def setUp(self):
        cache.clear()
        self.boss = self._client(self.owner)
        self.cash = self._client(self.cashier)

    # --- helpers -------------------------------------------------------------------

    def _client(self, user, slug=None):
        c = APIClient()
        c.credentials(
            HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG=slug or self.slug
        )
        return c

    def _order(self, *items, fire=True, table=None):
        order = create_order(tenant=self.tenant, table=table, table_label="" if table else "T1", branch=self.branch)
        lines = [
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=D("1"))
            for item in (items or (self.biryani,))
        ]
        if fire:
            send_to_kitchen(tenant=self.tenant, order=order)
        for line in lines:
            line.refresh_from_db()
        order.refresh_from_db()
        return order, lines

    def _token(self, action, requested_by=None, **binding):
        return issue_approval(
            tenant=self.tenant, approver=self.owner, action=action,
            requested_by=requested_by or self.cashier, **binding,
        )

    def _disc(self, line, kind, value=None, reason="Regular", client=None, token=None, **extra):
        body = {"discount_type": kind}
        if value is not None:
            body["discount_value"] = value
        if reason is not None:
            body["reason"] = reason
        headers = dict(extra)
        if token:
            headers["HTTP_X_MANAGER_APPROVAL"] = token
        return (client or self.boss).post(
            f"/api/v1/orders/lines/{line.id}/discount/", body, format="json", **headers
        )

    def _bill(self, order, **kwargs) -> Invoice:
        create_invoice_from_order(tenant=self.tenant, order=order, **kwargs)
        order.refresh_from_db()
        return Invoice.objects.get(pk=order.invoice_id)

    def _audits(self, action="order.line.discount"):
        return list(AuditLog.objects.filter(tenant=self.tenant, action=action).order_by("created_at"))

    def _api_line(self, res, line):
        self.assertEqual(res.status_code, 200, res.content)
        return next(x for x in res.json()["data"]["lines"] if x["id"] == str(line.id))


class ItemDiscountTests(_Shop):
    def test_percent_fixed_nc_none(self):
        _, (line,) = self._order()
        row = self._api_line(self._disc(line, "percent", "10"), line)
        self.assertEqual(
            (row["discount_type"], row["discount_value"], row["discount_amount"], row["discount_reason"]),
            ("percent", "10.00", "22.00", "Regular"),
        )
        row = self._api_line(self._disc(line, "fixed", "500"), line)  # capped at the line value
        self.assertEqual((row["discount_value"], row["discount_amount"]), ("500.00", "220.00"))
        row = self._api_line(self._disc(line, "nc", "5", reason="Staff meal"), line)
        self.assertEqual((row["discount_type"], row["discount_value"], row["discount_amount"]),
                         ("nc", "100.00", "220.00"))
        row = self._api_line(self._disc(line, "none", reason=None, client=self.cash), line)  # free
        self.assertEqual(
            (row["discount_type"], row["discount_value"], row["discount_amount"], row["discount_reason"]),
            ("none", "0.00", "0.00", ""),
        )
        logs = self._audits()
        self.assertEqual(len(logs), 4)
        first, last = logs[0].payload, logs[-1].payload
        self.assertEqual(first["before"], {"type": "none", "value": "0.00", "amount": "0.00"})
        self.assertEqual(first["after"], {"type": "percent", "value": "10.00", "amount": "22.00"})
        self.assertEqual(first["approved_by"], str(self.owner.id))  # owner self-approves
        self.assertEqual(first["order_id"], str(line.order_id))
        self.assertEqual(first["invoice_id"], "")
        self.assertEqual((first["name"], first["quantity"], first["reason"]), (line.name_snapshot, "1", "Regular"))
        self.assertEqual(logs[2].payload["reason"], "Staff meal")
        self.assertEqual(last["approved_by"], "")  # removal is free
        self.assertEqual(logs[0].actor, self.owner)

    def test_validation(self):
        _, (line,) = self._order()
        cases = [
            ({"discount_type": "percent", "discount_value": "0", "reason": "Regular"}, "discount_value"),
            ({"discount_type": "percent", "discount_value": "101", "reason": "Regular"}, "discount_value"),
            ({"discount_type": "fixed", "discount_value": "-5", "reason": "Regular"}, "discount_value"),
            ({"discount_type": "fixed", "discount_value": "abc", "reason": "Regular"}, "discount_value"),
            ({"discount_type": "fixed", "reason": "Regular"}, "discount_value"),
            ({"discount_type": "percent", "discount_value": "10", "reason": "ab"}, "reason"),
            ({"discount_type": "nc"}, "reason"),
            ({"discount_type": "half"}, "discount_type"),
        ]
        for body, field in cases:
            with self.subTest(body=body):
                res = self.boss.post(f"/api/v1/orders/lines/{line.id}/discount/", body, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                err = res.json()["error"]
                self.assertEqual(err["code"], "validation_error")
                self.assertIn(field, err["details"])
                self.assertTrue(err["message"])
        res = self.boss.post(f"/api/v1/orders/lines/{line.id}/discount/", {}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        line.refresh_from_db()
        self.assertEqual(line.discount_type, "none")
        self.assertEqual(self._audits(), [])

    def test_cashier_needs_bound_approval_and_missing_one_rolls_back(self):
        _, (line,) = self._order()
        res = self._disc(line, "percent", "10", client=self.cash)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        line.refresh_from_db()
        self.assertEqual((line.discount_type, line.discount_amount), ("none", D("0.00")))
        self.assertEqual(self._audits(), [])
        bad = [
            self._token(Approval.DISCOUNT, object_id=str(line.id), amount=D("5"), amount_unit="percent"),
            self._token(Approval.DISCOUNT, object_id=str(line.id), amount=D("10"), amount_unit="money"),
            self._token(Approval.DISCOUNT),  # unbound
            self._token(Approval.NO_CHARGE, object_id=str(line.id)),
        ]
        for token in bad:
            with self.subTest(token=token[:12]):
                res = self._disc(line, "percent", "10", client=self.cash, token=token)
                self.assertEqual(res.status_code, 403, res.content)
        ok = self._token(Approval.DISCOUNT, object_type="OrderLine", object_id=str(line.id),
                         amount=D("10"), amount_unit="percent")
        row = self._api_line(self._disc(line, "percent", "10", client=self.cash, token=ok), line)
        self.assertEqual(row["discount_amount"], "22.00")
        (log,) = self._audits()
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))
        self.assertEqual(log.actor, self.cashier)
        # single-use
        self.assertEqual(self._disc(line, "percent", "20", client=self.cash, token=ok).status_code, 403)

    def test_free_and_paid_changes(self):
        _, (line,) = self._order()
        self._api_line(self._disc(line, "percent", "10"), line)
        # lowering within the same kind and reason-only edits are free
        self._api_line(self._disc(line, "percent", "5", client=self.cash), line)
        self._api_line(self._disc(line, "percent", "5", reason="Birthday", client=self.cash), line)
        # raising needs approval for the new value
        self.assertEqual(self._disc(line, "percent", "15", client=self.cash).status_code, 403)
        tok = self._token(Approval.DISCOUNT, object_id=str(line.id), amount=D("15"), amount_unit="percent")
        self._api_line(self._disc(line, "percent", "15", client=self.cash, token=tok), line)
        # switching kind (percent → fixed) needs a money approval
        self.assertEqual(self._disc(line, "fixed", "10", client=self.cash).status_code, 403)
        tok = self._token(Approval.DISCOUNT, object_id=str(line.id), amount=D("10"), amount_unit="money")
        row = self._api_line(self._disc(line, "fixed", "10", client=self.cash, token=tok), line)
        self.assertEqual(row["discount_amount"], "10.00")
        # → nc needs no_charge; nc reason edit is free
        self.assertEqual(self._disc(line, "nc", reason="Kitchen error", client=self.cash).status_code, 403)
        tok = self._token(Approval.NO_CHARGE, object_id=str(line.id))
        self._api_line(self._disc(line, "nc", reason="Kitchen error", client=self.cash, token=tok), line)
        self._api_line(self._disc(line, "nc", reason="Guest complaint", client=self.cash), line)
        approvals = [log.payload["approved_by"] for log in self._audits()]
        self.assertEqual(approvals, [str(self.owner.id), "", "", str(self.owner.id), str(self.owner.id),
                                     str(self.owner.id), ""])
        # no change → 200, no audit
        before = len(self._audits())
        self._api_line(self._disc(line, "nc", reason="Guest complaint", client=self.cash), line)
        self.assertEqual(len(self._audits()), before)

    def test_token_for_another_line_is_rejected_and_not_used_up(self):
        _, (a, b) = self._order(self.biryani, self.peanuts)
        tok = self._token(Approval.NO_CHARGE, object_id=str(b.id))
        res = self._disc(a, "nc", reason="Staff meal", client=self.cash, token=tok)
        self.assertEqual(res.status_code, 403)
        self.assertIn("different item", res.json()["error"]["message"])
        self._api_line(self._disc(b, "nc", reason="Staff meal", client=self.cash, token=tok), b)

    def test_roles_and_tenant_isolation(self):
        _, (line,) = self._order()
        res = self._disc(line, "nc", reason="Staff meal", client=self._client(self.cook))
        self.assertEqual(res.status_code, 403)
        self.tenant.waiters_can_bill = False
        self.tenant.save(update_fields=["waiters_can_bill"])
        res = self._disc(line, "nc", reason="Staff meal", client=self._client(self.waiter))
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "bill_forbidden")
        self.tenant.waiters_can_bill = True
        self.tenant.save(update_fields=["waiters_can_bill"])
        res = self._disc(line, "nc", reason="Staff meal", client=self._client(self.waiter))
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        # another shop's owner on their own shop → 404; with this shop's slug → denied
        other = self._client(self.other_owner, slug=f"{self.slug}2")
        self.assertEqual(self._disc(line, "nc", reason="Staff meal", client=other).status_code, 404)
        cross = self._client(self.other_owner, slug=self.slug)
        self.assertIn(self._disc(line, "nc", reason="Staff meal", client=cross).status_code, (403, 404))
        line.refresh_from_db()
        self.assertEqual(line.discount_type, "none")

    def test_void_line_and_closed_bill_are_refused(self):
        order, (a, b) = self._order(self.biryani, self.peanuts, fire=False)
        void_order_line(tenant=self.tenant, line=b, reason="Wrong item")
        res = self._disc(b, "nc", reason="Staff meal")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        inv = self._bill(order)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        res = self._disc(a, "nc", reason="Staff meal")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "invoice_closed")
        inv.refresh_from_db()
        self.assertEqual(inv.lines.get().discount_type, "none")

    def test_open_bill_is_mirrored_and_recalculated(self):
        order, (a, b) = self._order(self.biryani, self.peanuts)
        inv = self._bill(order)
        self.assertEqual(inv.total, D("315.00"))  # 231 + 84
        inv_a = inv.lines.get(order_line=a)
        self.assertEqual(inv.lines.get(order_line=b).menu_item_id, self.peanuts.id)
        self._api_line(self._disc(a, "nc", reason="Staff meal"), a)
        inv.refresh_from_db()
        inv_a.refresh_from_db()
        self.assertEqual((inv_a.discount_type, inv_a.discount_amount, inv_a.taxable_value, inv_a.line_tax),
                         ("nc", D("220.00"), D("0.00"), D("0.00")))
        self.assertEqual((inv.subtotal, inv.no_charge_amount, inv.line_discount_amount), (D("300.00"), D("220.00"), D("0.00")))
        self.assertEqual(inv.total, D("84.00"))
        (log,) = self._audits()
        self.assertEqual(log.payload["invoice_id"], str(inv.id))
        # bill discount now works on the nets (80) — 10 % = 8
        set_invoice_pricing(tenant=self.tenant, invoice=inv, discount_type="percent", discount_value=D("10"))
        inv.refresh_from_db()
        self.assertEqual(inv.discount_amount, D("8.00"))
        self.assertEqual(inv.total, D("76.00"))  # 72 + 1.80 + 1.80 = 75.60 → 76
        self._api_line(self._disc(b, "percent", "50"), b)
        inv.refresh_from_db()
        self.assertEqual((inv.line_discount_amount, inv.discount_amount), (D("40.00"), D("4.00")))
        api = self.boss.get(f"/api/v1/billing/invoices/{inv.id}/").json()["data"]
        self.assertEqual((api["line_discount_amount"], api["no_charge_amount"], api["is_no_charge"]),
                         ("40.00", "220.00", False))
        row = next(x for x in api["lines"] if x["order_line"] == str(b.id))
        self.assertEqual((row["discount_type"], row["discount_value"], row["discount_amount"]),
                         ("percent", "50.00", "40.00"))

    def test_total_below_paid_is_refused(self):
        order, (a, b) = self._order(self.biryani, self.peanuts)
        inv = self._bill(order)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=D("200.00"))
        res = self._disc(a, "nc", reason="Staff meal")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assertIn("Remove payments first", res.json()["error"]["message"])
        a.refresh_from_db()
        inv.refresh_from_db()
        self.assertEqual((a.discount_type, inv.total), ("none", D("315.00")))
        self.assertEqual(inv.lines.get(order_line=a).discount_type, "none")
        self.assertEqual(self._audits(), [])

    def test_quantity_change_recomputes_percent_and_caps_fixed(self):
        _, (a, b) = self._order(self.biryani, self.peanuts, fire=False)
        self._api_line(self._disc(a, "percent", "10"), a)
        self._api_line(self._disc(b, "fixed", "100"), b)  # 80 line → 80 off
        set_line_quantity(tenant=self.tenant, line=a, quantity=D("3"))
        set_line_quantity(tenant=self.tenant, line=b, quantity=D("2"))
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(a.discount_amount, D("66.00"))
        self.assertEqual(b.discount_amount, D("100.00"))
        set_line_quantity(tenant=self.tenant, line=b, quantity=D("1"))
        b.refresh_from_db()
        self.assertEqual(b.discount_amount, D("80.00"))
        res = self.boss.post(f"/api/v1/orders/lines/{a.id}/quantity/", {"quantity": "2"}, format="json")
        self.assertEqual(self._api_line(res, a)["discount_amount"], "44.00")

    def test_move_lines_split_bill_discard_and_rebill_carry_the_adjustment(self):
        t7 = create_table(tenant=self.tenant, code="LD7")
        order, (a, b) = self._order(self.biryani, self.peanuts)
        self._api_line(self._disc(a, "percent", "10"), a)
        self._api_line(self._disc(b, "nc", reason="Owner's guest"), b)
        _, target = move_order_lines(tenant=self.tenant, source=order, line_ids=[b.id], to_table=t7)
        b.refresh_from_db()
        self.assertEqual((b.order_id, b.discount_type, b.discount_amount), (target.id, "nc", D("80.00")))
        # split bill: only line a on this bill
        inv = self._bill(order, line_ids=[a.id])
        ln = inv.lines.get()
        self.assertEqual((ln.order_line_id, ln.discount_type, ln.discount_value, ln.discount_reason, ln.discount_amount),
                         (a.id, "percent", D("10.00"), "Regular", D("22.00")))
        self.assertEqual(inv.total, D("208.00"))  # 198 + 4.95 + 4.95 = 207.90
        discard_open_invoice(tenant=self.tenant, invoice=inv)
        a.refresh_from_db()
        self.assertIsNone(a.invoice_id)
        self.assertEqual(a.discount_type, "percent")
        again = self._bill(order)
        self.assertEqual(again.lines.get().discount_amount, D("22.00"))
        moved = self._bill(target)
        self.assertEqual((moved.lines.get().discount_type, moved.total), ("nc", D("0.00")))

    def test_legacy_open_bill_line_is_matched_once_then_refused_when_ambiguous(self):
        order, (a, b) = self._order(self.biryani, self.biryani)
        inv = self._bill(order)
        InvoiceLine.objects.filter(invoice=inv).update(order_line=None)  # bill made before this slice
        res = self._disc(a, "nc", reason="Staff meal")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Discard the bill", res.json()["error"]["message"])
        InvoiceLine.objects.filter(invoice=inv).exclude(pk=inv.lines.first().pk).update(order_line=b)
        self._api_line(self._disc(a, "nc", reason="Staff meal"), a)
        self.assertEqual(inv.lines.get(order_line=a).discount_type, "nc")

    def test_idempotent_replay(self):
        _, (line,) = self._order()
        key = {"HTTP_IDEMPOTENCY_KEY": "ld-replay-1"}
        first = self._disc(line, "percent", "10", **key)
        second = self._disc(line, "percent", "10", **key)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["meta"]["replayed"])
        self.assertEqual(second.json()["data"]["lines"], first.json()["data"]["lines"])
        self.assertEqual(len(self._audits()), 1)
        # a 403 is not cached: the retry with a token under the same key runs
        _, (other,) = self._order()
        k2 = {"HTTP_IDEMPOTENCY_KEY": "ld-replay-2"}
        self.assertEqual(self._disc(other, "nc", reason="Staff meal", client=self.cash, **k2).status_code, 403)
        tok = self._token(Approval.NO_CHARGE, object_id=str(other.id))
        self._api_line(self._disc(other, "nc", reason="Staff meal", client=self.cash, token=tok, **k2), other)


class WholeBillNoChargeTests(_Shop):
    def _nc(self, inv, client=None, token=None, reason="Owner's guest"):
        headers = {"HTTP_X_MANAGER_APPROVAL": token} if token else {}
        return (client or self.boss).post(
            f"/api/v1/billing/invoices/{inv.id}/no-charge/", {"reason": reason}, format="json", **headers
        )

    def test_whole_bill_nc_then_close_at_zero_takes_the_normal_series(self):
        # a normal bill first, so the series has a number to follow
        o1, _ = self._order()
        normal = self._bill(o1)
        record_payment(tenant=self.tenant, invoice=normal, method="cash", amount=normal.total)
        close_invoice(tenant=self.tenant, invoice=normal)
        normal.refresh_from_db()

        order, (a, b) = self._order(self.biryani, self.peanuts)
        inv = self._bill(order)
        set_invoice_pricing(tenant=self.tenant, invoice=inv, discount_type="percent", discount_value=D("5"),
                            discount_reason="Regular", service_charge_type="percent", service_charge_value=D("10"))
        self.assertEqual(self._nc(inv, client=self.cash).status_code, 403)
        other_inv = self._bill(self._order()[0])
        bad = self._token(Approval.NO_CHARGE, object_id=str(other_inv.id))
        self.assertEqual(self._nc(inv, client=self.cash, token=bad).status_code, 403)
        inv.refresh_from_db()
        self.assertGreater(inv.total, 0)
        tok = self._token(Approval.NO_CHARGE, object_type="Invoice", object_id=str(inv.id))
        res = self._nc(inv, client=self.cash, token=tok)
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual((data["total"], data["round_off"], data["tax_amount"]), ("0.00", "0.00", "0.00"))
        self.assertEqual((data["discount_type"], data["discount_amount"], data["service_charge_type"],
                          data["service_charge_amount"]), ("none", "0.00", "none", "0.00"))
        self.assertEqual((data["subtotal"], data["no_charge_amount"], data["is_no_charge"]), ("300.00", "300.00", True))
        self.assertTrue(all(x["discount_type"] == "nc" and x["discount_reason"] == "Owner's guest"
                            for x in data["lines"]))
        for line in (a, b):
            line.refresh_from_db()
            self.assertEqual((line.discount_type, line.discount_reason), ("nc", "Owner's guest"))
        (log,) = self._audits("invoice.no_charge")
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))
        self.assertEqual(log.payload["gross"], "300.00")
        self.assertEqual(log.payload["reason"], "Owner's guest")
        self.assertEqual(log.payload["number"], inv.number)
        self.assertEqual([x["amount"] for x in log.payload["lines"]], ["220.00", "80.00"])
        self.assertEqual(log.actor, self.cashier)

        # nothing to pay: payments refused, close works without one
        res = self.cash.post(f"/api/v1/billing/invoices/{inv.id}/payments/", {"method": "cash", "amount": "1"},
                             format="json")
        self.assertEqual(res.status_code, 400)
        res = self.cash.post(f"/api/v1/billing/invoices/{inv.id}/close/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.CLOSED)
        self.assertEqual((inv.financial_year, inv.series), (normal.financial_year, normal.series))
        self.assertFalse(inv.number.startswith("OPEN-"))
        prefix, seq = normal.number.rsplit("-", 1)
        self.assertEqual(inv.number, f"{prefix}-{int(seq) + 1:0{len(seq)}d}")

        receipt = self.boss.get(f"/api/v1/billing/invoices/{inv.id}/receipt/").json()["data"]
        self.assertTrue(receipt["is_no_charge"])
        self.assertEqual((receipt["no_charge_amount"], receipt["grand_total"]), ("300.00", "0.00"))
        self.assertEqual(receipt["amount_in_words"], "")  # receipt.md § Compact bill
        self.assertEqual(receipt["lines"][0]["discount"],
                         {"type": "nc", "value": "100", "reason": "Owner's guest", "amount": "220.00"})
        self.assertEqual(receipt["tax_summary"], [])
        self.assertIsNone(receipt["upi_qr"])

    def test_refusals(self):
        order, _ = self._order()
        inv = self._bill(order)
        res = self._nc(inv, reason="no")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=D("10.00"))
        res = self._nc(inv)
        self.assertEqual(res.status_code, 400)
        self.assertIn("Remove payments first", res.json()["error"]["message"])
        inv.refresh_from_db()
        self.assertEqual(inv.lines.get().discount_type, "none")
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total - D("10.00"))
        close_invoice(tenant=self.tenant, invoice=inv)
        res = self._nc(inv)
        self.assertEqual((res.status_code, res.json()["error"]["code"]), (409, "invoice_closed"))
        other = self._client(self.other_owner, slug=f"{self.slug}2")
        self.assertEqual(self._nc(inv, client=other).status_code, 404)
        self.assertEqual(self._nc(inv, client=self._client(self.cook)).status_code, 403)
        self.assertEqual(self._audits("invoice.no_charge"), [])

    def test_idempotent_replay(self):
        order, _ = self._order()
        inv = self._bill(order)
        key = {"HTTP_IDEMPOTENCY_KEY": "ld-nc-1"}
        first = self.boss.post(f"/api/v1/billing/invoices/{inv.id}/no-charge/", {"reason": "Tasting"},
                               format="json", **key)
        second = self.boss.post(f"/api/v1/billing/invoices/{inv.id}/no-charge/", {"reason": "Tasting"},
                                format="json", **key)
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertTrue(second.json()["meta"]["replayed"])
        self.assertEqual(len(self._audits("invoice.no_charge")), 1)

    def test_undo_with_item_endpoint_restores_the_bill(self):
        order, (a,) = self._order()
        inv = self._bill(order)
        self.assertEqual(self._nc(inv).status_code, 200)
        self._api_line(self._disc(a, "none", reason=None, client=self.cash), a)
        inv.refresh_from_db()
        self.assertEqual((inv.total, inv.no_charge_amount), (D("231.00"), D("0.00")))


class ReceiptCreditNoteDayCloseTests(_Shop):
    def _mixed_closed_bill(self):
        order, (a, b) = self._order(self.biryani, self.peanuts)
        self._disc(a, "percent", "10")
        self._disc(b, "nc", reason="Staff meal")
        inv = self._bill(order)
        set_invoice_pricing(tenant=self.tenant, invoice=inv, discount_type="fixed", discount_value=D("18"),
                            discount_reason="Regular", service_charge_type="percent", service_charge_value=D("5"))
        inv.refresh_from_db()
        return order, a, b, inv

    def test_receipt_payload(self):
        _, a, b, inv = self._mixed_closed_bill()
        # nets 198 + 0; bill discount 18 → 180; service 5 % = 9 → taxable 189; GST 4.73 + 4.73
        self.assertEqual((inv.subtotal, inv.line_discount_amount, inv.no_charge_amount), (D("300.00"), D("22.00"), D("80.00")))
        self.assertEqual((inv.discount_amount, inv.service_charge_amount), (D("18.00"), D("9.00")))
        self.assertEqual(inv.total, D("198.00"))  # 189 + 9.46 = 198.46 → 198
        r = self.boss.get(f"/api/v1/billing/invoices/{inv.id}/receipt/").json()["data"]
        self.assertEqual((r["subtotal"], r["line_discount_amount"], r["no_charge_amount"], r["is_no_charge"]),
                         ("300.00", "22.00", "80.00", False))
        la, lb = r["lines"]
        self.assertEqual(la["discount"], {"type": "percent", "value": "10", "reason": "Regular", "amount": "22.00"})
        self.assertEqual((la["amount"], la["taxable_value"]), ("220.00", "189.00"))
        self.assertEqual(lb["discount"]["type"], "nc")
        self.assertEqual((lb["taxable_value"], lb["line_total"]), ("0.00", "0.00"))
        self.assertEqual(r["taxable_value"], "189.00")
        self.assertEqual([row["taxable_value"] for row in r["tax_summary"]], ["189.00"])
        plain_order, _ = self._order()
        plain = self._bill(plain_order)
        self.assertIsNone(self.boss.get(f"/api/v1/billing/invoices/{plain.id}/receipt/").json()["data"]["lines"][0]["discount"])

    def test_credit_notes(self):
        _, a, b, inv = self._mixed_closed_bill()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        inv_a = inv.lines.get(order_line=a)
        inv_b = inv.lines.get(order_line=b)
        url = f"/api/v1/billing/invoices/{inv.id}/credit-notes/"
        listing = self.boss.get(url).json()["data"]
        rows = {x["invoice_line_id"]: x for x in listing["lines"]}
        self.assertEqual((rows[str(inv_b.id)]["remaining_quantity"], rows[str(inv_b.id)]["remaining_total"],
                          rows[str(inv_b.id)]["discount_type"]), ("0", "0.00", "nc"))
        self.assertEqual(rows[str(inv_a.id)]["remaining_total"], str(inv_a.line_total))
        body = {"mode": "lines", "lines": [{"invoice_line_id": str(inv_b.id), "quantity": "1"}],
                "reason_code": "quality", "refund_method": "cash"}
        res = self.boss.post(url, body, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(res.json()["error"]["code"], "credit_note_invalid")
        self.assertIn("complimentary", res.json()["error"]["message"])
        body["lines"] = [{"invoice_line_id": str(inv_a.id), "quantity": "1"}]
        res = self.boss.post(url, body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        note = res.json()["data"]
        self.assertEqual(note["lines"][0]["taxable_value"], str(inv_a.taxable_value))
        # the discounted line was the whole remaining value → the note carries the round-off
        self.assertEqual(note["total"], str(inv.total))
        res = self.boss.post(url, {"mode": "full", "reason_code": "quality", "refund_method": "cash"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_full_credit_skips_nc_lines_and_all_nc_bill_is_refused(self):
        _, a, b, inv = self._mixed_closed_bill()
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        res = self.boss.post(f"/api/v1/billing/invoices/{inv.id}/credit-notes/",
                             {"mode": "full", "reason_code": "quality", "refund_method": "cash", "restock": True},
                             format="json")
        self.assertEqual(res.status_code, 201, res.content)
        note = res.json()["data"]
        self.assertEqual(note["total"], "198.00")
        self.assertEqual([x["invoice_line"] for x in note["lines"]], [str(inv.lines.get(order_line=a).id)])

        order, _ = self._order()
        nc_inv = self._bill(order)
        self.boss.post(f"/api/v1/billing/invoices/{nc_inv.id}/no-charge/", {"reason": "Owner's guest"}, format="json")
        close_invoice(tenant=self.tenant, invoice=nc_inv)
        res = self.boss.post(f"/api/v1/billing/invoices/{nc_inv.id}/credit-notes/",
                             {"mode": "full", "reason_code": "quality", "refund_method": "cash"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("complimentary", res.json()["error"]["message"])

    def test_day_close_summary_keys(self):
        start = timezone.now() - timedelta(minutes=5)
        res = self.boss.post("/api/v1/cashdesk/sessions/open/", {"opening_float": "500.00"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        _, a, b, mixed = self._mixed_closed_bill()  # item discount 22 + nc 80 + bill discount 18
        record_payment(tenant=self.tenant, invoice=mixed, method="cash", amount=mixed.total)
        close_invoice(tenant=self.tenant, invoice=mixed)
        o2, (c,) = self._order()
        self._disc(c, "fixed", "20")
        item_only = self._bill(o2)
        record_payment(tenant=self.tenant, invoice=item_only, method="cash", amount=item_only.total)
        close_invoice(tenant=self.tenant, invoice=item_only)
        o3, _ = self._order(self.peanuts)
        nc_only = self._bill(o3)
        self.boss.post(f"/api/v1/billing/invoices/{nc_only.id}/no-charge/", {"reason": "Tasting"}, format="json")
        close_invoice(tenant=self.tenant, invoice=nc_only)
        o4, _ = self._order()
        plain = self._bill(o4)
        record_payment(tenant=self.tenant, invoice=plain, method="cash", amount=plain.total)
        close_invoice(tenant=self.tenant, invoice=plain)

        x = self.boss.get("/api/v1/cashdesk/sessions/current/x-report/")
        self.assertEqual(x.status_code, 200, x.content)
        xs = x.json()["data"]["sales"]
        self.assertEqual((xs["item_discount"], xs["no_charge"], xs["no_charge_lines"], xs["discounted_bills"]),
                         ("42.00", "160.00", 2, 2))
        s = cash_selectors.sales_summary(self.tenant, self.branch, start, timezone.now() + timedelta(minutes=1))
        self.assertEqual(s["bills"], 4)
        self.assertEqual((s["item_discount"], s["no_charge"], s["no_charge_lines"]), ("42.00", "160.00", 2))
        self.assertEqual(s["discount_total"], "18.00")
        self.assertEqual(s["discounted_bills"], 2)  # mixed (bill + item) and item_only; nc_only is not
        self.assertEqual(s["subtotal"], "820.00")  # gross: 300 + 220 + 80 + 220
        rows = {r["rate"]: r for r in s["tax_by_rate"]}
        self.assertEqual(rows["5.00"]["taxable"], "609.00")  # 189 + 200 + 0 + 220
        self.assertEqual(s["net_sales"], "639.00")  # 198 + 210 + 0 + 231
