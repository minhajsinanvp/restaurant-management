from __future__ import annotations

import threading
from datetime import date
from decimal import Decimal

from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase

from apps.billing.models import Invoice
from apps.billing.services import (
    close_invoice,
    discard_open_invoice,
    financial_year_label,
    record_payment,
)
from apps.core.branch_services import create_branch
from apps.core.models import PlanFeature
from apps.fiscal.models import DocKind, DocumentSequence
from apps.fiscal.numbering import (
    format_number,
    is_provisional_number,
    next_document_number,
    tenant_local_today,
)
from apps.fiscal.tests.base import FiscalFixture


class NumberingTests(FiscalFixture, TestCase):
    def setUp(self):
        self.make_shop()
        self.fy = financial_year_label(on=tenant_local_today(self.tenant))

    def test_formats_fit_rule_46(self):
        self.assertEqual(
            format_number(doc_kind=DocKind.INVOICE, series="", financial_year="2627", value=1),
            "2627-0001",
        )
        self.assertEqual(
            format_number(doc_kind=DocKind.CREDIT_NOTE, series="", financial_year="2627", value=12),
            "CN2627-0012",
        )
        longest = format_number(
            doc_kind=DocKind.CREDIT_NOTE, series="KOCH", financial_year="2627", value=9999
        )
        self.assertEqual(longest, "KOCH-CN2627-9999")
        self.assertLessEqual(len(longest), 16)

    def test_requires_transaction(self):
        from types import SimpleNamespace
        from unittest import mock

        with mock.patch(
            "apps.fiscal.numbering.transaction.get_connection",
            return_value=SimpleNamespace(in_atomic_block=False),
        ):
            with self.assertRaises(RuntimeError):
                next_document_number(tenant=self.tenant, doc_kind=DocKind.INVOICE)

    def test_number_assigned_at_close_and_discard_leaves_no_gap(self):
        a = self.open_bill()
        b = self.open_bill()
        c = self.open_bill()
        self.assertTrue(is_provisional_number(a.number))
        discard_open_invoice(tenant=self.tenant, invoice=b)
        b.refresh_from_db()
        self.assertEqual(b.status, Invoice.Status.VOID)
        self.assertTrue(b.number.startswith("OPEN-"))  # never got a fiscal number
        for inv in (c, a):
            record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
            close_invoice(tenant=self.tenant, invoice=inv)
            inv.refresh_from_db()
        self.assertEqual(c.number, f"{self.fy}-0001")
        self.assertEqual(a.number, f"{self.fy}-0002")
        self.assertEqual(c.financial_year, self.fy)

    def test_seeds_from_existing_numbers(self):
        legacy = self.open_bill()
        Invoice.objects.filter(pk=legacy.pk).update(number=f"{self.fy}-0041")
        inv = self.closed_bill()
        self.assertEqual(inv.number, f"{self.fy}-0042")
        # Legacy open bill keeps its pre-assigned number at close.
        legacy.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=legacy, method="cash", amount=legacy.total)
        close_invoice(tenant=self.tenant, invoice=legacy)
        legacy.refresh_from_db()
        self.assertEqual(legacy.number, f"{self.fy}-0041")

    def test_branch_with_own_gstin_gets_own_series(self):
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        self.tenant.gstin = "32AAAAA0000A1Z5"
        self.tenant.save(update_fields=["gstin"])
        kochi = create_branch(tenant=self.tenant, code="kochi", name="Kochi")
        kochi.gstin = "32BBBBB1111B1Z5"
        kochi.save(update_fields=["gstin"])
        same = create_branch(tenant=self.tenant, code="east", name="East")
        same.gstin = self.tenant.gstin  # same registration → shop series
        same.save(update_fields=["gstin"])

        k1 = self.closed_bill(branch=kochi)
        e1 = self.closed_bill(branch=same)
        k2 = self.closed_bill(branch=kochi)
        self.assertEqual(k1.number, f"KOCH-{self.fy}-0001")
        self.assertEqual(k2.number, f"KOCH-{self.fy}-0002")
        self.assertEqual(k1.series, "KOCH")
        self.assertEqual(e1.number, f"{self.fy}-0001")

    def test_new_financial_year_resets(self):
        with transaction.atomic():
            a = next_document_number(
                tenant=self.tenant, doc_kind=DocKind.INVOICE, on=date(2027, 3, 31)
            )
            b = next_document_number(
                tenant=self.tenant, doc_kind=DocKind.INVOICE, on=date(2027, 4, 1)
            )
        self.assertEqual(a.number, "2627-0001")
        self.assertEqual(b.number, "2728-0001")
        self.assertEqual(
            DocumentSequence.objects.for_tenant(self.tenant).count(), 2
        )

    def test_rollback_does_not_burn_a_number(self):
        try:
            with transaction.atomic():
                next_document_number(tenant=self.tenant, doc_kind=DocKind.INVOICE)
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        with transaction.atomic():
            doc = next_document_number(tenant=self.tenant, doc_kind=DocKind.INVOICE)
        self.assertEqual(doc.value, 1)


class ConcurrentNumberingTests(FiscalFixture, TransactionTestCase):
    """Real parallel transactions (one DB connection per thread)."""

    slug = "racecafe"

    def setUp(self):
        self.make_shop()
        self.fy = financial_year_label(on=tenant_local_today(self.tenant))

    def _run_parallel(self, fns):
        barrier = threading.Barrier(len(fns))
        results: list = [None] * len(fns)

        def runner(i, fn):
            try:
                barrier.wait(timeout=10)
                results[i] = fn()
            except Exception as exc:  # surfaced by the assertions below
                results[i] = exc
            finally:
                connection.close()

        threads = [threading.Thread(target=runner, args=(i, fn)) for i, fn in enumerate(fns)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        return results

    def test_two_closes_at_once_get_distinct_consecutive_numbers(self):
        bills = []
        for _ in range(2):
            inv = self.open_bill(qty="1")
            record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
            bills.append(inv)

        def closer(inv):
            return lambda: close_invoice(tenant=self.tenant, invoice=inv).number

        results = self._run_parallel([closer(b) for b in bills])
        for r in results:
            self.assertIsInstance(r, str, msg=repr(r))
        self.assertEqual(sorted(results), [f"{self.fy}-0001", f"{self.fy}-0002"])
        self.assertEqual(
            DocumentSequence.objects.get(tenant=self.tenant, doc_kind=DocKind.INVOICE).next_value,
            3,
        )

    def test_brand_new_sequence_created_concurrently(self):
        def allocate():
            with transaction.atomic():
                return next_document_number(
                    tenant=self.tenant, doc_kind=DocKind.CREDIT_NOTE
                ).value

        results = self._run_parallel([allocate for _ in range(4)])
        self.assertEqual(sorted(results), [1, 2, 3, 4], msg=repr(results))

    def test_same_bill_closed_twice_at_once_deducts_stock_once(self):
        inv = self.open_bill(qty="2")
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)

        results = self._run_parallel(
            [lambda: close_invoice(tenant=self.tenant, invoice=inv) for _ in range(2)]
        )
        for r in results:
            self.assertIsInstance(r, Invoice, msg=repr(r))
        self.assertEqual(sorted(bool(r.already_closed) for r in results), [False, True])
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("9.500"))

    def test_parallel_payments_cannot_overpay(self):
        inv = self.open_bill(qty="1")
        total = inv.total

        def pay():
            return record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=total)

        results = self._run_parallel([pay, pay])
        ok = [r for r in results if not isinstance(r, Exception)]
        self.assertEqual(len(ok), 1, msg=repr(results))
        self.assertEqual(inv.payments.count(), 1)
