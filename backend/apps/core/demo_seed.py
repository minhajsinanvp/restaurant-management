"""Kerala cafe demo pack — tables, menu, stock, staff. Seed + clear."""
from __future__ import annotations

from decimal import Decimal

from django.utils.text import slugify

from apps.catalog.models import Category, MenuItem, MenuItemVariant
from apps.catalog.services import add_variant, create_category, create_menu_item
from apps.core.branch_services import ensure_default_branch
from apps.core.category_seed_images import ensure_category_seed_image
from apps.core.menu_item_seed_images import (
    ALL_KERALA_MENU_SLUGS,
    KERALA_CATEGORY_SLUGS,
    KERALA_DEMO_STAFF_LOGINS,
    KERALA_STOCK_SKUS,
    KERALA_SUPPLIER_NAME,
    KERALA_TABLE_CODES,
    MENU_ITEM_SEED_IMAGES,
    REMOVED_KERALA_MENU_SLUGS,
    ensure_menu_item_seed_image,
)
from apps.core.models import Tenant, User
from apps.core.tax_services import seed_tax_profiles
from apps.inventory.models import StockItem, Supplier
from apps.inventory.services import create_stock_item, create_supplier
from apps.production.models import ProductionRecipeLine
from apps.tables.models import Table
from apps.tables.services import create_table

DEMO_STAFF_PASSWORD = "pass12345"

# Demo seed follows the shop's module switches (plan-modules.md): tables only with Tables,
# stock + recipes only with Stock, the supplier only with Purchasing, the kitchen login only
# with the Kitchen screen.
TABLES_MODULE = "tables.floor"
STOCK_MODULE = "inventory.stock"
PURCHASING_MODULE = "inventory.purchasing"
KDS_MODULE = "orders.kds"

# menu slug → [(stock sku, qty_per_sale)] — sample Production recipes (base size, range =
# the normal amount) for client demos (production-vs-sales.md)
KERALA_RECIPE_LINKS: dict[str, list[tuple[str, str]]] = {
    "puttu-kadala": [("kerala-matta-rice", "0.150"), ("coconut", "0.500")],
    "palappam": [("kerala-matta-rice", "0.080"), ("coconut", "0.250")],
    "idiyappam": [("kerala-matta-rice", "0.100"), ("coconut", "0.200")],
    "dosa": [("kerala-matta-rice", "0.120"), ("coconut-oil", "0.020")],
    "idli-sambar": [("kerala-matta-rice", "0.100"), ("coconut", "0.150")],
    "parippu-vada": [("coconut-oil", "0.030")],
    "uzhunnu-vada": [("coconut-oil", "0.030")],
    "banana-chips": [("coconut-oil", "0.050")],
    "kerala-fish-curry": [
        ("fish", "0.250"),
        ("coconut", "1.000"),
        ("coconut-oil", "0.050"),
    ],
    "beef-fry": [("coconut", "0.500"), ("coconut-oil", "0.080")],
    "chicken-roast": [("chicken", "0.300"), ("coconut-oil", "0.050")],
    "vegetable-stew": [("coconut", "1.000"), ("coconut-oil", "0.030")],
    "chicken-biryani": [
        ("chicken", "0.250"),
        ("kerala-matta-rice", "0.200"),
        ("coconut-oil", "0.030"),
    ],
    "ghee-rice": [("kerala-matta-rice", "0.200"), ("coconut-oil", "0.040")],
    "kerala-meals": [
        ("kerala-matta-rice", "0.250"),
        ("coconut", "0.500"),
        ("coconut-oil", "0.030"),
    ],
    "tender-coconut": [("coconut", "1.000")],
    "ada-pradhaman": [("coconut", "1.000"), ("coconut-oil", "0.020")],
}


def _ensure_stock(
    tenant: Tenant,
    branch,
    *,
    name: str,
    unit: str,
    qty: str,
    reorder: str,
    cost: str,
) -> tuple[StockItem, bool]:
    sku = slugify(name)
    existing = StockItem.objects.filter(tenant=tenant, branch=branch, sku=sku).first()
    if existing is not None:
        if not existing.is_active:
            existing.is_active = True
            existing.save(update_fields=["is_active", "updated_at"])
        return existing, False
    item = create_stock_item(
        tenant=tenant,
        branch=branch,
        name=name,
        sku=sku,
        unit=unit,
        qty_on_hand=Decimal(qty),
        reorder_level=Decimal(reorder),
        cost_per_unit=Decimal(cost),
    )
    return item, True


