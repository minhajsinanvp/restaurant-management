"""Daily takeaway token numbers — docs/v2/types/takeaway-tokens.md.

Sequence per (branch, business date) incl. the day cut-off, wrap at ``token_max``, shop
switch + settings, idempotent replays, concurrency, ``GET /orders/?token=``, table moves,
KOT / move / bill payloads, KDS and cross-tenant isolation.
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.billing.models import Invoice
from apps.billing.services import close_invoice, record_payment
from apps.cashdesk import services as cash_services
from apps.catalog.models import MenuItem
from apps.core.authentication import issue_token
from apps.core.branch_services import ensure_default_branch
from apps.core.models import Branch, Tenant, User
from apps.core.services import provision_trial_tenant
from apps.orders.models import Order, TokenSequence
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
    void_order_line,
)
from apps.orders.table_moves import merge_orders, move_order_lines, move_order_table
from apps.orders.tokens import allocate_token, next_token_value, token_business_date
from apps.printjobs.models import PrintJob
from apps.tables.models import Table
from apps.tables.services import create_table

IST = ZoneInfo("Asia/Kolkata")


def at_local(y, m, d, hh, mm=0):
    """Patch "now" to this Asia/Kolkata wall-clock time (the shop timezone)."""
    return mock.patch(
        "django.utils.timezone.now", return_value=datetime(y, m, d, hh, mm, tzinfo=IST)
    )


class _Shop(TestCase):
    slug = "tokcafe"

    @classmethod
    def setUpTestData(cls):
        cls.tenant = provision_trial_tenant(
            slug=cls.slug, name="Token Cafe", owner_email=f"owner@{cls.slug}.test",
            password="Owner-pass-123",
        )
        cls.other = provision_trial_tenant(
            slug=f"{cls.slug}2", name="Other", owner_email=f"owner@{cls.slug}2.test",
            password="Owner-pass-123",
        )
        cls.branch = ensure_default_branch(tenant=cls.tenant)
        cls.branch2 = Branch.objects.create(tenant=cls.tenant, code="kochi", name="Kochi")
        cls.owner = User.objects.get(email=f"owner@{cls.slug}.test")
        cls.other_owner = User.objects.get(email=f"owner@{cls.slug}2.test")
        cls.manager = User.objects.create_user(
            tenant=cls.tenant, login_name="tkman", password="Man-pass-123", role=User.Role.MANAGER
        )
        cls.cashier = User.objects.create_user(
            tenant=cls.tenant, login_name="tkcash", password="Cash-pass-123", role=User.Role.CASHIER
        )
        cls.waiter = User.objects.create_user(
            tenant=cls.tenant, login_name="tkwait", password="Wait-pass-123", role=User.Role.WAITER
        )
        cls.cook = User.objects.create_user(
            tenant=cls.tenant, login_name="tkcook", password="Cook-pass-123", role=User.Role.KITCHEN
        )
        cls.biryani = MenuItem.objects.for_tenant(cls.tenant).get(slug="chicken-biryani")

    def setUp(self):
        cache.clear()
        self.tenant.refresh_from_db()
        self.boss = self._client(self.owner)
        self.cash = self._client(self.cashier)
        self.tables = {}
        for code in ("K1", "K2", "K3"):
            table = Table.objects.for_tenant(self.tenant).filter(branch=self.branch, code=code).first()
            self.tables[code] = table or create_table(tenant=self.tenant, code=code)

    # --- helpers -------------------------------------------------------------------

    def _client(self, user, slug=None, branch=None):
        c = APIClient()
        headers = {
            "HTTP_AUTHORIZATION": f"Token {issue_token(user).key}",
            "HTTP_X_TENANT_SLUG": slug or user.tenant.slug,
        }
        if branch is not None:
            headers["HTTP_X_BRANCH_ID"] = str(branch.id)
        c.credentials(**headers)
        return c

    def table(self, code) -> Table:
        return Table.objects.get(pk=self.tables[code].pk)

    def takeaway(self, branch=None, tenant=None, **kwargs) -> Order:
        return create_order(tenant=tenant or self.tenant, branch=branch or self.branch, **kwargs)

    def ticket(self, code=None, fire=True):
        order = create_order(
            tenant=self.tenant, table=self.table(code) if code else None, branch=self.branch
        )
        line = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani)
        if fire:
            send_to_kitchen(tenant=self.tenant, order=order)
        order.refresh_from_db()
        line.refresh_from_db()
        return order, line

    def set_tenant(self, **fields):
        Tenant.objects.filter(pk=self.tenant.pk).update(**fields)
        self.tenant.refresh_from_db()

    def kots(self, order):
        return list(
            PrintJob.objects.filter(order=order, kind=PrintJob.Kind.KOT).order_by("created_at")
        )


class SequenceTests(_Shop):
    def test_takeaway_gets_daily_numbers_per_branch(self):
        today = token_business_date(self.tenant)
        a1, a2, a3 = (self.takeaway() for _ in range(3))
        self.assertEqual([o.token_number for o in (a1, a2, a3)], [1, 2, 3])
        self.assertEqual({o.token_business_date for o in (a1, a2, a3)}, {today})
        self.assertEqual(a2.token_label, "Token 2")
        # another branch has its own counter
        b1 = self.takeaway(branch=self.branch2)
        self.assertEqual((b1.token_number, b1.branch_id), (1, self.branch2.id))
        self.assertEqual(self.takeaway().token_number, 4)
        seq = TokenSequence.objects.get(tenant=self.tenant, branch=self.branch, business_date=today)
        self.assertEqual(seq.last_value, 4)
        # the next business day starts again at 1
        with mock.patch(
            "django.utils.timezone.now", return_value=timezone.now() + timedelta(days=1)
        ):
            nxt = self.takeaway()
        self.assertEqual(nxt.token_number, 1)
        self.assertEqual(nxt.token_business_date, today + timedelta(days=1))

    def test_day_cutoff_keeps_counting_past_midnight(self):
        with mock.patch.object(cash_services, "DAY_CUTOFF_HOUR", 5):
            with at_local(2026, 10, 14, 22):
                late = self.takeaway()
            with at_local(2026, 10, 15, 1):  # before the 05:00 cut-off → still the 14th
                after_midnight = self.takeaway()
            with at_local(2026, 10, 15, 4, 59):
                last = self.takeaway()
            with at_local(2026, 10, 15, 5):  # cut-off reached → the 15th, back to 1
                morning = self.takeaway()
        d14, d15 = datetime(2026, 10, 14).date(), datetime(2026, 10, 15).date()
        self.assertEqual(
            [(o.token_number, o.token_business_date) for o in (late, after_midnight, last, morning)],
            [(1, d14), (2, d14), (3, d14), (1, d15)],
        )

    def test_wrap_at_token_max_and_zero_never_wraps(self):
        self.assertEqual(next_token_value(0, 999), 1)
        self.assertEqual(next_token_value(998, 999), 999)
        self.assertEqual(next_token_value(999, 999), 1)
        self.assertEqual(next_token_value(999, 0), 1000)
        self.assertEqual(next_token_value(500, 99), 1)  # max lowered mid-day → restart

        self.set_tenant(token_max=9)
        numbers = [self.takeaway().token_number for _ in range(11)]
        self.assertEqual(numbers, [1, 2, 3, 4, 5, 6, 7, 8, 9, 1, 2])

        self.set_tenant(token_max=0)
        TokenSequence.objects.filter(tenant=self.tenant, branch=self.branch).update(last_value=9999)
        self.assertEqual(self.takeaway().token_number, 10000)

        self.set_tenant(token_max=999)
        TokenSequence.objects.filter(tenant=self.tenant, branch=self.branch).update(last_value=999)
        self.assertEqual(self.takeaway().token_number, 1)

    def test_tokens_off_and_dine_in_get_none(self):
        dine, _ = self.ticket("K1", fire=False)
        self.assertIsNone(dine.token_number)
        self.assertIsNone(dine.token_business_date)
        self.assertEqual(dine.token_label, "")
        first = self.takeaway()
        self.set_tenant(tokens_enabled=False)
        off = self.takeaway()
        self.assertIsNone(off.token_number)
        self.assertEqual(off.token_label, "")
        first.refresh_from_db()
        self.assertEqual(first.token_label, "Token 1")  # existing orders keep theirs
        self.set_tenant(tokens_enabled=True)
        self.assertEqual(self.takeaway().token_number, 2)  # the counter did not move while off

    def test_client_uuid_replay_returns_same_order_and_token(self):
        cid = uuid.uuid4()
        first = self.takeaway(client_uuid=cid)
        again = self.takeaway(client_uuid=cid)
        self.assertEqual((again.id, again.token_number), (first.id, 1))
        self.assertEqual(self.takeaway().token_number, 2)  # the replay burned nothing
        # API replay (offline outbox): same order, same number
        cid2 = str(uuid.uuid4())
        r1 = self.cash.post("/api/v1/orders/", {"client_uuid": cid2}, format="json")
        r2 = self.cash.post("/api/v1/orders/", {"client_uuid": cid2}, format="json")
        self.assertIn(r1.status_code, (200, 201), r1.content)
        self.assertIn(r2.status_code, (200, 201), r2.content)
        d1, d2 = r1.json()["data"], r2.json()["data"]
        self.assertEqual((d1["id"], d1["token_number"], d1["token_label"]), (d2["id"], 3, "Token 3"))
        self.assertEqual(
            TokenSequence.objects.get(tenant=self.tenant, branch=self.branch).last_value, 3
        )

    def test_other_shop_has_its_own_counter(self):
        for _ in range(3):
            self.takeaway()
        theirs = self.takeaway(tenant=self.other, branch=ensure_default_branch(tenant=self.other))
        self.assertEqual(theirs.token_number, 1)
        self.assertEqual(TokenSequence.objects.filter(tenant=self.other).count(), 1)


class ApiTests(_Shop):
    def test_create_list_detail_and_kds_carry_the_token(self):
        res = self.cash.post("/api/v1/orders/", {}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()["data"]
        self.assertEqual((data["token_number"], data["token_label"]), (1, "Token 1"))
        self.assertEqual(data["token_business_date"], token_business_date(self.tenant).isoformat())
        self.assertEqual(data["table_label"], "Takeaway")  # unchanged; token shown next to it
        res = self.cash.post("/api/v1/orders/", {"table_id": str(self.tables["K1"].id)}, format="json")
        dine = res.json()["data"]
        self.assertEqual((dine["token_number"], dine["token_label"]), (None, ""))

        detail = self.cash.get(f"/api/v1/orders/{data['id']}/").json()["data"]
        self.assertEqual(detail["token_label"], "Token 1")
        rows = {r["id"]: r for r in self.cash.get("/api/v1/orders/?active=1").json()["data"]}
        self.assertEqual(rows[data["id"]]["token_number"], 1)
        self.assertEqual(rows[dine["id"]]["token_label"], "")

        order = Order.objects.get(pk=data["id"])
        add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani)
        send_to_kitchen(tenant=self.tenant, order=order)
        kds = self._client(self.cook).get("/api/v1/orders/kds/")
        self.assertEqual(kds.status_code, 200, kds.content)
        (card,) = [r for r in kds.json()["data"] if r["id"] == data["id"]]
        self.assertEqual((card["token_number"], card["token_label"]), (1, "Token 1"))

    def test_token_filter_today_this_branch_active_only(self):
        a1 = self.takeaway()                       # token 1, branch 1, today
        a2 = self.takeaway()                       # token 2
        b1 = self.takeaway(branch=self.branch2)    # token 1, branch 2
        old = self.takeaway()                      # token 3 → pretend it was yesterday's 1
        Order.objects.filter(pk=old.pk).update(
            token_number=1, token_business_date=old.token_business_date - timedelta(days=1)
        )
        gone = self.takeaway()                     # token 4, cancelled
        cancel_order(tenant=self.tenant, order=gone, reason="guest left")
        mine = self.takeaway(tenant=self.other, branch=ensure_default_branch(tenant=self.other))

        def ids(client, token):
            res = client.get(f"/api/v1/orders/?token={token}")
            self.assertEqual(res.status_code, 200, res.content)
            return [r["id"] for r in res.json()["data"]]

        self.assertEqual(ids(self.cash, 1), [str(a1.id)])  # default branch, today, active
        self.assertEqual(ids(self.cash, 2), [str(a2.id)])
        self.assertEqual(ids(self.cash, 4), [])  # cancelled
        self.assertEqual(ids(self.cash, 9), [])
        self.assertEqual(ids(self._client(self.cashier, branch=self.branch2), 1), [str(b1.id)])
        # the other shop only ever sees its own token 1
        self.assertEqual(ids(self._client(self.other_owner), 1), [str(mine.id)])
        # billed orders drop out too
        order, _ = self.ticket()  # takeaway token 5, fired
        create_invoice_from_order(tenant=self.tenant, order=order)
        order.refresh_from_db()
        inv = Invoice.objects.get(pk=order.invoice_id)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        self.assertEqual(Order.objects.get(pk=order.pk).status, Order.Status.BILLED)
        self.assertEqual(ids(self.cash, order.token_number), [])
        for bad in ("abc", "0", "-1", "1.5", "1234567890", "²"):
            with self.subTest(token=bad):
                res = self.cash.get(f"/api/v1/orders/?token={bad}")
                self.assertEqual(res.status_code, 400, res.content)
                self.assertEqual(res.json()["error"]["code"], "validation_error")

    def test_token_filter_finds_order_shifted_onto_a_table(self):
        order, _ = self.ticket()
        move_order_table(tenant=self.tenant, order=order, table=self.table("K2"))
        (row,) = self.cash.get(f"/api/v1/orders/?token={order.token_number}").json()["data"]
        self.assertEqual((row["id"], row["token_number"], row["token_label"]), (str(order.id), 1, ""))

    def test_cross_tenant_order_is_404(self):
        order = self.takeaway()
        res = self._client(self.other_owner).get(f"/api/v1/orders/{order.id}/")
        self.assertEqual(res.status_code, 404)
        res = self._client(self.other_owner, slug=self.slug).get("/api/v1/orders/?token=1")
        self.assertIn(res.status_code, (401, 403))


class TableMoveTests(_Shop):
    def test_shift_onto_a_table_hides_the_token(self):
        order, _ = self.ticket()
        self.assertEqual(order.token_label, "Token 1")
        move_order_table(tenant=self.tenant, order=order, table=self.table("K1"))
        order.refresh_from_db()
        self.assertEqual(order.token_number, 1)  # kept (history)
        self.assertEqual(order.token_label, "")
        data = self.cash.get(f"/api/v1/orders/{order.id}/").json()["data"]
        self.assertEqual((data["token_number"], data["token_label"]), (1, ""))
        (move,) = PrintJob.objects.filter(order=order, kind=PrintJob.Kind.KOT_MOVE)
        self.assertEqual((move.payload["token_number"], move.payload["token_label"]), (None, ""))
        self.assertEqual((move.payload["from_table"], move.payload["to_table"]), ("Takeaway", "K1"))
        self.assertEqual(self.takeaway().token_number, 2)  # never re-used

    def test_merge_and_move_lines_keep_the_target_token(self):
        target, _ = self.ticket()   # token 1
        source, _ = self.ticket()   # token 2
        merge_orders(tenant=self.tenant, target=target, source_ids=[source.id])
        target.refresh_from_db()
        source.refresh_from_db()
        self.assertEqual((target.token_number, target.token_label), (1, "Token 1"))
        self.assertEqual((source.status, source.token_number), (Order.Status.MERGED, 2))

        # a takeaway joined by seated guests becomes dine-in: no token shown
        seated, _ = self.ticket("K2")
        merge_orders(tenant=self.tenant, target=target, source_ids=[seated.id])
        target.refresh_from_db()
        self.assertEqual((target.table_id, target.token_label), (self.tables["K2"].id, ""))

        # move lines from a takeaway to another takeaway / to a free table
        a, a_line = self.ticket()   # token 3
        b, _ = self.ticket()        # token 4
        _, to = move_order_lines(tenant=self.tenant, source=a, line_ids=[a_line.id], to_order=b)
        self.assertEqual((to.id, to.token_label), (b.id, "Token 4"))
        c, c_line = self.ticket()   # token 5
        _, new = move_order_lines(
            tenant=self.tenant, source=c, line_ids=[c_line.id], to_table=self.table("K3")
        )
        self.assertIsNone(new.token_number)  # a new ticket on a table is dine-in
        (move,) = PrintJob.objects.filter(order=new, kind=PrintJob.Kind.KOT_MOVE)
        self.assertEqual((move.payload["token_number"], move.payload["token_label"]), (None, ""))


class PrintPayloadTests(_Shop):
    def test_kot_addon_and_cancel_carry_the_token(self):
        order, line = self.ticket()
        (new,) = self.kots(order)
        self.assertEqual(new.payload["kot_type"], "new")
        self.assertEqual((new.payload["token_number"], new.payload["token_label"]), (1, "Token 1"))
        self.assertEqual(new.payload["table_label"], "Takeaway")
        extra = add_order_line(tenant=self.tenant, order=order, menu_item=self.biryani)
        send_to_kitchen(tenant=self.tenant, order=order)
        void_order_line(tenant=self.tenant, line=line, reason="guest changed mind")
        _, addon, cancel = self.kots(order)
        self.assertEqual((addon.payload["kot_type"], cancel.payload["kot_type"]), ("addon", "cancel"))
        for job in (addon, cancel):
            self.assertEqual(job.payload["token_number"], 1)
            self.assertEqual(job.payload["token_label"], "Token 1")
        self.assertTrue(extra.id)

        dine, _ = self.ticket("K1")
        (kot,) = self.kots(dine)
        self.assertEqual((kot.payload["token_number"], kot.payload["token_label"]), (None, ""))

    def test_receipt_and_bill_job_carry_the_token(self):
        order, _ = self.ticket()
        create_invoice_from_order(tenant=self.tenant, order=order)
        order.refresh_from_db()
        inv = Invoice.objects.get(pk=order.invoice_id)
        res = self.cash.get(f"/api/v1/billing/invoices/{inv.id}/receipt/")
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual((data["token_number"], data["token_label"]), (1, "Token 1"))
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        (bill,) = PrintJob.objects.filter(invoice=inv, kind=PrintJob.Kind.BILL)
        self.assertEqual((bill.payload["token_number"], bill.payload["token_label"]), (1, "Token 1"))
        # other shop can't read it
        res = self._client(self.other_owner).get(f"/api/v1/billing/invoices/{inv.id}/receipt/")
        self.assertEqual(res.status_code, 404)

        dine, _ = self.ticket("K1")
        create_invoice_from_order(tenant=self.tenant, order=dine)
        dine.refresh_from_db()
        data = self.cash.get(f"/api/v1/billing/invoices/{dine.invoice_id}/receipt/").json()["data"]
        self.assertEqual((data["token_number"], data["token_label"]), (None, ""))


class SettingsTests(_Shop):
    def _audits(self):
        return list(
            AuditLog.objects.filter(tenant=self.tenant, action="tenant.settings.update")
            .order_by("created_at")
        )

    def test_get_and_patch(self):
        data = self.cash.get("/api/v1/tenant/settings/").json()["data"]  # any staff reads
        self.assertEqual((data["tokens_enabled"], data["token_max"]), (True, 999))
        res = self.boss.patch(
            "/api/v1/tenant/settings/", {"tokens_enabled": False, "token_max": 99}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()["data"]
        self.assertEqual((data["tokens_enabled"], data["token_max"]), (False, 99))
        self.assertIn("packing_charge_enabled", data)  # same GET shape
        self.tenant.refresh_from_db()
        self.assertEqual((self.tenant.tokens_enabled, self.tenant.token_max), (False, 99))
        (row,) = self._audits()
        self.assertEqual(sorted(row.payload["changed"]), ["token_max", "tokens_enabled"])
        self.assertEqual(row.payload["before"], {"tokens_enabled": "True", "token_max": "999"})
        self.assertEqual(row.payload["after"], {"tokens_enabled": "False", "token_max": "99"})
        # same values → no new audit row; 0 (never restart) and a digit string are fine
        self.boss.patch("/api/v1/tenant/settings/", {"token_max": 99}, format="json")
        self.assertEqual(len(self._audits()), 1)
        for value, stored in ((0, 0), ("120", 120), (9, 9), (9999, 9999)):
            with self.subTest(value=value):
                res = self._client(self.manager).patch(
                    "/api/v1/tenant/settings/", {"token_max": value}, format="json"
                )
                self.assertEqual(res.status_code, 200, res.content)
                self.assertEqual(res.json()["data"]["token_max"], stored)
        me = self.cash.get("/api/v1/tenant/me/").json()["data"]
        self.assertEqual((me["tokens_enabled"], me["token_max"]), (False, 9999))

    def test_validation_and_roles(self):
        for value in (5, 1, 8, 10000, -1, True, "abc", 9.5, None, "", "²", "12a"):
            with self.subTest(value=value):
                res = self.boss.patch("/api/v1/tenant/settings/", {"token_max": value}, format="json")
                self.assertEqual(res.status_code, 400, res.content)
                err = res.json()["error"]
                self.assertEqual(err["code"], "validation_error")
                self.assertIn("token_max", err["details"])
        res = self.boss.patch("/api/v1/tenant/settings/", {"tokens_enabled": "yes"}, format="json")
        self.assertEqual(res.status_code, 400)
        for user in (self.cashier, self.waiter, self.cook):
            with self.subTest(role=user.role):
                res = self._client(user).patch(
                    "/api/v1/tenant/settings/", {"tokens_enabled": False, "token_max": 50},
                    format="json",
                )
                self.assertEqual(res.status_code, 403)
        self.tenant.refresh_from_db()
        self.assertEqual((self.tenant.tokens_enabled, self.tenant.token_max), (True, 999))
        self.assertEqual(self._audits(), [])

    def test_db_constraint_holds_the_range(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Tenant.objects.filter(pk=self.tenant.pk).update(token_max=5)


class ConcurrentTokenTests(TransactionTestCase):
    """Real parallel transactions (one DB connection per thread), like fiscal numbering."""

    def setUp(self):
        self.tenant = provision_trial_tenant(
            slug="tokrace", name="Token Race", owner_email="owner@tokrace.test",
            password="Owner-pass-123",
        )
        self.branch = ensure_default_branch(tenant=self.tenant)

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

    def test_parallel_takeaway_creates_get_distinct_tokens(self):
        """First takeaway of the day on four terminals at once: the counter row is created
        once and every order gets its own token (and order number)."""
        tenant = Tenant.objects.get(pk=self.tenant.pk)

        def create():
            order = create_order(tenant=tenant, branch=self.branch)
            return order.token_number, order.number

        results = self._run_parallel([create for _ in range(4)])
        for r in results:
            self.assertIsInstance(r, tuple, msg=repr(r))
        self.assertEqual(sorted(r[0] for r in results), [1, 2, 3, 4])
        self.assertEqual(len({r[1] for r in results}), 4)
        self.assertEqual(TokenSequence.objects.get(tenant=tenant).last_value, 4)

    def test_allocate_requires_transaction(self):
        with self.assertRaises(RuntimeError):
            allocate_token(tenant=self.tenant, branch=self.branch)

    def test_parallel_allocations_on_an_existing_counter(self):
        with transaction.atomic():
            allocate_token(tenant=self.tenant, branch=self.branch)

        def allocate():
            with transaction.atomic():
                return allocate_token(tenant=self.tenant, branch=self.branch).number

        results = self._run_parallel([allocate for _ in range(4)])
        self.assertEqual(sorted(results), [2, 3, 4, 5], msg=repr(results))

    def test_parallel_replays_of_one_ticket_get_one_token(self):
        cid = uuid.uuid4()

        def create():
            return create_order(tenant=self.tenant, branch=self.branch, client_uuid=cid).id

        results = self._run_parallel([create for _ in range(3)])
        for r in results:
            self.assertIsInstance(r, uuid.UUID, msg=repr(r))
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(Order.objects.get(pk=results[0]).token_number, 1)
        self.assertEqual(TokenSequence.objects.get(tenant=self.tenant).last_value, 1)
