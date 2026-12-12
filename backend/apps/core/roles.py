"""Central shop role matrix — the ONLY place that maps roles to capabilities.

Views reference a capability (``Cap.*``) via ``apps.core.permissions.tenant_permission``;
they never compare ``user.role`` directly. Contract: docs/v2/types/pos-permissions.md.

Billing has one runtime modifier on top of this table: a waiter may bill only while
``Tenant.waiters_can_bill`` is on (see ``apps.core.billing_permissions``).
"""
from __future__ import annotations

from apps.core.models import User

R = User.Role

ALL_ROLES: frozenset[str] = frozenset(R.values)
MANAGERS: frozenset[str] = frozenset({R.OWNER, R.MANAGER})
FLOOR: frozenset[str] = MANAGERS | {R.CASHIER, R.WAITER}
KITCHEN_DISPLAY: frozenset[str] = FLOOR | {R.KITCHEN}


class Cap:
    """Capability keys (string constants so they read well in logs/tests)."""

    # Reads every shop member needs (POS / KDS / admin bootstrap).
    MEMBER = "member"  # any active member of the shop
    MENU_READ = "menu.read"
    FLOOR_READ = "floor.read"

    # Owner / manager configuration.
    CATALOG_WRITE = "catalog.write"
    INVENTORY_READ = "inventory.read"
    INVENTORY_WRITE = "inventory.write"
    TAX_WRITE = "tax.write"
    STAFF_MANAGE = "staff.manage"
    BRANCH_WRITE = "branch.write"
    TABLE_CONFIGURE = "table.configure"
    SHOP_SETTINGS_WRITE = "shop_settings.write"
    PRINT_SETTINGS_WRITE = "print_settings.write"
    ONBOARDING_WRITE = "onboarding.write"
    REPORTING_READ = "reporting.read"
    SHIFTS_READ_ALL = "shifts.read_all"

    # Floor service (orders / tickets / reservations / table status).
    ORDERS_READ = "orders.read"
    ORDERS_WRITE = "orders.write"
    TABLE_OPERATE = "table.operate"
    RESERVATIONS = "reservations"
    PRINT_JOBS = "print_jobs"
    SYNC_WRITE = "sync.write"

    # Kitchen display.
    KDS_READ = "kds.read"
    KDS_BUMP = "kds.bump"

    # Billing (invoice create / line / payment / pricing+discount / close / discard).
    BILLING_READ = "billing.read"
    BILLING_WRITE = "billing.write"
    # Bill history list + credit-note reads (owner / manager / cashier).
    BILL_HISTORY = "billing.history"
    # Issue a credit note / refund (also needs Approval.REFUND unless owner/manager).
    REFUND = "billing.refund"

    # Expenses book (expenses.md). Write = book / list / cancel own (waiter only while
    # ``waiters_can_bill``); manage = types, everyone's entries, report; salary = salary
    # entries + salary sheet (owner only, approved 2026-11-15).
    EXPENSES_WRITE = "expenses.write"
    EXPENSES_MANAGE = "expenses.manage"
    EXPENSES_SALARY = "expenses.salary"

    # Payroll (payroll.md): pay setup, salary sheet, bonus / cut, pay, lock — owner only.
    PAYROLL_MANAGE = "payroll.manage"

    # Production vs Sales (production-vs-sales.md): shop owner / shop admin only; the kitchen
    # has no login and enters nothing.
    PRODUCTION_MANAGE = "production.manage"


ROLE_MATRIX: dict[str, frozenset[str]] = {
    Cap.MEMBER: ALL_ROLES,
    Cap.MENU_READ: ALL_ROLES,
    Cap.FLOOR_READ: ALL_ROLES,
    Cap.CATALOG_WRITE: MANAGERS,
    Cap.INVENTORY_READ: MANAGERS,
    Cap.INVENTORY_WRITE: MANAGERS,
    Cap.TAX_WRITE: MANAGERS,
    Cap.STAFF_MANAGE: MANAGERS,
    Cap.BRANCH_WRITE: MANAGERS,
    Cap.TABLE_CONFIGURE: MANAGERS,
    Cap.SHOP_SETTINGS_WRITE: MANAGERS,
    Cap.PRINT_SETTINGS_WRITE: MANAGERS,
    Cap.ONBOARDING_WRITE: MANAGERS,
    Cap.REPORTING_READ: MANAGERS,
    Cap.SHIFTS_READ_ALL: MANAGERS,
    Cap.ORDERS_READ: FLOOR,
    Cap.ORDERS_WRITE: FLOOR,
    Cap.TABLE_OPERATE: FLOOR,
    Cap.RESERVATIONS: FLOOR,
    Cap.PRINT_JOBS: FLOOR,
    Cap.SYNC_WRITE: FLOOR,
    Cap.KDS_READ: KITCHEN_DISPLAY,
    Cap.KDS_BUMP: KITCHEN_DISPLAY,
    Cap.BILLING_READ: FLOOR,
    # Waiter additionally gated by Tenant.waiters_can_bill (billing_permissions).
    Cap.BILLING_WRITE: FLOOR,
    Cap.BILL_HISTORY: MANAGERS | {R.CASHIER},
    Cap.REFUND: MANAGERS | {R.CASHIER},
    # Waiter additionally gated by Tenant.waiters_can_bill (apps.expenses.permissions).
    Cap.EXPENSES_WRITE: FLOOR,
    Cap.EXPENSES_MANAGE: MANAGERS,
    Cap.EXPENSES_SALARY: frozenset({R.OWNER}),
    Cap.PAYROLL_MANAGE: frozenset({R.OWNER}),
    Cap.PRODUCTION_MANAGE: MANAGERS,
}


def role_has(role: str | None, cap: str) -> bool:
    """True when ``role`` is granted ``cap``. Unknown caps are denied (fail closed)."""
    allowed = ROLE_MATRIX.get(cap)
    if allowed is None or not role:
        return False
    return role in allowed


def user_has(user, cap: str) -> bool:
    return isinstance(user, User) and user.is_active and role_has(user.role, cap)
