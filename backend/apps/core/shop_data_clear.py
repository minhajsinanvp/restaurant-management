"""Superadmin: soft-clear a shop's data module by module, and restore it
(ops-admin.md § Clear shop data).

A clear only switches rows off (``is_active=False``), like the shop admin's own Remove.
The ``ShopDataClear`` row keeps the ids it hid, the quick codes it released and the recipe
links it took off with the stock, so restore puts back exactly those. Bills, orders and
every other record stay untouched.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from django.db import models, transaction
from django.utils import timezone

from apps.catalog.models import (
    KITCHEN_NOTE_MAX_ACTIVE,
    Category,
    KitchenNote,
    MenuItem,
    ModifierGroup,
)
from apps.core.models import Branch, ShopDataClear, TaxProfile, Tenant, User
from apps.inventory.models import RecipeComponent, StockItem, Supplier
from apps.tables.models import Table

HISTORY_LIMIT = 10

TABLES_IN_USE = "tables_in_use"
ALREADY_RESTORED = "already_restored"


class ShopDataClearBlocked(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _active(model: type[models.Model], tenant: Tenant) -> models.QuerySet:
    return model._default_manager.filter(tenant=tenant, is_active=True)


def _staff(tenant: Tenant) -> models.QuerySet:
    return (
        _active(User, tenant).exclude(role=User.Role.OWNER).exclude(is_superuser=True)
    )


def _tax_rates(tenant: Tenant) -> models.QuerySet:
    in_use = (
        _active(MenuItem, tenant).exclude(tax_profile=None).values("tax_profile_id")
    )
    return _active(TaxProfile, tenant).filter(is_default=False).exclude(pk__in=in_use)


@dataclass(frozen=True)
class Part:
    one: str
    many: str
    rows: Callable[[Tenant], models.QuerySet]

    def words(self, n: int) -> str:
        return f"{n} {self.one if n == 1 else self.many}"


@dataclass(frozen=True)
class Module:
    key: str
    label: str
    hint: str
    parts: tuple[Part, ...]


# Run order matters: ``menu`` before ``tax_rates`` frees the rates only hidden items used.
MODULES: tuple[Module, ...] = (
    Module(
        "menu",
        "Menu",
        "Sizes and recipes stay on the hidden items.",
        (
            Part("category", "categories", lambda t: _active(Category, t)),
            Part("menu item", "menu items", lambda t: _active(MenuItem, t)),
        ),
    ),
    Module(
        "addons",
        "Add-ons",
        "Options stay inside each group.",
        (Part("add-on group", "add-on groups", lambda t: _active(ModifierGroup, t)),),
    ),
    Module(
        "kitchen_notes",
        "Kitchen notes",
        "Preset notes like “Less spicy”.",
        (Part("kitchen note", "kitchen notes", lambda t: _active(KitchenNote, t)),),
    ),
    Module(
        "tables",
        "Tables",
        "Not allowed while a table has an open ticket.",
        (Part("table", "tables", lambda t: _active(Table, t)),),
    ),
    Module(
        "stock",
        "Stock items",
        "Their recipe links are set aside and come back on restore.",
        (Part("stock item", "stock items", lambda t: _active(StockItem, t)),),
    ),
    Module(
        "suppliers",
        "Suppliers",
        "Purchase orders stay.",
        (Part("supplier", "suppliers", lambda t: _active(Supplier, t)),),
    ),
    Module(
        "staff",
        "Staff logins",
        "Everyone except the owner. They are signed out on every device.",
        (Part("staff login", "staff logins", _staff),),
    ),
    Module(
        "branches",
        "Branches",
        "The main branch always stays.",
        (
            Part(
                "branch",
                "branches",
                lambda t: _active(Branch, t).filter(is_default=False),
            ),
        ),
    ),
    Module(
        "tax_rates",
        "Tax rates",
        "The default rate and any rate a menu item still uses stay.",
        (Part("tax rate", "tax rates", _tax_rates),),
    ),
)
MODULE_KEYS = tuple(m.key for m in MODULES)
_BY_KEY = {m.key: m for m in MODULES}


def _has_updated_at(model: type[models.Model]) -> bool:
    return any(f.name == "updated_at" for f in model._meta.concrete_fields)


def open_table_tickets(tenant: Tenant) -> int:
    from apps.tables.services import active_orders_on_tables

    table_ids = list(Table.objects.filter(tenant=tenant).values_list("pk", flat=True))
    if not table_ids:
        return 0
    return active_orders_on_tables(tenant, table_ids).distinct().count()


def clean_modules(raw) -> list[str]:
    """Known module keys in run order. Raises ``ValueError``."""
    if not isinstance(raw, list | tuple) or not raw:
        raise ValueError("Pick at least one module to clear")
    wanted = {str(k).strip() for k in raw}
    unknown = sorted(wanted - set(MODULE_KEYS))
    if unknown:
        raise ValueError(f"Unknown module: {', '.join(unknown)}")
    return [k for k in MODULE_KEYS if k in wanted]


# --- clear --------------------------------------------------------------------------


def _hide(record: ShopDataClear, tenant: Tenant, qs: models.QuerySet) -> int:
    from apps.core.authentication import revoke_all_tokens

    model = qs.model
    ids = list(qs.values_list("pk", flat=True))
    if not ids:
        return 0
    rows = model._default_manager.filter(tenant=tenant, pk__in=ids)
    changes: dict = {"is_active": False}
    if model is MenuItem:
        # A removed item releases its quick code (quick-bill.md § Short codes); keep it for restore.
        record.short_codes.update(
            {str(pk): code for pk, code in rows.exclude(short_code="").values_list("pk", "short_code")}
        )
        changes["short_code"] = ""
    elif model is Table:
        rows.exclude(status=Table.Status.BLOCKED).update(status=Table.Status.FREE)
    elif model is StockItem:
        # A hidden stock item would still gate sales of the items whose recipe uses it.
        links = RecipeComponent.objects.filter(tenant=tenant, stock_item_id__in=ids)
        record.recipes.extend(
            {
                "menu_item_id": str(menu_item_id),
                "stock_item_id": str(stock_item_id),
                "qty_per_sale": str(qty),
            }
            for menu_item_id, stock_item_id, qty in links.values_list(
                "menu_item_id", "stock_item_id", "qty_per_sale"
            )
        )
        links.delete()
    if _has_updated_at(model):
        changes["updated_at"] = timezone.now()
    rows.update(**changes)
    if model is User:
        for user in User.objects.filter(pk__in=ids):
            revoke_all_tokens(user)  # ``update`` skips User.save, which would do this
    record.rows.setdefault(model._meta.label, []).extend(str(pk) for pk in ids)
    return len(ids)


def clear_shop_data(
    tenant: Tenant,
    *,
    modules,
    confirm_slug: str,
    actor: User | None,
    request_id: str = "",
) -> ShopDataClear:
    """Hide the chosen modules' rows. Raises ``ValueError`` or ``ShopDataClearBlocked``.
    Audited ``tenant.data.clear``."""
    from apps.audit.services import record_audit

    wanted = clean_modules(modules)
    if (confirm_slug or "").strip().lower() != tenant.slug:
        raise ValueError("Type the shop code exactly to confirm")

    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        if "tables" in wanted and (busy := open_table_tickets(tenant)):
            raise ShopDataClearBlocked(
                TABLES_IN_USE,
                f"{busy} table ticket{'s are' if busy != 1 else ' is'} still open. "
                "Bill or cancel them first, or untick Tables.",
            )
        record = ShopDataClear(
            tenant=tenant, modules=wanted, rows={}, short_codes={}, recipes=[], cleared_by=actor
        )
        for key in wanted:
            record.counts[key] = sum(
                _hide(record, tenant, part.rows(tenant)) for part in _BY_KEY[key].parts
            )
        record.save()
        record_audit(
            action="tenant.data.clear",
            tenant=tenant,
            actor=actor,
            object_type="ShopDataClear",
            object_id=str(record.pk),
            request_id=request_id,
            payload={
                "modules": wanted,
                "counts": record.counts,
                "recipe_links_set_aside": len(record.recipes),
            },
        )
    return record


# --- restore ------------------------------------------------------------------------


def _restore_short_codes(
    record: ShopDataClear, tenant: Tenant, restored: set[str], notes: list[str]
) -> None:
    for item_id, code in record.short_codes.items():
        if item_id not in restored:
            continue
        holder = MenuItem.objects.filter(tenant=tenant, short_code=code).first()
        if holder is not None:
            item = MenuItem.objects.get(pk=item_id)
            notes.append(f"{item.name} came back without its quick code {code}: {holder.name} uses it now.")
            continue
        MenuItem.objects.filter(pk=item_id).update(short_code=code)


def _restore_recipes(record: ShopDataClear, tenant: Tenant, notes: list[str]) -> None:
    from decimal import Decimal

    skipped = 0
    for link in record.recipes:
        menu_item = MenuItem.objects.filter(tenant=tenant, pk=link["menu_item_id"]).first()
        stock_item = StockItem.objects.filter(tenant=tenant, pk=link["stock_item_id"]).first()
        if menu_item is None or stock_item is None:
            skipped += 1
            continue
        _, created = RecipeComponent.objects.get_or_create(
            tenant=tenant,
            menu_item=menu_item,
            stock_item=stock_item,
            defaults={"qty_per_sale": Decimal(link["qty_per_sale"])},
        )
        if not created:
            skipped += 1  # the owner linked them again meanwhile; their quantity wins
    if skipped:
        notes.append(
            f"{skipped} recipe link{'s' if skipped != 1 else ''} not put back: "
            "the item or stock is gone, or it was linked again."
        )


def _show(
    record: ShopDataClear, tenant: Tenant, model: type[models.Model], notes: list[str]
) -> int:
    ids = record.rows.get(model._meta.label) or []
    qs = model._default_manager.filter(tenant=tenant, pk__in=ids, is_active=False)
    pks = [str(pk) for pk in qs.values_list("pk", flat=True)]
    if model is KitchenNote:
        room = max(0, KITCHEN_NOTE_MAX_ACTIVE - _active(KitchenNote, tenant).count())
        if len(pks) > room:
            notes.append(
                f"{len(pks) - room} kitchen note{'s' if len(pks) - room != 1 else ''} not "
                f"restored: a shop can have {KITCHEN_NOTE_MAX_ACTIVE} active notes."
            )
            pks = [str(pk) for pk in qs.order_by("sort_order", "text").values_list("pk", flat=True)[:room]]
    if pks:
        changes: dict = {"is_active": True}
        if _has_updated_at(model):
            changes["updated_at"] = timezone.now()
        model._default_manager.filter(pk__in=pks).update(**changes)
    if model is MenuItem:
        _restore_short_codes(record, tenant, set(pks), notes)
    elif model is StockItem:
        _restore_recipes(record, tenant, notes)
    return len(pks)


def restore_shop_data(
    tenant: Tenant, clear_id, *, actor: User | None, request_id: str = ""
) -> ShopDataClear:
    """Switch back on what one clear hid. Raises ``ShopDataClear.DoesNotExist`` or
    ``ShopDataClearBlocked``. Audited ``tenant.data.restore``."""
    from apps.audit.services import record_audit

    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        record = ShopDataClear.objects.select_for_update().get(tenant=tenant, pk=clear_id)
        if record.restored_at is not None:
            raise ShopDataClearBlocked(ALREADY_RESTORED, "This clear was already restored.")
        notes: list[str] = []
        counts: dict[str, int] = {}
        for key in MODULE_KEYS:
            if key in record.modules:
                models_in_module = {part.rows(tenant).model for part in _BY_KEY[key].parts}
                counts[key] = sum(
                    _show(record, tenant, model, notes)
                    for model in sorted(models_in_module, key=lambda m: m._meta.label)
                )
        record.restored_at = timezone.now()
        record.restored_by = actor
        record.restore_counts = counts
        record.restore_notes = notes
        record.save(
            update_fields=[
                "restored_at", "restored_by", "restore_counts", "restore_notes", "updated_at"
            ]
        )
        record_audit(
            action="tenant.data.restore",
            tenant=tenant,
            actor=actor,
            object_type="ShopDataClear",
            object_id=str(record.pk),
            request_id=request_id,
            payload={"modules": record.modules, "counts": counts, "notes": notes},
        )
    return record


# --- read ---------------------------------------------------------------------------


def _who(user: User | None) -> str | None:
    if user is None:
        return None
    return user.login_name or user.email or None


def clear_payload(record: ShopDataClear) -> dict:
    return {
        "id": str(record.pk),
        "modules": record.modules,
        "counts": record.counts,
        "created_at": record.created_at.isoformat(),
        "cleared_by": _who(record.cleared_by),
        "restored_at": record.restored_at.isoformat() if record.restored_at else None,
        "restored_by": _who(record.restored_by),
        "restore_counts": record.restore_counts,
        "restore_notes": record.restore_notes,
    }


def clear_overview(tenant: Tenant) -> dict:
    modules = []
    for module in MODULES:
        counted = [(part, part.rows(tenant).count()) for part in module.parts]
        modules.append(
            {
                "key": module.key,
                "label": module.label,
                "hint": module.hint,
                "count": sum(n for _, n in counted),
                "summary": " · ".join(part.words(n) for part, n in counted),
            }
        )
    history = (
        ShopDataClear.objects.filter(tenant=tenant)
        .select_related("cleared_by", "restored_by")
        .order_by("-created_at")[:HISTORY_LIMIT]
    )
    return {
        "modules": modules,
        "open_table_tickets": open_table_tickets(tenant),
        "history": [clear_payload(r) for r in history],
    }
