"""Shop viewer additions: plain fields, ``kind=``, orders hidden by default, ``meta.counts``
(audit.md § Shop viewer additions)."""
from __future__ import annotations

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.audit.models import AuditLog
from apps.audit.tests.base import ActivityBase

URL = "/api/v1/audit/logs/"


class ShopViewerPlainTests(ActivityBase):
    def setUp(self):
        self.api = self.client_for(self.owner, self.shop.slug)
        self.removal = self.mazak_removal()
        self.kot = self.row("order.kot", actor=self.shabeer, object_type="Order", object_id=self.order.id,
                            payload={"order_id": str(self.order.id), "number": self.order.number, "table": "4",
                                     "add_on": False, "lines": [{"name": "Tea", "quantity": "1.000"}]})
        self.created = self.row("order.create", actor=self.shabeer, object_type="Order",
                                object_id=self.order.id,
                                payload={"number": self.order.number, "table": "4", "parcel": False,
                                         "quick_bill": False})
        self.login = self.row("auth.login", actor=self.siju, payload={"device": "Phone", "new_device": False})
        self.void = self.row("order.line.void", actor=self.shabeer,
                             payload={"order_id": str(self.order.id), "name": "Tea", "quantity": "1.000",
                                      "reason": "Spilt", "was_status": "served", "approved_by": str(self.siju.id)})

    def get(self, query: str = "", status: int = 200):
        res = self.api.get(f"{URL}{query}")
        self.assertEqual(res.status_code, status, res.content)
        return res.json()

    def ids(self, body) -> set[str]:
        return {row["id"] for row in body["data"]}

    def test_rows_carry_plain_fields_and_keep_the_old_ones(self):
        body = self.get(f"?kind=money_lost")
        row = next(r for r in body["data"] if r["id"] == str(self.removal.id))
        for key in ("id", "created_at", "action", "actor", "approver", "object_type", "object_id",
                    "request_id", "payload", "kind", "label", "who", "text", "note", "money", "details",
                    "needs_look"):
            self.assertIn(key, row)
        self.assertEqual(row["approver"]["id"], str(self.siju.id))
        self.assertEqual(row["text"], "removed 1× Peri peri alfaham mandhi (Quarter) from Table 4's bill")
        self.assertEqual(body["meta"]["currency_code"], self.shop.currency_code)
        void = next(r for r in body["data"] if r["id"] == str(self.void.id))
        self.assertEqual(void["needs_look"], "Removed after KOT")
        self.assertEqual(void["text"], "voided 1× Tea on Table 4's order")

    def test_all_hides_orders_and_counts_cover_every_kind(self):
        body = self.get()
        self.assertEqual(self.ids(body), {str(self.removal.id), str(self.login.id), str(self.void.id)})
        self.assertEqual(body["meta"]["total"], 3)
        counts = body["meta"]["counts"]
        self.assertEqual(counts["all"], 3)
        self.assertEqual(counts["orders"], 2)
        self.assertEqual(counts["money_lost"], 2)
        self.assertEqual(counts["sign_in"], 1)
        self.assertEqual(counts["money_in"], 0)
        orders = self.get("?kind=orders")
        self.assertEqual(self.ids(orders), {str(self.kot.id), str(self.created.id)})
        self.assertEqual(orders["meta"]["counts"], counts)  # counts ignore kind

    def test_kind_voids_and_old_links_still_work(self):
        voids = self.get("?kind=voids")
        self.assertEqual(self.ids(voids), {str(self.removal.id), str(self.void.id)})
        self.assertEqual(self.ids(self.get("?group=voids")), self.ids(voids))
        # ?action= keeps matching a family, order rows included.
        fam = self.get("?action=order")
        self.assertEqual(self.ids(fam), {str(self.kot.id), str(self.created.id), str(self.void.id)})
        self.assertEqual(self.ids(self.get("?action=auth.login")), {str(self.login.id)})
        self.assertEqual(self.ids(self.get("?kind=sign_in&action=auth")), {str(self.login.id)})

    def test_bad_kind_is_a_400(self):
        body = self.get("?kind=nope", status=400)
        self.assertEqual(body["error"]["code"], "validation_error")
        self.get("?group=nope", status=400)
        self.get("?from=30-10-2026", status=400)

    def test_counts_follow_staff_and_dates(self):
        body = self.get(f"?actor={self.siju.id}")
        self.assertEqual(body["meta"]["counts"]["all"], 1)
        self.assertEqual(body["meta"]["counts"]["orders"], 0)
        AuditLog.objects.filter(pk=self.login.pk).update(created_at=self.hours(24 * 5))
        today = self.get(f"?actor={self.siju.id}&from=2000-01-01&to=2000-01-02")
        self.assertEqual(today["meta"]["counts"]["all"], 0)

    def test_tenant_isolation(self):
        other = self.make_shop("actiso", "Other", preset="everything")
        from apps.core.models import User

        boss = User.objects.get(tenant=other, email="owner@actiso.test")
        theirs = self.client_for(boss, other.slug).get(f"{URL}?kind=money_lost").json()
        self.assertEqual(theirs["meta"]["total"], 0)
        self.assertEqual(theirs["meta"]["counts"]["all"], 0)
        # My shop's slug with their token: refused.
        self.assertIn(self.client_for(boss, self.shop.slug).get(URL).status_code, (403, 404))

    def test_query_count_does_not_grow_with_the_page(self):
        def count_for(n: int) -> int:
            AuditLog.objects.filter(tenant=self.shop).delete()
            self._mixed_rows(n)
            with CaptureQueriesContext(connection) as ctx:
                self.get("?page_size=50")
            return len(ctx.captured_queries)

        small, big = count_for(5), count_for(50)
        self.assertLessEqual(big, small + 2, (small, big))
        self.assertLessEqual(big, 25)

    def _mixed_rows(self, n: int) -> None:
        inv = self.close_bill(f"M-{n:04d}")
        makers = [
            lambda: self.mazak_removal(),
            lambda: self.row("invoice.payment", actor=self.shabeer, object_type="Payment",
                             payload={"invoice_id": str(inv.id), "method": "cash", "amount": "10.00"}),
            lambda: self.row("order.line.void", actor=self.shabeer,
                             payload={"order_id": str(self.order.id), "name": "Tea", "quantity": "1",
                                      "was_status": "pending", "approved_by": str(self.siju.id)}),
            lambda: self.row("catalog.item.update", actor=self.siju,
                             payload={"name": "Tea", "changed": ["base_price"], "before": {"base_price": "1"},
                                      "after": {"base_price": "2"}}),
            lambda: self.row("auth.login", actor=self.siju, payload={"device": "Phone", "new_device": True}),
        ]
        for i in range(n):
            makers[i % len(makers)]()
