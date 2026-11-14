"""Expenses permissions — docs/v2/types/expenses.md § Who may do what.

Role checks come from ``apps.core.roles.ROLE_MATRIX``; the one runtime rule on top: a waiter
books expenses only while the shop lets waiters bill (``Tenant.waiters_can_bill``), like
billing itself ("any role with billing rights").
"""
from __future__ import annotations

from apps.core.api_errors import RoleForbidden
from apps.core.models import User
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap

_Write = tenant_permission(read=Cap.EXPENSES_WRITE, write=Cap.EXPENSES_WRITE)


class CanWriteExpenses(_Write):
    def has_permission(self, request, view) -> bool:
        if not super().has_permission(request, view):
            return False
        user = request.user
        if user.role == User.Role.WAITER and not getattr(request.tenant, "waiters_can_bill", True):
            raise RoleForbidden()
        return True


#: Types: everyone who books reads them; only owner / manager change them.
class TypesPermission(CanWriteExpenses):
    write_cap = Cap.EXPENSES_MANAGE


CanManageExpenses = tenant_permission(read=Cap.EXPENSES_MANAGE, write=Cap.EXPENSES_MANAGE)
CanDoSalary = tenant_permission(read=Cap.EXPENSES_SALARY, write=Cap.EXPENSES_SALARY)
