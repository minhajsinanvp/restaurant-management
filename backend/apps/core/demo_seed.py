"""Kerala cafe demo pack — tables, menu, stock, staff. Idempotent."""
from __future__ import annotations

from decimal import Decimal

from django.utils.text import slugify

from apps.catalog.models import Category, MenuItem
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.branch_services import ensure_default_branch
from apps.core.category_seed_images import ensure_category_seed_image
from apps.core.models import Tenant, User
from apps.core.tax_services import seed_tax_profiles
from apps.inventory.models import StockItem, Supplier
from apps.inventory.services import create_stock_item, create_supplier
from apps.tables.models import Table
from apps.tables.services import create_table

DEMO_STAFF_PASSWORD = "pass12345"


def _category(tenant: Tenant, name: str, sort_order: int) -> Category:
    slug = slugify(name)
    obj = Category.objects.filter(tenant=tenant, slug=slug).first()
    if obj is None:
        obj = create_category(
            tenant=tenant, name=name, slug=slug, sort_order=sort_order
        )
    ensure_category_seed_image(obj)
    return obj


def _item(
    tenant: Tenant,
    category: Category,
    name: str,
    price: str,
    *,
    veg: bool,
    sort_order: int,
    description: str = "",
    variants: list[tuple[str, str]] | None = None,
) -> MenuItem:
    slug = slugify(name)
    item = MenuItem.objects.filter(tenant=tenant, slug=slug).first()
    if item is None:
        item = create_menu_item(
            tenant=tenant,
            category=category,
            name=name,
            slug=slug,
            base_price=Decimal(price),
            is_veg=veg,
            sort_order=sort_order,
            description=description,
        )
    if variants:
        for i, (vname, vprice) in enumerate(variants):
            if item.variants.filter(name=vname).exists():
                continue
            add_variant(
                tenant=tenant,
                item=item,
                name=vname,
                price=Decimal(vprice),
                sort_order=i + 1,
            )
    return item


