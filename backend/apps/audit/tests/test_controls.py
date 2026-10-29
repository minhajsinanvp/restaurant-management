"""Manager-approval wiring (void / cancel / discount) + audit coverage + audit log viewer."""
from __future__ import annotations

from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.services import add_invoice_line, create_invoice
from apps.catalog.models import MenuItem
from apps.core.approvals import set_manager_pin
from apps.core.authentication import issue_token
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order, OrderLine
from apps.orders.services import add_order_line, create_order, send_to_kitchen


class ControlsTestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = provision_trial_tenant(
            slug="ctlshop", name="Ctl Shop", owner_email="owner@ctl.test", password="Owner-pass-123",
            preset="everything",  # the audit viewer needs Audit log (plan-modules.md)
        )
        self.owner = User.objects.get(tenant=self.tenant, email="owner@ctl.test")
        set_manager_pin(user=self.owner, pin="1357")
        self.cashier = User.objects.create_user(
            tenant=self.tenant, login_name="ctlcash", password="Cash-pass-123", role=User.Role.CASHIER
        )
        self.item = MenuItem.objects.for_tenant(self.tenant).filter(is_active=True).first()
        self.cash = self._client(self.cashier)
        self.boss = self._client(self.owner)

    def _client(self, user, slug="ctlshop"):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Token {issue_token(user).key}", HTTP_X_TENANT_SLUG=slug)
        return c

    def _token(self, action, **binding):
        res = self.cash.post("/api/v1/auth/manager-approval/", {"pin": "1357", "action": action, **binding},
                             format="json")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()["data"]["approval_token"]

    def _order(self, fire=True):
        order = create_order(tenant=self.tenant, table_label="T1")
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.item, quantity=Decimal("1"))
        if fire:
            send_to_kitchen(tenant=self.tenant, order=order)
            line.refresh_from_db()
        return order, line


