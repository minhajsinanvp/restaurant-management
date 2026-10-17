"""Packing charge on parcel orders — docs/v2/types/packing-charge.md.

Shop switch (``/tenant/settings/``), item ``packing_charge`` (catalog), ``Order.is_parcel``
(default, ``POST /orders/<id>/parcel/``, table shift), bill snapshot + recalculation, NC,
split bills, receipt payload, day close and credit notes.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.services import close_invoice, record_payment, set_invoice_pricing
from apps.cashdesk import selectors as cash_selectors
from apps.catalog.models import MenuItem
from apps.catalog.services import create_menu_item
from apps.core.authentication import issue_token
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Tenant, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.orders.services import (
    add_order_line,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
)
from apps.tables.services import create_table

D = Decimal


class _Shop(TestCase):
    slug = "pkcafe"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug, name="PK Cafe", owner_email=f"owner@{cls.slug}.test", password="Owner-pass-123"
        )
        Tenant.objects.filter(pk=cls.tenant.pk).update(packing_charge_enabled=True)
        cls.tenant.refresh_from_db()
        cls.other = provision_trial_tenant(
            slug=f"{cls.slug}2", name="Other", owner_email=f"owner@{cls.slug}2.test", password="Owner-pass-123"
        )
        cls.branch = ensure_default_branch(tenant=cls.tenant)
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        cls.other_owner = User.objects.get(email=f"owner@{cls.slug}2.test")
        cls.cashier = User.objects.create_user(
            tenant=cls.tenant, login_name="pkcash", password="Cash-pass-123", role=User.Role.CASHIER
        )
        cls.waiter = User.objects.create_user(
            tenant=cls.tenant, login_name="pkwait", password="Wait-pass-123", role=User.Role.WAITER
        )
        cls.cook = User.objects.create_user(
            tenant=cls.tenant, login_name="pkcook", password="Cook-pass-123", role=User.Role.KITCHEN
        )
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")  # 220 @ 5 %
        cls.biryani.packing_charge = D("10.00")
        cls.biryani.save(update_fields=["packing_charge"])
        cls.peanuts = create_menu_item(  # 80 @ 5 %, ₹5 cup
            tenant=cls.tenant, category=cls.biryani.category, name="Peanut Masala",
            base_price=D("80.00"), packing_charge=D("5.00"),
        )
        cls.t1 = create_table(tenant=cls.tenant, code="P1", capacity=4)
        cls.t2 = create_table(tenant=cls.tenant, code="P2", capacity=4)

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

    def _order(self, *items, table=None, qty="1", fire=True):
        order = create_order(tenant=self.tenant, table=table, branch=self.branch)
        lines = [
            add_order_line(tenant=self.tenant, order=order, menu_item=item, quantity=D(qty))
            for item in (items or (self.biryani,))
        ]
        if fire:
            send_to_kitchen(tenant=self.tenant, order=order)
        for line in lines:
            line.refresh_from_db()
        order.refresh_from_db()
        return order, lines

    def _bill(self, order, tenant=None, **kwargs) -> Invoice:
        create_invoice_from_order(tenant=tenant or self.tenant, order=order, **kwargs)
        order.refresh_from_db()
        return Invoice.objects.get(pk=order.invoice_id)

    def _parcel(self, order, value, client=None, **headers):
        return (client or self.cash).post(
            f"/api/v1/orders/{order.id}/parcel/", {"is_parcel": value}, format="json", **headers
        )

    def _audits(self, action="order.parcel"):
        return list(AuditLog.objects.filter(tenant=self.tenant, action=action).order_by("created_at"))


class SettingsAndCatalogTests(_Shop):
    def test_settings_get_and_patch(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(packing_charge_enabled=False)
        res = self.cash.get("/api/v1/tenant/settings/")  # any staff can read
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.json()["data"]["packing_charge_enabled"], False)
        res = self.boss.patch("/api/v1/tenant/settings/", {"packing_charge_enabled": True}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertIs(data["packing_charge_enabled"], True)
        self.assertIn("waiters_can_bill", data)  # same GET shape
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.packing_charge_enabled)
        (row,) = self._audits("tenant.settings.update")
        self.assertEqual(row.payload["changed"], ["packing_charge_enabled"])
        self.assertEqual((row.payload["before"], row.payload["after"]),
                         ({"packing_charge_enabled": "False"}, {"packing_charge_enabled": "True"}))
        # same value again → no audit row; both flags in one PATCH
        self.boss.patch("/api/v1/tenant/settings/", {"packing_charge_enabled": True}, format="json")
        self.assertEqual(len(self._audits("tenant.settings.update")), 1)
        res = self.boss.patch("/api/v1/tenant/settings/",
                              {"packing_charge_enabled": False, "waiters_can_bill": False}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(sorted(self._audits("tenant.settings.update")[-1].payload["changed"]),
                         ["packing_charge_enabled", "waiters_can_bill"])
        me = self.cash.get("/api/v1/tenant/me/").json()["data"]
        self.assertIs(me["packing_charge_enabled"], False)

    def test_settings_validation_and_roles(self):
        res = self.boss.patch("/api/v1/tenant/settings/", {"packing_charge_enabled": "yes"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        for user in (self.cashier, self.waiter, self.cook):
            with self.subTest(role=user.role):
                res = self._client(user).patch(
                    "/api/v1/tenant/settings/", {"packing_charge_enabled": False}, format="json"
                )
                self.assertEqual(res.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertTrue(self.tenant.packing_charge_enabled)

    def test_item_packing_charge_create_patch_audit(self):
        res = self.boss.post("/api/v1/catalog/items/", {
            "category_id": str(self.biryani.category_id), "name": "Ghee rice box", "base_price": "90.00",
            "packing_charge": "7.5",
        }, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        item = res.json()["data"]
        self.assertEqual(item["packing_charge"], "7.50")
        res = self.boss.post("/api/v1/catalog/items/", {
            "category_id": str(self.biryani.category_id), "name": "Plain dosa", "base_price": "40.00",
        }, format="json")
        self.assertEqual(res.json()["data"]["packing_charge"], "0.00")  # default

        url = f"/api/v1/catalog/items/{item['id']}/"
        res = self.boss.patch(url, {"packing_charge": "12.00"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["data"]["packing_charge"], "12.00")
        row = self._audits("catalog.item.update")[-1]
        self.assertEqual(row.payload["changed"], ["packing_charge"])
        self.assertEqual((row.payload["before"], row.payload["after"]),
                         ({"packing_charge": "7.50"}, {"packing_charge": "12.00"}))
        self.assertEqual(self.boss.get(url).json()["data"]["packing_charge"], "12.00")
        items = self.cash.get("/api/v1/catalog/items/").json()["data"]
        self.assertEqual(next(x for x in items if x["id"] == str(self.biryani.id))["packing_charge"], "10.00")

    def test_item_packing_charge_validation_and_roles(self):
        url = f"/api/v1/catalog/items/{self.peanuts.id}/"
        for bad in ("-1", "-0.01", "abc", "1.005"):
            with self.subTest(value=bad):
                res = self.boss.patch(url, {"packing_charge": bad}, format="json")
                self.assertEqual(res.status_code, 400, res.content)
        res = self.boss.post("/api/v1/catalog/items/", {
            "category_id": str(self.biryani.category_id), "name": "Bad box", "base_price": "10.00",
            "packing_charge": "-2",
        }, format="json")
        self.assertEqual(res.status_code, 400)
        for user in (self.cashier, self.waiter, self.cook):
            with self.subTest(role=user.role):
                res = self._client(user).patch(url, {"packing_charge": "1.00"}, format="json")
                self.assertEqual(res.status_code, 403)
        self.peanuts.refresh_from_db()
        self.assertEqual(self.peanuts.packing_charge, D("5.00"))
        # another shop cannot see / edit this item
        res = self._client(self.other_owner, slug=f"{self.slug}2").patch(url, {"packing_charge": "0"}, format="json")
        self.assertEqual(res.status_code, 404)


class ParcelDefaultAndBillTests(_Shop):
    def test_create_order_default_parcel(self):
        res = self.cash.post("/api/v1/orders/", {}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIs(res.json()["data"]["is_parcel"], True)  # takeaway
        res = self.cash.post("/api/v1/orders/", {"table_id": str(self.t1.id)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIs(res.json()["data"]["is_parcel"], False)  # dine-in
        self.assertFalse(create_order(tenant=self.tenant, table=self.t2).is_parcel)
        self.assertTrue(create_order(tenant=self.tenant, table_label="Counter").is_parcel)

    def test_bill_snapshots_unit_charge_and_applies_packing(self):
        order, (line,) = self._order(qty="2")
        inv = self._bill(order)
        ln = inv.lines.get()
        self.assertTrue(inv.packing_applied)
        self.assertEqual((ln.packing_unit_charge, ln.packing_amount), (D("10.00"), D("20.00")))
        # 440 food + 20 packing = 460 taxable, GST 23.00 → 483.00
        self.assertEqual((ln.taxable_value, ln.cgst_amount, ln.sgst_amount), (D("460.00"), D("11.50"), D("11.50")))
        self.assertEqual((inv.subtotal, inv.packing_charge_amount, inv.tax_amount, inv.total),
                         (D("440.00"), D("20.00"), D("23.00"), D("483.00")))
        # the snapshot survives a menu change; a re-price keeps it
        MenuItem.objects.filter(pk=self.biryani.pk).update(packing_charge=D("15.00"))
        set_invoice_pricing(tenant=self.tenant, invoice=inv, discount_type="percent", discount_value=D("10"),
                            discount_reason="Regular")
        inv.refresh_from_db()
        # 10 % off the food only (44), packing untouched: 396 + 20 = 416, GST 20.80 → 436.80 → 437
        self.assertEqual((inv.discount_amount, inv.packing_charge_amount, inv.total),
                         (D("44.00"), D("20.00"), D("437.00")))
        self.assertEqual(inv.lines.get().packing_unit_charge, D("10.00"))

    def test_service_charge_is_not_computed_on_packing(self):
        order, _ = self._order()
        inv = self._bill(order)
        set_invoice_pricing(tenant=self.tenant, invoice=inv, service_charge_type="percent",
                            service_charge_value=D("10"))
        inv.refresh_from_db()
        # service 10 % of 220 = 22 (not of 230); taxable 220 + 22 + 10 = 252; GST 12.60 → 264.60 → 265
        self.assertEqual((inv.service_charge_amount, inv.packing_charge_amount), (D("22.00"), D("10.00")))
        self.assertEqual(inv.lines.get().taxable_value, D("252.00"))
        self.assertEqual(inv.total, D("265.00"))

    def test_no_packing_when_shop_off_or_dine_in(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(packing_charge_enabled=False)
        self.tenant.refresh_from_db()
        order, _ = self._order()
        inv = self._bill(order)
        ln = inv.lines.get()
        self.assertFalse(inv.packing_applied)
        self.assertEqual((ln.packing_unit_charge, ln.packing_amount), (D("10.00"), D("0.00")))
        self.assertEqual((inv.packing_charge_amount, inv.total), (D("0.00"), D("231.00")))  # exactly as before

        Tenant.objects.filter(pk=self.tenant.pk).update(packing_charge_enabled=True)
        self.tenant.refresh_from_db()
        dine, _ = self._order(table=self.t1)
        dinv = self._bill(dine)
        self.assertFalse(dinv.packing_applied)
        self.assertEqual(dinv.total, D("231.00"))

    def test_shop_switch_affects_new_bills_only(self):
        order, _ = self._order()
        inv = self._bill(order)
        Tenant.objects.filter(pk=self.tenant.pk).update(packing_charge_enabled=False)
        self.tenant.refresh_from_db()
        set_invoice_pricing(tenant=self.tenant, invoice=inv, discount_type="none")  # any recalculation
        inv.refresh_from_db()
        self.assertTrue(inv.packing_applied)
        self.assertEqual(inv.total, D("242.00"))

    def test_split_bills_charge_their_own_lines(self):
        order, (a, b) = self._order(self.biryani, self.peanuts)
        inv_a = self._bill(order, line_ids=[a.id])
        inv_b = self._bill(order, line_ids=[b.id])
        self.assertNotEqual(inv_a.id, inv_b.id)
        self.assertEqual(inv_a.packing_charge_amount, D("10.00"))
        self.assertEqual(inv_b.packing_charge_amount, D("5.00"))
        self.assertEqual((inv_a.total, inv_b.total), (D("242.00"), D("89.00")))  # 241.50 / 89.25

    def test_nc_line_has_no_packing_and_whole_bill_nc_clears_it(self):
        order, (a, b) = self._order(self.biryani, self.peanuts)
        res = self.boss.post(f"/api/v1/orders/lines/{b.id}/discount/",
                             {"discount_type": "nc", "reason": "Staff meal"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        inv = self._bill(order)
        rows = {ln.order_line_id: ln for ln in inv.lines.all()}
        self.assertEqual(rows[b.id].packing_amount, D("0.00"))
        self.assertEqual(rows[a.id].packing_amount, D("10.00"))
        self.assertEqual((inv.packing_charge_amount, inv.total), (D("10.00"), D("242.00")))

        res = self.boss.post(f"/api/v1/billing/invoices/{inv.id}/no-charge/", {"reason": "Owner's guest"},
                             format="json")
        self.assertEqual(res.status_code, 200, res.content)
        inv.refresh_from_db()
        self.assertEqual((inv.packing_charge_amount, inv.tax_amount, inv.total), (D("0.00"), D("0.00"), D("0.00")))
        self.assertEqual({ln.packing_amount for ln in inv.lines.all()}, {D("0.00")})
        self.assertTrue(inv.packing_applied)  # the flag stays; nc lines carry no packing
        self.assertEqual(res.json()["data"]["packing_charge_amount"], "0.00")
        self.assertIs(res.json()["data"]["is_no_charge"], True)
        # undo one line → its packing comes back
        res = self.boss.post(f"/api/v1/orders/lines/{a.id}/discount/", {"discount_type": "none"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        inv.refresh_from_db()
        self.assertEqual((inv.packing_charge_amount, inv.total), (D("10.00"), D("242.00")))


class ParcelEndpointTests(_Shop):
    def test_toggle_without_bill_and_noop(self):
        order, _ = self._order()
        res = self._parcel(order, False)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.json()["data"]["is_parcel"], False)
        order.refresh_from_db()
        self.assertFalse(order.is_parcel)
        (row,) = self._audits()
        self.assertEqual(row.actor_id, self.cashier.id)
        self.assertEqual(row.object_id, str(order.id))
        self.assertEqual(row.payload, {"number": order.number, "before": True, "after": False, "invoice_id": ""})
        res = self._parcel(order, False)  # nothing changes → 200, no audit row
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(self._audits()), 1)
        # a later bill follows the flag
        inv = self._bill(order)
        self.assertFalse(inv.packing_applied)
        self.assertEqual(inv.total, D("231.00"))

    def test_open_bill_follows_and_is_recalculated(self):
        order, _ = self._order()
        inv = self._bill(order)
        self.assertEqual(inv.total, D("242.00"))
        res = self._parcel(order, False)
        self.assertEqual(res.status_code, 200, res.content)
        inv.refresh_from_db()
        self.assertFalse(inv.packing_applied)
        self.assertEqual((inv.packing_charge_amount, inv.total), (D("0.00"), D("231.00")))
        self.assertEqual(inv.lines.get().packing_amount, D("0.00"))
        res = self._parcel(order, True, client=self._client(self.waiter))  # floor role, no PIN
        self.assertEqual(res.status_code, 200, res.content)
        inv.refresh_from_db()
        self.assertTrue(inv.packing_applied)
        self.assertEqual((inv.packing_charge_amount, inv.total), (D("10.00"), D("242.00")))
        rows = self._audits()
        self.assertEqual([(r.payload["before"], r.payload["after"], r.payload["invoice_id"]) for r in rows],
                         [(True, False, str(inv.id)), (False, True, str(inv.id))])
        api_inv = self.cash.get(f"/api/v1/billing/invoices/{inv.id}/").json()["data"]
        self.assertEqual((api_inv["packing_applied"], api_inv["packing_charge_amount"]), (True, "10.00"))

    def test_dine_in_guest_packing_everything(self):
        order, _ = self._order(table=self.t1)
        inv = self._bill(order)
        self.assertEqual(inv.total, D("231.00"))
        self.assertEqual(self._parcel(order, True).status_code, 200)
        inv.refresh_from_db()
        self.assertEqual(inv.total, D("242.00"))

    def test_parcel_on_with_shop_off_keeps_bill_without_packing(self):
        order, _ = self._order(table=self.t1)
        inv = self._bill(order)
        Tenant.objects.filter(pk=self.tenant.pk).update(packing_charge_enabled=False)
        self.assertEqual(self._parcel(order, True).status_code, 200)
        inv.refresh_from_db()
        order.refresh_from_db()
        self.assertTrue(order.is_parcel)
        self.assertFalse(inv.packing_applied)
        self.assertEqual(inv.total, D("231.00"))

    def test_closed_bill_never_changes(self):
        order, (a, b) = self._order(self.biryani, self.peanuts)
        closed = self._bill(order, line_ids=[a.id])
        record_payment(tenant=self.tenant, invoice=closed, method="cash", amount=closed.total)
        close_invoice(tenant=self.tenant, invoice=closed)
        res = self._parcel(order, False)
        self.assertEqual(res.status_code, 200, res.content)
        closed.refresh_from_db()
        self.assertEqual((closed.status, closed.packing_applied, closed.packing_charge_amount, closed.total),
                         ("closed", True, D("10.00"), D("242.00")))
        self.assertEqual(self._audits()[-1].payload["invoice_id"], "")
        rest = self._bill(order, line_ids=[b.id])
        self.assertFalse(rest.packing_applied)
        self.assertEqual(rest.total, D("84.00"))

    def test_split_open_bills_all_follow(self):
        order, (a, b) = self._order(self.biryani, self.peanuts)
        inv_a = self._bill(order, line_ids=[a.id])
        inv_b = self._bill(order, line_ids=[b.id])
        self.assertEqual(self._parcel(order, False).status_code, 200)
        inv_a.refresh_from_db()
        inv_b.refresh_from_db()
        self.assertEqual((inv_a.packing_applied, inv_a.total), (False, D("231.00")))
        self.assertEqual((inv_b.packing_applied, inv_b.total), (False, D("84.00")))
        payload = self._audits()[-1].payload
        self.assertEqual(payload["invoice_id"], str(inv_a.id))
        self.assertEqual(payload["invoice_ids"], [str(inv_a.id), str(inv_b.id)])

    def test_total_below_paid_is_refused(self):
        order, _ = self._order()
        inv = self._bill(order)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=D("242.00"))
        res = self._parcel(order, False)
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assertIn("Remove payments first", res.json()["error"]["message"])
        inv.refresh_from_db()
        order.refresh_from_db()
        self.assertTrue(order.is_parcel)
        self.assertEqual((inv.packing_applied, inv.total), (True, D("242.00")))
        self.assertEqual(self._audits(), [])
        # turning it ON with a partial payment is fine (total only grows)
        dine, _ = self._order(table=self.t1)
        dinv = self._bill(dine)
        record_payment(tenant=self.tenant, invoice=dinv, method="cash", amount=D("100.00"))
        self.assertEqual(self._parcel(dine, True).status_code, 200)

    def test_idempotent_replay(self):
        order, _ = self._order()
        inv = self._bill(order)
        key = {"HTTP_IDEMPOTENCY_KEY": "pk-parcel-1"}
        first = self._parcel(order, False, **key)
        self.assertEqual(first.status_code, 200, first.content)
        second = self._parcel(order, False, **key)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second["Idempotent-Replayed"], "true")
        self.assertEqual(len(self._audits()), 1)
        conflict = self._parcel(order, True, **key)  # same key, other body
        self.assertEqual(conflict.status_code, 409)
        inv.refresh_from_db()
        self.assertEqual(inv.total, D("231.00"))

    def test_roles_tenant_and_validation(self):
        order, _ = self._order()
        res = self._parcel(order, False, client=self._client(self.cook))
        self.assertEqual(res.status_code, 403)
        res = self._parcel(order, False, client=self._client(self.other_owner, slug=f"{self.slug}2"))
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json()["error"]["code"], "not_found")
        # the other shop's owner with this shop's slug is not a member
        res = self._parcel(order, False, client=self._client(self.other_owner))
        self.assertIn(res.status_code, (401, 403))
        for body in ({}, {"is_parcel": "maybe"}, {"is_parcel": None}):
            with self.subTest(body=body):
                res = self.cash.post(f"/api/v1/orders/{order.id}/parcel/", body, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.json()["error"]["code"], "validation_error")
        order.refresh_from_db()
        self.assertTrue(order.is_parcel)
        self.assertEqual(self._audits(), [])

    def test_open_bill_needs_billing_rights(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(waiters_can_bill=False)
        waiter = self._client(self.waiter)
        # no open bill → no money changes yet: Cap.ORDERS_WRITE is enough
        order, _ = self._order()
        res = self._parcel(order, False, client=waiter)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self._parcel(order, True, client=waiter).status_code, 200)
        # open bill → the toggle changes the amount due: same rule as bill pricing / discounts
        inv = self._bill(order)
        res = self._parcel(order, False, client=waiter)
        self.assertEqual(res.status_code, 403, res.content)
        self.assertEqual(res.json()["error"]["code"], "bill_forbidden")
        order.refresh_from_db()
        inv.refresh_from_db()
        self.assertEqual((order.is_parcel, inv.packing_applied, inv.total), (True, True, D("242.00")))
        self.assertEqual(len(self._audits()), 2)  # the two toggles before the bill
        # a request that changes nothing is still a 200 (no money moves)
        self.assertEqual(self._parcel(order, True, client=waiter).status_code, 200)
        # waiters may again once the shop allows them to bill; cashiers always
        Tenant.objects.filter(pk=self.tenant.pk).update(waiters_can_bill=True)
        self.assertEqual(self._parcel(order, False, client=waiter).status_code, 200)
        self.assertEqual(self._parcel(order, True).status_code, 200)
        inv.refresh_from_db()
        self.assertEqual(inv.total, D("242.00"))

    def test_closed_order_is_refused(self):
        order, _ = self._order()
        inv = self._bill(order)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.BILLED)
        res = self._parcel(order, False)
        self.assertEqual(res.status_code, 400)
        inv.refresh_from_db()
        self.assertEqual(inv.total, D("242.00"))


class TableMoveTests(_Shop):
    def _move(self, order, table):
        return self.cash.post(f"/api/v1/orders/{order.id}/move-table/", {"table_id": str(table.id)}, format="json")

    def test_shift_takeaway_onto_a_table_turns_parcel_off(self):
        order, _ = self._order()
        inv = self._bill(order)
        res = self._move(order, self.t1)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.json()["data"]["is_parcel"], False)
        inv.refresh_from_db()
        self.assertEqual((inv.packing_applied, inv.total), (False, D("231.00")))
        (row,) = self._audits()
        self.assertEqual(row.payload, {"number": order.number, "before": True, "after": False,
                                       "invoice_id": str(inv.id), "via": "move_table"})
        # and on to another table: nothing more to turn off
        self.assertEqual(self._move(order, self.t2).status_code, 200)
        self.assertEqual(len(self._audits()), 1)

    def test_shift_without_bill_and_takeaway_not_parcel(self):
        order, _ = self._order()
        self.assertEqual(self._move(order, self.t1).status_code, 200)
        order.refresh_from_db()
        self.assertFalse(order.is_parcel)
        self.assertEqual(self._audits()[0].payload["invoice_id"], "")
        counter, _ = self._order()
        self._parcel(counter, False)  # eaten at the counter
        self.assertEqual(self._move(counter, self.t2).status_code, 200)
        self.assertEqual(len(self._audits()), 2)  # the toggle only; the move had nothing to change

    def test_shift_with_fully_paid_open_bill_is_refused(self):
        order, _ = self._order()
        inv = self._bill(order)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        res = self._move(order, self.t1)
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("Remove payments first", res.json()["error"]["message"])
        order.refresh_from_db()
        inv.refresh_from_db()
        self.assertEqual((order.table_id, order.is_parcel, inv.total), (None, True, D("242.00")))

    def test_dine_in_parcel_keeps_flag_on_table_shift(self):
        order, _ = self._order(table=self.t1)
        self._parcel(order, True)
        self.assertEqual(self._move(order, self.t2).status_code, 200)
        order.refresh_from_db()
        self.assertTrue(order.is_parcel)

    def test_merge_and_move_lines_keep_the_target_flag(self):
        target, _ = self._order()  # takeaway parcel
        source, _ = self._order(self.peanuts, table=self.t1)
        res = self.cash.post(f"/api/v1/orders/{target.id}/merge/", {"order_ids": [str(source.id)]}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        target.refresh_from_db()
        self.assertEqual(target.table_id, self.t1.id)  # took the seated guests' table
        self.assertTrue(target.is_parcel)  # merge keeps the target's flag
        lines = list(target.lines.values_list("id", flat=True))
        res = self.cash.post(f"/api/v1/orders/{target.id}/move-lines/",
                             {"line_ids": [str(lines[0])], "to_table_id": str(self.t2.id)}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIs(res.json()["data"]["to_order"]["is_parcel"], False)  # new dine-in ticket
        self.assertIs(res.json()["data"]["from_order"]["is_parcel"], True)


class ReceiptDayCloseCreditTests(_Shop):
    def test_receipt_and_api_payloads(self):
        order, _ = self._order(self.biryani, self.peanuts)
        inv = self._bill(order)
        r = self.cash.get(f"/api/v1/billing/invoices/{inv.id}/receipt/").json()["data"]
        self.assertEqual((r["subtotal"], r["packing_charge_amount"], r["taxable_value"], r["total"]),
                         ("300.00", "15.00", "315.00", "331.00"))
        self.assertEqual([ln["packing_amount"] for ln in r["lines"]], ["10.00", "5.00"])
        self.assertEqual([ln["taxable_value"] for ln in r["lines"]], ["230.00", "85.00"])
        api = self.cash.get(f"/api/v1/billing/invoices/{inv.id}/").json()["data"]
        self.assertEqual((api["packing_applied"], api["packing_charge_amount"]), (True, "15.00"))
        self.assertEqual([(x["packing_unit_charge"], x["packing_amount"]) for x in api["lines"]],
                         [("10.00", "10.00"), ("5.00", "5.00")])
        o = self.cash.get(f"/api/v1/orders/{order.id}/").json()["data"]
        self.assertIs(o["is_parcel"], True)
        dine, _ = self._order(table=self.t1)
        plain = self._bill(dine)
        r = self.cash.get(f"/api/v1/billing/invoices/{plain.id}/receipt/").json()["data"]
        self.assertEqual((r["packing_charge_amount"], r["lines"][0]["packing_amount"]), ("0.00", "0.00"))

    def test_day_close_summary(self):
        start = timezone.now() - timedelta(minutes=5)
        res = self.boss.post("/api/v1/cashdesk/sessions/open/", {"opening_float": "500.00"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        for items, table in (((self.biryani, self.peanuts), None), ((self.biryani,), self.t1)):
            order, _ = self._order(*items, table=table)
            inv = self._bill(order)
            record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
            close_invoice(tenant=self.tenant, invoice=inv)
        open_order, _ = self._order()
        self._bill(open_order)  # open bills are not in the summary
        x = self.boss.get("/api/v1/cashdesk/sessions/current/x-report/").json()["data"]["sales"]
        self.assertEqual(x["packing"], "15.00")
        s = cash_selectors.sales_summary(self.tenant, self.branch, start, timezone.now() + timedelta(minutes=1))
        self.assertEqual((s["bills"], s["packing"], s["subtotal"], s["net_sales"]),
                         (2, "15.00", "520.00", "562.00"))  # 331 + 231
        self.assertEqual({r["rate"]: r["taxable"] for r in s["tax_by_rate"]}["5.00"], "535.00")  # 315 + 220

    def test_credit_note_refunds_packing_proportionally(self):
        order, _ = self._order(qty="2")
        inv = self._bill(order)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        ln = inv.lines.get()
        self.assertEqual((ln.taxable_value, ln.line_total), (D("460.00"), D("483.00")))
        url = f"/api/v1/billing/invoices/{inv.id}/credit-notes/"
        listing = self.boss.get(url).json()["data"]
        row = next(x for x in listing["lines"] if x["invoice_line_id"] == str(ln.id))
        self.assertEqual(row["remaining_total"], "483.00")  # food + packing + GST
        res = self.boss.post(url, {"mode": "lines", "lines": [{"invoice_line_id": str(ln.id), "quantity": "1"}],
                                   "reason_code": "quality", "refund_method": "cash"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        note = res.json()["data"]
        # half the line: 220 food + 10 packing = 230 taxable, GST 5.75 + 5.75
        self.assertEqual(note["lines"][0]["taxable_value"], "230.00")
        self.assertEqual(note["lines"][0]["line_total"], "241.50")
        res = self.boss.post(url, {"mode": "full", "reason_code": "quality", "refund_method": "cash"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        rest = res.json()["data"]
        self.assertEqual(rest["lines"][0]["taxable_value"], "230.00")
        self.assertEqual(D(note["total"]) + D(rest["total"]), D("483.00"))
