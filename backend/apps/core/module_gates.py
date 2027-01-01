"""Server gating map: which module switch each ``/api/v1/`` endpoint needs.

Contract: docs/v2/types/plan-modules.md § Server gating map (slice 3, 2026-10-29).

* ``ROUTE_MODULES`` maps a URL name to a **spec** (below). ``install_module_gates`` (called
  once from ``config/urls.py``) copies the spec onto the view class as ``required_feature``
  and appends ``HasPlanFeature`` — the single gate — to its permission classes, so the gate
  runs after authentication, shop membership and the role check.
* ``OPEN_ROUTES`` lists every endpoint that is deliberately **not** gated, with the reason
  (always-on screens, shared reads, ops, print agent, public). ``apps.core.tests.
  test_module_gates`` fails when an ``/api/v1/`` route is in neither map, so a new
  endpoint must be classified here.
* A few checks need the request body and run in code instead (``require_module``):
  ``PATCH /tenant/settings/`` per field (``SETTINGS_FIELD_MODULES``), an order on a table
  (``orders.services.create_order``) and a Kitchen-role login (``staff_services``).

Spec forms (``resolve_spec``):

* ``"tables.floor"`` — that switch must be on;
* a tuple — every switch in it must be on (the first one off is reported);
* a dict — by HTTP method: ``"GET"`` / ``"POST"`` / … first, then ``"read"`` (GET, HEAD,
  OPTIONS) or ``"write"`` (the rest), then ``"*"``; a missing entry = not gated;
* a callable ``(request) -> spec`` — decided per request (print agent, attendance report,
  dashboard window);
* ``None`` — not gated.

Refusal: ``ModuleDisabled`` → ``403 {code: "feature_disabled", message: "<Label> is turned
off for this shop.", details: {module: <key>}}``.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, Union

from django.core.exceptions import ImproperlyConfigured
from rest_framework.permissions import SAFE_METHODS

from apps.core.api_errors import ModuleDisabled

Spec = Union[str, tuple, dict, Callable[[Any], Any], None]

# --- keys ------------------------------------------------------------------------------

MENU = "catalog.menu"
POS = "billing.pos"
BILLS = "billing.bills"
REPORTS = "reports.sales"
STAFF = "core.staff"
SHOP_PROFILE = "settings.shop_profile"
TAX = "settings.tax"
TABLES = "tables.floor"
RESERVATIONS = "tables.reservations"
KDS = "orders.kds"
PRINTERS = "hardware.print"
DAY_CLOSE = "billing.day_close"
STOCK = "inventory.stock"
PURCHASING = "inventory.purchasing"
WASTE = "inventory.waste"
TRANSFERS = "inventory.transfers"
SHIFTS = "staff.shifts"
BIOMETRIC = "hr.biometric"
BRANCHES = "tenant.branches"
AUDIT = "reports.audit"
EXPENSES = "expenses.book"
PAYROLL = "hr.payroll"
PRODUCTION = "inventory.production"


def require_module(tenant, *keys: str) -> None:
    """Raise ``ModuleDisabled`` for the first of ``keys`` that is off for ``tenant``.
    For checks that need the request body or run inside a service."""
    for key in keys:
        if not tenant.has_feature(key):
            raise ModuleDisabled(key)


def resolve_spec(spec: Spec, request) -> tuple[str, ...]:
    """The switches ``request`` needs under ``spec`` (see the module docstring)."""
    for _ in range(4):  # callable → dict → leaf; bounded so a bad spec cannot loop
        if callable(spec):
            spec = spec(request)
            continue
        if isinstance(spec, dict):
            method = (request.method or "GET").upper()
            group = "read" if method in SAFE_METHODS else "write"
            if method in spec:
                spec = spec[method]
            elif group in spec:
                spec = spec[group]
            else:
                spec = spec.get("*")
            continue
        break
    if not spec:
        return ()
    if isinstance(spec, str):
        return (spec,)
    if isinstance(spec, (tuple, list, frozenset, set)):
        return tuple(spec)
    raise ImproperlyConfigured(f"Bad module gate spec: {spec!r}")


# --- per-request specs ------------------------------------------------------------------

def _print_jobs_list(request) -> Spec:
    """Agent poll stays open (agent token; with Printers off it simply gets no jobs —
    ``printjobs.views.print_job_list``); the staff job list is printer management."""
    return None if getattr(request.user, "is_print_agent", False) else PRINTERS


def _attendance_report(request) -> Spec:
    """``GET /shifts/report/`` feeds Admin › Shifts and Admin › Attendance; the shift list, the
    staff app's my-days / requests and the admin fixes (staff-shifts.md § Staff app attendance)
    serve both too: open while either switch is on."""
    tenant = getattr(request, "tenant", None)
    if tenant is not None and tenant.has_feature(BIOMETRIC):
        return None
    return SHIFTS


def _day_report(request) -> Spec:
    """``GET /reporting/day/`` is also the always-on admin dashboard summary. With Reports
    off only the dashboard's own window stays open: no branch filter, ending today, at
    most 7 days. Anything else is a Reports request."""
    tenant = getattr(request, "tenant", None)
    if tenant is None or tenant.has_feature(REPORTS):
        return REPORTS
    return None if dashboard_window(tenant, request.query_params) else REPORTS


DASHBOARD_WINDOW_DAYS = 7


def dashboard_window(tenant, params) -> bool:
    """``params`` ask for what the admin dashboard shows (today, or the last 7 days up to
    today, all branches). Unparseable dates count as inside: the view answers 400."""
    from datetime import date

    from apps.reporting.services import resolve_report_period

    if (params.get("branch") or "").strip().lower() not in ("", "all"):
        return False
    try:
        day = date.fromisoformat(params["date"]) if params.get("date") else None
        date_from = date.fromisoformat(params["from"]) if params.get("from") else None
        date_to = date.fromisoformat(params["to"]) if params.get("to") else None
        start, end = resolve_report_period(
            tenant=tenant, day=day, date_from=date_from, date_to=date_to
        )
    except ValueError:
        return True
    _, today = resolve_report_period(tenant=tenant)
    return end == today and (end - start).days < DASHBOARD_WINDOW_DAYS


# --- the map ------------------------------------------------------------------------------

#: URL name → spec. Keep in the same order as plan-modules.md § Server gating map.
ROUTE_MODULES: dict[str, Spec] = {
    # catalog.menu — Admin › Menu and every menu read (POS, KDS, stock all need Menu).
    "catalog-categories": MENU,
    "catalog-category-detail": MENU,
    "catalog-category-image": MENU,
    "catalog-items": MENU,
    "catalog-items-availability": MENU,
    "catalog-items-top": MENU,
    "catalog-items-promoted": MENU,
    "catalog-items-cook-times-sheet": MENU,
    "catalog-items-cook-times-import": MENU,
    "catalog-item-detail": MENU,
    "catalog-item-promote": MENU,
    "catalog-item-image": MENU,
    "catalog-item-variants": MENU,
    "catalog-variant-detail": MENU,
    "catalog-item-modifier-groups": MENU,
    "catalog-modifier-groups": MENU,
    "catalog-modifier-group-detail": MENU,
    "catalog-modifier-group-options": MENU,
    "catalog-modifier-option-detail": MENU,
    "catalog-kitchen-notes": MENU,
    "catalog-kitchen-note-detail": MENU,
    # billing.pos — POS counter: orders, quick sale, open orders, the bill and its payment,
    # the POS receipt page (browser print + original claim + Print again), tokens.
    "orders-list": POS,  # + tables.floor when POST carries table_id (create_order)
    "orders-quick-sale": POS,
    "orders-open": POS,
    "orders-totals": POS,
    "orders-detail": POS,
    "orders-add-line": POS,
    "orders-send-kitchen": POS,
    "orders-cancel": POS,
    "orders-drop-empty": POS,
    "orders-bill": POS,
    "orders-parcel": POS,
    "orders-contact": POS,  # takeaway-tokens.md § Parcel contact
    "orders-rings": POS,  # waiter-rings.md
    "orders-served": POS,
    "orders-ring": POS,
    "orders-quick-add": POS,
    "orders-quick-remove": POS,
    "orders-quick-edit": POS,
    "orders-cancel-items": POS,
    "orders-checkout": POS,
    "orders-bill-preview": POS,
    "orders-line-void": POS,
    "orders-line-note": POS,
    "orders-line-discount": POS,
    "orders-line-quantity": POS,
    "billing-invoices": {"read": BILLS, "write": POS},  # list = bill history; POST = new bill
    "billing-invoices-unpaid": POS,
    "billing-invoice-detail": POS,
    "billing-add-line": POS,
    "billing-add-payment": POS,
    "billing-close": POS,
    "billing-settle": POS,
    "billing-discard": POS,
    "billing-set-pricing": POS,
    "billing-receipt": POS,
    "billing-receipt-print": POS,
    "billing-print": POS,  # Printers off → 409 no_bill_printer (browser print), not 403
    "billing-set-buyer": POS,
    "billing-no-charge": POS,
    # The POS receipt page's "Print again" (DUPLICATE) — Bills history uses it too, and
    # Bills needs POS billing, so POS is the switch that decides.
    "billing-invoice-reprint": POS,
    "sync-transactions": POS,
    "reporting-staff-me": POS,  # POS floor "my day" chip, not the Reports screen
    "reporting-open-orders": POS,  # Admin → Open orders (dashboard tile), follows POS billing
    "reporting-orders": POS,  # Admin → Orders → All orders, follows POS billing like Open orders
    "feature-probe": POS,
    # billing.bills — bill history, refunds / credit notes.
    "billing-invoice-credit-notes": BILLS,
    "billing-credit-notes": BILLS,
    "billing-credit-note-detail": BILLS,
    "billing-credit-note-receipt": BILLS,
    "billing-credit-note-reprint": BILLS,
    # reports.sales — Admin › Reports (the dashboard window of /reporting/day/ stays open).
    "reporting-day": _day_report,
    "reporting-staff": REPORTS,
    "reporting-statement-print": REPORTS,  # Reports › Print › Print on bill printer
    "reporting-promoted": REPORTS,  # Reports › Sales › Promoted items (promote-item.md)
    "reporting-service-speed": REPORTS,
    "reporting-item-profit": (REPORTS, STOCK),  # Reports › Profit per item follows Stock
    # core.staff — staff management; the list read stays open (POS / bills / audit filters).
    "staff-list": {"write": STAFF},
    "staff-detail": STAFF,
    "staff-active": STAFF,
    "staff-password": STAFF,
    "staff-sign-in": STAFF,
    "staff-devices": STAFF,
    "staff-device-detail": STAFF,
    # settings.tax — tax-profile writes (the list stays open for the menu tax picker).
    "tax-profiles": {"write": TAX},
    "tax-profile-detail": TAX,
    "tax-profile-default": TAX,
    # tables.floor
    "tables-list": TABLES,
    "tables-floor": TABLES,
    "tables-status": TABLES,
    "tables-detail": TABLES,
    "orders-move-table": TABLES,
    "orders-merge": TABLES,
    "orders-move-lines": TABLES,
    "orders-line-seat": TABLES,
    # tables.reservations
    "tables-reservations": RESERVATIONS,
    "tables-reservation-status": RESERVATIONS,
    # orders.kds
    "orders-kds": KDS,
    "orders-line-status": KDS,
    # hardware.print — printer management (agent poll / ack / heartbeat stay open).
    "print-jobs-list": _print_jobs_list,
    "print-settings": {"write": PRINTERS},  # GET is the POS print gate
    "print-agents-list": PRINTERS,
    "print-agent-detail": PRINTERS,
    "print-agent-new-roll": PRINTERS,
    "print-paper-use": PRINTERS,
    "print-stations-list": PRINTERS,
    "print-station-detail": PRINTERS,
    "print-drawer-open": PRINTERS,
    "print-jobs-retry-bulk": PRINTERS,
    "print-jobs-retry": PRINTERS,
    "print-jobs-reprint": PRINTERS,
    # billing.day_close
    "cashdesk-current": DAY_CLOSE,
    "cashdesk-open": DAY_CLOSE,
    "cashdesk-movements": DAY_CLOSE,
    "cashdesk-x-report": DAY_CLOSE,
    "cashdesk-close": DAY_CLOSE,
    "cashdesk-z-reports": DAY_CLOSE,
    "cashdesk-z-report": DAY_CLOSE,
    # inventory.stock
    "inventory-items": STOCK,
    "inventory-item-detail": STOCK,
    "inventory-adjust": STOCK,
    "inventory-low-stock": STOCK,
    "inventory-low-stock-summary": STOCK,
    "inventory-low-stock-notify": STOCK,
    "inventory-movements": STOCK,
    # inventory.purchasing
    "inventory-suppliers": PURCHASING,
    "inventory-supplier-detail": PURCHASING,
    "inventory-purchase-orders": PURCHASING,
    "inventory-purchase-order-detail": PURCHASING,
    "inventory-purchase-order-order": PURCHASING,
    "inventory-purchase-order-cancel": PURCHASING,
    "inventory-receives": PURCHASING,
    "inventory-receive-detail": PURCHASING,
    # inventory.waste
    "inventory-waste": WASTE,
    # inventory.transfers
    "inventory-transfers": TRANSFERS,
    "inventory-transfer-detail": TRANSFERS,
    # staff.shifts
    "shifts-list": _attendance_report,
    "shifts-me": SHIFTS,
    "shifts-clock-in": SHIFTS,
    "shifts-clock-out": SHIFTS,
    "shifts-report": _attendance_report,
    "shifts-my-days": _attendance_report,
    "shifts-requests": _attendance_report,
    "shifts-request-cancel": _attendance_report,
    "shifts-request-approve": _attendance_report,
    "shifts-request-reject": _attendance_report,
    "shifts-detail": _attendance_report,
    "shifts-remove": _attendance_report,
    "shifts-restore": _attendance_report,
    # hr.biometric (device push on /iclock/ is refused in biometric.services)
    "biometric-devices": BIOMETRIC,
    "biometric-device-detail": BIOMETRIC,
    "biometric-device-commands": BIOMETRIC,
    "biometric-device-users": BIOMETRIC,
    "biometric-settings": BIOMETRIC,
    "biometric-staff": BIOMETRIC,
    "biometric-staff-detail": BIOMETRIC,
    "biometric-staff-hours": BIOMETRIC,
    "biometric-events": BIOMETRIC,
    # tenant.branches — the list / detail reads stay open (default-branch lookup).
    "branches": {"write": BRANCHES},
    "branch-detail": {"write": BRANCHES},
    "branch-default": BRANCHES,
    # reports.audit
    "audit-logs": AUDIT,
    # expenses.book (expenses.md)
    "expenses-settings": EXPENSES,
    "expenses-types": EXPENSES,
    "expenses-type-detail": EXPENSES,
    "expenses": EXPENSES,
    "expense-detail": EXPENSES,
    "expense-cancel": EXPENSES,
    "expense-voucher": EXPENSES,
    "expense-print": EXPENSES,
    "expenses-paid-to": EXPENSES,
    "expenses-report": EXPENSES,
    "expenses-salary-sheet": EXPENSES,
    "expenses-salary-detail": EXPENSES,
    # hr.payroll (payroll.md)
    "payroll-staff": PAYROLL,
    "payroll-rates": PAYROLL,
    "payroll-rate-detail": PAYROLL,
    "payroll-sheet": PAYROLL,
    "payroll-adjustments": PAYROLL,
    "payroll-adjustment-detail": PAYROLL,
    "payroll-pay": PAYROLL,
    "payroll-month-lock": PAYROLL,
    "payroll-month-unlock": PAYROLL,
    "payroll-payslip": PAYROLL,
    # inventory.production (production-vs-sales.md)
    "production-recipes": PRODUCTION,
    "production-recipe-detail": PRODUCTION,
}

#: Endpoints deliberately left open, with the reason (plan-modules.md § Shared reads).
OPEN_ROUTES: dict[str, str] = {
    # Always on: login, own account, Account page, POS ↔ Admin handoff.
    "auth-login": "public login",
    "auth-logout": "own session",
    "auth-logout-all": "own session",
    "auth-devices": "Account › own devices",
    "auth-device-detail": "Account › own devices",
    "auth-me": "shared read",
    "auth-password": "Account › own password",
    "auth-manager-approval": "manager PIN check (any gated action asks it)",
    "auth-manager-pin": "Account › own manager PIN",
    "auth-handoff": "POS ↔ Admin handoff",
    "auth-handoff-redeem": "POS ↔ Admin handoff (public)",
    # Shop reads every screen needs; per-field PATCH gate in code.
    "tenant-me": "shared read (features)",
    "tenant-settings": "GET shared read; PATCH gated per field (SETTINGS_FIELD_MODULES)",
    "onboarding-status": "Setup checklist (always on)",
    "onboarding-dismiss": "Setup checklist (always on)",
    "onboarding-restore": "Setup checklist (always on)",
    # Print agent (agent token): with Printers off it simply gets no jobs.
    "print-jobs-ack": "print agent",
    "print-agent-heartbeat": "print agent (registers; a new app turns Printers on)",
    "print-agent-log": "print agent (log upload for support)",
    "print-agent-self-new-roll": "print agent (tray New roll fitted)",
    "print-agent-reprint-event": "print agent (tray Reprint last bill, audited)",
    # Public pages.
    "public-shop-resolve": "public",
    "public-enquiry-create": "public",
    "public-shop-page": "public (no menu while Menu is off)",
    # Platform ops (superadmin): never gated.
    "ops-login": "ops",
    "ops-modules": "ops",
    "ops-tenants": "ops",
    "ops-tenant-detail": "ops",
    "ops-tenant-features": "ops",
    "ops-tenant-features-preview": "ops",
    "ops-shop-preview": "ops",
    "ops-owner-password": "ops",
    "ops-tenant-print-copies": "ops",
    "ops-tenant-bill-printing": "ops",
    "ops-tenant-manager-pin": "ops",
    "ops-tenant-bill-look": "ops",
    "ops-tenant-pos-screen": "ops",
    "ops-tenant-waiter-rings": "ops",
    "ops-tenant-cook-times": "ops",
    "ops-tenant-cook-times-sheet": "ops",
    "ops-tenant-cook-time-item": "ops",
    "ops-tenant-print-agents": "ops",
    "ops-tenant-print-agent-detail": "ops",
    "ops-tenant-print-agent-log-request": "ops",
    "ops-tenant-print-agent-logs": "ops",
    "ops-tenant-print-agent-log-detail": "ops",
    "ops-tenant-print-agent-new-roll": "ops",
    "ops-tenant-paper-use": "ops",
    "ops-tenant-bill-logo": "ops",
    "ops-tenant-printer-map": "ops",
    "ops-tenant-kot-sections": "ops",
    "ops-tenant-kot-section-detail": "ops",
    "ops-tenant-expenses": "ops",
    "ops-print-agent-token": "ops",
    "ops-seed-shop": "ops",
    "ops-clear-demo": "ops",
    "ops-demo": "ops",
    "ops-demo-clear": "ops",
    "ops-clear-data": "ops",
    "ops-clear-data-restore": "ops",
    "ops-shop-reset": "ops",
    "ops-enquiries": "ops",
    "ops-enquiry-detail": "ops",
    "ops-biometric-devices": "ops",
    "ops-biometric-device-detail": "ops",
    "ops-biometric-device-log": "ops",
    "ops-biometric-device-commands": "ops",
    "ops-biometric-profiles": "ops",
    "ops-biometric-profile-detail": "ops",
    "ops-activity": "ops (reads every shop's log, also with Audit log off)",
}

#: ``PATCH /tenant/settings/`` field → the switch whose screen owns it. A PATCH that
#: touches a field whose switch is off is refused for that switch (GET stays open).
SETTINGS_FIELD_MODULES: dict[str, str] = {
    # Admin › Shop profile: legal profile, bill footer, UPI QR, tokens, parcel charge,
    # tax-inclusive prices, public page.
    "legal_name": SHOP_PROFILE,
    "gstin": SHOP_PROFILE,
    "fssai_license": SHOP_PROFILE,
    "tax_regime": SHOP_PROFILE,
    "state_code": SHOP_PROFILE,
    "address_line1": SHOP_PROFILE,
    "address_line2": SHOP_PROFILE,
    "city": SHOP_PROFILE,
    "pincode": SHOP_PROFILE,
    "phone": SHOP_PROFILE,
    "bill_footer": SHOP_PROFILE,
    "upi_vpa": SHOP_PROFILE,
    "upi_payee_name": SHOP_PROFILE,
    "packing_charge_enabled": SHOP_PROFILE,
    "prices_include_tax": SHOP_PROFILE,
    "tokens_enabled": SHOP_PROFILE,
    "token_max": SHOP_PROFILE,
    "day_end_hour": SHOP_PROFILE,  # business-day.md
    "public_page": SHOP_PROFILE,
    # Admin › Staff
    "waiters_can_bill": STAFF,
    # ``paid_bill_print`` is superadmin only since 2026-10-29 and ``manager_pin_required`` /
    # ``manager_pin_skip`` since 2026-10-30 (core.views refuses them first).
}


def require_settings_fields(tenant, fields: Iterable[str]) -> None:
    """``PATCH /tenant/settings/``: refuse for the first touched field whose switch is
    off (fields in ``SETTINGS_FIELD_MODULES`` order)."""
    touched = set(fields)
    for field, key in SETTINGS_FIELD_MODULES.items():
        if field in touched and not tenant.has_feature(key):
            raise ModuleDisabled(key)


# --- install ------------------------------------------------------------------------------

def _walk(patterns):
    from django.urls import URLPattern, URLResolver

    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _walk(p.url_patterns)
        elif isinstance(p, URLPattern):
            yield p


def install_module_gates(urlpatterns) -> None:
    """Put ``ROUTE_MODULES`` on the view classes (``required_feature`` + ``HasPlanFeature``).
    Idempotent. Raises ``ImproperlyConfigured`` for a mapped name with no route, or a view
    that already declares a different ``required_feature``."""
    from apps.core.permissions import HasPlanFeature

    seen: set[str] = set()
    for pattern in _walk(urlpatterns):
        name = pattern.name
        if name not in ROUTE_MODULES:
            continue
        cls = getattr(pattern.callback, "cls", None)
        if cls is None:
            raise ImproperlyConfigured(f"Module gate on a non-DRF view: {name}")
        spec = ROUTE_MODULES[name]
        own = cls.__dict__.get("required_feature")
        current = own.__func__ if isinstance(own, staticmethod) else own
        if current is not None and current != spec:
            raise ImproperlyConfigured(f"{name}: required_feature {current!r} != map {spec!r}")
        # staticmethod: a callable spec must not bind to the view instance.
        cls.required_feature = staticmethod(spec) if callable(spec) else spec
        perms = tuple(cls.permission_classes)
        if HasPlanFeature not in perms:
            cls.permission_classes = (*perms, HasPlanFeature)
        seen.add(name)
    missing = set(ROUTE_MODULES) - seen
    if missing:
        raise ImproperlyConfigured(f"Module gate for unknown routes: {sorted(missing)}")
