from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from apps.catalog.models import MenuItem
from apps.core.services import provision_trial_tenant
from apps.inventory.models import StockItem, StockMovement
from apps.inventory.services import (
    apply_stock_movement,
    create_stock_item,
    deduct_for_menu_sale,
    link_recipe_component,
)


class InventoryTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="invcafe",
            name="Inv Cafe",
            owner_email="owner@invcafe.test",
            password="pass12345",
            features={
                "billing.pos", "orders.kds", "inventory.stock", "inventory.purchasing",
                "inventory.waste", "inventory.transfers",
            },
        )
        self.client = APIClient()
        # Kerala demo seed already ships a "chicken" stock row — reuse it.
        self.chicken = StockItem.objects.for_tenant(self.tenant).filter(sku="chicken").first()
        if self.chicken is None:
            self.chicken = create_stock_item(
                tenant=self.tenant,
                name="Chicken",
                unit="kg",
                qty_on_hand=Decimal("10.000"),
                reorder_level=Decimal("2.000"),
            )
        else:
            self.chicken.qty_on_hand = Decimal("10.000")
            self.chicken.reorder_level = Decimal("2.000")
            self.chicken.save(update_fields=["qty_on_hand", "reorder_level"])
        # Inventory reads now need an owner/manager token (Phase 0 role matrix).
        from rest_framework.authtoken.models import Token

        from apps.core.models import User

        owner = User.objects.get(email="owner@invcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        self.read = {
            "HTTP_X_TENANT_SLUG": "invcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }

    def test_list_stock(self):
        res = self.client.get("/api/v1/inventory/items/", **self.read)
        self.assertEqual(res.status_code, 200)
        skus = [row["sku"] for row in res.data["data"]]
        self.assertEqual(skus.count("chicken"), 1)

    def test_receive_and_low_stock(self):
        apply_stock_movement(
            tenant=self.tenant,
            stock_item=self.chicken,
            kind=StockMovement.Kind.RECEIVE,
            qty_delta=Decimal("1.000"),
            reason="purchase",
        )
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("11.000"))

        apply_stock_movement(
            tenant=self.tenant,
            stock_item=self.chicken,
            kind=StockMovement.Kind.ADJUST,
            qty_delta=Decimal("-9.500"),
            reason="use",
        )
        self.chicken.refresh_from_db()
        res = self.client.get("/api/v1/inventory/low-stock/", **self.read)
        self.assertEqual(res.status_code, 200)
        skus = {i["sku"] for i in res.data["data"]}
        self.assertIn("chicken", skus)

        summary = self.client.get(
            "/api/v1/inventory/low-stock/summary/",
            **self.read,
        )
        self.assertEqual(summary.status_code, 200)
        self.assertGreaterEqual(summary.data["data"]["count"], 1)
        self.assertIn("Chicken", summary.data["data"]["sample_names"])

    def test_low_stock_notify_stub(self):
        from rest_framework.authtoken.models import Token

        from apps.core.models import User
        from apps.inventory.services import notify_low_stock_stub

        self.chicken.qty_on_hand = Decimal("1.000")
        self.chicken.save(update_fields=["qty_on_hand"])
        result = notify_low_stock_stub(tenant=self.tenant)
        self.assertFalse(result["queued"])
        self.assertEqual(result["channel"], "log")
        self.assertGreaterEqual(result["count"], 1)
        self.assertIn("Chicken", result["sample_names"])

        owner = User.objects.get(email="owner@invcafe.test")
        token = Token.objects.get_or_create(user=owner)[0]
        res = self.client.post(
            "/api/v1/inventory/low-stock/notify/",
            {},
            format="json",
            HTTP_X_TENANT_SLUG="invcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["channel"], "log")
        self.assertFalse(res.data["data"]["queued"])

        anon = self.client.post(
            "/api/v1/inventory/low-stock/notify/",
            {},
            format="json",
            HTTP_X_TENANT_SLUG="invcafe",
        )
        self.assertEqual(anon.status_code, 401)

    def test_deduct_for_menu_sale(self):
        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        link_recipe_component(
            tenant=self.tenant,
            menu_item=biryani,
            stock_item=self.chicken,
            qty_per_sale=Decimal("0.250"),
        )
        deduct_for_menu_sale(
            tenant=self.tenant, menu_item=biryani, quantity=Decimal("2")
        )
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("9.500"))

    def test_sale_deduct_can_go_below_zero_but_waste_cannot(self):
        """Q4: a paid bill always closes; the wrong count shows as minus stock."""
        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        link_recipe_component(
            tenant=self.tenant, menu_item=biryani, stock_item=self.chicken,
            qty_per_sale=Decimal("0.250"),
        )
        self.chicken.qty_on_hand = Decimal("0.250")
        self.chicken.save(update_fields=["qty_on_hand"])
        deduct_for_menu_sale(tenant=self.tenant, menu_item=biryani, quantity=Decimal("3"))
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("-0.500"))
        with self.assertRaises(ValueError):
            apply_stock_movement(
                tenant=self.tenant, stock_item=self.chicken,
                kind=StockMovement.Kind.WASTE, qty_delta=Decimal("-1"),
            )

    def test_blocks_oversell_second_customer(self):
        from apps.orders.services import add_order_line, create_order

        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        # Only enough chicken for ONE plate
        self.chicken.qty_on_hand = Decimal("0.250")
        self.chicken.save(update_fields=["qty_on_hand"])
        link_recipe_component(
            tenant=self.tenant,
            menu_item=biryani,
            stock_item=self.chicken,
            qty_per_sale=Decimal("0.250"),
        )
        o1 = create_order(tenant=self.tenant, table_label="T1")
        add_order_line(
            tenant=self.tenant, order=o1, menu_item=biryani, quantity=Decimal("1")
        )
        o2 = create_order(tenant=self.tenant, table_label="T2")
        with self.assertRaises(ValueError) as ctx:
            add_order_line(
                tenant=self.tenant, order=o2, menu_item=biryani, quantity=Decimal("1")
            )
        self.assertIn("Insufficient stock", str(ctx.exception))

    def test_stock_module_off_ignores_recipes(self):
        """plan-modules.md: with Stock off, recipes never block a sale or move stock."""
        from apps.core.services import set_tenant_features
        from apps.inventory.services import restock_for_menu_return
        from apps.orders.services import add_order_line, create_order

        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.chicken.qty_on_hand = Decimal("0.250")
        self.chicken.save(update_fields=["qty_on_hand"])
        link_recipe_component(
            tenant=self.tenant,
            menu_item=biryani,
            stock_item=self.chicken,
            qty_per_sale=Decimal("0.250"),
        )
        set_tenant_features(self.tenant, {"billing.pos", "orders.kds"})

        for label in ("T1", "T2"):  # second plate would oversell with Stock on
            order = create_order(tenant=self.tenant, table_label=label)
            add_order_line(
                tenant=self.tenant, order=order, menu_item=biryani, quantity=Decimal("1")
            )
        self.assertEqual(
            deduct_for_menu_sale(tenant=self.tenant, menu_item=biryani, quantity=Decimal("2")),
            [],
        )
        self.assertEqual(
            restock_for_menu_return(
                tenant=self.tenant, menu_item=biryani, quantity=Decimal("1")
            ),
            [],
        )
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("0.250"))

    def test_movements_api(self):
        apply_stock_movement(
            tenant=self.tenant,
            stock_item=self.chicken,
            kind=StockMovement.Kind.RECEIVE,
            qty_delta=Decimal("2.000"),
            reason="truck",
        )
        apply_stock_movement(
            tenant=self.tenant,
            stock_item=self.chicken,
            kind=StockMovement.Kind.WASTE,
            qty_delta=Decimal("-0.500"),
            reason="spoil",
        )
        res = self.client.get(
            "/api/v1/inventory/movements/",
            **self.read,
        )
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(len(res.data["data"]), 2)
        kinds = {row["kind"] for row in res.data["data"]}
        self.assertIn("receive", kinds)
        self.assertIn("waste", kinds)

        filtered = self.client.get(
            f"/api/v1/inventory/movements/?stock_item={self.chicken.id}&kind=waste",
            **self.read,
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertTrue(all(r["kind"] == "waste" for r in filtered.data["data"]))
        self.assertEqual(filtered.data["data"][0]["reason"], "spoil")

    def test_waste_log_api_and_summary(self):
        from django.contrib.auth import get_user_model
        from rest_framework.authtoken.models import Token

        self.chicken.cost_per_unit = Decimal("200.00")
        self.chicken.save(update_fields=["cost_per_unit"])

        User = get_user_model()
        owner = User.objects.get(email="owner@invcafe.test")
        token, _ = Token.objects.get_or_create(user=owner)
        auth = {
            "HTTP_X_TENANT_SLUG": "invcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        create = self.client.post(
            "/api/v1/inventory/waste/",
            {
                "stock_item_id": str(self.chicken.id),
                "qty": "0.500",
                "category": "spoiled",
                "notes": "fridge warm",
            },
            format="json",
            **auth,
        )
        self.assertEqual(create.status_code, 201)
        self.assertEqual(create.data["data"]["category"], "spoiled")
        self.assertEqual(str(create.data["data"]["qty"]), "0.500")
        self.assertEqual(str(create.data["data"]["estimated_cost"]), "100.00")
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("9.500"))

        from django.utils import timezone

        day = timezone.localdate().isoformat()
        listed = self.client.get(
            f"/api/v1/inventory/waste/?from={day}&to={day}",
            **auth,
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.data["meta"]["count"], 1)
        self.assertEqual(str(listed.data["meta"]["total_cost"]), "100.00")
        self.assertEqual(str(listed.data["meta"]["by_category"]["spoiled"]), "100.00")

        bad = self.client.post(
            "/api/v1/inventory/waste/",
            {
                "stock_item_id": str(self.chicken.id),
                "qty": "0.100",
                "category": "bogus",
            },
            format="json",
            **auth,
        )
        self.assertEqual(bad.status_code, 400)

    def test_stock_receive_batch(self):
        from rest_framework.authtoken.models import Token

        from apps.core.models import User
        from apps.inventory.services import create_stock_receive

        rice = create_stock_item(
            tenant=self.tenant,
            name="Rice",
            unit="kg",
            qty_on_hand=Decimal("5.000"),
        )
        receive = create_stock_receive(
            tenant=self.tenant,
            supplier_name="Metro",
            reference="INV-9",
            lines=[
                {
                    "stock_item_id": self.chicken.id,
                    "qty": Decimal("2.500"),
                    "unit_cost": Decimal("180.00"),
                },
                {"stock_item_id": rice.id, "qty": Decimal("10.000")},
            ],
        )
        self.assertTrue(receive.number.startswith("RCV-"))
        self.assertEqual(receive.lines.count(), 2)
        self.chicken.refresh_from_db()
        rice.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("12.500"))
        self.assertEqual(self.chicken.cost_per_unit, Decimal("180.00"))
        self.assertEqual(rice.qty_on_hand, Decimal("15.000"))

        from apps.inventory.services import create_supplier

        vendor = create_supplier(
            tenant=self.tenant, name="Amul Dairy", phone="999", gstin="29AAAAA0000A1Z5"
        )
        linked = create_stock_receive(
            tenant=self.tenant,
            supplier_id=vendor.id,
            lines=[{"stock_item_id": rice.id, "qty": Decimal("1.000")}],
        )
        self.assertEqual(linked.supplier_id, vendor.id)
        self.assertEqual(linked.supplier_name, "Amul Dairy")

        user = User.objects.get(email="owner@invcafe.test")
        token = Token.objects.get_or_create(user=user)[0]
        auth = {
            "HTTP_X_TENANT_SLUG": "invcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        res_sup = self.client.post(
            "/api/v1/inventory/suppliers/",
            {"name": "Local Veg", "phone": "111"},
            format="json",
            **auth,
        )
        self.assertEqual(res_sup.status_code, 201, res_sup.content)
        self.assertEqual(res_sup.json()["data"]["code"], "local-veg")

        res = self.client.post(
            "/api/v1/inventory/receives/",
            {
                "supplier_name": "Local mart",
                "lines": [
                    {
                        "stock_item_id": str(rice.id),
                        "qty": "1.000",
                        "unit_cost": "40.00",
                    }
                ],
            },
            format="json",
            **auth,
        )
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["data"]["line_count"], 1)
        rice.refresh_from_db()
        self.assertEqual(rice.qty_on_hand, Decimal("17.000"))
        self.assertEqual(rice.cost_per_unit, Decimal("40.00"))

        listed = self.client.get("/api/v1/inventory/receives/", **auth)
        self.assertEqual(listed.status_code, 200)
        self.assertGreaterEqual(len(listed.data["data"]), 3)

        empty = self.client.post(
            "/api/v1/inventory/receives/",
            {"lines": []},
            format="json",
            **auth,
        )
        self.assertEqual(empty.status_code, 400)

    def test_purchase_order_partial_receive(self):
        from rest_framework.authtoken.models import Token

        from apps.core.models import User
        from apps.inventory.models import PurchaseOrder
        from apps.inventory.services import (
            create_purchase_order,
            create_stock_receive,
            create_supplier,
            mark_purchase_order_ordered,
        )

        vendor = create_supplier(tenant=self.tenant, name="Metro Foods")
        po = create_purchase_order(
            tenant=self.tenant,
            supplier=vendor,
            lines=[
                {
                    "stock_item_id": self.chicken.id,
                    "qty_ordered": Decimal("10.000"),
                    "unit_cost": Decimal("170.00"),
                }
            ],
        )
        self.assertTrue(po.number.startswith("PO-"))
        self.assertEqual(po.status, PurchaseOrder.Status.DRAFT)

        po = mark_purchase_order_ordered(po)
        self.assertEqual(po.status, PurchaseOrder.Status.ORDERED)

        before = self.chicken.qty_on_hand
        recv = create_stock_receive(
            tenant=self.tenant,
            purchase_order=po,
            lines=[
                {
                    "stock_item_id": self.chicken.id,
                    "qty": Decimal("4.000"),
                    "unit_cost": Decimal("170.00"),
                }
            ],
        )
        self.assertEqual(recv.purchase_order_id, po.id)
        po.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.Status.PARTIAL)
        line = po.lines.get()
        self.assertEqual(line.qty_received, Decimal("4.000"))
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, before + Decimal("4.000"))

        create_stock_receive(
            tenant=self.tenant,
            purchase_order=po,
            lines=[{"stock_item_id": self.chicken.id, "qty": Decimal("6.000")}],
        )
        po.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.Status.RECEIVED)

        user = User.objects.get(email="owner@invcafe.test")
        token = Token.objects.get_or_create(user=user)[0]
        auth = {
            "HTTP_X_TENANT_SLUG": "invcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        listed = self.client.get(
            "/api/v1/inventory/purchase-orders/?status=ordered,partial",
            **auth,
        )
        self.assertEqual(listed.status_code, 200)
        # fully received — not in open filter
        ids = {row["id"] for row in listed.json()["data"]}
        self.assertNotIn(str(po.id), ids)

        draft = self.client.post(
            "/api/v1/inventory/purchase-orders/",
            {
                "supplier_id": str(vendor.id),
                "lines": [
                    {"stock_item_id": str(self.chicken.id), "qty_ordered": "2.000"}
                ],
            },
            format="json",
            **auth,
        )
        self.assertEqual(draft.status_code, 201, draft.content)
        po_id = draft.json()["data"]["id"]
        ordered = self.client.post(
            f"/api/v1/inventory/purchase-orders/{po_id}/order/",
            {},
            format="json",
            **auth,
        )
        self.assertEqual(ordered.status_code, 200)
        self.assertEqual(ordered.json()["data"]["status"], "ordered")

        over = self.client.post(
            "/api/v1/inventory/receives/",
            {
                "purchase_order_id": po_id,
                "lines": [
                    {"stock_item_id": str(self.chicken.id), "qty": "99.000"}
                ],
            },
            format="json",
            **auth,
        )
        self.assertEqual(over.status_code, 400)

    def test_stock_transfer_between_branches(self):
        from rest_framework.authtoken.models import Token

        from apps.core.branch_services import create_branch, ensure_default_branch
        from apps.core.models import PlanFeature, User
        from apps.inventory.models import StockItem, StockMovement
        from apps.inventory.services import create_stock_transfer

        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan,
            feature_key="tenant.branches",
            defaults={"enabled": True},
        )
        main = ensure_default_branch(tenant=self.tenant)
        east = create_branch(tenant=self.tenant, code="east", name="East")

        transfer = create_stock_transfer(
            tenant=self.tenant,
            from_branch=main,
            to_branch=east,
            notes="restock east",
            lines=[{"stock_item_id": self.chicken.id, "qty": Decimal("3.000")}],
        )
        self.assertTrue(transfer.number.startswith("XFR-"))
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("7.000"))
        dest = StockItem.objects.for_tenant(self.tenant).get(branch=east, sku="chicken")
        self.assertEqual(dest.qty_on_hand, Decimal("3.000"))
        kinds = set(
            StockMovement.objects.for_tenant(self.tenant)
            .filter(reason__startswith=f"transfer:{transfer.number}")
            .values_list("kind", flat=True)
        )
        self.assertEqual(
            kinds,
            {StockMovement.Kind.TRANSFER_OUT, StockMovement.Kind.TRANSFER_IN},
        )

        user = User.objects.get(email="owner@invcafe.test")
        token = Token.objects.get_or_create(user=user)[0]
        auth = {
            "HTTP_X_TENANT_SLUG": "invcafe",
            "HTTP_AUTHORIZATION": f"Token {token.key}",
        }
        res = self.client.post(
            "/api/v1/inventory/transfers/",
            {
                "from_branch_id": str(main.id),
                "to_branch_id": str(east.id),
                "lines": [
                    {"stock_item_id": str(self.chicken.id), "qty": "1.000"},
                ],
            },
            format="json",
            **auth,
        )
        self.assertEqual(res.status_code, 201, res.data)
        self.chicken.refresh_from_db()
        dest.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("6.000"))
        self.assertEqual(dest.qty_on_hand, Decimal("4.000"))

        listed = self.client.get(
            "/api/v1/inventory/transfers/?scope=all", **auth
        )
        self.assertEqual(listed.status_code, 200)
        self.assertGreaterEqual(len(listed.data["data"]), 2)

        same = self.client.post(
            "/api/v1/inventory/transfers/",
            {
                "from_branch_id": str(main.id),
                "to_branch_id": str(main.id),
                "lines": [
                    {"stock_item_id": str(self.chicken.id), "qty": "0.100"},
                ],
            },
            format="json",
            **auth,
        )
        self.assertEqual(same.status_code, 400)

        east_items = self.client.get(
            f"/api/v1/inventory/items/?branch={east.id}",
            **auth,
        )
        self.assertEqual(east_items.status_code, 200)
        self.assertTrue(
            any(i["sku"] == "chicken" for i in east_items.data["data"])
        )

    def test_tenant_isolation(self):
        other = provision_trial_tenant(
            slug="otherinv",
            name="Other",
            owner_email="o@otherinv.test",
            password="pass12345",
        )
        create_stock_item(tenant=other, name="Oil", unit="L", qty_on_hand=Decimal("5"))
        mine = set(StockItem.objects.for_tenant(self.tenant).values_list("id", flat=True))
        theirs = set(StockItem.objects.for_tenant(other).values_list("id", flat=True))
        self.assertFalse(mine & theirs)
