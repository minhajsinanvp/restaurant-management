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

    def test_every_series_fits_16_chars_at_any_width(self):
        """Rule 46(b): ≤ 16 chars for every kind × series, including the 10000th+ number."""
        for kind in (DocKind.INVOICE, DocKind.BILL_OF_SUPPLY, DocKind.CREDIT_NOTE):
            for series in ("", "K", "KO", "KOC", "KOCH", "KOC1"):
                for value in (1, 9999, 10000, 99999, 100000, 999999, 1000000):
                    number = format_number(
                        doc_kind=kind, series=series, financial_year="2627", value=value
                    )
                    self.assertLessEqual(len(number), 16, number)
                    self.assertTrue(number.endswith(f"2627-{value:04d}"), number)
        # 10000th branch credit note: drop the series dash, never the counter.
        self.assertEqual(
            format_number(
                doc_kind=DocKind.CREDIT_NOTE, series="KOCH", financial_year="2627", value=10000
            ),
            "KOCHCN2627-10000",
        )
        self.assertEqual(
            format_number(
                doc_kind=DocKind.BILL_OF_SUPPLY, series="KOCH", financial_year="2627", value=100000
            ),
            "KOCBS2627-100000",
        )
        # Tax invoices keep the normal form far longer.
        self.assertEqual(
            format_number(doc_kind=DocKind.INVOICE, series="KOCH", financial_year="2627", value=10000),
            "KOCH-2627-10000",
        )

    def test_counter_continues_past_9999_on_branch_credit_notes(self):
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        self.tenant.gstin = "32AAAAA0000A1Z5"
        self.tenant.save(update_fields=["gstin"])
        kochi = create_branch(tenant=self.tenant, code="kochi", name="Kochi")
        kochi.gstin = "32BBBBB1111B1Z5"
        kochi.save(update_fields=["gstin"])
        with transaction.atomic():
            first = next_document_number(
                tenant=self.tenant, doc_kind=DocKind.CREDIT_NOTE, branch=kochi
            )
            DocumentSequence.objects.filter(pk__isnull=False, series="KOCH").update(next_value=9999)
            a = next_document_number(tenant=self.tenant, doc_kind=DocKind.CREDIT_NOTE, branch=kochi)
            b = next_document_number(tenant=self.tenant, doc_kind=DocKind.CREDIT_NOTE, branch=kochi)
        self.assertEqual(first.number, f"KOCH-CN{self.fy}-0001")
        self.assertEqual(a.number, f"KOCH-CN{self.fy}-9999")
        self.assertEqual(b.number, f"KOCHCN{self.fy}-10000")
        self.assertEqual(len(b.number), 16)
        self.assertEqual(b.series, "KOCH")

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

    def test_legacy_number_from_earlier_fy_is_renumbered_at_close(self):
        from apps.audit.models import AuditLog

        legacy = self.open_bill()
        Invoice.objects.filter(pk=legacy.pk).update(number="2425-0007")
        legacy.refresh_from_db()
        record_payment(tenant=self.tenant, invoice=legacy, method="cash", amount=legacy.total)
        close_invoice(tenant=self.tenant, invoice=legacy)
        legacy.refresh_from_db()
        self.assertEqual(legacy.number, f"{self.fy}-0001")
        self.assertEqual(legacy.financial_year, self.fy)
        self.assertIn("Legacy ref 2425-0007", legacy.notes)
        log = AuditLog.objects.get(action="invoice.renumbered", object_id=str(legacy.pk))
        self.assertEqual(log.payload["old_number"], "2425-0007")
        self.assertEqual(log.payload["new_number"], legacy.number)

    def test_legacy_number_of_wrong_kind_is_renumbered(self):
        legacy = self.open_bill()
        # Numbered as a tax invoice, but the shop is now composition → bill of supply.
        Invoice.objects.filter(pk=legacy.pk).update(number=f"{self.fy}-0003")
        self.tenant.tax_regime = "composition"
        self.tenant.save(update_fields=["tax_regime"])
        from apps.billing.services import recalculate_invoice

        legacy = recalculate_invoice(Invoice.objects.get(pk=legacy.pk))
        record_payment(tenant=self.tenant, invoice=legacy, method="cash", amount=legacy.total)
        close_invoice(tenant=self.tenant, invoice=legacy)
        legacy.refresh_from_db()
        self.assertEqual(legacy.number, f"BS{self.fy}-0001")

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

    def test_two_branches_first_series_at_once_get_distinct_prefixes(self):
        """Branch codes sharing 4 chars must not end up on one counter when both open their
        series concurrently."""
        PlanFeature.objects.update_or_create(
            plan=self.tenant.plan, feature_key="tenant.branches", defaults={"enabled": True}
        )
        self.tenant.gstin = "32AAAAA0000A1Z5"
        self.tenant.save(update_fields=["gstin"])
        branches = []
        for code, gstin in (("kochi", "32BBBBB1111B1Z5"), ("kochuveli", "32CCCCC2222C1Z5")):
            b = create_branch(tenant=self.tenant, code=code, name=code.title())
            b.gstin = gstin
            b.save(update_fields=["gstin"])
            branches.append(b)

        def allocate(branch):
            def run():
                with transaction.atomic():
                    return next_document_number(
                        tenant=self.tenant, doc_kind=DocKind.INVOICE, branch=branch
                    ).number
            return run

        results = self._run_parallel([allocate(b) for b in branches])
        for r in results:
            self.assertIsInstance(r, str, msg=repr(r))
        self.assertEqual(
            sorted(results), sorted([f"KOCH-{self.fy}-0001", f"KOC1-{self.fy}-0001"]), msg=results
        )
        rows = DocumentSequence.objects.filter(tenant=self.tenant).exclude(series="")
        self.assertEqual({(r.branch_id, r.series) for r in rows}.__len__(), 2)
        self.assertEqual(len({r.series for r in rows}), 2)

    def test_same_bill_closed_twice_at_once_closes_once(self):
        inv = self.open_bill(qty="2")
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)

        results = self._run_parallel(
            [lambda: close_invoice(tenant=self.tenant, invoice=inv) for _ in range(2)]
        )
        for r in results:
            self.assertIsInstance(r, Invoice, msg=repr(r))
        self.assertEqual(sorted(bool(r.already_closed) for r in results), [False, True])
        self.chicken.refresh_from_db()
        self.assertEqual(self.chicken.qty_on_hand, Decimal("10.000"))  # sales never move stock

    def test_parallel_payments_cannot_overpay(self):
        inv = self.open_bill(qty="1")
        total = inv.total

        def pay():
            return record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=total)

        results = self._run_parallel([pay, pay])
        ok = [r for r in results if not isinstance(r, Exception)]
        self.assertEqual(len(ok), 1, msg=repr(results))
        self.assertEqual(inv.payments.count(), 1)
