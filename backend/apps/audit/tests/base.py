"""Shared fixtures for the plain-rows / Activity tests (audit.md § Plain rows)."""
from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.billing.models import Invoice
from apps.billing.services import create_invoice
from apps.core.models import Tenant, User
from apps.core.services import ensure_platform_tenant, provision_trial_tenant
from apps.orders.services import create_order
from apps.tables.models import Table

#: Mazak's real ``invoice.remove_items`` payload (ids swapped for this test's rows).
MAZAK_LINE = {
    "name": "Peri peri alfaham mandhi (Quarter)",
    "was_status": "pending",
    "quantity_before": "1.000",
    "quantity_removed": "1.000",
}


class ActivityBase(TestCase):
    slug = "actmazak"

    @classmethod
    def make_shop(cls, slug: str, name: str, **kw) -> Tenant:
        return provision_trial_tenant(
            slug=slug, name=name, owner_email=f"owner@{slug}.test", password="Owner-pass-123", **kw
        )

    @classmethod
    def setUpTestData(cls):
        cls.shop = cls.make_shop(cls.slug, "Mazak", preset="everything")
        cls.owner = User.objects.get(tenant=cls.shop, email=f"owner@{cls.slug}.test")
        cls.shabeer = User.objects.create_user(
            tenant=cls.shop, login_name="shabeer", password="Cash-pass-123", role=User.Role.CASHIER
        )
        cls.siju = User.objects.create_user(
            tenant=cls.shop, login_name="siju", password="Mgr-pass-123", role=User.Role.MANAGER
        )
        cls.table = Table.objects.create(tenant=cls.shop, code="4", name="Table 4")
        cls.order = create_order(tenant=cls.shop, table=cls.table)
        cls.bill = create_invoice(tenant=cls.shop)
        cls.platform = ensure_platform_tenant()
        cls.ops = User.objects.create_superuser(
            email="ops@meelmate.test", password="ops-pass-12345", tenant=cls.platform, login_name="opsadmin"
        )

    # --- helpers -----------------------------------------------------------------------

    def client_for(self, user: User, slug: str | None = None) -> APIClient:
        client = APIClient()
        headers = {"HTTP_AUTHORIZATION": f"Token {Token.objects.get_or_create(user=user)[0].key}"}
        if slug:
            headers["HTTP_X_TENANT_SLUG"] = slug
        client.credentials(**headers)
        return client

    def row(self, action: str, *, tenant=None, actor=None, object_type="", object_id="", payload=None,
            at=None) -> AuditLog:
        row = record_audit(
            action=action,
            tenant=self.shop if tenant is None else tenant,
            actor=actor,
            object_type=object_type,
            object_id=str(object_id or ""),
            payload=payload or {},
        )
        if at is not None:
            AuditLog.objects.filter(pk=row.pk).update(created_at=at)
            row.refresh_from_db()
        return row

    def mazak_removal(self, **over) -> AuditLog:
        payload = {
            "order_id": str(self.order.id),
            "reason": "Wrong item",
            "lines": [{**MAZAK_LINE, "order_line_id": "d9804950-0000-4000-8000-000000000001",
                       "invoice_line_id": "534f9e66-0000-4000-8000-000000000002"}],
            "approved_by": str(self.siju.id),
            "total_before": "500.00",
            "total_after": "260.00",
            "removed_value": "240.00",
        }
        payload.update(over)
        return self.row("invoice.remove_items", actor=self.shabeer, object_type="Invoice",
                        object_id=self.bill.id, payload=payload)

    def close_bill(self, number: str, at=None) -> Invoice:
        inv = create_invoice(tenant=self.shop)
        Invoice.objects.filter(pk=inv.pk).update(
            status=Invoice.Status.CLOSED, number=number, closed_at=at or timezone.now()
        )
        inv.refresh_from_db()
        return inv

    @staticmethod
    def hours(n: float):
        return timezone.now() - timedelta(hours=n)