def seed_kerala_cafe(tenant: Tenant) -> dict:
    """Fill a shop so POS / Admin / KDS are not empty. Safe to run twice."""
    branch = ensure_default_branch(tenant=tenant)
    seed_tax_profiles(tenant)

    tables_spec = [
        ("T1", "Sit-out 1", 2),
        ("T2", "Sit-out 2", 2),
        ("T3", "Hall 3", 4),
        ("T4", "Hall 4", 4),
        ("T5", "Family 5", 6),
        ("T6", "Family 6", 6),
        ("T7", "AC 7", 4),
        ("T8", "AC 8", 4),
    ]
    tables_added = 0
    for i, (code, name, cap) in enumerate(tables_spec):
        if Table.objects.for_tenant(tenant).filter(code=code).exists():
            continue
        create_table(
            tenant=tenant,
            code=code,
            name=name,
            capacity=cap,
            sort_order=i,
            branch=branch,
        )
        tables_added += 1

    breakfast = _category(tenant, "Breakfast", 1)
    starters = _category(tenant, "Starters", 2)
    mains = _category(tenant, "Mains", 3)
    rice = _category(tenant, "Rice & meals", 4)
    drinks = _category(tenant, "Beverages", 5)
    sweets = _category(tenant, "Desserts", 6)

    breakfast_items = [
        ("Puttu & Kadala", "90.00", True, "Steamed rice puttu with kadala curry"),
        ("Palappam", "25.00", True, "Lacy fermented rice appam"),
        ("Idiyappam", "40.00", True, "String hoppers"),
        ("Dosa", "70.00", True, "Crisp dosa, sambar & chutney"),
        ("Idli sambar", "50.00", True, "Soft idli with sambar"),
    ]
    for i, (name, price, veg, desc) in enumerate(breakfast_items, start=1):
        _item(tenant, breakfast, name, price, veg=veg, sort_order=i, description=desc)

    snacks = [
        ("Pazhampori", "20.00", True, "Banana fritters"),
        ("Parippu vada", "18.00", True, "Dal vada"),
        ("Uzhunnu vada", "18.00", True, "Medu vada"),
        ("Banana chips", "40.00", True, "Kerala banana chips"),
        ("Masala Peanuts", "80.00", True, "Spiced peanuts"),
    ]
    for i, (name, price, veg, desc) in enumerate(snacks, start=1):
        _item(tenant, starters, name, price, veg=veg, sort_order=i, description=desc)

    _item(
        tenant,
        mains,
        "Kerala fish curry",
        "220.00",
        veg=False,
        sort_order=1,
        description="Coconut fish curry",
    )
    _item(
        tenant,
        mains,
        "Beef fry",
        "240.00",
        veg=False,
        sort_order=2,
        description="Kerala-style beef roast",
    )
    _item(
        tenant,
        mains,
        "Chicken roast",
        "210.00",
        veg=False,
        sort_order=3,
        description="Pepper chicken roast",
    )
    _item(
        tenant,
        mains,
        "Vegetable stew",
        "140.00",
        veg=True,
        sort_order=4,
        description="Coconut milk veg stew",
    )
    _item(
        tenant,
        mains,
        "Chicken Biryani",
        "220.00",
        veg=False,
        sort_order=5,
        description="Malabar chicken biryani",
        variants=[("Half", "140.00"), ("Full", "220.00")],
    )

    rice_items = [
        ("Kerala matta rice", "40.00", True, "Red parboiled rice"),
        ("Ghee rice", "90.00", True, "Neychoru"),
        ("Kerala meals", "160.00", True, "Veg meals / sadya plate"),
    ]
    for i, (name, price, veg, desc) in enumerate(rice_items, start=1):
        _item(tenant, rice, name, price, veg=veg, sort_order=i, description=desc)

    drink_items = [
        ("Sulaimani", "25.00", True, "Black tea with lemon"),
        ("Filter coffee", "35.00", True, "South Indian filter coffee"),
        ("Lime soda", "40.00", True, "Fresh lime soda"),
        ("Tender coconut", "50.00", True, "Karikku"),
    ]
    for i, (name, price, veg, desc) in enumerate(drink_items, start=1):
        _item(tenant, drinks, name, price, veg=veg, sort_order=i, description=desc)

    _item(
        tenant,
        sweets,
        "Palada payasam",
        "70.00",
        veg=True,
        sort_order=1,
        description="Ada payasam",
    )
    _item(
        tenant,
        sweets,
        "Ada pradhaman",
        "80.00",
        veg=True,
        sort_order=2,
        description="Jaggery coconut payasam",
    )

    stock_spec = [
        ("Kerala matta rice", "kg", "50", "10", "45.00"),
        ("Coconut oil", "L", "20", "4", "180.00"),
        ("Chicken", "kg", "15", "5", "220.00"),
        ("Fish", "kg", "10", "3", "280.00"),
        ("Tea dust", "kg", "5", "1", "420.00"),
        ("Coconut", "pcs", "80", "20", "25.00"),
    ]
    stock_added = 0
    for name, unit, qty, reorder, cost in stock_spec:
        sku = slugify(name)
        if StockItem.objects.filter(tenant=tenant, branch=branch, sku=sku).exists():
            continue
        create_stock_item(
            tenant=tenant,
            branch=branch,
            name=name,
            sku=sku,
            unit=unit,
            qty_on_hand=Decimal(qty),
            reorder_level=Decimal(reorder),
            cost_per_unit=Decimal(cost),
        )
        stock_added += 1

    if not Supplier.objects.for_tenant(tenant).exists():
        create_supplier(
            tenant=tenant,
            name="Kozhikode market",
            phone="9876543210",
            address="Valiyangadi, Kozhikode",
        )

    staff_rows = []
    for role, prefix in (
        (User.Role.CASHIER, "cashier"),
        (User.Role.KITCHEN, "kitchen"),
        (User.Role.WAITER, "waiter"),
    ):
        email = f"{prefix}@{tenant.slug}.test"
        user = User.objects.filter(tenant=tenant, login_name=prefix).first()
        if user is None:
            User.objects.create_user(
                email=email,
                password=DEMO_STAFF_PASSWORD,
                tenant=tenant,
                role=role,
                login_name=prefix,
            )
        staff_rows.append(
            {
                "username": prefix,
                "email": email,
                "password": DEMO_STAFF_PASSWORD,
                "role": role,
            }
        )

    return {
        "tables_added": tables_added,
        "menu_items": MenuItem.objects.for_tenant(tenant).filter(is_active=True).count(),
        "stock_added": stock_added,
        "staff": staff_rows,
    }