class VoidCancelApprovalTests(ControlsTestBase):
    def test_void_pending_line_needs_no_approval(self):
        _, line = self._order(fire=False)
        res = self.cash.post(f"/api/v1/orders/lines/{line.id}/void/", {"reason": "Wrong item"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_void_fired_line_requires_manager(self):
        _, line = self._order()
        url = f"/api/v1/orders/lines/{line.id}/void/"
        res = self.cash.post(url, {"reason": "Wrong item"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        line.refresh_from_db()
        self.assertNotEqual(line.status, OrderLine.Status.VOID)

        res = self.cash.post(url, {"reason": "Wrong item"}, format="json",
                             HTTP_X_MANAGER_APPROVAL=self._token("void_line", object_type="OrderLine",
                                                                 object_id=str(line.id)))
        self.assertEqual(res.status_code, 200, res.content)
        log = AuditLog.objects.get(tenant=self.tenant, action="order.line.void")
        self.assertEqual(log.actor, self.cashier)
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))
        self.assertTrue(log.request_id)

    def test_void_reason_required(self):
        _, line = self._order()
        res = self.boss.post(f"/api/v1/orders/lines/{line.id}/void/", {"reason": ""}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_wrong_action_token_rejected(self):
        _, line = self._order()
        res = self.cash.post(f"/api/v1/orders/lines/{line.id}/void/", {"reason": "Wrong item"}, format="json",
                             HTTP_X_MANAGER_APPROVAL=self._token("discount", object_id=str(line.id)))
        self.assertEqual(res.status_code, 403)

    def test_manager_self_approves_void(self):
        _, line = self._order()
        res = self.boss.post(f"/api/v1/orders/lines/{line.id}/void/", {"reason": "Kitchen error"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        log = AuditLog.objects.get(tenant=self.tenant, action="order.line.void")
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))

    def test_cancel_fired_order_requires_manager_and_reason(self):
        order, _ = self._order()
        url = f"/api/v1/orders/{order.id}/cancel/"
        self.assertEqual(self.cash.post(url, {}, format="json").status_code, 400)  # reason
        res = self.cash.post(url, {"reason": "Customer left"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        res = self.cash.post(url, {"reason": "Customer left"}, format="json",
                             HTTP_X_MANAGER_APPROVAL=self._token("cancel_order", object_type="Order",
                                                                 object_id=str(order.id)))
        self.assertEqual(res.status_code, 200, res.content)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        log = AuditLog.objects.get(tenant=self.tenant, action="order.cancel")
        self.assertEqual(log.payload["reason"], "Customer left")
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))

    def test_cancel_unfired_order_no_approval(self):
        order, _ = self._order(fire=False)
        res = self.cash.post(f"/api/v1/orders/{order.id}/cancel/", {"reason": "Duplicate order"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)


class DiscountApprovalTests(ControlsTestBase):
    def setUp(self):
        super().setUp()
        self.inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=self.inv, menu_item=self.item, skip_stock_check=True)
        self.url = f"/api/v1/billing/invoices/{self.inv.id}/pricing/"

    def test_discount_requires_reason_and_manager(self):
        body = {"discount_type": "percent", "discount_value": "10"}
        res = self.boss.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 400)  # reason missing
        body["discount_reason"] = "Regular customer"
        res = self.cash.post(self.url, body, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.discount_value, Decimal("0"))  # rolled back

        res = self.cash.post(self.url, body, format="json", HTTP_X_MANAGER_APPROVAL=self._token(
            "discount", object_type="Invoice", object_id=str(self.inv.id), amount="10", amount_unit="percent"))
        self.assertEqual(res.status_code, 200, res.content)
        log = AuditLog.objects.get(tenant=self.tenant, action="invoice.pricing")
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))
        self.assertIn("discount_amount", log.payload["changed"])

    def test_removing_discount_needs_no_approval(self):
        self.boss.post(self.url, {"discount_type": "fixed", "discount_value": "5",
                                  "discount_reason": "Promotion"}, format="json")
        res = self.cash.post(self.url, {"discount_type": "none"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_service_charge_change_needs_no_approval(self):
        res = self.cash.post(self.url, {"service_charge_type": "none"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)


class AuditCoverageTests(ControlsTestBase):
    def test_menu_price_change_audited_with_before_after(self):
        old = self.item.base_price
        res = self.boss.patch(f"/api/v1/catalog/items/{self.item.id}/", {"base_price": "999.00"},
                              format="json")
        self.assertIn(res.status_code, (200, 201), res.content)
        log = AuditLog.objects.get(tenant=self.tenant, action="catalog.item.update")
        self.assertEqual(log.payload["before"]["base_price"], str(old))
        self.assertEqual(log.payload["after"]["base_price"], "999.00")
        self.assertEqual(log.actor, self.owner)

    def test_staff_create_and_deactivate_audited(self):
        res = self.boss.post("/api/v1/staff/", {"username": "newbie", "password": "Newbie-pass-123",
                                                "role": "waiter"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        uid = res.json()["data"]["id"]
        self.boss.post(f"/api/v1/staff/{uid}/active/", {"is_active": False}, format="json")
        actions = set(AuditLog.objects.filter(tenant=self.tenant).values_list("action", flat=True))
        self.assertIn("staff.create", actions)
        self.assertIn("staff.deactivate", actions)


class AuditLogViewerTests(ControlsTestBase):
    def test_viewer_filters_and_permissions(self):
        _, line = self._order()
        self.boss.post(f"/api/v1/orders/lines/{line.id}/void/", {"reason": "Kitchen error"}, format="json")
        self.assertEqual(self.cash.get("/api/v1/audit/logs/").status_code, 403)

        res = self.boss.get("/api/v1/audit/logs/?action=order")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body["meta"]["total"], 1)
        row = body["data"][0]
        self.assertEqual(row["action"], "order.line.void")
        self.assertEqual(row["actor"]["id"], str(self.owner.id))
        self.assertEqual(row["approver"]["id"], str(self.owner.id))
        self.assertIn("order.line.void", body["meta"]["actions"])

        res = self.boss.get(f"/api/v1/audit/logs/?actor={self.cashier.id}")
        self.assertEqual(res.json()["meta"]["total"], 0)
        self.assertEqual(self.boss.get("/api/v1/audit/logs/?from=bad").status_code, 400)

    def test_viewer_is_tenant_scoped(self):
        _, line = self._order()
        self.boss.post(f"/api/v1/orders/lines/{line.id}/void/", {"reason": "Kitchen error"}, format="json")
        other = provision_trial_tenant(
            slug="ctlother", name="Other", owner_email="o@ctlother.test", password="Owner-pass-123",
            preset="everything",
        )
        oc = self._client(User.objects.get(tenant=other, email="o@ctlother.test"), slug="ctlother")
        res = oc.get("/api/v1/audit/logs/?action=order")
        self.assertEqual(res.json()["meta"]["total"], 0)


class QuantityDecreaseApprovalTests(ControlsTestBase):
    """Lowering qty on a fired line is a partial void (Approval.VOID_LINE + reason)."""

    def _set_qty(self, client, line, qty, **extra):
        headers = {}
        if "token" in extra:
            headers["HTTP_X_MANAGER_APPROVAL"] = extra.pop("token")
        return client.post(f"/api/v1/orders/lines/{line.id}/quantity/",
                           {"quantity": str(qty), **extra}, format="json", **headers)

    def _fired_line_qty3(self):
        order = create_order(tenant=self.tenant, table_label="T2")
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.item, quantity=Decimal("3"))
        send_to_kitchen(tenant=self.tenant, order=order)
        line.refresh_from_db()
        return line

    def test_pending_line_changes_are_free(self):
        _, line = self._order(fire=False)
        self.assertEqual(self._set_qty(self.cash, line, 3).status_code, 200)
        self.assertEqual(self._set_qty(self.cash, line, 1).status_code, 200)

    def test_fired_line_increase_is_free(self):
        _, line = self._order()
        res = self._set_qty(self.cash, line, 2)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(AuditLog.objects.filter(action="order.line.quantity_decrease").exists())

    def test_fired_line_decrease_needs_reason_and_manager(self):
        line = self._fired_line_qty3()
        self.assertEqual(self._set_qty(self.cash, line, 1).status_code, 400)  # reason
        res = self._set_qty(self.cash, line, 1, reason="Customer changed mind")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "manager_approval_required")
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal("3"))

        other = self._fired_line_qty3()
        wrong = self._token("void_line", object_type="OrderLine", object_id=str(other.id))
        res = self._set_qty(self.cash, line, 1, reason="Customer changed mind", token=wrong)
        self.assertEqual(res.status_code, 403)

        token = self._token("void_line", object_type="OrderLine", object_id=str(line.id))
        res = self._set_qty(self.cash, line, 1, reason="Customer changed mind", token=token)
        self.assertEqual(res.status_code, 200, res.content)
        line.refresh_from_db()
        self.assertEqual(line.quantity, Decimal("1"))
        log = AuditLog.objects.get(tenant=self.tenant, action="order.line.quantity_decrease")
        self.assertEqual(log.actor, self.cashier)
        self.assertEqual(Decimal(log.payload["before_quantity"]), Decimal("3"))
        self.assertEqual(Decimal(log.payload["after_quantity"]), Decimal("1"))
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))
        self.assertEqual(log.payload["reason"], "Customer changed mind")

    def test_manager_self_approves_decrease_but_still_needs_reason(self):
        line = self._fired_line_qty3()
        self.assertEqual(self._set_qty(self.boss, line, 2).status_code, 400)
        res = self._set_qty(self.boss, line, 2, reason="Kitchen error")
        self.assertEqual(res.status_code, 200, res.content)
        log = AuditLog.objects.get(tenant=self.tenant, action="order.line.quantity_decrease")
        self.assertEqual(log.payload["approved_by"], str(self.owner.id))


