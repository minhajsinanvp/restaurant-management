"""Superadmin reset a trial shop for go-live — docs/v2/types/ops-admin.md § Reset a shop for go-live."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.billing.models import Invoice, Payment
from apps.catalog.models import Category, MenuItem
from apps.catalog.services import create_menu_item
from apps.cashdesk.models import CashSession
from apps.cashdesk.services import open_session
from apps.core.models import Branch, TaxProfile, Tenant, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.core.shop_delete import delete_order
from apps.core.shop_reset import KEPT, WIPED
from apps.fiscal.models import CreditNote, DocumentSequence
from apps.fiscal.services import create_credit_note
from apps.inventory.models import StockItem
from apps.orders.models import Order, OrderLine
from apps.printjobs.models import PrintAgent
from apps.reporting.voids import voids_summary
from apps.tables.models import Table

D = Decimal


class OpsShopResetTests(TestCase):
    def setUp(self):
        self.platform = ensure_platform_tenant()
        self.ops = User.objects.create_superuser(
            email="meelmate@meelmate.in",
            password="ops-pass-12345",
            tenant=self.platform,
            login_name="meelmate",
        )
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.ops).key}")
        self.shop = self._shop("resetcafe")
        self.other = self._shop("keepcafe")

    # --- helpers -----------------------------------------------------------------

    def _shop(self, slug: str) -> Tenant:
        return provision_trial_tenant(
            slug=slug,
            name=f"{slug} cafe",
            owner_email=f"owner@{slug}.test",
            password="pass12345",
            features={"billing.pos", "hardware.print"},
            seed_demo=True,
        )

    def _owner(self, tenant: Tenant) -> User:
        return User.objects.get(email=f"owner@{tenant.slug}.test")

    def _url(self, tenant: Tenant) -> str:
        return f"/api/v1/ops/tenants/{tenant.id}/reset/"

    def _reset(self, tenant: Tenant, confirm: str | None = None, **extra):
        body = {"confirm_slug": tenant.slug if confirm is None else confirm, **extra}
        return self.client.post(self._url(tenant), body, format="json")

    def _quick_sale(self, tenant: Tenant, action: str) -> dict:
        category = Category.objects.for_tenant(tenant).order_by("sort_order").first()
        item = create_menu_item(
            tenant=tenant,
            category=category,
            name=f"Tea {action} {Order.objects.count()}",
            base_price=D("12.00"),
            tax_profile=TaxProfile.objects.for_tenant(tenant).get(code="gst_5"),
        )
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=self._owner(tenant))[0].key}",
            HTTP_X_TENANT_SLUG=tenant.slug,
        )
        body = {"action": action, "lines": [{"menu_item_id": str(item.id), "quantity": "2"}]}
        if action == "pay":
            body["payment"] = {"method": "cash"}
        res = client.post("/api/v1/orders/quick-sale/", body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        return res.data["data"]

    def _rows(self, tenant_id) -> dict[str, int]:
        rows = {}
        for model, field in delete_order():
            n = model._base_manager.filter(**{f"{field}_id": tenant_id}).count()
            if n:
                rows[model._meta.label] = n
        return rows

    def _busy_day(self, tenant: Tenant):
        """Paid bill + credit note, open bill, held order, open cash desk, a busy table."""
        self._quick_sale(tenant, "pay")
        paid = Invoice.objects.for_tenant(tenant).get(status=Invoice.Status.CLOSED)
        create_credit_note(
            tenant=tenant, invoice=paid, mode="full", reason_code="returned", refund_method="none"
        )
        self._quick_sale(tenant, "bill")
        self._quick_sale(tenant, "hold")
        branch = Branch.objects.filter(tenant=tenant).first()
        open_session(tenant=tenant, branch=branch, user=self._owner(tenant), opening_float=D("500"))
        for code, state in (("t1", "occupied"), ("t2", "reserved"), ("t3", "blocked")):
            Table.objects.create(tenant=tenant, branch=branch, code=code, status=state)
        StockItem.objects.create(tenant=tenant, branch=branch, name="Milk", sku="milk", qty_on_hand=D("7"))

    # --- every model decided ---------------------------------------------------------

    def test_every_shop_model_is_wiped_or_kept_once(self):
        owned = {model._meta.label for model, _ in delete_order()}
        self.assertEqual(owned - WIPED - KEPT, set(), "new shop model: add it to WIPED or KEPT")
        self.assertEqual(WIPED & KEPT, set())
        self.assertEqual((WIPED | KEPT) - owned, set(), "stale label in WIPED / KEPT")

    # --- preview ---------------------------------------------------------------------

    def test_preview_counts_what_would_go(self):
        self._busy_day(self.shop)
        res = self.client.get(self._url(self.shop))
        self.assertEqual(res.status_code, 200, res.content)
        data = res.data["data"]
        groups = {g["key"]: g["count"] for g in data["groups"]}
        self.assertIsNone(data["blocked"])
        self.assertEqual(groups["bills"], Invoice.objects.for_tenant(self.shop).count())
        self.assertEqual(groups["orders"], 3)
        self.assertEqual(groups["credit_notes"], 1)
        self.assertEqual(groups["cash_desk"], 1)
        self.assertEqual(groups["reservations"], 0)
        self.assertEqual(data["next_bill_no"], 2)
        # demo pack staff (cashier, kitchen, waiter): everyone but the owner
        self.assertEqual(
            data["staff_logins"],
            User.objects.filter(tenant=self.shop).exclude(role=User.Role.OWNER).count(),
        )
        self.assertGreater(data["staff_logins"], 0)
        self.assertEqual([g["key"] for g in data["groups"]][:3], ["bills", "orders", "credit_notes"])

    def test_preview_of_fresh_shop_is_empty(self):
        data = self.client.get(self._url(self.other)).data["data"]
        self.assertTrue(all(g["count"] == 0 for g in data["groups"]))
        self.assertIsNone(data["next_bill_no"])

    # --- guards ----------------------------------------------------------------------

    def test_only_trial_shop(self):
        self._quick_sale(self.shop, "pay")
        for status in ("active", "suspended", "expired"):
            Tenant.objects.filter(pk=self.shop.pk).update(status=status)
            self.assertEqual(self.client.get(self._url(self.shop)).data["data"]["blocked"], "shop_not_trial")
            res = self._reset(self.shop)
            self.assertEqual(res.status_code, 409, res.content)
            self.assertEqual(res.data["error"]["code"], "shop_not_trial")
        self.assertTrue(Invoice.objects.for_tenant(self.shop).exists())
        self.assertFalse(AuditLog.objects.filter(action="tenant.reset").exists())

    def test_needs_exact_shop_code(self):
        self._quick_sale(self.shop, "pay")
        res = self._reset(self.shop, confirm="keepcafe")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertTrue(Invoice.objects.for_tenant(self.shop).exists())
        self.assertEqual(self._reset(self.shop, confirm=" RESETCAFE ").status_code, 200)

    def test_platform_tenant_and_shop_owner_cannot_reset(self):
        self.assertEqual(self._reset(self.platform).status_code, 400)
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self._owner(self.shop)).key}"
        )
        self.assertEqual(client.get(self._url(self.shop)).status_code, 403)
        res = client.post(self._url(self.shop), {"confirm_slug": "resetcafe"}, format="json")
        self.assertEqual(res.status_code, 403)

    # --- reset -----------------------------------------------------------------------

    def test_reset_wipes_activity_and_keeps_setup(self):
        self._busy_day(self.shop)
        self._busy_day(self.other)
        other_before = self._rows(self.other.id)
        before = self._rows(self.shop.id)
        agent = PrintAgent.objects.filter(tenant=self.shop).first()
        staff_before = User.objects.filter(tenant=self.shop).count()

        res = self._reset(self.shop)
        self.assertEqual(res.status_code, 200, res.content)
        out = res.data["data"]["reset"]
        groups = {g["key"]: g["count"] for g in out["groups"]}
        self.assertEqual(groups["orders"], 3)
        self.assertEqual(groups["credit_notes"], 1)
        self.assertEqual(groups["cash_desk"], 1)
        self.assertEqual(groups["bills"], before["billing.Invoice"])
        self.assertEqual(out["staff_removed"], 0)
        self.assertEqual(out["stock_items_zeroed"], 1)
        self.assertEqual(out["tables_freed"], 2)

        after = self._rows(self.shop.id)
        for label in WIPED:
            self.assertNotIn(label, after, label)
        for label in KEPT - {"core.ShopDataClear"}:
            self.assertEqual(after.get(label), before.get(label), label)
        self.assertEqual(User.objects.filter(tenant=self.shop).count(), staff_before)
        self.assertFalse(
            StockItem.objects.filter(tenant=self.shop).exclude(qty_on_hand=0).exists()
        )
        self.assertEqual(
            set(Table.objects.filter(tenant=self.shop).values_list("status", flat=True)),
            {"blocked", "free"},
        )
        self.assertFalse(DocumentSequence.objects.filter(tenant=self.shop).exclude(next_value=1).exists())
        if agent:
            self.assertTrue(PrintAgent.objects.filter(pk=agent.pk).exists())
        # The other shop is untouched.
        self.assertEqual(self._rows(self.other.id), other_before)

        row = AuditLog.objects.get(action="tenant.reset")
        self.assertEqual(row.tenant_id, self.shop.id)
        self.assertEqual(row.actor_id, self.ops.id)
        self.assertEqual(row.object_id, str(self.shop.id))
        self.assertFalse(row.payload["remove_staff"])
        self.assertEqual(row.payload["deleted"]["orders.Order"], 3)
        self.assertEqual(row.payload["deleted"]["fiscal.CreditNote"], 1)
        self.assertGreater(row.payload["sequences_reset"], 0)

    def test_first_bill_after_reset_is_number_one(self):
        self._quick_sale(self.shop, "pay")
        self._quick_sale(self.shop, "pay")
        first_number = Invoice.objects.for_tenant(self.shop).order_by("closed_at").first().number
        self.assertEqual(self._reset(self.shop).status_code, 200)

        self._quick_sale(self.shop, "pay")
        bill = Invoice.objects.for_tenant(self.shop).get()
        self.assertEqual(bill.number, first_number)
        self.assertEqual(Payment.objects.filter(tenant=self.shop).count(), 1)
        self.assertEqual(
            self.client.get(self._url(self.shop)).data["data"]["next_bill_no"], 2
        )

    def test_remove_staff_keeps_owner_and_platform_staff(self):
        self._quick_sale(self.shop, "pay")
        cashier = User.objects.filter(tenant=self.shop).exclude(role=User.Role.OWNER).first()
        self.assertIsNotNone(cashier)
        cashier_token = Token.objects.create(user=cashier)
        ops2 = User.objects.create_superuser(
            email="ops2@meelmate.in", password="ops-pass-12345", tenant=self.shop, login_name="ops2"
        )
        staff = User.objects.filter(tenant=self.shop, is_superuser=False).exclude(role=User.Role.OWNER)
        n_staff = staff.count()

        res = self._reset(self.shop, remove_staff=True)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["data"]["reset"]["staff_removed"], n_staff)
        self.assertEqual(
            set(User.objects.filter(tenant=self.shop).values_list("pk", flat=True)),
            {self._owner(self.shop).pk, ops2.pk},
        )
        self.assertFalse(Token.objects.filter(pk=cashier_token.pk).exists())
        self.assertTrue(AuditLog.objects.get(action="tenant.reset").payload["remove_staff"])
        # The owner still bills.
        self._quick_sale(self.shop, "pay")
        self.assertTrue(MenuItem.objects.for_tenant(self.shop).filter(is_active=True).exists())

    def test_remove_staff_must_be_true_not_truthy(self):
        n = User.objects.filter(tenant=self.shop).count()
        self.assertEqual(self._reset(self.shop, remove_staff="yes").status_code, 200)
        self.assertEqual(User.objects.filter(tenant=self.shop).count(), n)

    def test_reset_twice_is_harmless(self):
        self._busy_day(self.shop)
        self.assertEqual(self._reset(self.shop).status_code, 200)
        res = self._reset(self.shop)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(all(g["count"] == 0 for g in res.data["data"]["reset"]["groups"]))
        self.assertFalse(OrderLine.objects.filter(tenant=self.shop).exists())
        self.assertFalse(CreditNote.objects.filter(tenant=self.shop).exists())
        self.assertFalse(CashSession.objects.filter(tenant=self.shop).exists())

    # --- audit log -------------------------------------------------------------------

    def _void_row(self, tenant: Tenant, **extra) -> AuditLog:
        return record_audit(
            action="order.line.void",
            tenant=tenant,
            object_type="OrderLine",
            payload={"order_id": "", "quantity": "1"},
            **extra,
        )

    def _voids_today(self, tenant: Tenant) -> int:
        now = timezone.now()
        return voids_summary(tenant, now - timedelta(hours=12), now + timedelta(hours=1))["count"]

    def test_reset_clears_the_audit_log_and_the_voids_tile(self):
        self._busy_day(self.shop)
        self._busy_day(self.other)
        for tenant in (self.shop, self.other):
            self._void_row(tenant)
            self._void_row(tenant)
        self.assertEqual(self._voids_today(self.shop), 2)
        other_log = AuditLog.objects.filter(tenant=self.other).count()
        shop_log = AuditLog.objects.filter(tenant=self.shop).count()

        preview = {g["key"]: g["count"] for g in self.client.get(self._url(self.shop)).data["data"]["groups"]}
        self.assertEqual(preview["audit_log"], shop_log)

        res = self._reset(self.shop)
        self.assertEqual(res.status_code, 200, res.content)
        groups = {g["key"]: g["count"] for g in res.data["data"]["reset"]["groups"]}
        self.assertEqual(groups["audit_log"], shop_log)
        self.assertEqual(self._voids_today(self.shop), 0)
        # Only this reset's own row is left; the other shop keeps its log.
        self.assertEqual(
            list(AuditLog.objects.filter(tenant=self.shop).values_list("action", flat=True)),
            ["tenant.reset"],
        )
        self.assertEqual(AuditLog.objects.get(action="tenant.reset").payload["deleted"]["audit.AuditLog"], shop_log)
        self.assertEqual(AuditLog.objects.filter(tenant=self.other).count(), other_log)
        self.assertEqual(self._voids_today(self.other), 2)

    def test_second_reset_keeps_the_first_reset_row(self):
        self._quick_sale(self.shop, "pay")
        self.assertEqual(self._reset(self.shop).status_code, 200)
        self._void_row(self.shop)
        res = self._reset(self.shop)
        self.assertEqual(res.status_code, 200, res.content)
        groups = {g["key"]: g["count"] for g in res.data["data"]["reset"]["groups"]}
        self.assertEqual(groups["audit_log"], 1)
        self.assertEqual(AuditLog.objects.filter(tenant=self.shop, action="tenant.reset").count(), 2)
        self.assertEqual(AuditLog.objects.filter(tenant=self.shop).count(), 2)

    def test_clear_log_before_reset_command(self):
        """A shop reset before the reset cleared the log (mazak): only its older rows go."""
        old = timezone.now() - timedelta(hours=2)
        reset_at = timezone.now() - timedelta(hours=1)
        before = [self._void_row(self.shop), self._void_row(self.shop)]
        AuditLog.objects.filter(pk__in=[r.pk for r in before]).update(created_at=old)
        reset_row = record_audit(action="tenant.reset", tenant=self.shop, payload={})
        AuditLog.objects.filter(pk=reset_row.pk).update(created_at=reset_at)
        after = self._void_row(self.shop)  # a real void on go-live day
        self._void_row(self.other)
        AuditLog.objects.filter(tenant=self.other).update(created_at=old)
        other_log = AuditLog.objects.filter(tenant=self.other).count()
        self._quick_sale(self.shop, "pay")
        bills = Invoice.objects.for_tenant(self.shop).count()

        out = StringIO()
        call_command("clear_log_before_reset", "resetcafe", stdout=out)
        self.assertIn("Log rows from before the reset: 2", out.getvalue())
        self.assertIn("Dry run", out.getvalue())
        self.assertEqual(AuditLog.objects.filter(pk__in=[r.pk for r in before]).count(), 2)

        out = StringIO()
        call_command("clear_log_before_reset", "resetcafe", "--yes", stdout=out)
        self.assertIn("Deleted 2 log rows", out.getvalue())
        self.assertFalse(AuditLog.objects.filter(pk__in=[r.pk for r in before]).exists())
        self.assertTrue(AuditLog.objects.filter(pk__in=[reset_row.pk, after.pk]).exists())
        self.assertEqual(AuditLog.objects.filter(tenant=self.other).count(), other_log)
        self.assertEqual(Invoice.objects.for_tenant(self.shop).count(), bills)
        cleared = AuditLog.objects.get(action="tenant.reset.log_cleared")
        self.assertEqual(cleared.tenant_id, self.shop.id)
        self.assertEqual(cleared.payload["deleted"], 2)

        # Again: nothing left from before the reset.
        out = StringIO()
        call_command("clear_log_before_reset", "resetcafe", "--yes", stdout=out)
        self.assertIn("Nothing to delete", out.getvalue())

    def test_clear_log_before_reset_needs_a_reset_shop(self):
        self._void_row(self.other)
        other_log = AuditLog.objects.filter(tenant=self.other).count()
        with self.assertRaisesMessage(CommandError, "never reset"):
            call_command("clear_log_before_reset", "keepcafe", "--yes", stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "No shop"):
            call_command("clear_log_before_reset", "nosuchshop", stdout=StringIO())
        self.assertEqual(AuditLog.objects.filter(tenant=self.other).count(), other_log)