def _seed_recipes(tenant: Tenant, stock_by_sku: dict[str, StockItem]) -> int:
    linked = 0
    for menu_slug, comps in KERALA_RECIPE_LINKS.items():
        menu_item = MenuItem.objects.filter(tenant=tenant, slug=menu_slug).first()
        if menu_item is None:
            continue
        for stock_sku, qty in comps:
            stock = stock_by_sku.get(stock_sku)
            if stock is None:
                continue
            q = Decimal(qty)
            ProductionRecipeLine.objects.update_or_create(
                tenant=tenant,
                menu_item=menu_item,
                variant=None,
                stock_item=stock,
                defaults={"qty_min": q, "qty_normal": q, "qty_max": q},
            )
            linked += 1
    return linked


def _category(tenant: Tenant, name: str, sort_order: int) -> Category:
    slug = slugify(name)
    obj = Category.objects.filter(tenant=tenant, slug=slug).first()
    if obj is None:
        obj = create_category(
            tenant=tenant, name=name, slug=slug, sort_order=sort_order
        )
    else:
        changed = False
        if not obj.is_active:
            obj.is_active = True
            changed = True
        if obj.sort_order != sort_order:
            obj.sort_order = sort_order
            changed = True
        if obj.name != name:
            obj.name = name
            changed = True
        if changed:
            obj.save(update_fields=["is_active", "sort_order", "name", "updated_at"])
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
    else:
        item.category = category
        item.name = name
        item.base_price = Decimal(price)
        item.is_veg = veg
        item.sort_order = sort_order
        item.description = description
        item.is_active = True
        item.save(
            update_fields=[
                "category",
                "name",
                "base_price",
                "is_veg",
                "sort_order",
                "description",
                "is_active",
                "updated_at",
            ]
        )
    if variants:
        for i, (vname, vprice) in enumerate(variants):
            existing = item.variants.filter(name=vname).first()
            if existing is None:
                add_variant(
                    tenant=tenant,
                    item=item,
                    name=vname,
                    price=Decimal(vprice),
                    sort_order=i + 1,
                )
            else:
                existing.price = Decimal(vprice)
                existing.sort_order = i + 1
                existing.is_active = True
                existing.save(
                    update_fields=["price", "sort_order", "is_active", "updated_at"]
                )
    ensure_menu_item_seed_image(item)
    return item


def _deactivate_removed_menu_items(tenant: Tenant) -> int:
    return (
        MenuItem.objects.for_tenant(tenant)
        .filter(slug__in=REMOVED_KERALA_MENU_SLUGS, is_active=True)
        .update(is_active=False, short_code="")  # a removed item releases its code
    )


