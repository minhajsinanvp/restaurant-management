"""Modifiers on order lines, bills, receipts, KDS and KOT — docs/v2/types/modifiers.md."""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.billing.receipt import build_receipt
from apps.billing.services import close_invoice, record_payment
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.catalog.modifier_services import (
    ModifierSelectionError,
    create_modifier_group,
    set_item_modifier_groups,
    update_modifier_group,
    update_modifier_option,
)
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.fiscal.receipt import build_credit_note_receipt
from apps.fiscal.services import create_credit_note, remaining_for_invoice
from apps.orders.models import OrderLine
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    void_order_line,
)
from apps.printjobs.models import PrintJob


class _ModShop(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="modord", name="Mod Ord", owner_email="owner@modord.test", password="pass12345"
        )
        cls.other = provision_trial_tenant(
            slug="modord2", name="Other", owner_email="owner@modord2.test", password="pass12345"
        )
        cls.dosa = MenuItem.objects.for_tenant(cls.tenant).get(slug="dosa")
        cls.masala = MenuItemVariant.objects.for_tenant(cls.tenant).get(item=cls.dosa, name="Masala")
        cls.plain_item = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")
        cls.spice = create_modifier_group(
            tenant=cls.tenant, name="Spice level", min_select=1, max_select=1,
            options=[{"name": "Mild spice", "price": "0"}, {"name": "Medium spice", "price": "0"},
                     {"name": "Extra spicy", "price": "0"}],
        )
        cls.addons = create_modifier_group(
            tenant=cls.tenant, name="Add-ons", min_select=0, max_select=2,
            options=[{"name": "Extra cheese", "price": "20"}, {"name": "Egg", "price": "15"},
                     {"name": "Extra chutney", "price": "0"}],
        )
        set_item_modifier_groups(tenant=cls.tenant, item=cls.dosa, group_ids=[cls.spice.id, cls.addons.id])
        cls.opt = {o.name: o for o in [*cls.spice.options.all(), *cls.addons.options.all()]}
        owner = User.objects.get(email="owner@modord.test")
        cls.token = Token.objects.get_or_create(user=owner)[0].key

    def setUp(self):
        self.client = APIClient()

    def ids(self, *names):
        return [str(self.opt[n].id) for n in names]

    def add(self, order, *names, item=None, variant=None, quantity="1"):
        return add_order_line(
            tenant=self.tenant, order=order, menu_item=item or self.dosa,
            variant=self.masala if variant is None and item is None else variant,
            quantity=Decimal(quantity), modifier_option_ids=self.ids(*names),
        )

    def post_line(self, order, body, headers=None):
        return self.client.post(
            f"/api/v1/orders/{order.id}/lines/", body, format="json",
            HTTP_X_TENANT_SLUG="modord", HTTP_AUTHORIZATION=f"Token {self.token}", **(headers or {}),
        )


