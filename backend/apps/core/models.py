"""
Core domain models — MeelMate ERP V2.

See docs/v2/types/domain.md for the type contracts these implement.
"""
from __future__ import annotations

import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class Plan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=128)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class PlanFeature(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="features")
    feature_key = models.CharField(max_length=128)
    enabled = models.BooleanField(default=True)

    class Meta:
        unique_together = ("plan", "feature_key")
        ordering = ["feature_key"]

    def __str__(self) -> str:
        return f"{self.plan.code}:{self.feature_key}"


class Tenant(models.Model):
    class Status(models.TextChoices):
        TRIAL = "trial", "Trial"
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=255)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.TRIAL
    )
    plan = models.ForeignKey(
        Plan, null=True, blank=True, on_delete=models.SET_NULL, related_name="tenants"
    )
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    # Business day (business-day.md, 2026-11-15): a day runs from this hour to the same hour next
    # morning (0-8, shop time), so a 00:30 bill counts for the night before. Reports, Orders,
    # Expenses, Dashboard and Day close all use it. db_default for rolling deploys.
    day_end_hour = models.PositiveSmallIntegerField(default=5, db_default=5)
    currency_code = models.CharField(max_length=3, default="INR")
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    # Yearly paid plan (ops-admin.md § Yearly plan, 2026-10-31): the shop-local day it was
    # first made active, and the day the next yearly payment is due. A reminder only: the
    # shop keeps working after ``paid_until`` (no lock). Superadmin only, not in TenantSerializer.
    active_since = models.DateField(null=True, blank=True)
    paid_until = models.DateField(null=True, blank=True)
    # Hardware-ready prefs (agent later). Safe defaults; no printer required.
    print_bill_on_close = models.BooleanField(default=True)
    # DEPRECATED (2026-10-24): replaced by ``paid_bill_print`` (false → "skip_after_pre_bill",
    # core 0027). Unused and gone from the API; kept so a rolling deploy's old code still
    # reads/writes it. Drop in a later cleanup migration.
    print_bill_after_pre_bill = models.BooleanField(default=True, db_default=True)

    class PaidBillPrint(models.TextChoices):
        """When closing a bill prints it (quick-bill.md § Printing when a bill is paid)."""

        ALWAYS = "always", "Print every time a bill is paid"
        SKIP_AFTER_PRE_BILL = "skip_after_pre_bill", "Don't print again if the guest has the pre-bill"
        ON_REQUEST = "on_request", "Print only when asked"

    # Shop setting, default "always". ``print_bill_on_close`` off still prints nothing at all.
    # db_default for rolling deploys.
    paid_bill_print = models.CharField(
        max_length=24,
        choices=PaidBillPrint.choices,
        default=PaidBillPrint.ALWAYS,
        db_default=PaidBillPrint.ALWAYS.value,
    )

    class BillLook(models.TextChoices):
        """How the shop's bills look (receipt.md § Bill looks; superadmin's choice)."""

        CLASSIC = "classic", "Classic"
        KHAMANG = "khamang", "Khamang style"

    # Superadmin only (receipt.md § Bill looks). db_default for rolling deploys.
    bill_look = models.CharField(
        max_length=16,
        choices=BillLook.choices,
        default=BillLook.CLASSIC,
        db_default=BillLook.CLASSIC.value,
    )
    # "Waiter: Raju" on bills of orders a waiter took (superadmin, default off; 2026-10-30).
    bill_waiter_name = models.BooleanField(default=False, db_default=False)
    # "Billing software: MeelMate" as the bill's last line (superadmin, default on).
    bill_brand_line = models.BooleanField(default=True, db_default=True)
    # Scan to pay UPI QR on bills printed before payment (superadmin, default off since
    # 2026-10-29: "no need now").
    bill_upi_qr = models.BooleanField(default=False, db_default=False)
    # ★ Top sellers chip on the POS (quick-bill.md § Short codes and top sellers; superadmin,
    # default on, 2026-10-30): off → GET /catalog/items/top/ is empty, screens open on All.
    pos_top_sellers = models.BooleanField(default=True, db_default=True)
    # Attendance card + requests in the staff phone app (staff-shifts.md § Staff app attendance;
    # superadmin, default off, 2026-10-31): some shops want staff to see it, some don't.
    staff_app_attendance = models.BooleanField(default=False, db_default=False)
    # Shop logo on print-app bills (print-jobs.md § 7. Shop logo on bill; superadmin,
    # PNG/JPEG <= 300 KB, default off). A new upload gets a new file name (the app caches by URL).
    bill_logo = models.ImageField(
        upload_to="shop-logos/", null=True, blank=True, width_field="bill_logo_width_px"
    )
    bill_logo_width_px = models.PositiveIntegerField(null=True, blank=True)
    bill_logo_enabled = models.BooleanField(default=False, db_default=False)
    # Waiter rings (waiter-rings.md § 1; superadmin, 2026-10-31): the order taker's app rings
    # "food served?" after the last send, "ask for more or close the bill" after Served, and
    # "check the parcel" on a takeaway. Each off by default; minutes 1–180.
    ring_food_on = models.BooleanField(default=False, db_default=False)
    ring_food_minutes = models.PositiveSmallIntegerField(default=15, db_default=15)
    ring_table_on = models.BooleanField(default=False, db_default=False)
    ring_table_minutes = models.PositiveSmallIntegerField(default=20, db_default=20)
    ring_parcel_on = models.BooleanField(default=False, db_default=False)
    ring_parcel_minutes = models.PositiveSmallIntegerField(default=20, db_default=20)
    print_kot_on_send = models.BooleanField(default=True)
    # Manager PIN (manager-approval.md § Shop setting; superadmin only since 2026-10-30): off =
    # no action asks for a PIN, on = every protected action asks a non-manager.
    # ``manager_pin_skip`` (the 2026-10-25 per-action skip list) is ignored since 2026-10-30;
    # kept so old rows and rolling deploys need no migration. db_default for rolling deploys.
    manager_pin_required = models.BooleanField(default=True, db_default=True)
    manager_pin_skip = models.JSONField(
        default=list, blank=True, db_default=models.Value([], output_field=models.JSONField())
    )
    # POS: waiters may open bills / pay / close when True (shop setting; default on).
    waiters_can_bill = models.BooleanField(default=True)
    # Per-item packing charge on parcel bills (packing-charge.md; shop setting, default off).
    # Read when a bill is made / its parcel flag changes. db_default for rolling deploys.
    packing_charge_enabled = models.BooleanField(default=False, db_default=False)
    # Menu prices already include GST (tax-profile.md § Tax-inclusive prices; shop setting,
    # default off). Copied to Invoice.prices_include_tax when a bill is made.
    prices_include_tax = models.BooleanField(default=False, db_default=False)
    # Daily takeaway token numbers (takeaway-tokens.md; shop setting, default on).
    # ``token_max``: restart at 1 after this number the same business day; 0 = never
    # (else TOKEN_MAX_MIN..TOKEN_MAX_MAX). db_default for rolling deploys.
    tokens_enabled = models.BooleanField(default=True, db_default=True)
    token_max = models.PositiveIntegerField(default=999, db_default=999)
    # Seconds a job stays eligible for agent poll before auto-fail (shop setting). 5 since
    # 2026-10-30 (was 15): a slip no print app took by then fails and never prints late;
    # Reprint sends it again (print-jobs.md § Timeout).
    print_job_timeout_seconds = models.PositiveIntegerField(default=5)
    # Browser bill paper (58 | 80 mm) when no print app holds the branch's Bills, set by
    # superadmin in the printer map (print-jobs.md § Paper width). db_default for rolling deploys.
    receipt_paper_mm = models.PositiveSmallIntegerField(
        default=80, db_default=80, choices=((58, "58 mm"), (80, "80 mm"))
    )
    # Copies per print kind, set by superadmin ({"bill": 2, "kot": 1, ...}; print-jobs.md
    # § Copies). Empty = never set: jobs carry no ``copies`` and the agent's config decides.
    print_copies = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, output_field=models.JSONField())
    )
    # Shop developer token for print-agent poll/ack/heartbeat — not staff DRF Token.
    print_agent_token = models.CharField(
        max_length=64, unique=True, null=True, blank=True, db_index=True
    )
    # Set when ops confirms cafe Mac app was built with this token — locks rotate.
    print_agent_confirmed_at = models.DateTimeField(null=True, blank=True)
    onboarding_dismissed_at = models.DateTimeField(null=True, blank=True)
    # --- Legal / bill profile (shop-profile.md). Branch fields override when set. ---
    class TaxRegime(models.TextChoices):
        REGULAR = "regular", "Regular GST (restaurant 5%, no ITC)"
        SPECIFIED_PREMISES = "specified_premises", "Specified premises (18% with ITC)"
        COMPOSITION = "composition", "Composition scheme (Bill of Supply)"
        # Below the GST registration limit, no GSTIN: no tax collected (CGST Act s.32).
        UNREGISTERED = "unregistered", "Not GST registered (no GST)"

    #: Regimes whose bills collect no GST (tax amounts 0, document type Bill of Supply).
    NO_TAX_REGIMES = (TaxRegime.COMPOSITION, TaxRegime.UNREGISTERED)

    legal_name = models.CharField(max_length=255, blank=True, default="")
    gstin = models.CharField(max_length=15, blank=True, default="")
    fssai_license = models.CharField(max_length=14, blank=True, default="")
    tax_regime = models.CharField(
        max_length=24, choices=TaxRegime.choices, default=TaxRegime.REGULAR
    )
    state_code = models.CharField(max_length=2, blank=True, default="")  # GST state code, e.g. "32" Kerala
    address_line1 = models.CharField(max_length=255, blank=True, default="")
    address_line2 = models.CharField(max_length=255, blank=True, default="")
    city = models.CharField(max_length=128, blank=True, default="")
    pincode = models.CharField(max_length=10, blank=True, default="")
    phone = models.CharField(max_length=32, blank=True, default="")
    bill_footer = models.TextField(blank=True, default="")
    upi_vpa = models.CharField(max_length=128, blank=True, default="")
    upi_payee_name = models.CharField(max_length=128, blank=True, default="")
    # Public landing page at {slug}.meelmate.in/ (shop-page.md): enabled, tagline, about,
    # hours, instagram, maps_url, show_prices, accent. Empty = never set (page off).
    public_page = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, output_field=models.JSONField())
    )
    created_at = models.DateTimeField(auto_now_add=True)

    #: ``token_max`` bounds (takeaway-tokens.md): 0 = no wrap, else 9..9999.
    TOKEN_MAX_MIN = 9
    TOKEN_MAX_MAX = 9999

    class Meta:
        ordering = ["slug"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(token_max=0) | models.Q(token_max__gte=9, token_max__lte=9999),
                name="core_tenant_token_max_range",
            ),
        ]

    def __str__(self) -> str:
        return self.slug

    def enable_feature_cache(self) -> Tenant:
        """Load the enabled keys once for this instance. ``TenantMiddleware`` turns it on for
        ``request.tenant`` (a fresh instance per request = once per request). Other instances
        (services, tasks, tests holding a tenant across changes) keep reading fresh."""
        self.__dict__["_feature_cache_on"] = True
        return self

    def enabled_feature_keys(self) -> frozenset[str]:
        """The plan's enabled keys. Cached as ``(plan_id, keys)`` when the instance has the
        cache on, so a plan fork reloads; ``set_tenant_features`` and ``refresh_from_db``
        drop it."""
        caching = self.__dict__.get("_feature_cache_on", False)
        cached = self.__dict__.get("_feature_cache")
        if caching and cached is not None and cached[0] == self.plan_id:
            return cached[1]
        if not self.plan_id:
            keys: frozenset[str] = frozenset()
        else:
            keys = frozenset(
                PlanFeature.objects.filter(plan_id=self.plan_id, enabled=True).values_list(
                    "feature_key", flat=True
                )
            )
        if caching:
            self.__dict__["_feature_cache"] = (self.plan_id, keys)
        return keys

    def invalidate_feature_cache(self) -> None:
        self.__dict__.pop("_feature_cache", None)

    def refresh_from_db(self, *args, **kwargs):
        self.invalidate_feature_cache()
        return super().refresh_from_db(*args, **kwargs)

    def has_feature(self, feature_key: str) -> bool:
        return feature_key in self.enabled_feature_keys()


