"""Preset kitchen notes write logic — docs/v2/types/kitchen-notes.md § Preset model.

Every function takes the ``tenant`` and refuses rows of another tenant. Delete is soft
(``is_active=False``); re-adding the same text (case-insensitive) reactivates the row.
At most ``KITCHEN_NOTE_MAX_ACTIVE`` active presets per shop.
"""
from __future__ import annotations

from typing import Any, Iterable

from django.db import IntegrityError, transaction
from django.db.models import Max

from apps.catalog.models import (
    KITCHEN_NOTE_MAX_ACTIVE,
    KITCHEN_NOTE_TEXT_MAX,
    Category,
    KitchenNote,
    KitchenNoteCategory,
)
from apps.core.models import Tenant


class KitchenNoteError(ValueError):
    """Invalid preset write (400 ``validation_error``)."""


def clean_note_text(value: Any) -> str:
    """Trim + collapse inner whitespace; required, ≤ ``KITCHEN_NOTE_TEXT_MAX``."""
    text = " ".join(str(value or "").split())
    if not text:
        raise KitchenNoteError("Kitchen note text is required")
    if len(text) > KITCHEN_NOTE_TEXT_MAX:
        raise KitchenNoteError(
            f"Kitchen note must be {KITCHEN_NOTE_TEXT_MAX} characters or fewer"
        )
    return text


def _resolve_categories(tenant: Tenant, category_ids: Iterable | None) -> list[Category]:
    """This shop's categories for ``category_ids`` (order kept, duplicates dropped).
    Unknown and other-tenant ids are both reported as unknown (nothing about the other
    shop leaks)."""
    ids: list[str] = []
    for cid in category_ids or []:
        sid = str(cid)
        if sid not in ids:
            ids.append(sid)
    if not ids:
        return []
    found = {str(c.id): c for c in Category.objects.for_tenant(tenant).filter(pk__in=ids)}
    missing = [cid for cid in ids if cid not in found]
    if missing:
        raise KitchenNoteError("Unknown category id(s): " + ", ".join(missing))
    return [found[cid] for cid in ids]


def note_category_ids(note: KitchenNote) -> list[str]:
    """Linked category ids in category display order (payload + audit before/after)."""
    return [
        str(cid)
        for cid in KitchenNoteCategory.objects.filter(note=note, tenant_id=note.tenant_id)
        .order_by("category__sort_order", "category__name", "category_id")
        .values_list("category_id", flat=True)
    ]


def _set_categories(tenant: Tenant, note: KitchenNote, categories: list[Category]) -> None:
    wanted = {c.id for c in categories}
    links = KitchenNoteCategory.objects.for_tenant(tenant).filter(note=note)
    links.exclude(category_id__in=wanted).delete()
    have = set(links.values_list("category_id", flat=True))
    KitchenNoteCategory.objects.bulk_create(
        [
            KitchenNoteCategory(tenant=tenant, note=note, category=c)
            for c in categories
            if c.id not in have
        ]
    )


def _lock_shop_presets(tenant: Tenant) -> None:
    """Serialise preset writes that can change the active count of one shop.

    ``FOR NO KEY UPDATE`` on the tenant row: concurrent creates / reactivations of this
    shop queue here (so the 40 cap holds), while inserts of other tenant rows — which only
    take ``FOR KEY SHARE`` on the tenant for their FK check — are not blocked.
    """
    Tenant.objects.select_for_update(no_key=True).only("id").get(pk=tenant.pk)


def _active_count(tenant: Tenant, *, exclude_pk=None) -> int:
    qs = KitchenNote.objects.for_tenant(tenant).filter(is_active=True)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.count()


def _check_room(tenant: Tenant, *, exclude_pk=None) -> None:
    if _active_count(tenant, exclude_pk=exclude_pk) >= KITCHEN_NOTE_MAX_ACTIVE:
        raise KitchenNoteError(
            f"A shop can have at most {KITCHEN_NOTE_MAX_ACTIVE} kitchen notes — "
            "remove one first"
        )


