from django.db import transaction
from django.utils.text import slugify

from apps.accounts.models import Role, User
from apps.accounts.validators import restaurant_username_taken
from apps.billing.models import RestaurantSettings
from apps.catalog.models import Category, MenuItem
from apps.floor.models import DiningTable, TableStatus
from apps.printing.models import Printer
from apps.tenants.logging import log_action
from apps.tenants.models import Tenant


DEFAULT_MENU = [
    ("Biryani", 1, [
        ("Chicken Biryani", 220, True),
        ("Veg Biryani", 180, True),
    ]),
    ("Snacks", 2, [
        ("Veg Cutlet", 35, True),
        ("Parippu Vada", 15, True),
    ]),
    ("Beverages", 3, [
        ("Chai", 20, True),
        ("Fresh Lime", 40, True),
    ]),
]


@transaction.atomic
def provision_restaurant(
    *,
    name: str,
    slug: str,
    admin_username: str,
    admin_password: str,
    admin_name: str,
    admin_email: str = "",
    phone: str = "",
    address: str = "",
    gstin: str = "",
    tax_percent: float = 5.0,
    seed_demo: bool = False,
    created_by=None,
    request=None,
):
    slug = slugify(slug) or slugify(name)
    if Tenant.objects.filter(slug=slug).exists():
        raise ValueError(f"Restaurant slug '{slug}' already exists")
    if restaurant_username_taken(admin_username):
        raise ValueError(f"Username '{admin_username}' is already used by another restaurant account")

    tenant = Tenant.objects.create(name=name, slug=slug, is_active=True)
    RestaurantSettings.objects.create(
        tenant=tenant,
        restaurant_name=name,
        phone=phone or None,
        address_line=address,
        gstin=gstin or None,
        tax_percent=tax_percent,
    )

    admin = User.objects.create_user(
        username=admin_username,
        password=admin_password,
        name=admin_name,
        email=admin_email or None,
        tenant=tenant,
        role=Role.ADMIN,
        is_active=True,
        is_staff=True,
    )

    if seed_demo:
        for cat_name, sort_order, items in DEFAULT_MENU:
            cat = Category.objects.create(
                tenant=tenant, name=cat_name, sort_order=sort_order, is_active=True
            )
            for item_name, price, is_veg in items:
                MenuItem.objects.create(
                    tenant=tenant,
                    category=cat,
                    name=item_name,
                    price=price,
                    is_veg=is_veg,
                    available=True,
                )
        for i in range(1, 9):
            DiningTable.objects.create(
                tenant=tenant,
                name=f"T{i}",
                seats=4,
                zone="Main Hall",
                status=TableStatus.FREE,
                sort_order=i,
            )
        Printer.objects.create(
            tenant=tenant, name="Kitchen Printer", host="192.168.1.50", port=9100, is_active=True
        )
        Printer.objects.create(
            tenant=tenant, name="Cashier Printer", host="192.168.1.51", port=9100, is_active=True
        )

    log_action(
        tenant=tenant,
        user=created_by,
        action="restaurant.created",
        message=f"Restaurant '{name}' created (slug: {slug})",
        resource_type="tenant",
        resource_id=tenant.id,
        metadata={
            "admin_username": admin_username,
            "seed_demo": seed_demo,
        },
        request=request,
    )

    return tenant, admin