class Branch(models.Model):
    """Physical shop under a tenant — see docs/v2/types/branches.md."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="branches")
    code = models.SlugField(max_length=64)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=512, blank=True, default="")
    # Per-outlet legal overrides (blank = use the shop's) — shop-profile.md
    gstin = models.CharField(max_length=15, blank=True, default="")
    fssai_license = models.CharField(max_length=14, blank=True, default="")
    state_code = models.CharField(max_length=2, blank=True, default="")
    phone = models.CharField(max_length=32, blank=True, default="")
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"], name="core_branch_tenant_code_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.code}"


class TenantQuerySet(models.QuerySet):
    def for_tenant(self, tenant: Tenant | None):
        if tenant is None:
            return self.none()
        return self.filter(tenant=tenant)


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    def for_tenant(self, tenant: Tenant | None):
        return self.get_queryset().for_tenant(tenant)


class TenantAwareModel(models.Model):
    """Abstract base: every tenant-scoped row carries tenant_id."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="%(class)ss")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        abstract = True


class UserManager(BaseUserManager):
    def create_user(self, email: str | None = None, password: str | None = None, **extra):
        from apps.core.login_names import login_name_from_email, normalize_login_name

        tenant = extra.get("tenant")
        if tenant is None:
            raise ValueError("Users must belong to a tenant")
        email = self.normalize_email(email or "").lower() if email else ""
        login_name = extra.pop("login_name", None)
        if login_name:
            login_name = normalize_login_name(login_name)
        elif email:
            login_name = login_name_from_email(email)
        else:
            raise ValueError("login_name or email required")
        extra.pop("username", None)
        django_username = f"{tenant.slug}__{login_name}"
        user = self.model(
            email=email,
            login_name=login_name,
            username=django_username,
            **extra,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("role", User.Role.OWNER)
        if not extra.get("tenant"):
            raise ValueError("Superuser requires tenant")
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        MANAGER = "manager", "Manager"
        CASHIER = "cashier", "Cashier"
        WAITER = "waiter", "Waiter"
        KITCHEN = "kitchen", "Kitchen"
        STAFF = "staff", "Staff"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="users")
    # Globally unique Django key: "{tenant.slug}__{login_name}"
    username = models.CharField(max_length=320, unique=True)
    # Shop-facing handle (cashier, raju) — unique per tenant
    login_name = models.CharField(max_length=64)
    email = models.EmailField(blank=True, default="")
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.STAFF)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    # Blank until biometric enroll; vendor/device external id (see biometric.md)
    biometric_ref = models.CharField(max_length=128, blank=True, default="")
    # Hashed 4–6 digit PIN (owner/manager) for on-floor approvals — see manager-approval.md
    manager_pin = models.CharField(max_length=128, blank=True, default="")
    # Staff with no login (staff.md § Staff with no login, 2026-11-15): real name, phone and
    # job for payroll / vouchers; ``can_sign_in=False`` = never signs in (cook, cleaner).
    full_name = models.CharField(max_length=80, blank=True, default="", db_default="")
    phone = models.CharField(max_length=20, blank=True, default="", db_default="")
    job_title = models.CharField(max_length=40, blank=True, default="", db_default="")
    can_sign_in = models.BooleanField(default=True, db_default=True)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["login_name"]

    class Meta:
        ordering = ["login_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "login_name"],
                name="core_user_tenant_login_name_uniq",
            ),
            models.UniqueConstraint(
                fields=["tenant", "email"],
                condition=~models.Q(email=""),
                name="core_user_tenant_email_when_set_uniq",
            ),
            # One staff member per device user ID in a shop (biometric.md).
            models.UniqueConstraint(
                fields=["tenant", "biometric_ref"],
                condition=~models.Q(biometric_ref=""),
                name="core_user_tenant_biometric_ref_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.login_name}@{self.tenant.slug}"

    @property
    def display_name(self) -> str:
        """Full name, else the sign-in name (staff.md § Staff with no login)."""
        return (self.full_name or "").strip() or self.login_name

    def save(self, *args, **kwargs):
        # ``set_password`` stores the raw value in ``_password`` until save (hash upgrades
        # in ``check_password`` reset it first, so they don't count as a change).
        password_changed = self._password is not None and not self._state.adding
        super().save(*args, **kwargs)
        if (password_changed or not self.is_active) and self.pk:
            # Every path (staff API, ops owner reset, Django admin) signs the user out
            # everywhere — auth.md "Revocation".
            from apps.core.authentication import revoke_all_tokens

            revoke_all_tokens(self)


class AuthToken(models.Model):
    """Per-device staff API token — see docs/v2/types/auth.md (Per-device tokens).

    Only a SHA-256 digest of the key is stored; the raw key is returned once at login.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_tokens")
    digest = models.CharField(max_length=64, unique=True)
    key_prefix = models.CharField(max_length=8, blank=True, default="")
    device_label = models.CharField(max_length=128, blank=True, default="")
    user_agent = models.CharField(max_length=256, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="core_authtoken_user_created"),
            models.Index(fields=["expires_at"], name="core_authtoken_expires"),
        ]

    def __str__(self) -> str:
        return f"{self.key_prefix}… {self.device_label or 'device'} ({self.user_id})"


class TaxProfile(TenantAwareModel):
    """GST / VAT slab — see docs/v2/types/tax-profile.md."""

    code = models.SlugField(max_length=64)
    name = models.CharField(max_length=128)
    rate_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    split_halves = models.BooleanField(
        default=True,
        help_text="Receipt shows CGST/SGST as half of combined tax",
    )
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["rate_percent", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"], name="core_taxprofile_tenant_code_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.code}"


class StaffShiftManager(TenantManager):
    """Default manager: shifts that were not removed (staff-shifts.md § StaffShift additions), so
    every list, report and the fingerprint toggle leave removed ones out without a filter."""

    def get_queryset(self):
        return super().get_queryset().filter(removed_at__isnull=True)


class StaffShift(TenantAwareModel):
    """Clock-in / clock-out — see docs/v2/types/staff-shifts.md."""

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual"
        BIOMETRIC = "biometric", "Biometric"
        ADMIN = "admin", "Added by admin"
        REQUEST = "request", "Request"

    objects = StaffShiftManager()
    all_objects = TenantManager()  # removed shifts too (Admin "removed" list, restore)

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="shifts"
    )
    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="staff_shifts",
    )
    clocked_in_at = models.DateTimeField()
    clocked_out_at = models.DateTimeField(null=True, blank=True)
    source = models.CharField(
        max_length=16, choices=Source.choices, default=Source.MANUAL
    )
    note = models.CharField(max_length=255, blank=True, default="")
    # Times changed in Admin (source stays what it was).
    edited_at = models.DateTimeField(null=True, blank=True)
    edited_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Removed = hidden from everything but kept (put back with restore).
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    remove_reason = models.CharField(max_length=255, blank=True, default="", db_default="")

    class Meta:
        ordering = ["-clocked_in_at"]
        indexes = [
            models.Index(fields=["tenant", "user", "clocked_out_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.clocked_in_at}"

    @property
    def is_open(self) -> bool:
        return self.clocked_out_at is None


class AttendanceRequest(TenantAwareModel):
    """A staff member asks to add a missed shift or remove a wrong one; the owner / manager
    approves in Admin — staff-shifts.md § Staff app attendance, requests and admin fixes."""

    class Kind(models.TextChoices):
        ADD = "add", "Add"
        REMOVE = "remove", "Remove"

    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="attendance_requests"
    )
    branch = models.ForeignKey(
        "core.Branch", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    kind = models.CharField(max_length=8, choices=Kind.choices)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.WAITING
    )
    # Shop date of the clock-in; add = the asked times, remove = a copy of the shift's times.
    date = models.DateField()
    clock_in_at = models.DateTimeField()
    clock_out_at = models.DateTimeField(null=True, blank=True)
    # remove: the shift to hide; add: the shift made when approved.
    shift = models.ForeignKey(
        StaffShift, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reason = models.CharField(max_length=255)
    decided_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status", "created_at"])]

    def __str__(self) -> str:
        return f"{self.kind}:{self.user_id}:{self.date}:{self.status}"


class ShopEnquiry(models.Model):
    """Lead from an unknown cafe subdomain — see docs/v2/types/shop-enquiry.md."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        CONTACTED = "contacted", "Contacted"
        CONVERTED = "converted", "Converted"
        CLOSED = "closed", "Closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requested_slug = models.SlugField(max_length=64, db_index=True)
    business_name = models.CharField(max_length=255)
    contact_name = models.CharField(max_length=255)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=32)
    message = models.TextField(blank=True, default="")
    source_path = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.NEW
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "shop enquiries"

    def __str__(self) -> str:
        return f"{self.requested_slug}:{self.phone or self.email}"


