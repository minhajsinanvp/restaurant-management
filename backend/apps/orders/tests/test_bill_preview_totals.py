"""Bill preview and table totals: ``GET /api/v1/orders/<id>/bill-preview/`` and
``GET /api/v1/orders/totals/`` — docs/v2/types/quick-bill.md § Bill preview and table totals.

The ticket shows Subtotal / GST / Total before its bill is opened, and the bill strip shows the
money still to come per table: the unbilled lines priced like the real bill plus what the
order's open bills still owe.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest import mock

from django.db import connection, reset_queries
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token

from apps.billing.models import Invoice
from apps.billing.services import close_invoice, record_payment
from apps.core.models import Branch
from apps.orders.models import Order, OrderLine
from apps.orders.services import cancel_order, create_invoice_from_order, set_line_discount
from apps.orders.tests.test_open_orders import PREVIEW_FIELDS, OpenOrdersFixture
from apps.orders.tests.test_quick_sale import KL_GSTIN
from apps.tables.services import create_table

D = Decimal
TOTALS = "/api/v1/orders/totals/"


def preview_url(order_id) -> str:
    return f"/api/v1/orders/{order_id}/bill-preview/"


class PreviewTotalsFixture(OpenOrdersFixture):
    def get_preview(self, order_id, *, user=None, expect=200, **headers):
        res = self.client_for(user or self.cashier).get(preview_url(order_id), **headers)
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def get_totals(self, *, user=None, expect=200, **headers):
        res = self.client_for(user or self.cashier).get(TOTALS, **headers)
        self.assertEqual(res.status_code, expect, res.content)
        return res

    def totals_by_id(self, **headers) -> dict:
        return {r["order_id"]: r for r in self.get_totals(**headers).data["data"]}

    def bill_lines(self, order: Order, *lines: OrderLine) -> Invoice:
        """A split bill of ``lines`` (``POST /orders/<id>/bill/`` with ``line_ids``); returns
        the new open bill."""
        res = self.client_for(self.cashier).post(
            f"/api/v1/orders/{order.id}/bill/",
            {"line_ids": [str(ln.id) for ln in lines]} if lines else {},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.content)
        return Invoice.objects.get(pk=Order.objects.get(pk=order.id).invoice_id)

    def pay(self, invoice: Invoice, amount: str) -> None:
        record_payment(tenant=self.tenant, invoice=invoice, method="cash", amount=D(amount))

    def pay_and_close(self, invoice: Invoice) -> None:
        invoice.refresh_from_db()
        self.pay(invoice, str(invoice.total))
        close_invoice(tenant=self.tenant, invoice=invoice)

    def first_line(self, order: Order) -> OrderLine:
        return order.lines.order_by("created_at", "id").first()


class BillPreviewEndpointTests(PreviewTotalsFixture, TestCase):
    slug = "bpview"

    def setUp(self):
        super().setUp()
        self.set_flags(gstin=KL_GSTIN, state_code="32", legal_name="BP View Cafe LLP")

    def test_preview_is_the_open_orders_preview_and_the_bill_post_bill_makes(self):
        table = create_table(tenant=self.tenant, code="BP1", name="BP1")
        order = self.order(table=table)
        data = self.get_preview(order.id).data["data"]
        self.assertEqual(
            data,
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
        # Exactly the bill_preview GET /orders/open/ gives for that order …
        self.assertEqual(data, self.preview(order))
        # … and, field by field, the bill POST /orders/<id>/bill/ then makes.
        invoice = self.bill_lines(order)
        for field in PREVIEW_FIELDS:
            self.assertEqual(data[field], str(getattr(invoice, field)), field)
        self.assertEqual(data["currency_code"], invoice.currency_code)
        # Every line is on that (open) bill now: nothing left to preview.
        self.assertIsNone(self.get_preview(order.id).data["data"])

    def test_discounts_and_parcel_packing_match_the_bill(self):
        self.set_flags(packing_charge_enabled=True)
        order = self.order(items=[(self.tea, "3"), (self.puff, "2"), (self.puff, "1")],
                           label="Takeaway")
        tea, puff2, puff1 = order.lines.order_by("created_at")
        set_line_discount(tenant=self.tenant, line=tea, discount_type="percent",
                          discount_value="15", reason="Regular guest")
        set_line_discount(tenant=self.tenant, line=puff1, discount_type="nc",
                          reason="Birthday treat")
        data = self.get_preview(order.id).data["data"]
        invoice = self.bill_lines(order)
        for field in PREVIEW_FIELDS:
            self.assertEqual(data[field], str(getattr(invoice, field)), field)
        self.assertNotEqual(data["packing_charge_amount"], "0.00")

    def test_partly_billed_order_previews_only_the_unbilled_lines(self):
        order = self.order()  # 3 × Tea + 1 × Puff
        first_bill = self.bill_lines(order, self.first_line(order))  # the teas: 36 + 1.80
        self.assertEqual(first_bill.total, D("38.00"))
        # Only the puff is left: 25.00 + 18 % = 29.50 → 30.00.
        data = self.get_preview(order.id).data["data"]
        self.assertEqual((data["subtotal"], data["tax_amount"], data["total"]),
                         ("25.00", "4.50", "30.00"))
        # The next POST /orders/<id>/bill/ makes exactly that bill.
        second_bill = self.bill_lines(order)
        self.assertNotEqual(second_bill.pk, first_bill.pk)
        for field in PREVIEW_FIELDS:
            self.assertEqual(data[field], str(getattr(second_bill, field)), field)
        self.assertIsNone(self.get_preview(order.id).data["data"])

    def test_lines_added_after_the_bill_are_previewed(self):
        order = self.order()
        self.bill_lines(order)
        self.assertIsNone(self.get_preview(order.id).data["data"])
        from apps.orders.services import add_order_line

        add_order_line(tenant=self.tenant, order=order, menu_item=self.puff, quantity=D("1"))
        self.assertEqual(self.get_preview(order.id).data["data"]["total"], "30.00")

    def test_null_when_nothing_is_unbilled_or_the_order_is_closed(self):
        empty = self.order(items=[])
        voided = self.order(items=[(self.tea, "1")])
        OrderLine.objects.filter(order=voided).update(status=OrderLine.Status.VOID)
        cancelled = self.order()
        cancel_order(tenant=self.tenant, order=cancelled, reason="Guest left")
        merged = self.order()
        Order.objects.filter(pk=merged.pk).update(status=Order.Status.MERGED)
        paid = self.order()
        self.pay_and_close(self.bill_lines(paid))
        self.assertEqual(Order.objects.get(pk=paid.pk).status, Order.Status.BILLED)
        for order in (empty, voided, cancelled, merged, paid):
            res = self.get_preview(order.id)
            self.assertIn("data", res.data)
            self.assertIsNone(res.data["data"], order.number)

    def test_another_shops_order_and_an_unknown_id_are_404(self):
        theirs = self.order(tenant=self.other["tenant"])
        for order_id in (theirs.id, uuid.uuid4()):
            res = self.get_preview(order_id, expect=404)
            self.assertEqual(res.data["error"]["code"], "not_found")
        # Their staff with our shop's slug: refused before any lookup.
        mine = self.order()
        api = self.client_for(self.other["cashier"])
        api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.other['cashier'])[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        self.assertEqual(api.get(preview_url(mine.id)).status_code, 403)
        # And their own shop never finds our order.
        self.assertEqual(
            self.client_for(self.other["cashier"]).get(preview_url(mine.id)).status_code, 404
        )

    def test_waiter_without_billing_rights_can_read(self):
        order = self.order()
        self.set_flags(waiters_can_bill=False)
        res = self.get_preview(order.id, user=self.waiter)
        self.assertEqual(res.data["data"]["total"], "67.00")

    def test_found_whatever_branch_the_device_has_selected_like_order_detail(self):
        annex = Branch.objects.create(tenant=self.tenant, code="bpannex", name="Annex")
        order = self.order(branch=annex)
        detail = self.client_for(self.cashier).get(f"/api/v1/orders/{order.id}/")
        self.assertEqual(detail.status_code, 200)  # GET /orders/<id>/ is not branch-filtered
        self.assertEqual(self.get_preview(order.id).data["data"]["total"], "67.00")

    def test_query_count_does_not_grow_with_lines(self):
        api = self.client_for(self.cashier)
        small = self.order(items=[(self.tea, "1")])
        api.get(preview_url(small.id))  # warm-up: first use of the token touches it
        with CaptureQueriesContext(connection) as few:
            self.assertEqual(api.get(preview_url(small.id)).status_code, 200)
        from apps.catalog.models import MenuItem

        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        variant = biryani.variants.order_by("sort_order").first()
        big = self.order(items=[(self.tea, "2"), (self.puff, "1"), (biryani, "2", variant),
                                (self.tea, "1"), (self.puff, "3")])
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(api.get(preview_url(big.id)).status_code, 200)
        self.assertEqual(len(many), len(few), [q["sql"][:120] for q in many.captured_queries])
        # Shop, branch, token, the shop's switches (module gate, once per request); the
        # order, its lines, the shop's fallback tax rate.
        self.assertLessEqual(len(many), 7, [q["sql"][:120] for q in many.captured_queries])


class OrderTotalsTests(PreviewTotalsFixture, TestCase):
    slug = "bptotals"

    def test_every_active_order_with_unbilled_total_and_bill_due(self):
        t1 = create_table(tenant=self.tenant, code="BT1", name="BT1")
        t2 = create_table(tenant=self.tenant, code="BT2", name="BT2")
        t3 = create_table(tenant=self.tenant, code="BT3", name="BT3")
        # Running ticket, nothing billed: 67.00 to bill.
        plain = self.order(table=t1)
        # Printed bill (open), part-paid 20.00, then a puff added: 47.00 due + 30.00 unbilled.
        printed = self.order(table=t2)
        printed_bill = self.bill_lines(printed)
        self.pay(printed_bill, "20.00")
        from apps.orders.services import add_order_line

        add_order_line(tenant=self.tenant, order=printed, menu_item=self.puff, quantity=D("1"))
        # Split: the teas paid and closed (counts 0), the puff on an open bill (30.00 due),
        # one more tea not billed yet (12.60 → 13.00).
        split = self.order(table=t3)
        tea_line, puff_line = split.lines.order_by("created_at", "id")
        self.pay_and_close(self.bill_lines(split, tea_line))
        self.bill_lines(split, puff_line)
        add_order_line(tenant=self.tenant, order=split, menu_item=self.tea, quantity=D("1"))
        # Takeaway just opened, no items yet.
        empty = self.order(items=[], label="Takeaway")
        # Not listed: billed (paid + closed), cancelled, merged, another branch, another shop.
        self.sale("pay")
        cancelled = self.order()
        cancel_order(tenant=self.tenant, order=cancelled, reason="Guest left")
        merged = self.order()
        Order.objects.filter(pk=merged.pk).update(status=Order.Status.MERGED)
        annex = Branch.objects.create(tenant=self.tenant, code="btannex", name="Annex")
        annex_order = self.order(branch=annex)
        self.order(tenant=self.other["tenant"])

        res = self.get_totals()
        rows = res.data["data"]
        self.assertEqual(
            [r["order_id"] for r in rows],
            [str(empty.id), str(split.id), str(printed.id), str(plain.id)],
        )
        self.assertEqual((res.data["meta"]["count"], res.data["meta"]["limit"]), (4, 100))
        # The same set as GET /orders/?active=1, same order.
        active = self.client_for(self.cashier).get("/api/v1/orders/?active=1").data["data"]
        self.assertEqual([r["order_id"] for r in rows], [o["id"] for o in active])

        by_id = {r["order_id"]: r for r in rows}
        self.assertEqual(
            by_id[str(plain.id)],
            {"order_id": str(plain.id), "unbilled_total": "67.00", "bill_due": "0.00",
             "bill_printed": False, "currency_code": "INR"},
        )
        self.assertEqual(
            (by_id[str(printed.id)]["unbilled_total"], by_id[str(printed.id)]["bill_due"]),
            ("30.00", "47.00"),
        )
        self.assertEqual(
            (by_id[str(split.id)]["unbilled_total"], by_id[str(split.id)]["bill_due"]),
            ("13.00", "30.00"),
        )
        self.assertEqual(
            (by_id[str(empty.id)]["unbilled_total"], by_id[str(empty.id)]["bill_due"],
             by_id[str(empty.id)]["currency_code"]),
            ("0.00", "0.00", "INR"),
        )
        # unbilled_total is the bill preview's total, order by order.
        for order in (plain, printed, split):
            preview = self.get_preview(order.id).data["data"]
            self.assertEqual(by_id[str(order.id)]["unbilled_total"], preview["total"])

        # The other branch sees only its own order.
        annex_rows = self.get_totals(HTTP_X_BRANCH_ID=str(annex.id)).data["data"]
        self.assertEqual([r["order_id"] for r in annex_rows], [str(annex_order.id)])

    def test_bill_printed_once_the_open_bill_was_given_to_the_guest(self):
        from django.utils import timezone

        order = self.order()
        bill = self.bill_lines(order)
        self.assertFalse(self.totals_by_id()[str(order.id)]["bill_printed"])
        Invoice.objects.filter(pk=bill.pk).update(pre_bill_printed_at=timezone.now())
        self.assertTrue(self.totals_by_id()[str(order.id)]["bill_printed"])

    def test_bill_due_follows_payments(self):
        order = self.order()
        bill = self.bill_lines(order)
        self.assertEqual(self.totals_by_id()[str(order.id)]["bill_due"], "67.00")
        self.pay(bill, "60.00")
        row = self.totals_by_id()[str(order.id)]
        self.assertEqual((row["unbilled_total"], row["bill_due"]), ("0.00", "7.00"))
        bill.refresh_from_db()
        self.pay(bill, "7.00")
        close_invoice(tenant=self.tenant, invoice=bill)
        self.assertNotIn(str(order.id), self.totals_by_id())  # billed: no longer active

    def test_other_shops_staff_are_refused_and_never_see_our_orders(self):
        mine = self.order()
        api = self.client_for(self.other["cashier"])
        api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.other['cashier'])[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        self.assertEqual(api.get(TOTALS).status_code, 403)
        theirs = self.order(tenant=self.other["tenant"])
        rows = self.client_for(self.other["cashier"]).get(TOTALS).data["data"]
        self.assertEqual([r["order_id"] for r in rows], [str(theirs.id)])
        self.assertNotIn(str(mine.id), [r["order_id"] for r in rows])

    def test_waiter_without_billing_rights_can_read(self):
        self.order()
        self.set_flags(waiters_can_bill=False)
        self.assertEqual(len(self.get_totals(user=self.waiter).data["data"]), 1)

    def test_capped_newest_first(self):
        orders = [self.order() for _ in range(3)]
        with mock.patch("apps.orders.selectors.OPEN_ORDERS_CAP", 2):
            res = self.get_totals()
        self.assertEqual([r["order_id"] for r in res.data["data"]],
                         [str(o.id) for o in orders[:0:-1]])
        self.assertEqual((res.data["meta"]["count"], res.data["meta"]["limit"]), (2, 2))

    def test_no_query_per_order(self):
        api = self.client_for(self.cashier)
        api.get(TOTALS)  # warm-up: first use of the token touches it

        def billed_order(**kwargs):
            """An order with an open, part-paid bill and a line added after it."""
            order = self.order(**kwargs)
            self.pay(self.bill_lines(order), "10.00")
            from apps.orders.services import add_order_line

            add_order_line(tenant=self.tenant, order=order, menu_item=self.tea, quantity=D("1"))
            return order

        self.order()
        billed_order()
        reset_queries()
        with CaptureQueriesContext(connection) as few:
            self.assertEqual(len(api.get(TOTALS).data["data"]), 2)
        from apps.catalog.models import MenuItem

        biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        variant = biryani.variants.order_by("sort_order").first()
        table = create_table(tenant=self.tenant, code="BQ1", name="BQ1")
        for i in range(3):
            self.order(table=table if i == 0 else None,
                       items=[(self.tea, "1"), (biryani, "2", variant), (self.puff, "1")])
            discounted = self.order()
            set_line_discount(
                tenant=self.tenant, line=discounted.lines.first(), discount_type="percent",
                discount_value="10", reason="Regular guest",
            )
            billed_order(is_parcel=True)
            split = self.order()
            self.bill_lines(split, self.first_line(split))
            self.order(items=[])
        reset_queries()
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(len(api.get(TOTALS).data["data"]), 17)
        self.assertEqual(len(many), len(few), [q["sql"][:120] for q in many.captured_queries])
        # Small and fixed: shop, branch, token, the shop's switches (module gate); orders,
        # lines, shop tax rate; open bills, payments.
        self.assertLessEqual(len(many), 9, [q["sql"][:120] for q in many.captured_queries])
