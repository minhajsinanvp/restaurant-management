"""Running numbers for orders and stock documents (running-numbers.md)."""
from django.test import TestCase

from apps.core.models import RunningNumber
from apps.core.running_numbers import next_running_number
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order
from apps.orders.services import create_order


class RunningNumberTests(TestCase):
    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="numcafe", name="Num Cafe", owner_email="o@numcafe.test", password="pass12345"
        )

    def test_first_orders_count_up_from_one(self):
        a = create_order(tenant=self.tenant, table_label="T1")
        b = create_order(tenant=self.tenant, table_label="T2")
        self.assertEqual((a.number, b.number), ("ORD-0001", "ORD-0002"))

    def test_order_after_9999_gets_10000_then_10001(self):
        # The old "text maximum" kept returning ORD-10000 after ORD-9999 (unique-key 500).
        first = create_order(tenant=self.tenant, table_label="T1")
        Order.objects.filter(pk=first.pk).update(number="ORD-9999")
        RunningNumber.objects.filter(tenant=self.tenant).delete()  # counter seeds from data
        n1 = create_order(tenant=self.tenant, table_label="T2").number
        n2 = create_order(tenant=self.tenant, table_label="T3").number
        self.assertEqual((n1, n2), ("ORD-10000", "ORD-10001"))

    def test_new_counter_seeds_numerically_not_as_text(self):
        o1 = create_order(tenant=self.tenant, table_label="T1")
        o2 = create_order(tenant=self.tenant, table_label="T2")
        Order.objects.filter(pk=o1.pk).update(number="ORD-9999")
        Order.objects.filter(pk=o2.pk).update(number="ORD-10004")
        RunningNumber.objects.filter(tenant=self.tenant).delete()
        self.assertEqual(next_running_number(self.tenant, "ORD", Order), "ORD-10005")

    def test_skips_a_number_already_taken(self):
        create_order(tenant=self.tenant, table_label="T1")  # ORD-0001, counter at 1
        stray = create_order(tenant=self.tenant, table_label="T2")
        Order.objects.filter(pk=stray.pk).update(number="ORD-0003")  # written outside the counter
        RunningNumber.objects.filter(tenant=self.tenant, key="ORD").update(last_value=2)
        self.assertEqual(next_running_number(self.tenant, "ORD", Order), "ORD-0004")

    def test_counters_are_per_shop(self):
        other = provision_trial_tenant(
            slug="numtwo", name="Num Two", owner_email="o@numtwo.test", password="pass12345"
        )
        create_order(tenant=self.tenant, table_label="T1")
        create_order(tenant=self.tenant, table_label="T2")
        self.assertEqual(create_order(tenant=other, table_label="T1").number, "ORD-0001")

    def test_stock_documents_use_their_own_counter(self):
        from apps.inventory.models import PurchaseOrder, StockReceive, StockTransfer

        self.assertEqual(next_running_number(self.tenant, "PO", PurchaseOrder), "PO-0001")
        self.assertEqual(next_running_number(self.tenant, "RCV", StockReceive), "RCV-0001")
        self.assertEqual(next_running_number(self.tenant, "XFR", StockTransfer), "XFR-0001")
        self.assertEqual(next_running_number(self.tenant, "PO", PurchaseOrder), "PO-0002")
