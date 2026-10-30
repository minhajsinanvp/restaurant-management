"""Trial onboarding checklist — docs/v2/types/onboarding.md."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from django.utils import timezone

from apps.core.models import Tenant, User
from apps.core.selectors import list_enabled_features
from apps.core.shop_profile import missing_profile_fields


def _days_left(trial_ends_at: datetime | None) -> int | None:
    if trial_ends_at is None:
        return None
    delta = trial_ends_at - timezone.now()
    return max(0, delta.days)


def build_onboarding_status(tenant: Tenant) -> dict[str, Any]:
    from apps.billing.models import Invoice
    from apps.catalog.models import MenuItem
    from apps.inventory.models import StockItem
    from apps.tables.models import Table

    tables_ok = (
        Table.objects.for_tenant(tenant).filter(is_active=True).exists()
    )
    menu_ok = (
        MenuItem.objects.for_tenant(tenant).filter(is_active=True).exists()
    )
    staff_ok = (
        User.objects.filter(tenant=tenant, is_active=True)
        .exclude(role=User.Role.OWNER)
        .exists()
    )
    stock_ok = StockItem.objects.for_tenant(tenant).exists()
    sale_ok = (
        Invoice.objects.for_tenant(tenant)
        .filter(status=Invoice.Status.CLOSED)
        .exists()
    )

    features = set(list_enabled_features(tenant))
    steps = [
        {
            "key": "add_tables",
            "title": "Add floor tables",
            "done": tables_ok,
            "optional": False,
            "href": "/tables",
            "hint": "Create at least one table for the POS floor",
        },
        {
            "key": "review_menu",
            "title": "Menu has items",
            "done": menu_ok,
            "optional": False,
            "href": "/menu",
            "hint": "Sample items are seeded — edit or add your dishes",
        },
        {
            "key": "shop_profile",
            "title": "Add GSTIN, FSSAI & address for bills",
            "done": not missing_profile_fields(tenant),
            "optional": False,
            "href": "/shop-profile",
            "hint": "Required on every Indian bill (GST Rule 46 + FSSAI)",
        },
        {
            "key": "add_staff",
            "title": "Invite a teammate",
            "done": staff_ok,
            "optional": False,
            "href": "/staff",
            "hint": "Add a cashier or manager login",
        },
        {
            "key": "add_stock",
            "title": "Add a stock item",
            "done": stock_ok,
            "optional": True,
            "href": "/inventory",
            "hint": "Optional — track ingredients and recipes",
        },
        {
            "key": "first_sale",
            "title": "Close first bill",
            "done": sale_ok,
            "optional": False,
            "href": "",
            "hint": "Open POS, take an order, pay and close the bill",
        },
    ]
    if "tables.floor" not in features:
        steps = [s for s in steps if s["key"] != "add_tables"]
    if "billing.pos" not in features:
        steps = [s for s in steps if s["key"] != "first_sale"]
    if (tenant.currency_code or "INR").upper() != "INR" or "settings.shop_profile" not in features:
        steps = [s for s in steps if s["key"] != "shop_profile"]
    if "inventory.stock" not in features:
        steps = [s for s in steps if s["key"] != "add_stock"]

    required = [s for s in steps if not s["optional"]]
    completed_required = sum(1 for s in required if s["done"])
    total_required = len(required)
    all_required_done = completed_required >= total_required
    dismissed = tenant.onboarding_dismissed_at is not None

    # Show for trials, or until required steps done, unless dismissed
    show = (not dismissed) and (
        tenant.status == Tenant.Status.TRIAL or not all_required_done
    )

    return {
        "show": show,
        "dismissed": dismissed,
        "all_required_done": all_required_done,
        "completed_required": completed_required,
        "total_required": total_required,
        "trial_status": tenant.status,
        "trial_ends_at": tenant.trial_ends_at.isoformat()
        if tenant.trial_ends_at
        else None,
        # Trial shops only: an active (paid) shop showed its leftover "10d trial left".
        "days_left": (
            _days_left(tenant.trial_ends_at) if tenant.status == Tenant.Status.TRIAL else None
        ),
        "steps": steps,
    }


def dismiss_onboarding(tenant: Tenant) -> Tenant:
    tenant.onboarding_dismissed_at = timezone.now()
    tenant.save(update_fields=["onboarding_dismissed_at"])
    return tenant


def restore_onboarding(tenant: Tenant) -> Tenant:
    tenant.onboarding_dismissed_at = None
    tenant.save(update_fields=["onboarding_dismissed_at"])
    return tenant
