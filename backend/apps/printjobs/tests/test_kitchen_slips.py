"""Kitchen never misses a dish (print-jobs.md § Quantity change, § Section without a printer,
§ Failed slip alert, § Reprint)."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core.models import Branch, User
from apps.core.services import provision_trial_tenant
from apps.orders.services import add_order_line, create_order, send_to_kitchen, set_line_quantity
from apps.printjobs.models import PrintAgent, PrintJob
from apps.printjobs.services import (
    ack_print_job,
    enqueue_kot_move_jobs,
    failed_kitchen_slips,
    kot_gaps,
    retry_print_jobs,
    set_print_copies,
)
from apps.printjobs.tests.test_supplier import SupplierFixture

D = Decimal


class SlipFixture(SupplierFixture):
    def setUp(self):
        super().setUp()
        self.staff = APIClient()
        token, _ = Token.objects.get_or_create(user=self.owner)
        self.staff.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG=self.slug)

    def sent_order(self, *items, qty="2", table="T3"):
        order = create_order(tenant=self.tenant, table_label=table)
        lines = [
            add_order_line(tenant=self.tenant, order=order, menu_item=i, quantity=D(qty)) for i in items
        ]
        send_to_kitchen(tenant=self.tenant, order=order)
        for line in lines:
            line.refresh_from_db()
        return order, lines

    def new_slips(self, order, before):
        return [j for j in self.kots(order) if j.id not in {b.id for b in before}]

    @staticmethod
    def rows(job):
        return [(r["name"], r["quantity"], r["cancelled"]) for r in job.payload["lines"]]


class QuantityChangeTests(SlipFixture):
    def setUp(self):
        super().setUp()
        self.put_map(self.full_map())

    def test_plus_prints_add_on_with_only_the_extra_plates(self):
        order, (line,) = self.sent_order(self.biryani)
        before = self.kots(order)
        set_line_quantity(tenant=self.tenant, line=line, quantity=D("5"))
        kitchen, supplier = self.new_slips(order, before)
        self.assertTrue(kitchen.station.is_default_kitchen)
        self.assertEqual((kitchen.payload["kot_type"], self.rows(kitchen)),
                         ("addon", [("Chicken Biryani", "3", False)]))
        self.assertEqual((supplier.payload["kot_type"], self.rows(supplier)),
                         ("addon", [("Chicken Biryani", "3", False)]))
        line.refresh_from_db()
        self.assertEqual(line.quantity, D("5"))  # the slip's 3 is never saved

    def test_minus_prints_cancel_with_only_the_plates_taken_off(self):
        order, (line,) = self.sent_order(self.soda, qty="3")
        before = self.kots(order)
        set_line_quantity(tenant=self.tenant, line=line, quantity=D("2"), reason="Wrong count",
                          actor=self.owner, approved_by=self.owner)
        bar, supplier = self.new_slips(order, before)
        self.assertEqual(bar.station, self.bar)
        for job in (bar, supplier):
            self.assertEqual((job.payload["kot_type"], job.payload["reason"], self.rows(job)),
                             ("cancel", "Wrong count", [("Lime Soda", "1", True)]))
        line.refresh_from_db()
        self.assertEqual(line.quantity, D("2"))

    def test_full_order_supplier_slip_keeps_the_plates_already_sent(self):
        self.put_map({**self.full_map(), "supplier_addon": "full_order", "supplier_cancel": "full_order"})
        order, (biryani, _soda) = self.sent_order(self.biryani, self.soda, qty="1")
        set_line_quantity(tenant=self.tenant, line=biryani, quantity=D("3"))
        self.assertEqual(self.rows(self.supplier_jobs(order)[-1]), [
            ("Chicken Biryani", "1", False), ("Lime Soda", "1", False), ("Chicken Biryani (NEW)", "2", False),
        ])
        biryani.refresh_from_db()
        set_line_quantity(tenant=self.tenant, line=biryani, quantity=D("2"), reason="Too many",
                          actor=self.owner, approved_by=self.owner)
        self.assertEqual(self.rows(self.supplier_jobs(order)[-1]), [
            ("Chicken Biryani", "2", False), ("Chicken Biryani", "1", True), ("Lime Soda", "1", False),
        ])

    def test_pending_line_and_same_quantity_print_nothing(self):
        order = create_order(tenant=self.tenant, table_label="T1")
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani, quantity=D("1"))
        set_line_quantity(tenant=self.tenant, line=line, quantity=D("4"))
        self.assertEqual(self.kots(order), [])
        send_to_kitchen(tenant=self.tenant, order=order)
        sent = self.kots(order)
        self.assertEqual(self.rows(sent[0]), [("Chicken Biryani", "4", False)])
        line.refresh_from_db()
        set_line_quantity(tenant=self.tenant, line=line, quantity=D("4"))
        self.assertEqual(self.kots(order), sent)

    def test_api_plus_prints_once_when_the_request_is_resent(self):
        order, (line,) = self.sent_order(self.biryani)
        before = self.kots(order)
        key = str(uuid.uuid4())
        for _ in range(2):
            res = self.staff.post(f"/api/v1/orders/lines/{line.id}/quantity/", {"quantity": "3"},
                                  format="json", HTTP_IDEMPOTENCY_KEY=key)
            self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(self.new_slips(order, before)), 2)  # kitchen + supplier, once


class SectionWithoutPrinterTests(SlipFixture):
    def no_bar(self, **kitchen):
        self.put_map({"printers": [
            self.tick(self.kitchen_pc, **(kitchen or {"bills": True, "kot": True})),
            self.tick(self.pass_pc, supplier=True),
        ]})
        self.tenant.refresh_from_db()

    def test_dish_goes_to_the_main_kitchen_on_one_slip(self):
        self.no_bar()
        order, _ = self.sent_order(self.biryani, self.soda)
        kitchen = [j for j in self.kots(order) if not j.station.is_supplier]
        self.assertEqual(len(kitchen), 1)
        self.assertTrue(kitchen[0].station.is_default_kitchen)
        self.assertEqual(self.names(kitchen[0]), ["Chicken Biryani", "Lime Soda"])
        self.assertEqual(kot_gaps(self.tenant), [{"section": "Bar", "prints_on": kitchen[0].station.name}])
        moved = enqueue_kot_move_jobs(tenant=self.tenant, order=order, lines=list(order.lines.all()),
                                      from_table="T3", to_table="T5")
        self.assertEqual(len([j for j in moved if not j.station.is_supplier]), 1)
        self.assertEqual(len(moved[0].payload["lines"]), 2)

    def test_second_send_after_fallback_is_an_add_on(self):
        self.no_bar()
        order, _ = self.sent_order(self.biryani)
        add_order_line(tenant=self.tenant, order=order, menu_item=self.soda, quantity=D("1"))
        send_to_kitchen(tenant=self.tenant, order=order)
        last = [j for j in self.kots(order) if not j.station.is_supplier][-1]
        self.assertEqual((last.payload["kot_type"], self.names(last)), ("addon", ["Lime Soda"]))

    def test_main_kitchen_without_printer_is_named_not_sent_elsewhere(self):
        self.put_map({"printers": [self.tick(self.bar_pc, sections=[self.bar])]})
        self.tenant.refresh_from_db()
        order, _ = self.sent_order(self.biryani, self.soda)
        self.assertEqual([self.names(j) for j in self.kots(order)], [["Lime Soda"]])
        self.assertEqual(kot_gaps(self.tenant), [{"section": "Main kitchen", "prints_on": ""}])
        res = self.staff.get("/api/v1/print-jobs/settings/")
        self.assertEqual(res.json()["data"]["kot_gaps"], kot_gaps(self.tenant))

    def test_all_sections_have_printers(self):
        self.put_map(self.full_map())
        self.tenant.refresh_from_db()
        self.assertEqual(kot_gaps(self.tenant), [])


class FailedSlipAlertTests(SlipFixture):
    def setUp(self):
        super().setUp()
        self.put_map(self.full_map())

    def meta(self):
        res = self.staff.get("/api/v1/print-jobs/agents/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()["meta"]

    def test_failed_kitchen_slip_is_listed_until_retried(self):
        order, _ = self.sent_order(self.biryani)
        self.assertEqual(self.meta()["failed_slips"], [])
        kitchen = next(j for j in self.kots(order) if j.station.is_default_kitchen)
        ack_print_job(tenant=self.tenant, job=kitchen, status=PrintJob.Status.FAILED, error_message="Paper out")
        (slip,) = self.meta()["failed_slips"]
        self.assertEqual((slip["id"], slip["error_message"]), (str(kitchen.id), "Paper out"))
        retry_print_jobs(tenant=self.tenant, job_ids=[kitchen.id])
        self.assertEqual(self.meta()["failed_slips"], [])

    def test_slip_nobody_took_is_listed_without_any_other_screen_open(self):
        order, _ = self.sent_order(self.biryani)
        PrintJob.objects.filter(order=order).update(queued_at=timezone.now() - timedelta(minutes=5))
        self.assertEqual(len(self.meta()["failed_slips"]), 2)

    def test_old_failures_bills_and_other_shops_stay_out(self):
        order, _ = self.sent_order(self.biryani)
        PrintJob.objects.filter(order=order).update(
            status=PrintJob.Status.FAILED, queued_at=timezone.now() - timedelta(hours=2)
        )
        PrintJob.objects.create(tenant=self.tenant, kind=PrintJob.Kind.BILL, status=PrintJob.Status.FAILED)
        other = provision_trial_tenant(slug="othercafe", name="Other", owner_email="o@other.test", password="pass12345")
        PrintJob.objects.create(tenant=other, kind=PrintJob.Kind.KOT, status=PrintJob.Status.FAILED)
        self.assertEqual(self.meta()["failed_slips"], [])


    def test_shop_without_a_working_print_app_never_alerts(self):
        order, _ = self.sent_order(self.biryani)
        PrintJob.objects.filter(order=order).update(status=PrintJob.Status.FAILED)
        self.assertEqual(len(self.meta()["failed_slips"]), 2)
        PrintAgent.objects.filter(tenant=self.tenant).update(
            last_seen=timezone.now() - timedelta(days=8), last_poll_at=None
        )
        self.assertEqual(self.meta()["failed_slips"], [])  # retired
        PrintAgent.objects.filter(tenant=self.tenant).delete()
        self.assertEqual(self.meta()["failed_slips"], [])

    def test_only_this_branch(self):
        order, _ = self.sent_order(self.biryani)
        PrintJob.objects.filter(order=order).update(status=PrintJob.Status.FAILED)
        beach = Branch.objects.create(tenant=self.tenant, code="beach", name="Beach")
        self.assertEqual(failed_kitchen_slips(self.tenant, branch_id=beach.id), [])
        self.assertEqual(len(failed_kitchen_slips(self.tenant, branch_id=order.branch_id)), 2)
        res = self.staff.get("/api/v1/print-jobs/agents/", HTTP_X_BRANCH_ID=str(beach.id))
        self.assertEqual(res.json()["meta"]["failed_slips"], [])


class ReprintTests(SlipFixture):
    def setUp(self):
        super().setUp()
        self.put_map(self.full_map())
        self.order, _ = self.sent_order(self.biryani)
        self.job = next(j for j in self.kots(self.order) if j.station.is_default_kitchen)

    def reprint(self, job=None, client=None, **body):
        return (client or self.staff).post(
            f"/api/v1/print-jobs/{(job or self.job).id}/reprint/", body, format="json"
        )

    def test_printed_slip_prints_again_marked_reprint(self):
        ack_print_job(tenant=self.tenant, job=self.job, status=PrintJob.Status.PRINTED)
        key = str(uuid.uuid4())
        res = self.reprint(client_uuid=key)
        self.assertEqual(res.status_code, 201, res.content)
        again = self.reprint(client_uuid=key)  # double tap / Wi-Fi resend
        self.assertEqual(again.json()["data"]["id"], res.json()["data"]["id"])
        copy = PrintJob.objects.get(pk=res.json()["data"]["id"])
        self.assertEqual((copy.status, copy.station, copy.order), ("pending", self.job.station, self.order))
        self.assertTrue(copy.payload["station_name"].endswith(" - REPRINT"))
        self.assertIn("do not cook twice", copy.payload["reason"])
        self.assertEqual(copy.payload["lines"], self.job.payload["lines"])
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, PrintJob.Status.PRINTED)
        self.assertNotIn("is_reprint", self.job.payload)
        self.assertTrue(AuditLog.objects.filter(tenant=self.tenant, action="print.kitchen_slip.reprint").exists())
        self.assertIn(str(copy.id), [j["id"] for j in self.poll("kitchen-pc")])

    def test_one_copy_and_no_kot_number_used(self):
        set_print_copies(self.tenant, {"kot": 2})
        self.tenant.refresh_from_db()
        ack_print_job(tenant=self.tenant, job=self.job, status=PrintJob.Status.PRINTED)
        copy = PrintJob.objects.get(pk=self.reprint().json()["data"]["id"])
        self.assertNotIn("copies", copy.payload)
        add_order_line(tenant=self.tenant, order=self.order, menu_item=self.biryani, quantity=D("1"))
        send_to_kitchen(tenant=self.tenant, order=self.order)
        last = [j for j in self.kots(self.order) if j.station.is_default_kitchen][-1]
        self.assertEqual((last.payload["kot_seq"], last.payload["copies"]), (2, 2))

    def test_refused_when_not_printed_not_a_kitchen_slip_or_other_shop(self):
        self.assertEqual(self.reprint().status_code, 400)
        bill = PrintJob.objects.create(tenant=self.tenant, kind=PrintJob.Kind.BILL, status=PrintJob.Status.PRINTED)
        self.assertEqual(self.reprint(bill).status_code, 400)
        other = provision_trial_tenant(slug="othercafe", name="Other", owner_email="o@other.test", password="pass12345")
        token, _ = Token.objects.get_or_create(user=User.objects.get(email="o@other.test"))
        theirs = APIClient()
        theirs.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG=other.slug)
        self.assertEqual(self.reprint(client=theirs).status_code, 404)

    def test_retry_is_marked_only_when_it_may_have_printed(self):
        now = timezone.now()
        supplier = self.supplier_jobs(self.order)[0]
        PrintJob.objects.filter(pk=self.job.pk).update(status="failed", claimed_at=now)
        PrintJob.objects.filter(pk=supplier.pk).update(status="failed", claimed_at=None)
        retry_print_jobs(tenant=self.tenant)
        self.job.refresh_from_db()
        supplier.refresh_from_db()
        self.assertTrue(self.job.payload["is_reprint"])
        self.assertNotIn("is_reprint", supplier.payload)