class ShopDataClear(TenantAwareModel):
    """One Superadmin "Clear data" run on a shop — docs/v2/types/ops-admin.md § Clear shop data.

    Keeps what the clear hid so restore can switch back on exactly those rows.
    """

    modules = models.JSONField(default=list)
    # "<app_label>.<Model>" → ids hidden (as strings)
    rows = models.JSONField(default=dict)
    # Released menu item quick codes {item_id: code}
    short_codes = models.JSONField(default=dict)
    # Recipe links taken off with their stock items [{menu_item_id, stock_item_id, qty_per_sale}]
    recipes = models.JSONField(default=list)
    counts = models.JSONField(default=dict)
    cleared_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    restored_at = models.DateTimeField(null=True, blank=True)
    restored_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    restore_counts = models.JSONField(default=dict)
    restore_notes = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "-created_at"], name="core_dataclear_t_created")]

    def __str__(self) -> str:
        return f"{self.tenant_id}:{','.join(self.modules)}@{self.created_at:%Y-%m-%d}"


class DemoActivity(TenantAwareModel):
    """One Superadmin Load demo on a trial shop — docs/v2/types/ops-admin.md § Full demo.

    The activity rows themselves carry ids in ``demo_activity.DEMO_ID_MIN``–``DEMO_ID_MAX``;
    this row keeps what was added (per model) and the bill / credit-note counters the demo
    moved, so Clear demo can put them back.
    """

    days = models.PositiveSmallIntegerField(default=0)
    # "<app_label>.<Model>" → rows added
    counts = models.JSONField(default=dict)
    # DocumentSequence moves [{id, from, to}]: rewound on clear when next_value is still "to"
    sequences = models.JSONField(default=list)
    loaded_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    cleared_at = models.DateTimeField(null=True, blank=True)
    cleared_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    clear_counts = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.tenant_id}:demo@{self.created_at:%Y-%m-%d}"


class RunningNumber(TenantAwareModel):
    """Per-shop counter for non-fiscal document numbers: ORD-, PO-, RCV-, XFR- (running-numbers.md).

    Replaces the old "text maximum + 1" (``Max("number")`` sorts "ORD-9999" above "ORD-10000",
    so order 10,001 repeated ORD-10000 and failed on the unique key). ``last_value`` = the last
    number handed out. Read only with ``select_for_update`` (``core.running_numbers``); a new
    row is seeded from the highest number already used. Gaps are fine (not a GST series).
    """

    key = models.CharField(max_length=8)
    last_value = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "key"], name="core_runningnumber_tenant_key_uniq"),
        ]

    def __str__(self) -> str:
        return f"{self.tenant_id}:{self.key}→{self.last_value}"
