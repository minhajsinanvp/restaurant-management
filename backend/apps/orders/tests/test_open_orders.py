"""Open orders screen: ``GET /api/v1/orders/open/`` and ``POST /api/v1/orders/<id>/checkout/``
— docs/v2/types/quick-bill.md § Open orders screen.

The list shows open orders with no bill yet, each with the bill it would make now
(``bill_preview``, priced by the same code as the real bill). Checkout is quick sale's steps
4.1–4.5 on an order that already exists, in one transaction.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest import mock

from django.db import connection, reset_queries
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.audit.models import AuditLog
from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.core.models import Branch
from apps.orders.models import Order, OrderLine
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    set_line_discount,
)
from apps.orders.tests.test_quick_sale import KL_GSTIN, QuickSaleFixture
from apps.printjobs.models import PrintJob
from apps.tables.models import Table
from apps.tables.services import create_table

D = Decimal
OPEN = "/api/v1/orders/open/"
PREVIEW_FIELDS = (
    "subtotal",
    "line_discount_amount",
    "no_charge_amount",
    "packing_charge_amount",
    "service_charge_amount",
    "tax_amount",
    "round_off",
    "total",
)


class OpenOrdersFixture(QuickSaleFixture):
    def order(self, *, tenant=None, table=None, items=None, branch=None, is_parcel=None,
              label="") -> Order:
        """An order made like the ticket does (``create_order`` + ``add_order_line``).
        Default: 3 × QB Tea + 1 × QB Puff (67.00 in a regular GST shop)."""
        tenant = tenant or self.tenant
        if items is None:
            items = [(self.tea, "3"), (self.puff, "1")] if tenant == self.tenant else [
                (self.other["tea"], "1")
            ]
        order = create_order(
            tenant=tenant, table=table, table_label=label, branch=branch, is_parcel=is_parcel,
            taken_by=self.waiter if tenant == self.tenant else None,
        )
        for entry in items:
            item, qty, *rest = entry
            add_order_line(
                tenant=tenant, order=order, menu_item=item, quantity=D(qty),
                variant=rest[0] if rest else None,
            )
        return order

    def open_list(self, *, user=None, expect=200, **headers):
        res = self.client_for(user or self.cashier).get(OPEN, **headers)
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def preview(self, order: Order) -> dict:
        rows = {r["id"]: r for r in self.open_list().data["data"]}
        self.assertIn(str(order.id), rows)
        return rows[str(order.id)]["bill_preview"]

    def checkout(self, order_id, action="pay", *, user=None, expect=200, headers=None, **body):
        payload = {"action": action, **body}
        if action == "pay" and "payment" not in body:
            payload["payment"] = {"method": "cash"}
        res = self.client_for(user or self.cashier).post(
            f"/api/v1/orders/{order_id}/checkout/", payload, format="json", **(headers or {})
        )
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def assert_preview_is_the_bill(self, order: Order) -> dict:
        """The preview equals, field by field, the bill ``POST /orders/<id>/bill/`` makes."""
        preview = self.preview(order)
        self.assertIsNotNone(preview)
        res = self.client_for(self.cashier).post(
            f"/api/v1/orders/{order.id}/bill/", {}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        invoice = Invoice.objects.get(pk=Order.objects.get(pk=order.id).invoice_id)
        for field in PREVIEW_FIELDS:
            self.assertEqual(preview[field], str(getattr(invoice, field)), field)
        self.assertEqual(preview["currency_code"], invoice.currency_code)
        return preview


class OpenOrdersListTests(OpenOrdersFixture, TestCase):
    slug = "oolist"

    def test_lists_open_orders_without_a_bill_newest_first(self):
        table = create_table(tenant=self.tenant, code="OT4", name="OT4")
        dine_in = self.order(table=table)
        takeaway = self.order(label="Parcel · Ali")
        held = self.sale("hold").data["data"]["order"]  # Quick bill "Open as ticket"
        no_items = self.order(items=[(self.tea, "1")])
        OrderLine.objects.filter(order=no_items).update(status=OrderLine.Status.VOID)
        # Not listed: no items (only void lines, quick-bill.md § Leaving an empty bill), billed,
        # printed bill (open, in Unpaid bills), cancelled, merged, split-billed (a line on a
        # bill), another branch, another shop.
        self.sale("pay")
        self.sale("bill")
        cancelled = self.order()
        cancel_order(tenant=self.tenant, order=cancelled, reason="Guest left")
        merged = self.order()
        Order.objects.filter(pk=merged.pk).update(status=Order.Status.MERGED)
        split = self.order()
        first_line = split.lines.order_by("created_at").first()
        create_invoice_from_order(tenant=self.tenant, order=split, line_ids=[first_line.id])
        Order.objects.filter(pk=split.pk).update(invoice=None)  # only the line holds the bill
        annex = Branch.objects.create(tenant=self.tenant, code="annex", name="Annex")
        annex_order = self.order(branch=annex)
        self.order(tenant=self.other["tenant"])

        res = self.open_list()
        rows = res.data["data"]
        self.assertEqual(
            [r["id"] for r in rows],
            [held["id"], str(takeaway.id), str(dine_in.id)],
        )
        self.assertNotIn(str(no_items.id), [r["id"] for r in rows])
        self.assertEqual((res.data["meta"]["count"], res.data["meta"]["limit"]), (3, 100))
        by_id = {r["id"]: r for r in rows}
        # Each row is the OrderSerializer (as GET /orders/<id>/) + bill_preview.
        detail = self.client_for(self.cashier).get(f"/api/v1/orders/{dine_in.id}/").data["data"]
        row = dict(by_id[str(dine_in.id)])
        preview = row.pop("bill_preview")
        self.assertEqual(row, detail)
        self.assertEqual(row["table_label"], "OT4")
        self.assertEqual(row["taken_by"]["id"], str(self.waiter.id))
        self.assertEqual(
            preview,
            {
                "subtotal": "61.00",
                "line_discount_amount": "0.00",
                "no_charge_amount": "0.00",
                "packing_charge_amount": "0.00",
                "service_charge_amount": "0.00",
                "tax_amount": "6.30",
                "round_off": "-0.30",
                "total": "67.00",
                "currency_code": "INR",
            },
        )
        self.assertEqual(by_id[held["id"]]["bill_preview"]["total"], "67.00")

        # The other branch sees only its own order.
        annex_rows = self.open_list(HTTP_X_BRANCH_ID=str(annex.id)).data["data"]
        self.assertEqual([r["id"] for r in annex_rows], [str(annex_order.id)])

    def test_a_void_line_on_a_bill_does_not_count_as_billed(self):
        order = self.order()
        line = order.lines.order_by("created_at").first()
        create_invoice_from_order(tenant=self.tenant, order=order, line_ids=[line.id])
        Order.objects.filter(pk=order.pk).update(invoice=None)
        OrderLine.objects.filter(pk=line.pk).update(status=OrderLine.Status.VOID)
        rows = self.open_list().data["data"]
        self.assertEqual([r["id"] for r in rows], [str(order.id)])
        # The preview bills only the line not on a bill (1 × QB Puff: 25 + 4.50 = 29.50 → 30).
        self.assertEqual(rows[0]["bill_preview"]["total"], "30.00")

    def test_discarded_bill_brings_the_order_back(self):
        from apps.billing.services import discard_open_invoice

        order = self.order()
        create_invoice_from_order(tenant=self.tenant, order=order)
        self.assertEqual(self.open_list().data["data"], [])
        order.refresh_from_db()
        discard_open_invoice(tenant=self.tenant, invoice=order.invoice)
        self.assertEqual([r["id"] for r in self.open_list().data["data"]], [str(order.id)])

    def test_capped_newest_first(self):
        orders = [self.order() for _ in range(3)]
        with mock.patch("apps.orders.selectors.OPEN_ORDERS_CAP", 2):
            res = self.open_list()
        self.assertEqual([r["id"] for r in res.data["data"]], [str(o.id) for o in orders[:0:-1]])
        self.assertEqual(res.data["meta"]["limit"], 2)
        self.assertEqual(res.data["meta"]["count"], 2)

    def test_no_query_per_order(self):
        api = self.client_for(self.cashier)
        api.get(OPEN)  # warm-up: first use of the token touches it
        self.order()
        self.order(items=[(self.puff, "2")], is_parcel=True)
        reset_queries()
        with CaptureQueriesContext(connection) as few:
            self.assertEqual(len(api.get(OPEN).data["data"]), 2)
        biryani = self.biryani()
        variant = biryani.variants.order_by("sort_order").first()
        table = create_table(tenant=self.tenant, code="OQ1", name="OQ1")
        for _ in range(2):
            self.order(table=table if _ == 0 else None,
                       items=[(self.tea, "1"), (biryani, "2", variant), (self.puff, "1")])
            discounted = self.order()
            set_line_discount(
                tenant=self.tenant, line=discounted.lines.first(), discount_type="percent",
                discount_value="10", reason="Regular guest",
            )
        reset_queries()
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(len(api.get(OPEN).data["data"]), 6)
        self.assertEqual(len(many), len(few), [q["sql"][:120] for q in many.captured_queries])

    def test_waiter_can_list_other_shops_staff_cannot(self):
        self.order()
        self.set_flags(waiters_can_bill=False)  # reading never needs billing rights
        self.assertEqual(len(self.open_list(user=self.waiter).data["data"]), 1)
        from rest_framework.authtoken.models import Token

        api = self.client_for(self.other["cashier"])
        api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.other['cashier'])[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        self.assertEqual(api.get(OPEN).status_code, 403)

    def biryani(self):
        from apps.catalog.models import MenuItem

        return MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")


class BillPreviewTests(OpenOrdersFixture, TestCase):
    """``bill_preview`` == the bill ``POST /orders/<id>/bill/`` makes, field by field."""

    slug = "oopreview"

    def setUp(self):
        super().setUp()
        self.set_flags(gstin=KL_GSTIN, state_code="32", legal_name="OO Preview Cafe LLP")

    def test_plain_dine_in(self):
        table = create_table(tenant=self.tenant, code="OP1", name="OP1")
        preview = self.assert_preview_is_the_bill(self.order(table=table))
        self.assertEqual((preview["tax_amount"], preview["total"]), ("6.30", "67.00"))

    def test_variant_and_modifier_snapshot_prices(self):
        from apps.catalog.models import MenuItem

        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        variant = biryani.variants.order_by("sort_order").first()
        order = self.order(items=[(biryani, "2", variant), (self.tea, "1")])
        # The bill uses the order line's snapshot, never a changed catalog price.
        type(variant).objects.filter(pk=variant.pk).update(price=variant.price + 50)
        self.assert_preview_is_the_bill(order)

    def test_parcel_with_packing(self):
        self.set_flags(packing_charge_enabled=True)
        order = self.order(label="Takeaway")  # takeaway = parcel by default
        self.assertTrue(order.is_parcel)
        preview = self.assert_preview_is_the_bill(order)
        self.assertEqual((preview["packing_charge_amount"], preview["total"]), ("5.00", "73.00"))

    def test_dine_in_never_gets_packing(self):
        self.set_flags(packing_charge_enabled=True)
        table = create_table(tenant=self.tenant, code="OP2", name="OP2")
        preview = self.assert_preview_is_the_bill(self.order(table=table))
        self.assertEqual(preview["packing_charge_amount"], "0.00")

    def test_line_discounts_and_complimentary(self):
        self.set_flags(packing_charge_enabled=True)
        order = self.order(items=[(self.tea, "3"), (self.puff, "2"), (self.puff, "1")],
                           label="Takeaway")
        tea, puff2, puff1 = order.lines.order_by("created_at")
        set_line_discount(tenant=self.tenant, line=tea, discount_type="percent",
                          discount_value="15", reason="Regular guest")
        set_line_discount(tenant=self.tenant, line=puff2, discount_type="fixed",
                          discount_value="7.50", reason="Burnt edge")
        set_line_discount(tenant=self.tenant, line=puff1, discount_type="nc",
                          reason="Birthday treat")
        preview = self.assert_preview_is_the_bill(order)
        self.assertEqual(preview["line_discount_amount"], "12.90")  # 5.40 + 7.50
        self.assertEqual(preview["no_charge_amount"], "25.00")
        # Packing on the 2 paid puffs only (complimentary lines carry none).
        self.assertEqual(preview["packing_charge_amount"], "10.00")

    def test_a_bill_default_reaches_the_preview_through_the_shared_path(self):
        """No shop has a default service charge today (off by default, CCPA). Whatever a new
        bill starts with is set in ``billing.services.new_invoice``, which both the real bill
        and the preview build from — so a default there shows in both, equally."""
        from apps.billing import services as billing_services

        real_new_invoice = billing_services.new_invoice

        def with_service_charge(**kwargs):
            invoice = real_new_invoice(**kwargs)
            invoice.service_charge_type = Invoice.ChargeType.PERCENT
            invoice.service_charge_value = D("10")
            return invoice

        order = self.order()
        with mock.patch.object(billing_services, "new_invoice", side_effect=with_service_charge):
            preview = self.assert_preview_is_the_bill(order)
        # 10 % of 61.00 = 6.10, taxed at each line's rate.
        self.assertEqual(preview["service_charge_amount"], "6.10")
        self.assertEqual(preview["total"], "74.00")

    def test_no_service_charge_by_default(self):
        preview = self.assert_preview_is_the_bill(self.order())
        self.assertEqual(preview["service_charge_amount"], "0.00")

    def test_prices_include_tax_shop(self):
        self.set_flags(prices_include_tax=True, packing_charge_enabled=True)
        preview = self.assert_preview_is_the_bill(self.order(label="Takeaway"))
        self.assertEqual((preview["tax_amount"], preview["total"]), ("6.30", "66.00"))

    def test_composition_shop_collects_no_tax(self):
        self.set_flags(tax_regime="composition")
        preview = self.assert_preview_is_the_bill(self.order())
        self.assertEqual((preview["tax_amount"], preview["round_off"], preview["total"]),
                         ("0.00", "0.00", "61.00"))

    def test_unregistered_shop_collects_no_tax(self):
        self.set_flags(tax_regime="unregistered", gstin="")
        preview = self.assert_preview_is_the_bill(self.order())
        self.assertEqual((preview["tax_amount"], preview["total"]), ("0.00", "61.00"))

    def test_item_without_a_tax_profile_uses_the_shop_rate(self):
        from apps.catalog.models import MenuItem

        MenuItem.objects.filter(pk=self.tea.pk).update(tax_profile=None)
        self.set_flags(tax_regime="specified_premises")
        self.tea.refresh_from_db()
        preview = self.assert_preview_is_the_bill(self.order(items=[(self.tea, "3")]))
        self.assertEqual(preview["tax_amount"], "6.48")  # 18 % of 36.00

    def test_preview_writes_and_locks_nothing(self):
        self.order()
        with CaptureQueriesContext(connection) as ctx:
            self.open_list()
        sql = " ".join(q["sql"].upper() for q in ctx.captured_queries)
        self.assertNotIn("FOR UPDATE", sql)
        self.assertNotIn("INSERT INTO \"BILLING", sql)
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())
        self.assertFalse(InvoiceLine.objects.for_tenant(self.tenant).exists())


class CheckoutTests(OpenOrdersFixture, TestCase):
    slug = "oocheck"

    def test_pay_bills_pays_closes_and_frees_the_table(self):
        table = create_table(tenant=self.tenant, code="OC1", name="OC1")
        order = self.order(table=table)
        res = self.checkout(order.id, "pay", payment={"method": "upi", "reference": "UTR42"},
                            expected_total="67.00")
        data = res.data["data"]
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        self.assertEqual(data["order"]["id"], str(order.id))
        self.assertEqual(data["order"]["status"], Order.Status.BILLED)
        invoice = data["invoice"]
        self.assertEqual(str(data["order"]["invoice"]), invoice["id"])
        self.assertEqual(invoice["status"], Invoice.Status.CLOSED)
        self.assertFalse(invoice["number"].startswith("OPEN-"), invoice["number"])
        self.assertEqual((invoice["total"], invoice["amount_paid"], invoice["amount_due"]),
                         ("67.00", "67.00", "0.00"))
        self.assertEqual(invoice["taken_by"]["id"], str(self.waiter.id))  # the order's taker
        inv = Invoice.objects.get(pk=invoice["id"])
        self.assertTrue(inv.financial_year)
        (payment,) = Payment.objects.for_tenant(self.tenant)
        self.assertEqual(
            (payment.method, payment.amount, payment.reference, payment.idempotency_key),
            ("upi", D("67.00"), "UTR42", f"checkout:{inv.id}"),
        )
        self.assertEqual(payment.received_by_id, self.cashier.id)
        self.assertEqual(
            AuditLog.objects.filter(tenant=self.tenant, action="invoice.payment").count(), 1
        )
        self.assertEqual(
            AuditLog.objects.get(tenant=self.tenant, action="invoice.close").payload["number"],
            inv.number,
        )
        (bill_job,) = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL)
        self.assertEqual(bill_job.invoice_id, inv.id)
        self.assertFalse(bill_job.payload["is_provisional"])
        table.refresh_from_db()
        self.assertEqual(table.status, Table.Status.FREE)
        # Gone from the open list.
        self.assertEqual(self.open_list().data["data"], [])

    def test_bill_leaves_it_open_with_a_pre_bill_in_unpaid_bills(self):
        order = self.order(label="Takeaway")
        res = self.checkout(order.id, "bill", expected_total="67.00")
        data = res.data["data"]
        self.assertIs(res.data["meta"]["bill_print_skipped"], False)
        invoice = data["invoice"]
        self.assertEqual(invoice["status"], Invoice.Status.OPEN)
        self.assertTrue(invoice["number"].startswith("OPEN-"))
        self.assertEqual((invoice["total"], invoice["amount_due"]), ("67.00", "67.00"))
        self.assertIsNone(invoice["pre_bill_printed_at"])  # slip on its way, not printed yet
        self.assertNotEqual(data["order"]["status"], Order.Status.BILLED)
        self.app_prints_pre_bills()
        inv = Invoice.objects.get(pk=invoice["id"])
        self.assertEqual(inv.pre_bill_total, D("67.00"))
        self.assertIsNotNone(inv.pre_bill_printed_at)
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())
        (pre,) = PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL)
        self.assertIsNone(pre.invoice_id)  # never the bill's original
        self.assertEqual(pre.order_id, order.id)
        self.assertIs(pre.payload["is_provisional"], True)
        unpaid = self.client_for(self.cashier).get("/api/v1/billing/invoices/unpaid/").data["data"]
        self.assertEqual([u["id"] for u in unpaid], [invoice["id"]])
        self.assertEqual(unpaid[0]["order_id"], str(order.id))
        self.assertEqual(self.open_list().data["data"], [])

    def test_bill_without_bill_printing_prints_and_marks_nothing(self):
        self.set_flags(print_bill_on_close=False)
        order = self.order()
        invoice = self.checkout(order.id, "bill", expected_total="67.00").data["data"]["invoice"]
        self.assertIsNone(invoice["pre_bill_printed_at"])
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exists())

    def test_pay_reports_a_skipped_bill_print(self):
        self.set_flags(paid_bill_print="on_request")
        res = self.checkout(self.order().id, "pay", expected_total="67.00")
        self.assertIs(res.data["meta"]["bill_print_skipped"], True)
        self.assertFalse(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.BILL).exists()
        )

    def test_kitchen_gets_only_the_lines_not_sent_yet(self):
        self.set_flags(print_kot_on_send=True)
        order = self.order(items=[(self.tea, "2")])
        send_to_kitchen(tenant=self.tenant, order=order)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("1"))
        self.assertEqual(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT).count(), 1
        )
        res = self.checkout(order.id, "pay", expected_total="55.00")  # 25.20 + 29.50
        lines = res.data["data"]["order"]["lines"]
        self.assertEqual({ln["status"] for ln in lines}, {OrderLine.Status.PREPARING})
        kots = list(
            PrintJob.objects.for_tenant(self.tenant)
            .filter(kind=PrintJob.Kind.KOT)
            .order_by("created_at")
        )
        self.assertEqual(len(kots), 2)
        self.assertEqual([ln["name"] for ln in kots[1].payload["lines"]], ["QB Puff"])

    def test_kitchen_with_every_line_already_sent_fires_nothing(self):
        self.set_flags(print_kot_on_send=True)
        order = self.order()
        send_to_kitchen(tenant=self.tenant, order=order)
        self.checkout(order.id, "pay", expected_total="67.00")
        self.assertEqual(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT).count(), 1
        )

    def test_kitchen_screen_gets_the_lines(self):
        self.set_feature("orders.kds", True)
        order = self.order()
        res = self.checkout(order.id, "bill", expected_total="67.00")
        statuses = {ln["status"] for ln in res.data["data"]["order"]["lines"]}
        self.assertEqual(statuses, {OrderLine.Status.PREPARING})
        self.assertFalse(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT).exists()
        )

    def test_no_kitchen_lines_stay_pending_and_no_kot(self):
        order = self.order()
        res = self.checkout(order.id, "pay", expected_total="67.00")
        statuses = {ln["status"] for ln in res.data["data"]["order"]["lines"]}
        self.assertEqual(statuses, {OrderLine.Status.PENDING})
        self.assertFalse(
            PrintJob.objects.for_tenant(self.tenant).filter(kind=PrintJob.Kind.KOT).exists()
        )

    def test_total_changed_rolls_everything_back(self):
        self.set_flags(print_kot_on_send=True)  # a KOT would have been queued too
        order = self.order()
        res = self.checkout(order.id, "pay", expected_total="60.00", expect=409)
        err = res.data["error"]
        self.assertEqual(err["code"], "total_changed")
        self.assertEqual(err["details"], {"total": "67.00", "expected_total": "60.00"})
        order.refresh_from_db()
        self.assertIsNone(order.invoice_id)
        self.assertEqual(order.status, Order.Status.OPEN)
        self.assertEqual(
            set(order.lines.values_list("status", "invoice_id")), {(OrderLine.Status.PENDING, None)}
        )
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())
        self.assertFalse(PrintJob.objects.for_tenant(self.tenant).exists())
        self.assertFalse(
            AuditLog.objects.filter(tenant=self.tenant, action__startswith="invoice.").exists()
        )
        # Still listed with the real total; "tap again" with it works.
        self.assertEqual(self.preview(order)["total"], "67.00")
        self.checkout(order.id, "pay", expected_total="67.00")

    def test_second_checkout_is_already_billed(self):
        order = self.order()
        first = self.checkout(order.id, "pay", expected_total="67.00").data["data"]
        res = self.checkout(order.id, "pay", expected_total="67.00", expect=409)
        self.assertEqual(res.data["error"]["code"], "already_billed")
        self.assertEqual(res.data["error"]["details"], {"invoice_id": first["invoice"]["id"]})
        self.assertEqual(Payment.objects.for_tenant(self.tenant).count(), 1)

    def test_printed_bill_split_bill_and_cancelled_order_are_already_billed(self):
        printed = self.order()
        bill = self.checkout(printed.id, "bill", expected_total="67.00").data["data"]["invoice"]
        res = self.checkout(printed.id, "pay", expected_total="67.00", expect=409)
        self.assertEqual(res.data["error"]["details"], {"invoice_id": bill["id"]})

        split = self.order()
        line = split.lines.order_by("created_at").first()
        create_invoice_from_order(tenant=self.tenant, order=split, line_ids=[line.id])
        Order.objects.filter(pk=split.pk).update(invoice=None)
        line.refresh_from_db()
        res = self.checkout(split.id, "bill", expected_total="30.00", expect=409)
        self.assertEqual(res.data["error"]["details"], {"invoice_id": str(line.invoice_id)})

        cancelled = self.order()
        cancel_order(tenant=self.tenant, order=cancelled, reason="Guest left")
        res = self.checkout(cancelled.id, "pay", expected_total="67.00", expect=409)
        self.assertEqual(res.data["error"]["code"], "already_billed")
        self.assertEqual(res.data["error"]["details"], {"invoice_id": None})
        self.assertEqual(res.data["error"]["message"], "This order was cancelled.")
        self.assertEqual(Invoice.objects.for_tenant(self.tenant).count(), 2)

    def test_nothing_to_bill(self):
        empty = self.order(items=[])
        res = self.checkout(empty.id, "pay", expected_total="0.00", expect=400)
        self.assertEqual(
            (res.data["error"]["code"], res.data["error"]["message"]),
            ("order_error", "Nothing to bill on this order"),
        )
        voided = self.order(items=[(self.tea, "1")])
        OrderLine.objects.filter(order=voided).update(status=OrderLine.Status.VOID)
        res = self.checkout(voided.id, "bill", expected_total="0.00", expect=400)
        self.assertEqual(res.data["error"]["message"], "Nothing to bill on this order")
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())

    def test_waiter_without_billing_rights_is_refused(self):
        self.set_flags(waiters_can_bill=False)
        order = self.order()
        for action in ("pay", "bill"):
            res = self.checkout(order.id, action, user=self.waiter, expected_total="67.00",
                                expect=403)
            self.assertEqual(res.data["error"]["code"], "bill_forbidden")
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())
        self.set_flags(waiters_can_bill=True)
        self.checkout(order.id, "pay", user=self.waiter, expected_total="67.00")

    def test_idempotency_key_replay(self):
        order = self.order()
        headers = {"HTTP_IDEMPOTENCY_KEY": f"co-{uuid.uuid4()}"}
        first = self.checkout(order.id, "pay", expected_total="67.00", headers=headers)
        again = self.checkout(order.id, "pay", expected_total="67.00", headers=headers)
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertIs(again.data["meta"]["replayed"], True)
        self.assertEqual(again.data["data"]["invoice"]["id"], first.data["data"]["invoice"]["id"])
        self.assertEqual(Invoice.objects.for_tenant(self.tenant).count(), 1)
        self.assertEqual(Payment.objects.for_tenant(self.tenant).count(), 1)
        # Same key, another body → idempotency_conflict.
        res = self.checkout(order.id, "bill", expected_total="67.00", headers=headers,
                            expect=409)
        self.assertEqual(res.data["error"]["code"], "idempotency_conflict")

    def test_failed_attempt_with_a_key_can_be_retried(self):
        order = self.order()
        headers = {"HTTP_IDEMPOTENCY_KEY": f"co-{uuid.uuid4()}"}
        self.checkout(order.id, "pay", expected_total="1.00", headers=headers, expect=409)
        ok = self.checkout(order.id, "pay", expected_total="67.00", headers=headers)
        self.assertEqual(ok.data["data"]["invoice"]["total"], "67.00")

    def test_other_shops_order_is_404(self):
        theirs = self.order(tenant=self.other["tenant"])
        res = self.checkout(theirs.id, "pay", expected_total="13.00", expect=404)
        self.assertEqual(res.data["error"]["code"], "not_found")
        res = self.checkout(uuid.uuid4(), "pay", expected_total="13.00", expect=404)
        self.assertEqual(res.data["error"]["code"], "not_found")
        self.assertFalse(Invoice.objects.for_tenant(self.other["tenant"]).exists())
        theirs.refresh_from_db()
        self.assertEqual(theirs.status, Order.Status.OPEN)

    def test_zero_total_order_closes_without_a_payment(self):
        from apps.catalog.models import Category
        from apps.catalog.services import create_menu_item

        water = create_menu_item(
            tenant=self.tenant, category=Category.objects.for_tenant(self.tenant).first(),
            name="OO Water", base_price=D("0.00"),
        )
        order = self.order(items=[(water, "2")])
        invoice = self.checkout(order.id, "pay", expected_total="0.00").data["data"]["invoice"]
        self.assertEqual((invoice["status"], invoice["total"]), (Invoice.Status.CLOSED, "0.00"))
        self.assertFalse(Payment.objects.for_tenant(self.tenant).exists())

    def test_validation(self):
        order = self.order()
        cases = [
            ({"expected_total": "67.00", "payment": {"method": "cash"}}, "action"),
            ({"action": "hold", "expected_total": "67.00"}, "action"),
            ({"action": "pay", "expected_total": "67.00"}, "payment"),
            ({"action": "pay", "payment": None, "expected_total": "67.00"}, "payment"),
            ({"action": "bill", "payment": {"method": "cash"}, "expected_total": "67.00"},
             "payment"),
            ({"action": "pay", "payment": {"method": "cheque"}, "expected_total": "67.00"},
             "payment"),
            ({"action": "pay", "payment": {"method": "upi", "reference": "x" * 65},
              "expected_total": "67.00"}, "payment"),
            ({"action": "pay", "payment": {"method": "cash"}}, "expected_total"),
            ({"action": "bill", "expected_total": None}, "expected_total"),
            ({"action": "bill", "expected_total": "lots"}, "expected_total"),
        ]
        api = self.client_for(self.cashier)
        for body, field in cases:
            with self.subTest(field=field, body=str(body)[:80]):
                res = api.post(f"/api/v1/orders/{order.id}/checkout/", body, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertIn(field, res.data["error"]["details"])
        self.assertFalse(Invoice.objects.for_tenant(self.tenant).exists())
