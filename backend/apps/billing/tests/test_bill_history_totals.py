"""Bill history: ``method`` filter and ``totals=1`` — docs/v2/types/billing.md § Bill history."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import connection, reset_queries
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice, Payment
from apps.billing.services import record_payment
from apps.billing.tests.test_settle_unpaid import SettleUnpaidFixture
from apps.core.models import Branch

D = Decimal
URL = "/api/v1/billing/invoices/"
ZERO_PAID = {"cash": "0.00", "upi": "0.00", "card": "0.00", "other": "0.00"}


class BillHistoryFixture(SettleUnpaidFixture):
    def paid_bill(self, *payments, **bill) -> Invoice:
        """A closed 67.00 bill paid by ``payments`` = (method, amount) …, the last one
        settling whatever is still due."""
        inv = self.order_bill(**bill)
        *first, last = payments or (("cash", None),)
        for method, amount in first:
            record_payment(tenant=inv.tenant, invoice=inv, method=method, amount=D(amount))
        user = self.cashier if inv.tenant_id == self.tenant.id else self.other["cashier"]
        self.settle(inv, {"method": last[0]}, user=user)
        inv.refresh_from_db()
        return inv

    def history(self, query: str = "", *, user=None, expect=200):
        res = self.client_for(user or self.owner).get(f"{URL}?{query}")
        if expect is not None:
            self.assertEqual(res.status_code, expect, res.content)
        return res

    def ids(self, res) -> list[str]:
        return [row["id"] for row in res.data["data"]]

    def expected_totals(self, rows: list[dict]) -> dict:
        """``meta.totals`` worked out from the serialized rows (all on one page)."""
        paid = {"cash": D("0"), "upi": D("0"), "card": D("0"), "other": D("0")}
        for row in rows:
            for p in row["payments"]:
                key = p["method"] if p["method"] in ("cash", "upi", "card") else "other"
                paid[key] += D(p["amount"])
        return {
            "count": len(rows),
            "total": str(sum((D(r["total"]) for r in rows), D("0.00")).quantize(D("0.01"))),
            "paid": {k: str(v.quantize(D("0.01"))) for k, v in paid.items()},
        }


class BillHistoryMethodTests(BillHistoryFixture, TestCase):
    slug = "bhmethod"

    def test_method_filter_split_bills_and_no_duplicates(self):
        cash = self.paid_bill(("cash", None))
        upi = self.paid_bill(("upi", None))
        split = self.paid_bill(("cash", "20.00"), ("upi", None))
        cash_twice = self.paid_bill(("cash", "10.00"), ("cash", None))
        self.order_bill()  # open, unpaid: never matches a method
        self.paid_bill(("cash", None), tenant=self.other["tenant"])  # another shop

        by_cash = self.history("method=cash")
        self.assertEqual(sorted(self.ids(by_cash)), sorted(str(i.id) for i in (cash, split, cash_twice)))
        self.assertEqual(by_cash.data["meta"]["count"], 3)
        self.assertEqual(len(self.ids(by_cash)), len(set(self.ids(by_cash))))
        self.assertEqual(sorted(self.ids(self.history("method=upi"))), sorted([str(upi.id), str(split.id)]))
        self.assertEqual(self.history("method=card").data["data"], [])
        # Combines with the other filters.
        self.assertEqual(self.ids(self.history(f"method=upi&q={split.number}")), [str(split.id)])
        self.assertEqual(self.history("method=cash&status=open").data["meta"]["count"], 0)

    def test_method_with_totals_still_sums_every_payment_of_the_bills(self):
        self.paid_bill(("cash", None))
        self.paid_bill(("upi", None))
        self.paid_bill(("cash", "20.00"), ("upi", None))
        self.paid_bill(("cash", "10.00"), ("cash", None))
        res = self.history("method=cash&totals=1")
        self.assertEqual(
            res.data["meta"]["totals"],
            {
                "count": 3,
                "total": "201.00",
                # split bill: its 47.00 UPI still shows; the UPI-only bill does not.
                "paid": {"cash": "154.00", "upi": "47.00", "card": "0.00", "other": "0.00"},
            },
        )

    def test_invalid_method_is_400(self):
        for bad in ("cheque", "CASH", "cash,upi", "other"):
            with self.subTest(method=bad):
                res = self.history(f"method={bad}", expect=400)
                self.assertEqual(res.data["error"]["code"], "validation_error")
                self.assertEqual(
                    res.data["error"]["details"], {"method": "method must be cash, upi or card"}
                )
        self.history("method=")  # blank = no filter

    def test_needs_bill_history_rights(self):
        self.paid_bill()
        self.history("method=cash&totals=1", user=self.waiter, expect=403)
        self.history("totals=1", user=self.kitchen, expect=403)
        self.assertEqual(self.history("totals=1", user=self.cashier).data["meta"]["totals"]["count"], 1)


class BillHistoryTotalsTests(BillHistoryFixture, TestCase):
    slug = "bhtotals"

    def test_totals_cover_every_page(self):
        self.paid_bill(("cash", None))
        self.paid_bill(("upi", None))
        self.paid_bill(("card", None))
        self.paid_bill(("cash", "17.00"), ("upi", None))
        open_bill = self.order_bill()
        record_payment(tenant=self.tenant, invoice=open_bill, method="cash", amount=D("5.00"))
        expected = {
            "count": 5,
            "total": "335.00",
            "paid": {"cash": "89.00", "upi": "117.00", "card": "67.00", "other": "0.00"},
        }
        first = self.history("totals=1&limit=2")
        self.assertEqual(len(first.data["data"]), 2)
        self.assertEqual(first.data["meta"]["count"], 5)
        self.assertEqual(first.data["meta"]["totals"], expected)
        last = self.history("totals=1&limit=2&offset=4")
        self.assertEqual(len(last.data["data"]), 1)
        self.assertEqual(last.data["meta"]["totals"], expected)
        self.assertEqual(self.history("totals=true").data["meta"]["totals"], expected)

    def test_without_totals_the_meta_is_unchanged(self):
        self.paid_bill()
        for query in ("", "totals=0", "totals=", "limit=1"):
            with self.subTest(query=query):
                meta = self.history(query).data["meta"]
                self.assertNotIn("totals", meta)
                self.assertEqual(
                    set(meta), {"request_id", "count", "limit", "offset", "next_offset", "pagination"}
                )

    def test_empty_and_other_methods(self):
        self.assertEqual(
            self.history("totals=1").data["meta"]["totals"],
            {"count": 0, "total": "0.00", "paid": ZERO_PAID},
        )
        inv = self.paid_bill(("upi", None))
        # A method outside cash / upi / card (older data) lands in ``other``.
        Payment.objects.create(tenant=self.tenant, invoice=inv, method="wallet", amount=D("3.50"))
        paid = self.history("totals=1").data["meta"]["totals"]["paid"]
        self.assertEqual(paid, {"cash": "0.00", "upi": "67.00", "card": "0.00", "other": "3.50"})

    def test_totals_honour_every_filter(self):
        tz = ZoneInfo("Asia/Kolkata")
        branch2 = Branch.objects.create(tenant=self.tenant, code="annex", name="Annex")
        old = self.paid_bill(("cash", None))
        Invoice.objects.filter(pk=old.pk).update(closed_at=datetime(2026, 1, 15, 12, tzinfo=tz))
        waiter_bill = self.paid_bill(("upi", None), taken_by=self.waiter)
        annex = self.paid_bill(("card", None), branch=branch2)
        self.paid_bill(("cash", "30.00"), ("upi", None), taken_by=self.cashier)
        record_payment(tenant=self.tenant, invoice=self.order_bill(), method="cash", amount=D("9.00"))
        Invoice.objects.filter(pk=self.direct_bill().pk).update(status=Invoice.Status.VOID)
        self.paid_bill(("cash", None), tenant=self.other["tenant"])
        queries = {
            "status=closed": 4,
            "status=open,void": 2,
            "from=2026-01-01&to=2026-01-31": 1,
            "from=2026-02-01": 5,
            f"q={waiter_bill.number}": 1,
            f"branch={branch2.id}": 1,
            f"taken_by={self.waiter.id}": 1,
            "taken_by=none": 3,  # old, annex, open (the direct bill has the cashier)
            "method=cash&status=closed": 2,
            "": 6,
        }
        Invoice.objects.filter(pk=old.pk).update(taken_by=None)
        for query, count in queries.items():
            with self.subTest(query=query):
                res = self.history(f"{query}&totals=1&limit=200")
                totals = res.data["meta"]["totals"]
                self.assertEqual(totals["count"], count)
                self.assertEqual(totals["count"], res.data["meta"]["count"])
                self.assertEqual(totals, self.expected_totals(res.data["data"]))
        self.assertEqual(
            self.history(f"branch={branch2.id}&totals=1").data["meta"]["totals"]["paid"]["card"],
            "67.00",
        )
        self.assertIn(str(annex.id), self.ids(self.history(f"branch={branch2.id}")))

    def capture(self, api, url):
        """Queries of one request. The test client's ``request_started`` empties
        ``queries_log``, so start from an empty log or the capture loses its first rows."""
        reset_queries()
        with CaptureQueriesContext(connection) as ctx:
            res = api.get(url)
        self.assertEqual(res.status_code, 200, res.content)
        return res, ctx

    def test_fixed_number_of_queries(self):
        api = self.client_for(self.owner)
        api.get(URL)  # warm-up: first use of the token touches it
        self.paid_bill(("cash", "10.00"), ("upi", None))
        _, plain_one = self.capture(api, URL)
        res, one = self.capture(api, f"{URL}?totals=1&method=cash")
        self.assertEqual(res.data["meta"]["totals"]["count"], 1)
        for i in range(19):
            self.paid_bill(("card" if i % 2 else "upi", "1.00"), ("cash", None))
        res, twenty = self.capture(api, f"{URL}?totals=1&method=cash")
        self.assertEqual(res.data["meta"]["totals"]["count"], 20)
        self.assertEqual(len(twenty), len(one), [q["sql"][:80] for q in twenty.captured_queries])
        self.assertEqual(len(one) - len(plain_one), 2)  # totals = two aggregate queries


class BillHistoryIsolationTests(BillHistoryFixture, TestCase):
    slug = "bhiso"

    def test_totals_and_method_stay_in_the_shop(self):
        self.paid_bill(("cash", None))
        theirs = [self.paid_bill(("cash", None), tenant=self.other["tenant"]) for _ in range(2)]
        mine = self.history("method=cash&totals=1").data
        self.assertEqual(mine["meta"]["totals"]["count"], 1)
        self.assertEqual(mine["meta"]["totals"]["paid"]["cash"], "67.00")
        self.assertNotIn(str(theirs[0].id), [r["id"] for r in mine["data"]])
        their_api = self.client_for(self.other["cashier"])
        res = their_api.get(f"{URL}?method=cash&totals=1")
        self.assertEqual(res.data["meta"]["totals"]["count"], 2)
        self.assertEqual(res.data["meta"]["totals"]["total"], "134.00")
        # Their staff with this shop's header: refused.
        api = APIClient()
        api.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self.other['cashier'])[0].key}",
            HTTP_X_TENANT_SLUG=self.tenant.slug,
        )
        self.assertEqual(api.get(f"{URL}?totals=1").status_code, 403)
