"""Modifier groups / options write logic + order-line selection — docs/v2/types/modifiers.md.

Every function takes the ``tenant`` and refuses rows of another tenant. Delete is soft
(``is_active=False``); re-adding the same name (case-insensitive) reactivates the row.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable

from django.db import IntegrityError, transaction

from apps.catalog.models import (
    MODIFIER_MAX_GROUPS_PER_ITEM,
    MODIFIER_MAX_OPTIONS_PER_GROUP,
    MODIFIER_MAX_SELECT,
    MODIFIER_NAME_MAX,
    MenuItem,
    MenuItemModifierGroup,
    ModifierGroup,
    ModifierOption,
)
from apps.core.models import Tenant

ZERO = Decimal("0.00")


class ModifierError(ValueError):
    """Invalid modifier group / option / link write (400 ``validation_error``)."""


class ModifierSelectionError(ValueError):
    """``modifier_option_ids`` on an order line failed validation (400 ``validation_error``)."""


# --- helpers ---------------------------------------------------------------------------


def _clean_name(value: Any, *, what: str) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise ModifierError(f"{what} name is required")
    if len(name) > MODIFIER_NAME_MAX:
        raise ModifierError(f"{what} name must be {MODIFIER_NAME_MAX} characters or fewer")
    return name


def _clean_price(value: Any) -> Decimal:
    try:
        price = Decimal(str(value if value not in (None, "") else "0"))
    except Exception as exc:  # decimal.InvalidOperation
        raise ModifierError("Option price must be a number") from exc
    if not price.is_finite():
        raise ModifierError("Option price must be a number")
    if price < 0:
        raise ModifierError("Option price can't be negative")
    return price.quantize(Decimal("0.01"))


def _check_select_range(min_select: int, max_select: int) -> None:
    if max_select < 1:
        raise ModifierError("max_select must be at least 1")
    if max_select > MODIFIER_MAX_SELECT:
        raise ModifierError(f"max_select can be at most {MODIFIER_MAX_SELECT}")
    if min_select < 0:
        raise ModifierError("min_select can't be negative")
    if min_select > max_select:
        raise ModifierError("min_select can't be more than max_select")


def _active_option_count(group: ModifierGroup) -> int:
    return ModifierOption.objects.filter(group=group, is_active=True).count()


def _check_min_vs_options(group: ModifierGroup, active_options: int | None = None) -> None:
    """A group's ``min_select`` can't exceed its number of active options."""
    if not group.is_active:
        return
    count = _active_option_count(group) if active_options is None else active_options
    if group.min_select > count:
        raise ModifierError(
            f"{group.name} needs at least {group.min_select} active option"
            f"{'' if group.min_select == 1 else 's'} (has {count})"
        )


def _own_group(tenant: Tenant, group: ModifierGroup) -> None:
    if group.tenant_id != tenant.id:
        raise ModifierError("Modifier group belongs to another tenant")


# --- groups ----------------------------------------------------------------------------


@transaction.atomic
def create_modifier_group(
    *,
    tenant: Tenant,
    name: str,
    min_select: int = 0,
    max_select: int = 1,
    sort_order: int = 0,
    options: Iterable[dict] | None = None,
) -> ModifierGroup:
    """Create a group (with optional inline options). An inactive group of the same name
    is reactivated with these settings instead (``group.reactivated = True``)."""
    name = _clean_name(name, what="Group")
    _check_select_range(min_select, max_select)
    options = list(options or [])
    if len(options) > MODIFIER_MAX_OPTIONS_PER_GROUP:
        raise ModifierError(f"A group can have at most {MODIFIER_MAX_OPTIONS_PER_GROUP} options")
    seen: set[str] = set()
    cleaned: list[tuple[str, Decimal, int]] = []
    for i, opt in enumerate(options):
        opt_name = _clean_name(opt.get("name"), what="Option")
        if opt_name.lower() in seen:
            raise ModifierError(f"Option {opt_name} is listed twice")
        seen.add(opt_name.lower())
        cleaned.append((opt_name, _clean_price(opt.get("price")), int(opt.get("sort_order", i) or 0)))

    existing = (
        ModifierGroup.objects.for_tenant(tenant)
        .select_for_update()
        .filter(name__iexact=name)
        .first()
    )
    if existing is not None and existing.is_active:
        raise ModifierError(f"A modifier group named {existing.name} already exists")
    if existing is not None:
        group = existing
        group.name = name
        group.min_select = min_select
        group.max_select = max_select
        group.sort_order = sort_order
        group.is_active = True
        group.save(
            update_fields=["name", "min_select", "max_select", "sort_order", "is_active", "updated_at"]
        )
        group.reactivated = True
        if cleaned:
            # Re-added with an option list: that list becomes the active set.
            keep = {n.lower() for n, _, _ in cleaned}
            for opt in ModifierOption.objects.for_tenant(tenant).filter(group=group, is_active=True):
                if opt.name.lower() not in keep:
                    opt.is_active = False
                    opt.save(update_fields=["is_active", "updated_at"])
            for opt_name, price, opt_sort in cleaned:
                _upsert_option(
                    tenant=tenant, group=group, name=opt_name, price=price,
                    sort_order=opt_sort, replace_active=True,
                )
    else:
        try:
            with transaction.atomic():
                group = ModifierGroup.objects.create(
                    tenant=tenant,
                    name=name,
                    min_select=min_select,
                    max_select=max_select,
                    sort_order=sort_order,
                )
        except IntegrityError as exc:  # concurrent create of the same name
            raise ModifierError(f"A modifier group named {name} already exists") from exc
        group.reactivated = False
        for opt_name, price, opt_sort in cleaned:
            _upsert_option(tenant=tenant, group=group, name=opt_name, price=price, sort_order=opt_sort)
    _check_min_vs_options(group)
    return group


@transaction.atomic
def update_modifier_group(*, tenant: Tenant, group: ModifierGroup, fields: dict) -> ModifierGroup:
    _own_group(tenant, group)
    group = ModifierGroup.objects.select_for_update().get(pk=group.pk, tenant=tenant)
    update_fields: list[str] = ["updated_at"]
    if "name" in fields:
        name = _clean_name(fields["name"], what="Group")
        clash = (
            ModifierGroup.objects.for_tenant(tenant)
            .filter(name__iexact=name)
            .exclude(pk=group.pk)
            .first()
        )
        if clash is not None:
            raise ModifierError(
                f"A modifier group named {clash.name} already exists"
                + ("" if clash.is_active else " (inactive — re-add it to reactivate)")
            )
        group.name = name
        update_fields.append("name")
    for key in ("min_select", "max_select", "sort_order", "is_active"):
        if key in fields and fields[key] is not None:
            setattr(group, key, fields[key])
            update_fields.append(key)
    _check_select_range(group.min_select, group.max_select)
    _check_min_vs_options(group)
    group.save(update_fields=update_fields)
    return group


def deactivate_modifier_group(*, tenant: Tenant, group: ModifierGroup) -> ModifierGroup:
    """Soft delete. Items keep the link; inactive groups are hidden from the POS."""
    return update_modifier_group(tenant=tenant, group=group, fields={"is_active": False})


# --- options ---------------------------------------------------------------------------


def _upsert_option(
    *,
    tenant: Tenant,
    group: ModifierGroup,
    name: str,
    price: Decimal,
    sort_order: int,
    replace_active: bool = False,
) -> ModifierOption:
    """Create, or reactivate an inactive option of the same name. An active one is a
    clash unless ``replace_active`` (group re-add with a full option list)."""
    existing = (
        ModifierOption.objects.for_tenant(tenant)
        .filter(group=group, name__iexact=name)
        .first()
    )
    if existing is not None and existing.is_active:
        if not replace_active:
            raise ModifierError(f"{group.name} already has an option named {existing.name}")
        existing.name = name
        existing.price = price
        existing.sort_order = sort_order
        existing.save(update_fields=["name", "price", "sort_order", "updated_at"])
        existing.reactivated = False
        return existing
    if _active_option_count(group) >= MODIFIER_MAX_OPTIONS_PER_GROUP:
        raise ModifierError(f"A group can have at most {MODIFIER_MAX_OPTIONS_PER_GROUP} options")
    if existing is not None:
        existing.name = name
        existing.price = price
        existing.sort_order = sort_order
        existing.is_active = True
        existing.save(update_fields=["name", "price", "sort_order", "is_active", "updated_at"])
        existing.reactivated = True
        return existing
    try:
        with transaction.atomic():
            option = ModifierOption.objects.create(
                tenant=tenant, group=group, name=name, price=price, sort_order=sort_order
            )
    except IntegrityError as exc:
        raise ModifierError(f"{group.name} already has an option named {name}") from exc
    option.reactivated = False
    return option


@transaction.atomic
def add_modifier_option(
    *,
    tenant: Tenant,
    group: ModifierGroup,
    name: str,
    price: Any,
    sort_order: int | None = None,
) -> ModifierOption:
    _own_group(tenant, group)
    group = ModifierGroup.objects.select_for_update().get(pk=group.pk, tenant=tenant)
    if sort_order is None:
        last = (
            ModifierOption.objects.filter(group=group, is_active=True)
            .order_by("-sort_order")
            .values_list("sort_order", flat=True)
            .first()
        )
        sort_order = 0 if last is None else last + 1
    return _upsert_option(
        tenant=tenant,
        group=group,
        name=_clean_name(name, what="Option"),
        price=_clean_price(price),
        sort_order=sort_order,
    )


@transaction.atomic
def update_modifier_option(*, tenant: Tenant, option: ModifierOption, fields: dict) -> ModifierOption:
    if option.tenant_id != tenant.id:
        raise ModifierError("Modifier option belongs to another tenant")
    # Lock the group: option count checks (min_select / 30 cap) must not race.
    group = ModifierGroup.objects.select_for_update().get(pk=option.group_id, tenant=tenant)
    option = ModifierOption.objects.get(pk=option.pk, tenant=tenant)
    update_fields: list[str] = ["updated_at"]
    if "name" in fields:
        name = _clean_name(fields["name"], what="Option")
        clash = (
            ModifierOption.objects.for_tenant(tenant)
            .filter(group=group, name__iexact=name)
            .exclude(pk=option.pk)
            .first()
        )
        if clash is not None:
            raise ModifierError(f"{group.name} already has an option named {clash.name}")
        option.name = name
        update_fields.append("name")
    if "price" in fields:
        option.price = _clean_price(fields["price"])
        update_fields.append("price")
    if "sort_order" in fields and fields["sort_order"] is not None:
        option.sort_order = fields["sort_order"]
        update_fields.append("sort_order")
    if "is_active" in fields and fields["is_active"] is not None:
        becoming = bool(fields["is_active"])
        if becoming != option.is_active:
            count = _active_option_count(group)
            if becoming and count >= MODIFIER_MAX_OPTIONS_PER_GROUP:
                raise ModifierError(
                    f"A group can have at most {MODIFIER_MAX_OPTIONS_PER_GROUP} options"
                )
            if not becoming:
                _check_min_vs_options(group, active_options=count - 1)
        option.is_active = becoming
        update_fields.append("is_active")
    option.save(update_fields=update_fields)
    return option


def deactivate_modifier_option(*, tenant: Tenant, option: ModifierOption) -> ModifierOption:
    return update_modifier_option(tenant=tenant, option=option, fields={"is_active": False})


# --- item links ------------------------------------------------------------------------


def item_group_ids(tenant: Tenant, item: MenuItem) -> list[str]:
    """Linked group ids in display order (audit before/after)."""
    return [
        str(gid)
        for gid in MenuItemModifierGroup.objects.for_tenant(tenant)
        .filter(item=item)
        .order_by("sort_order", "created_at")
        .values_list("group_id", flat=True)
    ]


@transaction.atomic
def set_item_modifier_groups(*, tenant: Tenant, item: MenuItem, group_ids: list) -> list[str]:
    """Replace the item's groups; array order = display order. Unknown / other-tenant ids
    and duplicates are rejected. Returns the new ordered group id list."""
    if item.tenant_id != tenant.id:
        raise ModifierError("Item belongs to another tenant")
    ids = [str(g) for g in group_ids]
    if len(set(ids)) != len(ids):
        raise ModifierError("A modifier group is listed twice")
    if len(ids) > MODIFIER_MAX_GROUPS_PER_ITEM:
        raise ModifierError(f"An item can have at most {MODIFIER_MAX_GROUPS_PER_ITEM} modifier groups")
    MenuItem.objects.select_for_update().filter(pk=item.pk, tenant=tenant).first()
    found = {
        str(g.id): g for g in ModifierGroup.objects.for_tenant(tenant).filter(pk__in=ids)
    }
    missing = [g for g in ids if g not in found]
    if missing:
        raise ModifierError("Unknown modifier group id(s): " + ", ".join(missing))
    links = MenuItemModifierGroup.objects.for_tenant(tenant).filter(item=item)
    links.exclude(group_id__in=ids).delete()
    current = {str(link.group_id): link for link in links.filter(group_id__in=ids)}
    for pos, gid in enumerate(ids):
        link = current.get(gid)
        if link is None:
            MenuItemModifierGroup.objects.create(
                tenant=tenant, item=item, group=found[gid], sort_order=pos
            )
        elif link.sort_order != pos:
            link.sort_order = pos
            link.save(update_fields=["sort_order", "updated_at"])
    return ids


# --- order line selection --------------------------------------------------------------


def resolve_line_modifiers(
    *, tenant: Tenant, menu_item: MenuItem, option_ids: Iterable | None
) -> tuple[list[dict], Decimal]:
    """Validate ``modifier_option_ids`` for one order line and return
    ``(snapshot, Σ price)``. Snapshot rows: ``{option_id, group_id, group_name, name,
    price}`` sorted by the item's group link order, then option ``sort_order`` / name.

    Rules (modifiers.md § Ordering): every id is an active option of an active group linked
    to this item (same tenant); no duplicates; per group ``min_select ≤ picked ≤
    max_select``; an item with no groups rejects any id. No offline-replay leniency.
    """
    if menu_item.tenant_id != tenant.id:
        raise ModifierSelectionError("Menu item tenant mismatch")
    ids = [str(x) for x in (option_ids or [])]

    links = list(
        MenuItemModifierGroup.objects.for_tenant(tenant)
        .filter(item=menu_item, group__is_active=True)
        .select_related("group")
        .order_by("sort_order", "created_at")
    )
    groups = {link.group_id: link.group for link in links}
    link_pos = {link.group_id: i for i, link in enumerate(links)}
    options_by_group: dict = {gid: [] for gid in groups}
    for opt in (
        ModifierOption.objects.for_tenant(tenant)
        .filter(group_id__in=list(groups), is_active=True)
        .order_by("sort_order", "name")
    ):
        options_by_group[opt.group_id].append(opt)
    available = {str(o.id): o for opts in options_by_group.values() for o in opts}

    seen: set[str] = set()
    picked: list[ModifierOption] = []
    for oid in ids:
        opt = available.get(oid)
        if opt is None:
            raise ModifierSelectionError(
                _unavailable_message(tenant, menu_item, oid, has_modifiers=bool(available))
            )
        if oid in seen:
            raise ModifierSelectionError(
                f"{opt.name} is picked twice in {groups[opt.group_id].name}"
            )
        seen.add(oid)
        picked.append(opt)

    for gid, group in groups.items():
        if not options_by_group[gid]:
            continue  # hidden from the POS (no active options) — not validated
        count = sum(1 for o in picked if o.group_id == gid)
        if count < group.min_select:
            raise ModifierSelectionError(
                f"Choose {group.name}"
                if group.min_select == 1
                else f"Choose at least {group.min_select} from {group.name}"
            )
        if count > group.max_select:
            raise ModifierSelectionError(f"Pick at most {group.max_select} from {group.name}")

    order_in_group = {
        o.id: i for opts in options_by_group.values() for i, o in enumerate(opts)
    }
    picked.sort(key=lambda o: (link_pos[o.group_id], order_in_group[o.id]))
    snapshot = [
        {
            "option_id": str(o.id),
            "group_id": str(o.group_id),
            "group_name": groups[o.group_id].name,
            "name": o.name,
            "price": f"{o.price:.2f}",
        }
        for o in picked
    ]
    total = sum((o.price for o in picked), ZERO)
    return snapshot, total


def _unavailable_message(
    tenant: Tenant, menu_item: MenuItem, option_id: str, *, has_modifiers: bool
) -> str:
    """Name the option + group when it is ours but inactive or not linked to this item.
    Other-tenant / unknown ids get a generic message (nothing about the other shop)."""
    opt = (
        ModifierOption.objects.for_tenant(tenant)
        .select_related("group")
        .filter(pk=option_id)
        .first()
    )
    if opt is not None and (not opt.is_active or not opt.group.is_active):
        return (
            f"{opt.name} ({opt.group.name}) is no longer available — re-add "
            f"{menu_item.name}"
        )
    if not has_modifiers:
        return f"{menu_item.name} has no modifiers to choose"
    if opt is None:
        return f"A chosen option is not available for {menu_item.name}"
    return f"{opt.name} ({opt.group.name}) is not an option for {menu_item.name}"


def modifier_names(modifiers: Any, *, max_items: int | None = None, max_len: int | None = None) -> list[str]:
    """Names from an OrderLine/InvoiceLine ``modifiers`` snapshot (KDS / KOT payloads)."""
    out: list[str] = []
    for row in modifiers or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        out.append(name[:max_len] if max_len else name)
    return out[:max_items] if max_items else out


def modifier_display_rows(modifiers: Any) -> list[dict]:
    """``[{name, price}]`` (price 2 dp string) for receipts / credit notes."""
    rows: list[dict] = []
    for row in modifiers or []:
        if not isinstance(row, dict) or not row.get("name"):
            continue
        try:
            price = Decimal(str(row.get("price") or "0"))
        except Exception:
            price = ZERO
        rows.append({"name": str(row["name"]), "price": f"{price:.2f}"})
    return rows
