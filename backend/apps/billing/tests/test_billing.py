from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    record_payment,
    set_invoice_pricing,
)
from apps.catalog.models import MenuItem
from apps.core.services import provision_trial_tenant
from apps.inventory.models import StockItem, StockMovement
from apps.inventory.services import create_stock_item
from apps.production.models import ProductionRecipeLine

User = get_user_model()


class BillingTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="billcafe",
            name="Bill Cafe",
            owner_email="owner@billcafe.test",
            password="pass12345",
            features={
                "billing.pos", "orders.kds", "inventory.stock", "settings.tax",
                "billing.bills", "hardware.print",
            },
        )
        self.user = User.objects.get(email="owner@billcafe.test")
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.chicken = create_stock_item(
            tenant=self.tenant,
            name="Chicken",
            unit="kg",
            qty_on_hand=Decimal("10.000"),
            reorder_level=Decimal("1.000"),
        )
        # A Production recipe no longer moves stock on a sale (production-vs-sales.md).
        ProductionRecipeLine.objects.create(
            tenant=self.tenant,
            menu_item=self.biryani,
            stock_item=self.chicken,
            qty_min=Decimal("0.250"),
            qty_normal=Decimal("0.250"),
            qty_max=Decimal("0.250"),
        )
        self.client = APIClient()

    def test_create_line_pay_close_leaves_stock(self):
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("2"),
            tax_rate=Decimal("5.00"),
        )
        inv.refresh_from_db()
        # 2 * 220 = 440; tax 5% = 22; total 462
        self.assertEqual(inv.subtotal, Decimal("440.00"))
        self.assertEqual(inv.tax_amount, Decimal("22.00"))
        self.assertEqual(inv.total, Decimal("462.00"))

        record_payment(
            tenant=self.tenant,
            invoice=inv,
            method="upi",
            amount=inv.total,
            reference="UPI123",
        )
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.CLOSED)
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("10.000"))
        self.assertFalse(StockMovement.objects.for_tenant(self.tenant).exists())

    def test_client_uuid_idempotent(self):
        import uuid

        cid = uuid.uuid4()
        a = create_invoice(tenant=self.tenant, client_uuid=cid)
        b = create_invoice(tenant=self.tenant, client_uuid=cid)
        self.assertEqual(a.id, b.id)

    def test_fy_invoice_number_series(self):
        from datetime import date

        from apps.billing.services import financial_year_label, _tenant_local_today

        today = _tenant_local_today(self.tenant)
        fy = financial_year_label(on=today)
        # Open bills carry a provisional reference; the fiscal number comes at close
        # (gapless series — docs/v2/types/invoice-numbering.md).
        a = create_invoice(tenant=self.tenant)
        b = create_invoice(tenant=self.tenant)
        self.assertTrue(a.number.startswith("OPEN-"))
        for inv in (b, a):  # close order decides the number, not create order
            add_invoice_line(
                tenant=self.tenant, invoice=inv, menu_item=self.biryani, quantity=Decimal("1")
            )
            inv.refresh_from_db()
            record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
            close_invoice(tenant=self.tenant, invoice=inv)
            inv.refresh_from_db()
        self.assertEqual(b.number, f"{fy}-0001")
        self.assertEqual(a.number, f"{fy}-0002")
        self.assertEqual(a.financial_year, fy)

        self.assertEqual(financial_year_label(on=date(2026, 9, 8)), "2627")
        self.assertEqual(financial_year_label(on=date(2026, 3, 15)), "2526")
        self.assertEqual(financial_year_label(on=date(2026, 4, 1)), "2627")

    def test_split_pay_then_close(self):
        from apps.billing.services import invoice_amount_due

        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("1"),
            tax_rate=Decimal("5.00"),
        )
        inv.refresh_from_db()
        # 220 + 11 = 231
        self.assertEqual(inv.total, Decimal("231.00"))
        record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=Decimal("100.00")
        )
        record_payment(
            tenant=self.tenant, invoice=inv, method="upi", amount=Decimal("131.00")
        )
        inv.refresh_from_db()
        self.assertEqual(invoice_amount_due(inv), Decimal("0.00"))
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.CLOSED)

        inv2 = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv2,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        inv2.refresh_from_db()
        with self.assertRaises(ValueError):
            record_payment(
                tenant=self.tenant,
                invoice=inv2,
                method="cash",
                amount=inv2.total + Decimal("1.00"),
            )
        with self.assertRaises(ValueError):
            close_invoice(tenant=self.tenant, invoice=inv2)

    def test_list_api(self):
        create_invoice(tenant=self.tenant)
        # Invoice list is no longer readable anonymously (Phase 0 tenant auth).
        from rest_framework.authtoken.models import Token

        anon = self.client.get("/api/v1/billing/invoices/", HTTP_X_TENANT_SLUG="billcafe")
        self.assertEqual(anon.status_code, 401)
        token, _ = Token.objects.get_or_create(user=self.user)
        res = self.client.get(
            "/api/v1/billing/invoices/",
            HTTP_X_TENANT_SLUG="billcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["ok"])
        self.assertGreaterEqual(len(res.data["data"]), 1)

    def test_receipt_api(self):
        from rest_framework.authtoken.models import Token

        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("1"),
        )
        inv.refresh_from_db()
        record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=inv.total
        )
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        token = Token.objects.create(user=self.user)
        res = self.client.get(
            f"/api/v1/billing/invoices/{inv.id}/receipt/",
            HTTP_X_TENANT_SLUG="billcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["invoice_number"], inv.number)
        self.assertEqual(res.data["data"]["shop_code"], "billcafe")
        self.assertEqual(len(res.data["data"]["lines"]), 1)

    def test_discard_unpaid_open_invoice_releases_lines(self):
        from rest_framework.authtoken.models import Token

        from apps.orders.models import OrderLine
        from apps.orders.services import (
            add_order_line,
            create_invoice_from_order,
            create_order,
        )

        order = create_order(tenant=self.tenant, table_label="T9")
        line = add_order_line(
            tenant=self.tenant,
            order=order,
            menu_item=self.biryani,
            quantity=Decimal("1"),
            seat="A",
        )
        create_invoice_from_order(tenant=self.tenant, order=order)
        line.refresh_from_db()
        self.assertIsNotNone(line.invoice_id)
        inv_id = line.invoice_id

        token = Token.objects.create(user=self.user)
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv_id}/discard/",
            {},
            format="json",
            HTTP_X_TENANT_SLUG="billcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["data"]["status"], "void")
        line.refresh_from_db()
        self.assertIsNone(line.invoice_id)
        self.assertEqual(
            OrderLine.objects.get(pk=line.id).invoice_id,
            None,
        )

    def test_discount_and_service_charge_recalc(self):
        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("2"),
            tax_rate=Decimal("5.00"),
        )
        inv.refresh_from_db()
        self.assertEqual(inv.subtotal, Decimal("440.00"))
        self.assertEqual(inv.total, Decimal("462.00"))

        set_invoice_pricing(
            tenant=self.tenant,
            invoice=inv,
            discount_type="percent",
            discount_value=Decimal("10"),
            discount_reason="loyalty",
            service_charge_type="percent",
            service_charge_value=Decimal("5"),
        )
        inv.refresh_from_db()
        # disc 44 → 396; SC 5% = 19.80; taxable 415.80; CGST=SGST=10.40 (per line,
        # ROUND_HALF_UP) → tax 20.80; exact 436.60 → grand total 437 (round-off +0.40)
        self.assertEqual(inv.discount_amount, Decimal("44.00"))
        self.assertEqual(inv.service_charge_amount, Decimal("19.80"))
        self.assertEqual(inv.tax_amount, Decimal("20.80"))
        self.assertEqual(inv.round_off, Decimal("0.40"))
        self.assertEqual(inv.total, Decimal("437.00"))
        self.assertEqual(inv.discount_reason, "loyalty")

    def test_pricing_api_and_refuse_below_paid(self):
        from rest_framework.authtoken.models import Token

        inv = create_invoice(tenant=self.tenant)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal("1"),
            tax_rate=Decimal("5.00"),
        )
        inv.refresh_from_db()
        # total 231
        record_payment(
            tenant=self.tenant, invoice=inv, method="cash", amount=Decimal("200.00")
        )
        token = Token.objects.create(user=self.user)
        # 50% off → total ~115.50 < paid 200 → refuse
        res = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/pricing/",
            {
                "discount_type": "percent",
                "discount_value": "50",
                "discount_reason": "too much",
            },
            format="json",
            HTTP_X_TENANT_SLUG="billcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res.status_code, 400)

        res_ok = self.client.post(
            f"/api/v1/billing/invoices/{inv.id}/pricing/",
            {
                "discount_type": "fixed",
                "discount_value": "20",
                "discount_reason": "vip",
                "service_charge_type": "none",
            },
            format="json",
            HTTP_X_TENANT_SLUG="billcafe",
            HTTP_AUTHORIZATION=f"Token {token.key}",
        )
        self.assertEqual(res_ok.status_code, 200)
        # subtotal 220 − 20 = 200; tax 10; total 210
        self.assertEqual(res_ok.data["data"]["discount_amount"], "20.00")
        self.assertEqual(res_ok.data["data"]["total"], "210.00")
        self.assertEqual(res_ok.data["data"]["amount_due"], "10.00")
