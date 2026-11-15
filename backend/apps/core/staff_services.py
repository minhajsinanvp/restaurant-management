"""Staff user management — see docs/v2/types/staff.md."""
from __future__ import annotations

import re

from apps.core.login_names import LOGIN_NAME_RE, normalize_login_name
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


GIVE_LOGIN_FIRST = "Give a login first"
FULL_NAME_MIN, FULL_NAME_MAX = 2, 80
PHONE_MAX = 20
JOB_TITLE_MAX = 40
PHONE_RE = re.compile(r"^[0-9 +\-]*$")


def clean_profile(
    *,
    full_name: str | None = None,
    phone: str | None = None,
    job_title: str | None = None,
    name_required: bool = False,
) -> dict:
    """Name / phone / job fields that were sent, trimmed and checked (staff.md § Staff with no
    login). ``None`` = not sent (left out of the result)."""
    out: dict[str, str] = {}
    if full_name is not None or name_required:
        name = " ".join((full_name or "").split())
        if name_required and len(name) < FULL_NAME_MIN:
            raise ValueError(f"Name must be at least {FULL_NAME_MIN} characters")
        if name and len(name) < FULL_NAME_MIN:
            raise ValueError(f"Name must be at least {FULL_NAME_MIN} characters")
        if len(name) > FULL_NAME_MAX:
            raise ValueError(f"Name can be at most {FULL_NAME_MAX} characters")
        out["full_name"] = name
    if phone is not None:
        value = (phone or "").strip()
        if len(value) > PHONE_MAX:
            raise ValueError(f"Phone can be at most {PHONE_MAX} characters")
        if not PHONE_RE.match(value):
            raise ValueError("Phone can have only digits, spaces, + and -")
        out["phone"] = value
    if job_title is not None:
        value = " ".join((job_title or "").split())
        if len(value) > JOB_TITLE_MAX:
            raise ValueError(f"Job can be at most {JOB_TITLE_MAX} characters")
        out["job_title"] = value
    return out


def _free_login_name(tenant: Tenant, full_name: str) -> str:
    """A sign-in name made from the person's name: "Ramu K" → ramuk, then ramuk-2, ramuk-3…"""
    base = re.sub(r"[^a-z0-9._-]", "", full_name.lower().replace(" ", ""))
    base = base.lstrip("._-")[:56] or "staff"
    if not LOGIN_NAME_RE.match(base):
        base = "staff"
    taken = set(
        User.objects.filter(tenant=tenant, login_name__startswith=base).values_list("login_name", flat=True)
    )
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def create_no_login_staff(
    *,
    tenant: Tenant,
    actor: User,
    full_name: str,
    phone: str = "",
    job_title: str = "",
) -> User:
    """A cook / cleaner who never signs in: role ``staff``, unusable password."""
    if actor.tenant_id != tenant.id:
        raise ValueError("Actor tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can create staff")
    profile = clean_profile(full_name=full_name, phone=phone, job_title=job_title, name_required=True)
    login_name = _free_login_name(tenant, profile["full_name"])
    user = User.objects.create_user(
        password=None,
        tenant=tenant,
        role=User.Role.STAFF,
        login_name=login_name,
        is_staff=False,
        can_sign_in=False,
        **profile,
    )
    return user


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
    full_name: str | None = None,
    phone: str | None = None,
    job_title: str | None = None,
) -> User:
    if actor.tenant_id != tenant.id:
        raise ValueError("Actor tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can create staff")
    profile = clean_profile(full_name=full_name, phone=phone, job_title=job_title)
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
        **profile,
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
    full_name: str | None = None,
    phone: str | None = None,
    job_title: str | None = None,
) -> User:
    """Rename the sign-in name, change the role and / or name / phone / job (staff.md "Edit")."""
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
    if username is None and role is None and full_name is None and phone is None and job_title is None:
        raise ValueError("Nothing to change")
    if not user.can_sign_in and (username is not None or role is not None):
        raise ValueError(GIVE_LOGIN_FIRST)
    profile = clean_profile(full_name=full_name, phone=phone, job_title=job_title)
    if not user.can_sign_in and "full_name" in profile and not profile["full_name"]:
        raise ValueError(f"Name must be at least {FULL_NAME_MIN} characters")

    fields: list[str] = []
    for key, value in profile.items():
        if getattr(user, key) != value:
            setattr(user, key, value)
            fields.append(key)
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


def set_sign_in(
    *,
    tenant: Tenant,
    actor: User,
    user: User,
    can_sign_in: bool,
    username: str = "",
    password: str = "",
    role: str = "",
) -> User:
    """Give or remove a login (staff.md § Staff with no login, "Give / remove login")."""
    if actor.tenant_id != tenant.id or user.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    if actor.role not in (User.Role.OWNER, User.Role.MANAGER):
        raise ValueError("Only owner or manager can change logins")
    if user.id == actor.id:
        raise ValueError("Cannot change your own login here")
    if user.role == User.Role.OWNER:
        raise ValueError("Cannot change the owner's login via staff API")
    if user.role == User.Role.MANAGER and actor.role != User.Role.OWNER:
        raise ValueError("Only owner can change a manager's login")

    if not can_sign_in:
        user.can_sign_in = False
        user.set_unusable_password()
        # A password change revokes every token in User.save; revoke again for the record.
        user.save(update_fields=["can_sign_in", "password"])
        from apps.core.authentication import revoke_all_tokens

        revoke_all_tokens(user)
        return user

    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    if role == User.Role.OWNER:
        raise ValueError("Cannot make someone owner via staff API")
    if role not in MANAGER_OK:
        raise ValueError("Invalid role")
    if role == User.Role.MANAGER and actor.role != User.Role.OWNER:
        raise ValueError("Only owner can make managers")
    if role == User.Role.KITCHEN and not tenant.has_feature(KITCHEN_SCREEN_MODULE):
        raise ValueError(KITCHEN_ROLE_NEEDS_KDS)
    if not (username or "").strip():
        raise ValueError("username and password required")
    login_name = normalize_login_name(username)
    if User.objects.filter(tenant=tenant, login_name=login_name).exclude(pk=user.pk).exists():
        raise ValueError("User with this username already exists")
    user.login_name = login_name
    user.username = f"{tenant.slug}__{login_name}"
    user.role = role
    user.can_sign_in = True
    user.set_password(password)
    user.save(update_fields=["login_name", "username", "role", "can_sign_in", "password"])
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
    if not user.can_sign_in:
        raise ValueError(GIVE_LOGIN_FIRST)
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