def seed_kerala_cafe(tenant: Tenant, *, all_modules: bool = False) -> dict:
    """Fill a shop so POS / Admin / KDS show a realistic Kerala cafe. Idempotent. Seeds
    only what the shop's switches show (see the module constants above); ``all_modules``
    (Superadmin full demo, ops-admin.md § Full demo) seeds every part whatever the switches."""
    branch = ensure_default_branch(tenant=tenant)
    seed_tax_profiles(tenant)
    seed_tables = all_modules or tenant.has_feature(TABLES_MODULE)
    seed_stock = all_modules or tenant.has_feature(STOCK_MODULE)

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
    if not seed_tables:
        tables_spec = []
    tables_added = 0
    for i, (code, name, cap) in enumerate(tables_spec):
        existing = Table.objects.for_tenant(tenant).filter(code=code).first()
        if existing is not None:
            if not existing.is_active or existing.name != name or existing.capacity != cap:
                existing.is_active = True
                existing.name = name
                existing.capacity = cap
                existing.sort_order = i
                existing.save(
                    update_fields=[
                        "is_active",
                        "name",
                        "capacity",
                        "sort_order",
                        "updated_at",
                    ]
                )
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

    # Prices / portion names are sample sell values for client demos.
    breakfast_items = [
        (
            "Puttu & Kadala",
            "90.00",
            True,
            "Steamed rice puttu with kadala curry — sample breakfast plate",
            [("Single", "90.00"), ("Double", "160.00")],
        ),
        (
            "Palappam",
            "25.00",
            True,
            "Lacy fermented rice appam — pair with stew at service",
            [("Plain", "25.00"), ("With stew", "60.00"), ("Egg appam", "45.00")],
        ),
        (
            "Idiyappam",
            "40.00",
            True,
            "String hoppers — soft rice nests",
            [("Plain", "40.00"), ("With stew", "70.00")],
        ),
        (
            "Dosa",
            "70.00",
            True,
            "Crisp dosa with sambar & coconut chutney",
            [("Plain", "70.00"), ("Masala", "90.00")],
        ),
        (
            "Idli sambar",
            "50.00",
            True,
            "Soft idli with sambar & chutney",
            [("2 pcs", "50.00"), ("4 pcs", "90.00")],
        ),
    ]
    for i, (name, price, veg, desc, variants) in enumerate(breakfast_items, start=1):
        _item(
            tenant,
            breakfast,
            name,
            price,
            veg=veg,
            sort_order=i,
            description=desc,
            variants=variants,
        )

    snacks = [
        (
            "Parippu vada",
            "18.00",
            True,
            "Crispy dal vada — tea-time snack",
            [("1 pc", "18.00"), ("2 pcs", "30.00")],
        ),
        (
            "Uzhunnu vada",
            "18.00",
            True,
            "Medu vada with coconut chutney",
            [("1 pc", "18.00"), ("2 pcs", "30.00")],
        ),
        (
            "Banana chips",
            "40.00",
            True,
            "Kerala banana chips — packet / plate",
            [("Small", "40.00"), ("Large", "70.00")],
        ),
    ]
    for i, (name, price, veg, desc, variants) in enumerate(snacks, start=1):
        _item(
            tenant,
            starters,
            name,
            price,
            veg=veg,
            sort_order=i,
            description=desc,
            variants=variants,
        )

    _item(
        tenant,
        mains,
        "Kerala fish curry",
        "220.00",
        veg=False,
        sort_order=1,
        description="Coconut fish curry — sample non-veg main",
        variants=[("Half", "140.00"), ("Full", "220.00")],
    )
    _item(
        tenant,
        mains,
        "Beef fry",
        "240.00",
        veg=False,
        sort_order=2,
        description="Kerala-style beef roast with coconut & pepper",
        variants=[("Half", "150.00"), ("Full", "240.00")],
    )
    _item(
        tenant,
        mains,
        "Chicken roast",
        "210.00",
        veg=False,
        sort_order=3,
        description="Pepper chicken roast",
        variants=[("Half", "130.00"), ("Full", "210.00")],
    )
    _item(
        tenant,
        mains,
        "Vegetable stew",
        "140.00",
        veg=True,
        sort_order=4,
        description="Mild coconut-milk veg stew — pairs with appam / puttu",
        variants=[("Bowl", "140.00"), ("Family", "240.00")],
    )
    _item(
        tenant,
        mains,
        "Chicken Biryani",
        "220.00",
        veg=False,
        sort_order=5,
        description="Malabar chicken biryani with raita",
        variants=[("Half", "140.00"), ("Full", "220.00")],
    )

    rice_items = [
        (
            "Ghee rice",
            "90.00",
            True,
            "Neychoru — fragrant ghee rice",
            [("Half", "60.00"), ("Full", "90.00")],
        ),
        (
            "Kerala meals",
            "160.00",
            True,
            "Veg meals / sadya-style plate — rice + sides",
            [("Mini", "120.00"), ("Full", "160.00")],
        ),
    ]
    for i, (name, price, veg, desc, variants) in enumerate(rice_items, start=1):
        _item(
            tenant,
            rice,
            name,
            price,
            veg=veg,
            sort_order=i,
            description=desc,
            variants=variants,
        )

    drink_items = [
        (
            "Lime soda",
            "40.00",
            True,
            "Fresh lime soda — sweet / salt / mixed at counter",
            [("Regular", "40.00"), ("Large", "55.00")],
        ),
        (
            "Tender coconut",
            "50.00",
            True,
            "Karikku — chilled tender coconut water",
            [("One", "50.00")],
        ),
    ]
    for i, (name, price, veg, desc, variants) in enumerate(drink_items, start=1):
        _item(
            tenant,
            drinks,
            name,
            price,
            veg=veg,
            sort_order=i,
            description=desc,
            variants=variants,
        )

    _item(
        tenant,
        sweets,
        "Ada pradhaman",
        "80.00",
        veg=True,
        sort_order=1,
        description="Jaggery coconut payasam — festival dessert sample",
        variants=[("Cup", "80.00"), ("Bowl", "120.00")],
    )

    removed = _deactivate_removed_menu_items(tenant)

    stock_spec = [
        ("Kerala matta rice", "kg", "50", "10", "45.00"),
        ("Coconut oil", "L", "20", "4", "180.00"),
        ("Chicken", "kg", "15", "5", "220.00"),
        ("Fish", "kg", "10", "3", "280.00"),
        ("Tea dust", "kg", "5", "1", "420.00"),
        ("Coconut", "pcs", "80", "20", "25.00"),
    ]
    if not seed_stock:
        stock_spec = []
    stock_by_sku: dict[str, StockItem] = {}
    stock_added = 0
    for name, unit, qty, reorder, cost in stock_spec:
        item, created = _ensure_stock(
            tenant,
            branch,
            name=name,
            unit=unit,
            qty=qty,
            reorder=reorder,
            cost=cost,
        )
        stock_by_sku[item.sku] = item
        if created:
            stock_added += 1

    recipes_linked = _seed_recipes(tenant, stock_by_sku)

    if all_modules or tenant.has_feature(PURCHASING_MODULE):
        supplier = Supplier.objects.for_tenant(tenant).filter(name=KERALA_SUPPLIER_NAME).first()
        if supplier is None:
            if not Supplier.objects.for_tenant(tenant).exists():
                create_supplier(
                    tenant=tenant,
                    name=KERALA_SUPPLIER_NAME,
                    phone="9876543210",
                    address="Valiyangadi, Kozhikode",
                )
        elif not supplier.is_active:
            supplier.is_active = True
            supplier.save(update_fields=["is_active", "updated_at"])

    staff_rows = []
    for role, prefix in (
        (User.Role.CASHIER, "cashier"),
        (User.Role.KITCHEN, "kitchen"),
        (User.Role.WAITER, "waiter"),
    ):
        if role == User.Role.KITCHEN and not (all_modules or tenant.has_feature(KDS_MODULE)):
            continue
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
        else:
            if not user.is_active or user.role != role:
                user.is_active = True
                user.role = role
                user.save(update_fields=["is_active", "role"])
        staff_rows.append(
            {
                "username": prefix,
                "email": email,
                "password": DEMO_STAFF_PASSWORD,
                "role": role,
            }
        )

    menu_count = (
        MenuItem.objects.for_tenant(tenant)
        .filter(slug__in=MENU_ITEM_SEED_IMAGES, is_active=True)
        .count()
    )
    variant_count = (
        MenuItemVariant.objects.for_tenant(tenant)
        .filter(item__slug__in=MENU_ITEM_SEED_IMAGES, is_active=True)
        .count()
    )
    recipe_count = (
        ProductionRecipeLine.objects.for_tenant(tenant)
        .filter(menu_item__slug__in=MENU_ITEM_SEED_IMAGES)
        .count()
    )

    return {
        "tables_added": tables_added,
        "menu_items": menu_count,
        "menu_variants": variant_count,
        "categories": Category.objects.for_tenant(tenant)
        .filter(slug__in=KERALA_CATEGORY_SLUGS, is_active=True)
        .count(),
        "menu_items_removed": removed,
        "stock_added": stock_added,
        "stock_items": len(stock_by_sku),
        "recipes_linked": recipes_linked,
        "recipe_components": recipe_count,
        "staff": staff_rows,
    }