class AddLineValidationTests(_ModShop):
    def test_snapshot_and_unit_price(self):
        order = create_order(tenant=self.tenant, table_label="T1")
        # given out of order: snapshot follows link order (spice, add-ons) then option sort
        line = self.add(order, "Egg", "Extra cheese", "Medium spice")
        self.assertEqual(line.unit_price, Decimal("125.00"))  # 90 + 20 + 15
        self.assertEqual(line.name_snapshot, "Dosa (Masala)")
        self.assertEqual([m["name"] for m in line.modifiers], ["Medium spice", "Extra cheese", "Egg"])
        self.assertEqual(line.modifiers[1], {
            "option_id": str(self.opt["Extra cheese"].id), "group_id": str(self.addons.id),
            "group_name": "Add-ons", "name": "Extra cheese", "price": "20.00",
        })
        # catalog price changes later never touch the snapshot
        update_modifier_option(tenant=self.tenant, option=self.opt["Extra cheese"], fields={"price": "99"})
        line.refresh_from_db()
        self.assertEqual(line.unit_price, Decimal("125.00"))
        self.assertEqual(line.modifiers[1]["price"], "20.00")

    def test_api_add_line_with_modifiers(self):
        order = create_order(tenant=self.tenant, table_label="T2")
        res = self.post_line(order, {
            "menu_item_id": str(self.dosa.id), "variant_id": str(self.masala.id), "quantity": "2",
            "modifier_option_ids": self.ids("Mild spice", "Extra chutney"),
        })
        self.assertEqual(res.status_code, 200, res.content)
        line = res.json()["data"]["lines"][0]
        self.assertEqual(line["unit_price"], "90.00")
        self.assertEqual([m["name"] for m in line["modifiers"]], ["Mild spice", "Extra chutney"])
        self.assertEqual(set(line["modifiers"][0]), {"option_id", "group_id", "group_name", "name", "price"})
        # same item, different modifiers → separate lines
        self.post_line(order, {"menu_item_id": str(self.dosa.id), "variant_id": str(self.masala.id),
                               "modifier_option_ids": self.ids("Extra spicy")})
        self.assertEqual(OrderLine.objects.for_tenant(self.tenant).filter(order=order).count(), 2)

    def test_item_without_groups(self):
        order = create_order(tenant=self.tenant, table_label="T3")
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.plain_item)
        self.assertEqual(line.modifiers, [])
        self.assertEqual(line.unit_price, self.plain_item.base_price)
        res = self.post_line(order, {"menu_item_id": str(self.plain_item.id),
                                     "modifier_option_ids": self.ids("Egg")})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "validation_error")
        self.assertIn("has no modifiers", res.json()["error"]["message"])

    def test_validation_errors(self):
        order = create_order(tenant=self.tenant, table_label="T4")
        cases = [
            ([], "Choose Spice level"),  # required group missing
            (["Mild spice", "Extra spicy"], "Pick at most 1 from Spice level"),
            (["Mild spice", "Egg", "Extra cheese", "Extra chutney"], "Pick at most 2 from Add-ons"),
            (["Mild spice", "Mild spice"], "picked twice in Spice level"),
        ]
        for names, msg in cases:
            with self.subTest(names=names):
                res = self.post_line(order, {"menu_item_id": str(self.dosa.id),
                                             "variant_id": str(self.masala.id),
                                             "modifier_option_ids": self.ids(*names)})
                self.assertEqual(res.status_code, 400, res.content)
                err = res.json()["error"]
                self.assertEqual(err["code"], "validation_error")
                self.assertIn(msg, err["message"])
        self.assertFalse(OrderLine.objects.for_tenant(self.tenant).filter(order=order).exists())

    def test_min_select_above_one(self):
        update_modifier_group(tenant=self.tenant, group=self.addons, fields={"min_select": 2})
        order = create_order(tenant=self.tenant, table_label="T5")
        with self.assertRaisesMessage(ModifierSelectionError, "Choose at least 2 from Add-ons"):
            self.add(order, "Mild spice", "Egg")
        self.add(order, "Mild spice", "Egg", "Extra chutney")

    def test_unlinked_inactive_and_foreign_options(self):
        order = create_order(tenant=self.tenant, table_label="T6")
        unlinked = create_modifier_group(tenant=self.tenant, name="Drinks size",
                                         options=[{"name": "Large", "price": "10"}])
        foreign = create_modifier_group(tenant=self.other, name="Spice level", min_select=1,
                                        options=[{"name": "Mild spice", "price": "0"}])
        large = str(unlinked.options.get().id)
        their = str(foreign.options.get().id)
        base = {"menu_item_id": str(self.dosa.id), "variant_id": str(self.masala.id)}
        res = self.post_line(order, {**base, "modifier_option_ids": [*self.ids("Mild spice"), large]})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Large (Drinks size) is not an option for Dosa", res.json()["error"]["message"])
        res = self.post_line(order, {**base, "modifier_option_ids": [their]})
        self.assertEqual(res.status_code, 400)
        msg = res.json()["error"]["message"]
        self.assertNotIn(str(self.other.id), msg)
        self.assertIn("not available for Dosa", msg)
        # option deactivated (e.g. while the POS was offline) → replay fails, no leniency
        update_modifier_option(tenant=self.tenant, option=self.opt["Egg"], fields={"is_active": False})
        res = self.post_line(order, {**base, "modifier_option_ids": self.ids("Mild spice", "Egg")},
                             headers={"HTTP_X_OFFLINE_REPLAY": "1"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Egg (Add-ons) is no longer available", res.json()["error"]["message"])
        # inactive group: hidden, not validated, its options rejected
        update_modifier_group(tenant=self.tenant, group=self.spice, fields={"is_active": False})
        line = self.add(order, "Extra cheese")
        self.assertEqual(line.unit_price, Decimal("110.00"))
        with self.assertRaisesMessage(ModifierSelectionError, "no longer available"):
            self.add(order, "Mild spice")
        self.assertEqual(OrderLine.objects.for_tenant(self.tenant).filter(order=order).count(), 1)


class BillingWithModifiersTests(_ModShop):
    def _billed(self):
        order = create_order(tenant=self.tenant, table_label="T7")
        line = self.add(order, "Medium spice", "Extra cheese", quantity="2")  # 110 × 2
        plain = add_order_line(tenant=self.tenant, order=order, menu_item=self.plain_item)
        send_to_kitchen(tenant=self.tenant, order=order)
        # catalog moves after the order: the bill must use the order line snapshot
        update_modifier_option(tenant=self.tenant, option=self.opt["Extra cheese"], fields={"price": "50"})
        self.masala.price = Decimal("300.00")
        self.masala.save(update_fields=["price"])
        create_invoice_from_order(tenant=self.tenant, order=order)
        order.refresh_from_db()
        return order, line, plain, Invoice.objects.get(pk=order.invoice_id)

    def test_bill_uses_snapshot_price_and_copies_modifiers(self):
        order, line, plain, inv = self._billed()
        inv_line = inv.lines.get(menu_item=self.dosa)
        self.assertEqual(inv_line.unit_price, Decimal("110.00"))
        self.assertEqual(inv_line.line_subtotal, Decimal("220.00"))
        self.assertEqual(inv_line.modifiers, line.modifiers)
        self.assertEqual(inv_line.name_snapshot, "Dosa (Masala)")
        self.assertEqual(inv_line.hsn_sac_code, self.dosa.hsn_sac_code or "996331")
        self.assertEqual(inv.lines.get(menu_item=self.plain_item).modifiers, [])
        self.assertEqual(inv.subtotal, Decimal("220.00") + plain.unit_price)
        # invoice API exposes the snapshot
        res = self.client.get(f"/api/v1/billing/invoices/{inv.id}/", HTTP_X_TENANT_SLUG="modord",
                              HTTP_AUTHORIZATION=f"Token {self.token}")
        api_line = next(ln for ln in res.json()["data"]["lines"] if ln["menu_item"] == str(self.dosa.id))
        self.assertEqual([m["name"] for m in api_line["modifiers"]], ["Medium spice", "Extra cheese"])

    def test_receipt_payload_and_credit_note(self):
        order, line, plain, inv = self._billed()
        receipt = build_receipt(tenant=self.tenant, invoice=inv)
        # Bills print the size short (receipt.md § Bill looks › Size short names): Masala → M.
        rl = next(r for r in receipt["lines"] if r["name"] == "Dosa (M)")
        self.assertEqual(rl["modifiers"], [{"name": "Medium spice", "price": "0.00"},
                                           {"name": "Extra cheese", "price": "20.00"}])
        self.assertEqual(rl["unit_price"], "110.00")
        other = next(r for r in receipt["lines"] if r["name"] != "Dosa (M)")
        self.assertEqual(other["modifiers"], [])

        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        inv_line = inv.lines.get(menu_item=self.dosa)
        rem = remaining_for_invoice(inv)
        rem_line = next(r for r in rem["lines"] if r["invoice_line_id"] == str(inv_line.id))
        self.assertEqual([m["name"] for m in rem_line["modifiers"]], ["Medium spice", "Extra cheese"])
        note = create_credit_note(
            tenant=self.tenant, invoice=inv, mode="lines", reason_code="returned",
            refund_method="cash", lines=[{"invoice_line_id": inv_line.id, "quantity": "1"}],
        )
        cn_line = note.lines.get()
        self.assertEqual(cn_line.modifiers, inv_line.modifiers)
        self.assertEqual(cn_line.unit_price, Decimal("110.00"))
        printable = build_credit_note_receipt(note)
        self.assertEqual(printable["lines"][0]["modifiers"][1], {"name": "Extra cheese", "price": "20.00"})

    def test_direct_invoice_line_still_prices_from_catalog(self):
        from apps.billing.services import add_invoice_line, create_invoice

        inv = create_invoice(tenant=self.tenant)
        ln = add_invoice_line(tenant=self.tenant, invoice=inv, menu_item=self.dosa, variant=self.masala)
        self.assertEqual(ln.unit_price, self.masala.price)
        self.assertEqual(ln.modifiers, [])


class KitchenPayloadTests(_ModShop):
    def kot_payloads(self, order):
        return [
            j.payload for j in PrintJob.objects.for_tenant(self.tenant)
            .filter(order=order, kind=PrintJob.Kind.KOT).order_by("created_at")
        ]

    def test_kds_payload_lists_names(self):
        order = create_order(tenant=self.tenant, table_label="T8")
        self.add(order, "Extra spicy", "Egg")
        add_order_line(tenant=self.tenant, order=order, menu_item=self.plain_item)
        send_to_kitchen(tenant=self.tenant, order=order)
        kitchen = User.objects.create_user(
            tenant=self.tenant, login_name="kdsmod", password="pass12345", role=User.Role.KITCHEN
        )
        token = Token.objects.get_or_create(user=kitchen)[0].key
        res = self.client.get("/api/v1/orders/kds/", HTTP_X_TENANT_SLUG="modord",
                              HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(res.status_code, 200)
        ticket = next(o for o in res.json()["data"] if o["number"] == order.number)
        by_name = {ln["name_snapshot"]: ln for ln in ticket["lines"]}
        self.assertEqual(by_name["Dosa (Masala)"]["modifiers"], ["Extra spicy", "Egg"])
        self.assertEqual(by_name[self.plain_item.name]["modifiers"], [])

    def test_kot_payload_new_and_cancel(self):
        order = create_order(tenant=self.tenant, table_label="T9")
        line = self.add(order, "Mild spice", "Extra cheese", "Egg")
        add_order_line(tenant=self.tenant, order=order, menu_item=self.plain_item)
        send_to_kitchen(tenant=self.tenant, order=order)
        (kot,) = self.kot_payloads(order)
        rows = {r["name"]: r for r in kot["lines"]}
        self.assertEqual(rows["Dosa (Masala)"]["modifiers"], ["Mild spice", "Extra cheese", "Egg"])
        self.assertEqual(rows[self.plain_item.name]["modifiers"], [])
        line.refresh_from_db()
        void_order_line(tenant=self.tenant, line=line, reason="guest changed mind")
        cancel = self.kot_payloads(order)[-1]
        self.assertEqual(cancel["kot_type"], "cancel")
        self.assertEqual(cancel["lines"][0]["modifiers"], ["Mild spice", "Extra cheese", "Egg"])
        self.assertTrue(cancel["lines"][0]["cancelled"])

    def test_cancel_order_kot_includes_modifiers(self):
        order = create_order(tenant=self.tenant, table_label="T10")
        self.add(order, "Medium spice")
        send_to_kitchen(tenant=self.tenant, order=order)
        cancel_order(tenant=self.tenant, order=order, reason="table left")
        cancel = self.kot_payloads(order)[-1]
        self.assertEqual(cancel["kot_type"], "cancel")
        self.assertEqual(cancel["lines"][0]["modifiers"], ["Medium spice"])

    def test_kot_modifier_limits(self):
        big = create_modifier_group(
            tenant=self.tenant, name="Toppings", max_select=20,
            options=[{"name": f"Topping {i:02d} " + "x" * 50, "price": "1"} for i in range(15)],
        )
        set_item_modifier_groups(tenant=self.tenant, item=self.plain_item, group_ids=[big.id])
        order = create_order(tenant=self.tenant, table_label="T11")
        line = add_order_line(
            tenant=self.tenant, order=order, menu_item=self.plain_item,
            modifier_option_ids=[o.id for o in big.options.all()],
        )
        self.assertEqual(len(line.modifiers), 15)
        self.assertEqual(line.unit_price, self.plain_item.base_price + Decimal("15.00"))
        send_to_kitchen(tenant=self.tenant, order=order)
        mods = self.kot_payloads(order)[0]["lines"][0]["modifiers"]
        self.assertEqual(len(mods), 12)
        self.assertTrue(all(len(m) <= 40 for m in mods))
        self.assertTrue(mods[0].startswith("Topping 00"))
