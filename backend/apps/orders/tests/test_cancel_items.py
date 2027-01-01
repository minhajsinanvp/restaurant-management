"""Cancel several sent dishes together (void-line.md § Cancel several dishes together)."""
from __future__ import annotations

from decimal import Decimal

from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.approvals import set_manager_pin
from apps.core.models import User
from apps.orders.models import OrderLine
from apps.orders.services import add_order_line, send_to_kitchen
from apps.printjobs.models import PrintAgent
from apps.printjobs.tests.test_kitchen_slips import SlipFixture

D = Decimal


class CancelItemsTests(SlipFixture):
    def setUp(self):
        super().setUp()
        self.put_map(self.full_map())
        self.order, (self.a, self.b) = self.sent_order(self.biryani, self.soda, qty="3")

    def cancel(self, *rows, reason="Wrong item", client=None, **headers):
        return (client or self.staff).post(
            f"/api/v1/orders/{self.order.id}/cancel-items/",
            {"lines": [{"line_id": str(ln.id), "quantity": q, "of": of} for ln, q, of in rows],
             "reason": reason},
            format="json", **headers,
        )

    def test_two_dishes_one_slip_per_kitchen(self):
        before = self.kots(self.order)
        res = self.cancel((self.a, "2", "3"), (self.b, "3", "3"))
        self.assertEqual(res.status_code, 200, res.content)
        self.a.refresh_from_db(), self.b.refresh_from_db()
        self.assertEqual((self.a.quantity, self.a.status), (D("1"), OrderLine.Status.PREPARING))
        self.assertEqual((self.b.status, self.b.void_reason), (OrderLine.Status.VOID, "Wrong item"))
        new = self.new_slips(self.order, before)
        self.assertEqual(len(new), 3)  # main kitchen, bar, supplier
        self.assertTrue(all(j.payload["kot_type"] == "cancel" for j in new))
        supplier = self.supplier_jobs(self.order)[-1]
        self.assertEqual(self.rows(supplier), [("Chicken Biryani", "2", True), ("Lime Soda", "3", True)])
        actions = set(AuditLog.objects.filter(tenant=self.tenant).values_list("action", flat=True))
        self.assertTrue({"order.line.void", "order.line.quantity_decrease"} <= actions)

    def test_kitchens_only(self):
        self.put_map({**self.full_map(), "supplier_cancel": "none"})
        before = self.kots(self.order)
        self.assertEqual(self.cancel((self.a, "2", "3"), (self.b, "3", "3")).status_code, 200)
        new = self.new_slips(self.order, before)
        self.assertEqual([j.payload.get("supplier", False) for j in new], [False, False])
        add_order_line(tenant=self.tenant, order=self.order, menu_item=self.soda, quantity=D("1"))
        send_to_kitchen(tenant=self.tenant, order=self.order)  # add-ons still reach the supplier
        self.assertEqual(self.supplier_jobs(self.order)[-1].payload["kot_type"], "addon")

    def test_supplier_is_told_when_no_kitchen_prints(self):
        self.put_map({**self.full_map(), "supplier_cancel": "none"})
        PrintAgent.objects.filter(tenant=self.tenant).exclude(stations__is_supplier=True).update(prints_nothing=True)
        before = self.kots(self.order)
        self.assertEqual(self.cancel((self.a, "1", "3")).status_code, 200)
        self.assertEqual([j.payload.get("supplier") for j in self.new_slips(self.order, before)], [True])

    def test_supplier_hears_only_what_no_kitchen_printed(self):
        self.put_map({**self.full_map(), "supplier_cancel": "none"})
        main = PrintAgent.objects.filter(tenant=self.tenant, stations__is_default_kitchen=True)
        PrintAgent.objects.filter(pk__in=list(main.values_list("pk", flat=True))).update(prints_nothing=True)
        before = self.kots(self.order)
        self.assertEqual(self.cancel((self.a, "1", "3"), (self.b, "1", "3")).status_code, 200)
        self.assertEqual(
            [(j.payload.get("supplier", False), self.names(j)) for j in self.new_slips(self.order, before)],
            [(False, ["Lime Soda"]), (True, ["Chicken Biryani"])],
        )

    def test_a_repeat_or_a_changed_row_cancels_nothing(self):
        self.assertEqual(self.cancel((self.a, "1", "3")).status_code, 200)
        before = self.kots(self.order)
        res = self.cancel((self.b, "1", "3"), (self.a, "1", "3"))
        self.assertEqual((res.status_code, res.json()["error"]["code"]), (409, "order_changed"))
        self.b.refresh_from_db()
        self.assertEqual(self.b.quantity, D("3"))
        self.assertEqual(self.new_slips(self.order, before), [])

    def test_refused_rows(self):
        pending = add_order_line(tenant=self.tenant, order=self.order, menu_item=self.soda, quantity=D("2"))
        self.assertEqual(self.cancel((pending, "1", "2")).status_code, 409)
        self.assertEqual(self.cancel((self.a, "4", "3")).status_code, 409)
        self.assertEqual(self.cancel((self.a, "1", "3"), reason="x").status_code, 400)
        self.assertEqual(self.cancel((self.a, "1", "3"), (self.a, "1", "3")).status_code, 400)
        self.assertEqual(self.cancel().status_code, 400)

    def test_another_shop_cannot_touch_it(self):
        from apps.core.services import provision_trial_tenant

        other = provision_trial_tenant(
            slug="other-ci", name="Other", password="pass12345", owner_username="other")
        client = APIClient()
        token, _ = Token.objects.get_or_create(user=User.objects.get(tenant=other, role="owner"))
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG="other-ci")
        self.assertEqual(self.cancel((self.a, "1", "3"), client=client).status_code, 404)

    def test_cashier_needs_one_pin_for_all_of_it(self):
        set_manager_pin(user=self.owner, pin="2468")
        cashier = User.objects.create_user(
            email="c@ci.test", password="pass12345", tenant=self.tenant, role="cashier", login_name="cci")
        client = APIClient()
        token, _ = Token.objects.get_or_create(user=cashier)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG=self.slug)
        rows = ((self.a, "1", "3"), (self.b, "2", "3"))
        self.assertEqual(self.cancel(*rows, client=client).status_code, 403)
        self.a.refresh_from_db()
        self.assertEqual(self.a.quantity, D("3"))
        value = self.a.unit_price + 2 * self.b.unit_price

        def approve(amount):
            res = client.post("/api/v1/auth/manager-approval/", {
                "pin": "2468", "action": "void_line", "object_type": "Order",
                "object_id": str(self.order.id), "amount": str(amount)}, format="json")
            self.assertEqual(res.status_code, 200, res.content)
            return res.json()["data"]["approval_token"]

        low = self.cancel(*rows, client=client, HTTP_X_MANAGER_APPROVAL=approve(value - 1))
        self.assertEqual(low.status_code, 403)
        ok = self.cancel(*rows, client=client, HTTP_X_MANAGER_APPROVAL=approve(value))
        self.assertEqual(ok.status_code, 200, ok.content)