def clear_kerala_cafe(tenant: Tenant, *, keep_tables: bool = False) -> dict:
    """Soft-clear Kerala demo pack (menu, categories, tables, stock, supplier, demo staff).

    Owner account, branches, tax profiles, and real orders are left intact.
    Menu items are deactivated (not deleted) because order lines PROTECT them. Their recipe
    links stay (the Recipes tab hides links of removed items), so Load demo brings them back.
    ``keep_tables``: leave T1–T8 active (a real shop may already seat guests on them).
    """
    from apps.core.authentication import revoke_all_tokens

    items = (
        MenuItem.objects.for_tenant(tenant)
        .filter(slug__in=ALL_KERALA_MENU_SLUGS, is_active=True)
        .update(is_active=False, short_code="")  # a removed item releases its code
    )
    variants = (
        MenuItemVariant.objects.for_tenant(tenant)
        .filter(item__slug__in=ALL_KERALA_MENU_SLUGS, is_active=True)
        .update(is_active=False)
    )
    categories = (
        Category.objects.for_tenant(tenant)
        .filter(slug__in=KERALA_CATEGORY_SLUGS, is_active=True)
        .update(is_active=False)
    )
    tables = (
        0
        if keep_tables
        else Table.objects.for_tenant(tenant)
        .filter(code__in=KERALA_TABLE_CODES, is_active=True)
        .update(is_active=False)
    )
    stock = (
        StockItem.objects.filter(tenant=tenant, sku__in=KERALA_STOCK_SKUS, is_active=True)
        .update(is_active=False)
    )
    suppliers = (
        Supplier.objects.for_tenant(tenant)
        .filter(name=KERALA_SUPPLIER_NAME, is_active=True)
        .update(is_active=False)
    )
    demo_staff = list(
        User.objects.filter(
            tenant=tenant,
            login_name__in=KERALA_DEMO_STAFF_LOGINS,
            is_active=True,
        ).exclude(role=User.Role.OWNER)
    )
    User.objects.filter(pk__in=[u.pk for u in demo_staff]).update(is_active=False)
    for user in demo_staff:
        revoke_all_tokens(user)  # ``update`` skips User.save, which would sign them out
    return {
        "menu_items": items,
        "menu_variants": variants,
        "categories": categories,
        "tables": tables,
        "stock_items": stock,
        "suppliers": suppliers,
        "staff": len(demo_staff),
    }


