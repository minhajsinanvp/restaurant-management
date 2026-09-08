"""Staff user management — see docs/v2/types/staff.md."""
from __future__ import annotations

from apps.core.models import Tenant, User

STAFF_ROLES = {
    User.Role.WAITER,
    User.Role.KITCHEN,
    User.Role.CASHIER,
    User.Role.STAFF,
}
MANAGER_OK = STAFF_ROLES | {User.Role.MANAGER}


def list_staff(*, tenant: Tenant):
    return User.objects.filter(tenant=tenant).order_by("email")


def create_staff_user(
    *,
    tenant: Tenant,
    actor: User,
    email: str,
    password: str,
    role: str,
) -> User:
    if actor.tenant_id != tenant.id:
        raise ValueError("Actor tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can create staff")
    if not email or not password:
        raise ValueError("email and password required")
    if role == User.Role.OWNER:
        raise ValueError("Cannot create owner via staff API")
    if role == User.Role.MANAGER and actor.role != User.Role.OWNER:
        raise ValueError("Only owner can create managers")
    if role not in MANAGER_OK:
        raise ValueError("Invalid role")
    if actor.role == User.Role.MANAGER and role not in STAFF_ROLES:
        raise ValueError("Managers can only create waiter/kitchen/cashier/staff")

    email = email.strip().lower()
    if User.objects.filter(tenant=tenant, email=email).exists():
        raise ValueError("User with this email already exists")

    return User.objects.create_user(
        email=email,
        password=password,
        tenant=tenant,
        role=role,
        is_staff=False,
    )


def set_staff_active(
    *,
    tenant: Tenant,
    actor: User,
    user: User,
    is_active: bool,
) -> User:
    if actor.tenant_id != tenant.id or user.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can change staff status")
    if user.id == actor.id:
        raise ValueError("Cannot change your own active status")
    if user.role == User.Role.OWNER and actor.role != User.Role.OWNER:
        raise ValueError("Cannot deactivate owner")
    if user.role == User.Role.MANAGER and actor.role != User.Role.OWNER:
        raise ValueError("Only owner can deactivate managers")

    user.is_active = is_active
    user.save(update_fields=["is_active"])
    return user


def set_staff_password(
    *,
    tenant: Tenant,
    actor: User,
    user: User,
    password: str,
) -> User:
    if actor.tenant_id != tenant.id or user.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can set staff password")
    if user.id == actor.id:
        raise ValueError("Cannot set your own password via staff API")
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    if user.role == User.Role.OWNER:
        raise ValueError("Cannot reset owner password via staff API")
    if user.role == User.Role.MANAGER and actor.role != User.Role.OWNER:
        raise ValueError("Only owner can reset manager password")

    user.set_password(password)
    user.save(update_fields=["password"])

    from rest_framework.authtoken.models import Token

    Token.objects.filter(user=user).delete()
    return user
