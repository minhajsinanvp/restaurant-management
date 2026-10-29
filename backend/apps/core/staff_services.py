"""Staff user management — see docs/v2/types/staff.md."""
from __future__ import annotations

from apps.core.login_names import normalize_login_name
from apps.core.models import Tenant, User

STAFF_ROLES = {
    User.Role.WAITER,
    User.Role.KITCHEN,
    User.Role.CASHIER,
    User.Role.STAFF,
}
MANAGER_OK = STAFF_ROLES | {User.Role.MANAGER}

KITCHEN_SCREEN_MODULE = "orders.kds"
KITCHEN_ROLE_NEEDS_KDS = (
    "Kitchen staff sign in to the Kitchen screen, which is turned off for this shop. "
    "Pick another role."
)


def list_staff(*, tenant: Tenant):
    return User.objects.filter(tenant=tenant).order_by("login_name")


def create_staff_user(
    *,
    tenant: Tenant,
    actor: User,
    password: str,
    role: str,
    username: str = "",
    email: str = "",
) -> User:
    if actor.tenant_id != tenant.id:
        raise ValueError("Actor tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can create staff")
    if not password:
        raise ValueError("password required")
    if role == User.Role.OWNER:
        raise ValueError("Cannot create owner via staff API")
    if role == User.Role.MANAGER and actor.role != User.Role.OWNER:
        raise ValueError("Only owner can create managers")
    if role not in MANAGER_OK:
        raise ValueError("Invalid role")
    if actor.role == User.Role.MANAGER and role not in STAFF_ROLES:
        raise ValueError("Managers can only create waiter/kitchen/cashier/staff")
    if role == User.Role.KITCHEN and not tenant.has_feature(KITCHEN_SCREEN_MODULE):
        # plan-modules.md: the Kitchen role only signs in to the KDS (400 staff_error).
        raise ValueError(KITCHEN_ROLE_NEEDS_KDS)

    email = (email or "").strip().lower()
    handle = (username or "").strip() or email
    if not handle or not password:
        raise ValueError("username and password required")
    login_name = normalize_login_name(handle)
    if User.objects.filter(tenant=tenant, login_name=login_name).exists():
        raise ValueError("User with this username already exists")
    if email and User.objects.filter(tenant=tenant, email=email).exists():
        raise ValueError("User with this email already exists")

    return User.objects.create_user(
        email=email,
        password=password,
        tenant=tenant,
        role=role,
        login_name=login_name,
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


def update_staff_user(
    *,
    tenant: Tenant,
    actor: User,
    user: User,
    username: str | None = None,
    role: str | None = None,
) -> User:
    """Rename the sign-in name and/or change the role (staff.md "Edit")."""
    if actor.tenant_id != tenant.id or user.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can edit staff")
    if user.id == actor.id:
        raise ValueError("Cannot edit your own login here")
    if user.role == User.Role.OWNER:
        raise ValueError("Cannot edit the owner via staff API")
    if user.role == User.Role.MANAGER and actor.role != User.Role.OWNER:
        raise ValueError("Only owner can edit managers")
    if username is None and role is None:
        raise ValueError("Nothing to change")

    fields: list[str] = []
    if username is not None:
        login_name = normalize_login_name(username)
        if login_name != user.login_name:
            if (
                User.objects.filter(tenant=tenant, login_name=login_name)
                .exclude(pk=user.pk)
                .exists()
            ):
                raise ValueError("User with this username already exists")
            user.login_name = login_name
            # Django USERNAME_FIELD stays "{slug}__{login_name}".
            user.username = f"{tenant.slug}__{login_name}"
            fields += ["login_name", "username"]

    role_changed = False
    if role is not None and role != user.role:
        if role == User.Role.OWNER:
            raise ValueError("Cannot make someone owner via staff API")
        if role not in MANAGER_OK:
            raise ValueError("Invalid role")
        if role == User.Role.MANAGER and actor.role != User.Role.OWNER:
            raise ValueError("Only owner can make managers")
        if role == User.Role.KITCHEN and not tenant.has_feature(KITCHEN_SCREEN_MODULE):
            raise ValueError(KITCHEN_ROLE_NEEDS_KDS)
        user.role = role
        fields.append("role")
        role_changed = True

    if fields:
        user.save(update_fields=fields)
    if role_changed:
        # New screens and rights on next sign-in (staff.md "Edit").
        from apps.core.authentication import revoke_all_tokens

        revoke_all_tokens(user)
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


def change_own_password(
    *,
    user: User,
    current_password: str,
    new_password: str,
    device_label: str = "",
    user_agent: str = "",
) -> tuple[User, str]:
    """Self-serve password change. Returns (user, new_token_key)."""
    if not current_password or not new_password:
        raise ValueError("current_password and new_password required")
    if not user.check_password(current_password):
        raise ValueError("Current password is incorrect")
    if len(new_password) < 8:
        raise ValueError("Password must be at least 8 characters")
    if current_password == new_password:
        raise ValueError("New password must differ from current")

    user.set_password(new_password)
    # User.save revokes every device token of this user (auth.md "Revocation").
    user.save(update_fields=["password"])

    from apps.core.authentication import issue_token

    token = issue_token(user, device_label=device_label, user_agent=user_agent)
    return user, token.key