# --- demo modifiers (bootstrap_pos_demo only — not every trial shop) -------------------

DEMO_MODIFIER_GROUPS: list[dict] = [
    {
        "name": "Spice level",
        "min_select": 1,
        "max_select": 1,
        "sort_order": 1,
        "options": [("Mild spice", "0.00"), ("Medium spice", "0.00"), ("Extra spicy", "0.00")],
    },
    {
        "name": "Add-ons",
        "min_select": 0,
        "max_select": 3,
        "sort_order": 2,
        "options": [("Extra cheese", "20.00"), ("Egg", "15.00"), ("Extra chutney", "0.00")],
    },
]
# menu slug → group names (link order). Multi-size items only, so the e2e smoke's
# single-size pick is never blocked by a required group.
DEMO_MODIFIER_LINKS: dict[str, list[str]] = {
    "dosa": ["Spice level", "Add-ons"],
    "idli-sambar": ["Add-ons"],
    "chicken-roast": ["Spice level"],
    "beef-fry": ["Spice level"],
}


def seed_demo_modifiers(tenant: Tenant) -> dict:
    """Idempotent: creates the demo groups/options/links that are missing. Groups or
    options the shop already has (even edited or deactivated) are left as they are."""
    from apps.catalog.models import (
        MODIFIER_MAX_GROUPS_PER_ITEM,
        MenuItemModifierGroup,
        ModifierGroup,
        ModifierOption,
    )
    from apps.catalog.modifier_services import create_modifier_group

    groups_added = options_added = links_added = 0
    by_name: dict[str, ModifierGroup] = {}
    for spec in DEMO_MODIFIER_GROUPS:
        group = ModifierGroup.objects.for_tenant(tenant).filter(name__iexact=spec["name"]).first()
        if group is None:
            group = create_modifier_group(
                tenant=tenant,
                name=spec["name"],
                min_select=spec["min_select"],
                max_select=spec["max_select"],
                sort_order=spec["sort_order"],
                options=[
                    {"name": n, "price": p, "sort_order": i}
                    for i, (n, p) in enumerate(spec["options"])
                ],
            )
            groups_added += 1
            options_added += len(spec["options"])
        elif group.is_active:
            for i, (n, p) in enumerate(spec["options"]):
                if not ModifierOption.objects.for_tenant(tenant).filter(
                    group=group, name__iexact=n
                ).exists():
                    ModifierOption.objects.create(
                        tenant=tenant, group=group, name=n, price=Decimal(p), sort_order=i
                    )
                    options_added += 1
        by_name[spec["name"]] = group

    for slug, names in DEMO_MODIFIER_LINKS.items():
        item = MenuItem.objects.for_tenant(tenant).filter(slug=slug).first()
        if item is None:
            continue
        links = MenuItemModifierGroup.objects.for_tenant(tenant).filter(item=item)
        linked = set(links.values_list("group_id", flat=True))
        next_pos = links.count()
        for name in names:
            group = by_name.get(name)
            if group is None or group.id in linked or next_pos >= MODIFIER_MAX_GROUPS_PER_ITEM:
                continue
            MenuItemModifierGroup.objects.create(
                tenant=tenant, item=item, group=group, sort_order=next_pos
            )
            next_pos += 1
            links_added += 1
    return {
        "modifier_groups_added": groups_added,
        "modifier_options_added": options_added,
        "modifier_links_added": links_added,
    }


