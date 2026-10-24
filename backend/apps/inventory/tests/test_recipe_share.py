"""Size share of a recipe — inventory.md § RecipeComponent, reporting.md § Item profit.

Stock used = ``qty_per_sale × MenuItemVariant.recipe_share × quantity`` on every recipe path:
deduction at close, credit-note restock and the anti-oversell gate. Share 1 (the default) is
the behaviour from before the field existed.
"""
from __future__ import annotations

from decimal import Decimal

from django.test import TestCase

from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.catalog.models import MenuItemVariant
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.services import provision_trial_tenant
from apps.inventory.models import StockMovement
from apps.inventory.services import (
    create_stock_item,
    deduct_for_menu_sale,
    link_recipe_component,
    reserved_stock_qty,
    restock_for_menu_return,
)


class RecipeShareStockTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug="sharestock",
            name="Share Stock",
            owner_email="owner@sharestock.test",
            password="pass12345",
            features={"billing.pos", "orders.kds", "inventory.stock"},
            seed_demo=False,
        )
        t = cls.tenant
        cat = create_category(tenant=t, name="Grill")
        cls.alfaham = create_menu_item(tenant=t, category=cat, name="Alfaham", base_price=Decimal("400"))
        cls.quarter = add_variant(
            tenant=t, item=cls.alfaham, name="Quarter", price=Decimal("120"), recipe_share=Decimal("0.25")
        )
        cls.full = add_variant(tenant=t, item=cls.alfaham, name="Full", price=Decimal("400"))
        cls.chicken = create_stock_item(
            tenant=t, name="Chicken", unit="kg", qty_on_hand=Decimal("10.000"), cost_per_unit=Decimal("300")
        )
        cls.oil = create_stock_item(tenant=t, name="Oil", unit="L", qty_on_hand=Decimal("5.000"))
        link_recipe_component(tenant=t, menu_item=cls.alfaham, stock_item=cls.chicken, qty_per_sale=Decimal("1.000"))
        link_recipe_component(tenant=t, menu_item=cls.alfaham, stock_item=cls.oil, qty_per_sale=Decimal("0.040"))

    def _on_hand(self):
        self.chicken.refresh_from_db()
        self.oil.refresh_from_db()
        return self.chicken.qty_on_hand, self.oil.qty_on_hand

    def _close(self, variant, qty):
        t = self.tenant
        inv = create_invoice(tenant=t)
        add_invoice_line(tenant=t, invoice=inv, menu_item=self.alfaham, variant=variant, quantity=Decimal(qty))
        inv.refresh_from_db()
        record_payment(tenant=t, invoice=inv, method="cash", amount=inv.total)
        return close_invoice(tenant=t, invoice=inv)

    def test_quarter_share_deducts_a_quarter_at_close(self):
        self._close(self.quarter, "2")
        self.assertEqual(self._on_hand(), (Decimal("9.500"), Decimal("4.980")))
        move = StockMovement.objects.filter(stock_item=self.chicken).latest("created_at")
        self.assertEqual(move.kind, StockMovement.Kind.SALE_DEDUCT)
        self.assertEqual(move.qty_delta, Decimal("-0.500"))
        self.assertEqual(move.qty_after, Decimal("9.500"))
        self.assertEqual(move.reason, "sale:alfaham/Quarter×2.000")

    def test_default_share_is_the_old_full_recipe(self):
        self.assertEqual(self.full.recipe_share, Decimal("1"))
        self._close(self.full, "2")
        self.assertEqual(self._on_hand(), (Decimal("8.000"), Decimal("4.920")))
        self._close(None, "1")  # no size: the whole recipe, as before
        self.assertEqual(self._on_hand(), (Decimal("7.000"), Decimal("4.880")))
        # Same movements with or without the default-share size.
        with_size = deduct_for_menu_sale(
            tenant=self.tenant, menu_item=self.alfaham, quantity=Decimal("3"), variant=self.full
        )
        without = deduct_for_menu_sale(tenant=self.tenant, menu_item=self.alfaham, quantity=Decimal("3"))
        self.assertEqual(
            [(m.stock_item_id, m.qty_delta) for m in with_size],
            [(m.stock_item_id, m.qty_delta) for m in without],
        )
        self.assertEqual(self._on_hand(), (Decimal("1.000"), Decimal("4.640")))

    def test_db_default_share_row_deducts_full(self):
        legacy = MenuItemVariant.objects.create(
            tenant=self.tenant, item=self.alfaham, name="Plate", price=Decimal("400")
        )
        legacy.refresh_from_db()
        deduct_for_menu_sale(tenant=self.tenant, menu_item=self.alfaham, quantity=Decimal("1"), variant=legacy)
        self.assertEqual(self._on_hand()[0], Decimal("9.000"))

    def test_odd_share_rounds_to_stock_scale(self):
        third = add_variant(
            tenant=self.tenant, item=self.alfaham, name="Third", price=Decimal("150"),
            recipe_share=Decimal("0.333"),
        )
        moves = deduct_for_menu_sale(tenant=self.tenant, menu_item=self.alfaham, quantity=Decimal("1"), variant=third)
        by_item = {m.stock_item_id: m for m in moves}
        self.assertEqual(by_item[self.oil.id].qty_delta, Decimal("-0.013"))  # 0.04 × 0.333 = 0.01332
        self.assertEqual(self._on_hand(), (Decimal("9.667"), Decimal("4.987")))

    def test_credit_note_restock_uses_the_same_share(self):
        moves = restock_for_menu_return(
            tenant=self.tenant, menu_item=self.alfaham, quantity=Decimal("2"), variant=self.quarter
        )
        self.assertEqual({m.qty_delta for m in moves}, {Decimal("0.500"), Decimal("0.020")})
        self.assertEqual(self._on_hand(), (Decimal("10.500"), Decimal("5.020")))
        self.assertTrue(all(m.reason == "return:alfaham/Quarter×2" for m in moves))

    def test_credit_note_with_restock_returns_the_size_share(self):
        from apps.fiscal.services import create_credit_note

        inv = self._close(self.quarter, "4")
        self.assertEqual(self._on_hand()[0], Decimal("9.000"))
        line = inv.lines.get()
        create_credit_note(
            tenant=self.tenant,
            invoice=inv,
            mode="lines",
            reason_code="returned",
            refund_method="cash",
            lines=[{"invoice_line_id": line.id, "quantity": Decimal("2")}],
            restock=True,
        )
        self.assertEqual(self._on_hand()[0], Decimal("9.500"))

    def test_variant_of_another_item_is_refused(self):
        other = create_menu_item(
            tenant=self.tenant, category=self.alfaham.category, name="Shawai", base_price=Decimal("300")
        )
        with self.assertRaises(ValueError):
            deduct_for_menu_sale(tenant=self.tenant, menu_item=other, quantity=Decimal("1"), variant=self.quarter)
        with self.assertRaises(ValueError):
            restock_for_menu_return(tenant=self.tenant, menu_item=other, quantity=Decimal("1"), variant=self.quarter)

    def test_oversell_gate_and_reservations_use_the_share(self):
        from apps.orders.services import add_order_line, create_order

        self.chicken.qty_on_hand = Decimal("0.500")
        self.chicken.save(update_fields=["qty_on_hand"])
        order = create_order(tenant=self.tenant, table_label="T1")
        # Two quarters fit in half a kilo; a full one no longer does.
        add_order_line(tenant=self.tenant, order=order, menu_item=self.alfaham, variant=self.quarter)
        self.assertEqual(
            reserved_stock_qty(tenant=self.tenant, stock_item_id=self.chicken.id), Decimal("0.250")
        )
        add_order_line(tenant=self.tenant, order=order, menu_item=self.alfaham, variant=self.quarter)
        with self.assertRaises(ValueError) as ctx:
            add_order_line(tenant=self.tenant, order=order, menu_item=self.alfaham, variant=self.quarter)
        self.assertIn("Insufficient stock for Chicken", str(ctx.exception))

        bill = create_invoice(tenant=self.tenant)
        with self.assertRaises(ValueError):
            add_invoice_line(tenant=self.tenant, invoice=bill, menu_item=self.alfaham, variant=self.full)
