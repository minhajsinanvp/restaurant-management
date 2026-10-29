"""Permission exceptions. Kept free of ``rest_framework.views`` imports so the
default permission class can be loaded from REST_FRAMEWORK settings without a cycle."""
from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied


class TenantRequired(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Shop not resolved. Use your shop subdomain or the X-Tenant-Slug header."
    default_code = "tenant_required"


class TenantMismatch(PermissionDenied):
    default_detail = "This account does not belong to this shop."
    default_code = "tenant_mismatch"


class StaffLoginRequired(PermissionDenied):
    default_detail = "Staff login required."
    default_code = "staff_required"


class RoleForbidden(PermissionDenied):
    default_detail = "Your role is not allowed to perform this action."
    default_code = "role_forbidden"


class ManagerApprovalRequired(PermissionDenied):
    """403 ``manager_approval_required``. ``action`` (an ``Approval`` key) goes out as
    ``error.details.action`` so the client asks the PIN for the right action
    (manager-approval.md § Use it)."""

    default_detail = "Manager approval required for this action."
    default_code = "manager_approval_required"

    def __init__(self, detail=None, code=None, *, action: str = ""):
        super().__init__(detail, code)
        self.approval_action = action


class ModuleDisabled(PermissionDenied):
    """403 ``feature_disabled``: the shop's module switch for this endpoint is off
    (plan-modules.md § Error shape). ``error.details`` is exactly ``{"module": <key>}``;
    the message names the switch ("Tables is turned off for this shop.")."""

    default_detail = "This module is turned off for this shop."
    default_code = "feature_disabled"

    def __init__(self, module: str):
        from apps.core.plan_modules import MODULE_BY_KEY

        mod = MODULE_BY_KEY.get(module)
        label = mod.label if mod is not None else module
        super().__init__(f"{label} is turned off for this shop.")
        self.module = module
        #: Replaces ``error.details`` in the envelope (apps.core.exceptions).
        self.error_details = {"module": module}