# --- demo kitchen notes (kitchen-notes.md § Demo seed; bootstrap_pos_demo only) --------

# (text, category slugs) — [] = offered on every item.
DEMO_KITCHEN_NOTES: list[tuple[str, list[str]]] = [
    ("Less spicy", []),
    ("Extra spicy", []),
    ("No onion", []),
    ("No coconut", []),
    ("Parcel", []),
    ("No ice", ["beverages", "desserts"]),
    ("Less sugar", ["beverages", "desserts"]),
]


def _demo_note_categories(tenant: Tenant, keys: list[str]) -> list:
    """Categories by slug, falling back to a case-insensitive name match (a shop that
    renamed "Beverages" keeps its slug; a hand-made "Desserts" may have another slug).
    Keys that match nothing are skipped."""
    found = []
    for key in keys:
        cat = (
            Category.objects.for_tenant(tenant).filter(slug=slugify(key)).first()
            or Category.objects.for_tenant(tenant).filter(name__iexact=key).first()
        )
        if cat is not None and cat not in found:
            found.append(cat)
    return found


def seed_demo_kitchen_notes(tenant: Tenant) -> dict:
    """Idempotent: creates the demo presets that are missing. Presets the shop already has
    (same text, any case — even edited, re-scoped or removed) are left as they are."""
    from apps.catalog.kitchen_note_services import KitchenNoteError, create_kitchen_note
    from apps.catalog.models import KITCHEN_NOTE_MAX_ACTIVE, KitchenNote

    added = 0
    for i, (text, keys) in enumerate(DEMO_KITCHEN_NOTES):
        if KitchenNote.objects.for_tenant(tenant).filter(text__iexact=text).exists():
            continue
        if (
            KitchenNote.objects.for_tenant(tenant).filter(is_active=True).count()
            >= KITCHEN_NOTE_MAX_ACTIVE
        ):
            break
        categories = _demo_note_categories(tenant, keys)
        if keys and not categories:
            continue  # scoped preset without its categories would show on every item
        try:
            create_kitchen_note(
                tenant=tenant,
                text=text,
                category_ids=[c.id for c in categories],
                sort_order=i,
            )
        except KitchenNoteError:
            continue
        added += 1
    return {"kitchen_notes_added": added}



# --- demo packing charges (packing-charge.md; bootstrap_pos_demo only) ------------------

# menu slug → per-unit packing charge (₹). The shop switch (packing_charge_enabled) stays off.
DEMO_PACKING_CHARGES: dict[str, str] = {
    "chicken-biryani": "10.00",
    "kerala-fish-curry": "5.00",
    "vegetable-stew": "5.00",
    "chicken-roast": "5.00",
    "beef-fry": "5.00",
}


def seed_demo_packing_charges(tenant: Tenant) -> dict:
    """Idempotent: sets the demo per-item packing charge on items that still have none.
    Items the shop already priced (any non-zero charge) are left as they are."""
    from django.utils import timezone

    set_count = 0
    for slug, amount in DEMO_PACKING_CHARGES.items():
        set_count += (
            MenuItem.objects.for_tenant(tenant)
            .filter(slug=slug, packing_charge=0)
            .update(packing_charge=Decimal(amount), updated_at=timezone.now())
        )
    return {"packing_charges_set": set_count}