def _next_sort_order(tenant: Tenant) -> int:
    last = (
        KitchenNote.objects.for_tenant(tenant)
        .filter(is_active=True)
        .aggregate(m=Max("sort_order"))["m"]
    )
    return 0 if last is None else last + 1


@transaction.atomic
def create_kitchen_note(
    *,
    tenant: Tenant,
    text: str,
    category_ids: Iterable | None = None,
    sort_order: int | None = None,
) -> KitchenNote:
    """Create a preset. An inactive preset with the same text (case-insensitive) is
    reactivated with these settings instead (``note.reactivated = True``); an active one
    is a clash. ``sort_order`` omitted → after the shop's active presets. ``category_ids``
    empty → offered on every item."""
    text = clean_note_text(text)
    categories = _resolve_categories(tenant, category_ids)
    _lock_shop_presets(tenant)
    existing = (
        KitchenNote.objects.for_tenant(tenant)
        .select_for_update()
        .filter(text__iexact=text)
        .first()
    )
    if existing is not None and existing.is_active:
        raise KitchenNoteError(f'A kitchen note "{existing.text}" already exists')
    _check_room(tenant)
    order = _next_sort_order(tenant) if sort_order is None else int(sort_order)
    if existing is not None:
        note = existing
        note.text = text
        note.sort_order = order
        note.is_active = True
        note.save(update_fields=["text", "sort_order", "is_active", "updated_at"])
        note.reactivated = True
    else:
        try:
            with transaction.atomic():
                note = KitchenNote.objects.create(tenant=tenant, text=text, sort_order=order)
        except IntegrityError as exc:  # concurrent create of the same text
            raise KitchenNoteError(f'A kitchen note "{text}" already exists') from exc
        note.reactivated = False
    _set_categories(tenant, note, categories)
    return note


@transaction.atomic
def update_kitchen_note(*, tenant: Tenant, note: KitchenNote, fields: dict) -> KitchenNote:
    """PATCH ``text`` / ``category_ids`` / ``sort_order`` / ``is_active``. Re-activating
    counts toward the 40-preset cap."""
    if note.tenant_id != tenant.id:
        raise KitchenNoteError("Kitchen note belongs to another tenant")
    becoming_active = fields.get("is_active") is True
    if becoming_active:
        _lock_shop_presets(tenant)
    note = KitchenNote.objects.select_for_update().get(pk=note.pk, tenant=tenant)
    update_fields: list[str] = ["updated_at"]
    if "text" in fields:
        text = clean_note_text(fields["text"])
        clash = (
            KitchenNote.objects.for_tenant(tenant)
            .filter(text__iexact=text)
            .exclude(pk=note.pk)
            .first()
        )
        if clash is not None:
            raise KitchenNoteError(
                f'A kitchen note "{clash.text}" already exists'
                + ("" if clash.is_active else " (removed — add it again to restore it)")
            )
        note.text = text
        update_fields.append("text")
    if "sort_order" in fields and fields["sort_order"] is not None:
        note.sort_order = int(fields["sort_order"])
        update_fields.append("sort_order")
    if "is_active" in fields and fields["is_active"] is not None:
        active = bool(fields["is_active"])
        if active and not note.is_active:
            _check_room(tenant, exclude_pk=note.pk)
        note.is_active = active
        update_fields.append("is_active")
    categories = None
    if "category_ids" in fields and fields["category_ids"] is not None:
        categories = _resolve_categories(tenant, fields["category_ids"])
    try:
        with transaction.atomic():
            note.save(update_fields=update_fields)
    except IntegrityError as exc:  # concurrent rename to the same text
        raise KitchenNoteError(f'A kitchen note "{note.text}" already exists') from exc
    if categories is not None:
        _set_categories(tenant, note, categories)
    return note


def deactivate_kitchen_note(*, tenant: Tenant, note: KitchenNote) -> KitchenNote:
    """Soft delete: hidden from the POS; lines that already carry the text keep it."""
    return update_kitchen_note(tenant=tenant, note=note, fields={"is_active": False})
