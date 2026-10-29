from __future__ import annotations

from decimal import Decimal

from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.billing.models import Invoice
from apps.billing.services import add_invoice_line, close_invoice, create_invoice, record_payment
from apps.catalog.models import MenuItem
from apps.core.approvals import issue_approval
from apps.core.models import User
from apps.core.services import provision_trial_tenant
from apps.inventory.services import create_stock_item, link_recipe_component


class FiscalFixture:
    """Shop with owner + cashier + waiter, a recipe-linked item, and API helpers."""

    slug = "fiscalcafe"

    def make_shop(self):
        self.tenant = provision_trial_tenant(
            slug=self.slug,
            name="Fiscal Cafe",
            owner_email=f"owner@{self.slug}.test",
            password="pass12345",
            # GST, refunds and print jobs are server-gated switches (plan-modules.md).
            features={
                "billing.pos", "orders.kds", "inventory.stock", "settings.tax",
                "billing.bills", "hardware.print",
            },
        )
        self.owner = User.objects.get(email=f"owner@{self.slug}.test")
        self.cashier = User.objects.create_user(
            email=f"cash@{self.slug}.test", password="pass12345", tenant=self.tenant,
            role=User.Role.CASHIER,
        )
        self.waiter = User.objects.create_user(
            email=f"wait@{self.slug}.test", password="pass12345", tenant=self.tenant,
            role=User.Role.WAITER,
        )
        self.biryani = MenuItem.objects.for_tenant(self.tenant).get(slug="chicken-biryani")
        self.chicken = create_stock_item(
            tenant=self.tenant,
            name="Chicken",
            unit="kg",
            qty_on_hand=Decimal("10.000"),
            reorder_level=Decimal("1.000"),
        )
        link_recipe_component(
            tenant=self.tenant,
            menu_item=self.biryani,
            stock_item=self.chicken,
            qty_per_sale=Decimal("0.250"),
        )

    def client_for(self, user) -> APIClient:
        token, _ = Token.objects.get_or_create(user=user)
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_SLUG=self.tenant.slug
        )
        return client

    def approval(self, action: str, requested_by, **binding) -> str:
        """``binding``: object_type / object_id / amount / amount_unit (manager-approval.md)."""
        return issue_approval(
            tenant=self.tenant,
            approver=self.owner,
            action=action,
            requested_by=requested_by,
            **binding,
        )

    def open_bill(self, qty: str = "2", **kwargs) -> Invoice:
        inv = create_invoice(tenant=self.tenant, **kwargs)
        add_invoice_line(
            tenant=self.tenant,
            invoice=inv,
            menu_item=self.biryani,
            quantity=Decimal(qty),
            tax_rate=Decimal("5.00"),
        )
        inv.refresh_from_db()
        return inv

    def closed_bill(self, qty: str = "2", **kwargs) -> Invoice:
        inv = self.open_bill(qty, **kwargs)
        record_payment(tenant=self.tenant, invoice=inv, method="cash", amount=inv.total)
        close_invoice(tenant=self.tenant, invoice=inv)
        inv.refresh_from_db()
        return inv