class DiscountConfiguredValueTests(ControlsTestBase):
    """Approval covers the configured discount (type + value), not today's amount."""

    def setUp(self):
        super().setUp()
        self.inv = create_invoice(tenant=self.tenant)
        add_invoice_line(tenant=self.tenant, invoice=self.inv, menu_item=self.item, skip_stock_check=True)
        self.inv.refresh_from_db()
        self.url = f"/api/v1/billing/invoices/{self.inv.id}/pricing/"

    def _price(self, body, token=None):
        headers = {"HTTP_X_MANAGER_APPROVAL": token} if token else {}
        return self.cash.post(self.url, {"discount_reason": "Promotion", **body}, format="json", **headers)

    def _disc_token(self, value, unit="money", inv=None):
        return self._token("discount", object_type="Invoice", object_id=str((inv or self.inv).id),
                           amount=str(value), amount_unit=unit)

    def test_fixed_discount_above_bill_needs_approval_for_full_value(self):
        big = (self.inv.subtotal + Decimal("500")).quantize(Decimal("1"))
        small_token = self._disc_token(self.inv.subtotal)
        res = self._price({"discount_type": "fixed", "discount_value": str(big)}, small_token)
        self.assertEqual(res.status_code, 403)
        res = self._price({"discount_type": "fixed", "discount_value": str(big)}, self._disc_token(big))
        self.assertEqual(res.status_code, 200, res.content)
        log = AuditLog.objects.get(tenant=self.tenant, action="invoice.pricing")
        self.assertEqual(log.payload["approved_discount"]["type"], "fixed")
        self.assertEqual(Decimal(log.payload["approved_discount"]["value"]), big)

    def test_raising_value_needs_new_approval_even_if_amount_capped(self):
        sub = self.inv.subtotal
        self.boss.post(self.url, {"discount_type": "fixed", "discount_value": str(sub),
                                  "discount_reason": "Promotion"}, format="json")
        # Amount already capped at the bill; raising the configured value still needs a PIN.
        res = self._price({"discount_type": "fixed", "discount_value": str(sub + 100)})
        self.assertEqual(res.status_code, 403)
        # Lowering is free.
        res = self._price({"discount_type": "fixed", "discount_value": "1"})
        self.assertEqual(res.status_code, 200, res.content)

    def test_type_switch_needs_approval(self):
        self.boss.post(self.url, {"discount_type": "fixed", "discount_value": "20",
                                  "discount_reason": "Promotion"}, format="json")
        res = self._price({"discount_type": "percent", "discount_value": "5"})
        self.assertEqual(res.status_code, 403)
        res = self._price({"discount_type": "percent", "discount_value": "5"}, self._disc_token(20))
        self.assertEqual(res.status_code, 403)  # money approval ≠ percent approval
        res = self._price({"discount_type": "percent", "discount_value": "5"}, self._disc_token(5, "percent"))
        self.assertEqual(res.status_code, 200, res.content)

    def test_percent_token_covers_the_percentage_only(self):
        res = self._price({"discount_type": "percent", "discount_value": "15"}, self._disc_token(10, "percent"))
        self.assertEqual(res.status_code, 403)
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.discount_value, Decimal("0"))

    def test_discount_token_bound_to_invoice(self):
        other = create_invoice(tenant=self.tenant)
        res = self._price({"discount_type": "percent", "discount_value": "10"},
                          self._disc_token(10, "percent", inv=other))
        self.assertEqual(res.status_code, 403)

    def test_reason_only_change_is_free(self):
        self.boss.post(self.url, {"discount_type": "percent", "discount_value": "10",
                                  "discount_reason": "Promotion"}, format="json")
        res = self.cash.post(self.url, {"discount_type": "percent", "discount_value": "10",
                                        "discount_reason": "Regular customer"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
