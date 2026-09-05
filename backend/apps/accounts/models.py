import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models

from apps.common.models import AllObjectsManager, SoftDeleteQuerySet
from apps.tenants.models import Tenant


class Role(models.TextChoices):
    SUPERADMIN = "SUPERADMIN", "Super Admin"
    ADMIN = "ADMIN", "Admin"
    STAFF = "STAFF", "Staff"
    MONITOR = "MONITOR", "Monitor"


class StaffDuty(models.TextChoices):
    """Mobile app job — only applies when role=STAFF."""
    FLOOR = "FLOOR", "Floor"  # take orders; see status; no serve actions
    SERVER = "SERVER", "Server"  # Served / Unserved board
    # Legacy — treated as FLOOR. Kept so old rows still load.
    KITCHEN = "KITCHEN", "Kitchen (legacy)"


def normalize_staff_duty(duty: str | None) -> str:
    """Map legacy KITCHEN to FLOOR; kitchen ticket board removed."""
    if not duty:
        return StaffDuty.FLOOR
    d = str(duty).upper()
    if d == StaffDuty.SERVER:
        return StaffDuty.SERVER
    return StaffDuty.FLOOR


class UserQuerySet(SoftDeleteQuerySet):
    pass


class UserManager(BaseUserManager.from_queryset(UserQuerySet)):
    def get_queryset(self):
        return super().get_queryset().filter(is_active=True)

    def create_user(self, username, password=None, **extra_fields):
        if not username:
            raise ValueError("Username is required")
        tenant = extra_fields.get("tenant")
        login_key = f"{tenant.slug}:{username}" if tenant else username
        user = self.model(username=username, login_key=login_key, **extra_fields)
        if password:
            user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, username, password=None, **extra_fields):
        extra_fields.setdefault("role", Role.SUPERADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        return self.create_user(username, password, **extra_fields)


class UserAllManager(BaseUserManager.from_queryset(UserQuerySet)):
    """Includes soft-deleted users (Django admin recovery)."""

    use_in_migrations = False


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="users", null=True, blank=True
    )
    name = models.CharField(max_length=128)
    email = models.EmailField(blank=True, null=True)
    username = models.CharField(max_length=64)
    login_key = models.CharField(max_length=128, unique=True, editable=False)
    pin_hash = models.CharField(max_length=128, blank=True, null=True)
    token_version = models.PositiveIntegerField(
        default=0,
        help_text="Bumped on deactivate to invalidate existing JWTs.",
    )
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.STAFF)
    duty = models.CharField(
        max_length=16,
        choices=StaffDuty.choices,
        default=StaffDuty.FLOOR,
        help_text="FLOOR = take orders; SERVER = Served/Unserved (kitchen duty retired)",
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        help_text="False = soft-deleted / deactivated. Set True in Django admin to recover.",
    )
    is_staff = models.BooleanField(default=False)
    last_login_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()
    all_objects = UserAllManager()

    USERNAME_FIELD = "login_key"
    REQUIRED_FIELDS = ["name", "username"]

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "username"], name="uniq_username_per_tenant"),
            models.UniqueConstraint(
                fields=["username"],
                condition=models.Q(tenant__isnull=False),
                name="uniq_restaurant_username",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.tenant_id:
            self.login_key = f"{self.tenant.slug}:{self.username}"
        else:
            self.login_key = self.username
        super().save(*args, **kwargs)

    def delete(self, using=None, keep_parents=False):
        self.is_active = False
        self.save(using=using, update_fields=["is_active", "updated_at"])

    def hard_delete(self, using=None, keep_parents=False):
        return super().delete(using=using, keep_parents=keep_parents)

    def restore(self):
        self.is_active = True
        self.save(update_fields=["is_active", "updated_at"])

    def __str__(self):
        return self.username
