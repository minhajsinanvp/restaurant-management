"""Per-shop running numbers for orders and stock documents (docs/v2/types/running-numbers.md).

``next_running_number(tenant, "ORD", Order)`` → "ORD-0001", "ORD-0002", … "ORD-9999",
"ORD-10000", … The counter row is locked with ``select_for_update``; inside the caller's
transaction it stays locked until the document is saved, so two tills never get the same
number. Outside one, the counter still hands out distinct values (gaps are allowed).
"""
from __future__ import annotations

import re

from django.db import IntegrityError, models, transaction

from apps.core.models import RunningNumber, Tenant

PREFIX_WIDTH = 4  # ORD-0001: zero-padded to 4 digits, wider numbers simply grow


def format_running_number(key: str, value: int) -> str:
    return f"{key}-{value:0{PREFIX_WIDTH}d}"


def _highest_used(tenant: Tenant, key: str, model: type[models.Model]) -> int:
    """Highest number this shop already used for ``key`` (numeric, not text order)."""
    pattern = re.compile(rf"^{re.escape(key)}-(\d+)$")
    best = 0
    numbers = model.objects.for_tenant(tenant).filter(number__startswith=f"{key}-")
    for number in numbers.values_list("number", flat=True).iterator():
        m = pattern.match(number or "")
        if m:
            best = max(best, int(m.group(1)))
    return best


def _locked_counter(tenant: Tenant, key: str, model: type[models.Model]) -> RunningNumber:
    qs = RunningNumber.objects.select_for_update().filter(tenant=tenant, key=key)
    row = qs.first()
    if row is not None:
        return row
    seed = _highest_used(tenant, key, model)
    try:
        with transaction.atomic():  # savepoint: a concurrent creator wins the race
            RunningNumber.objects.create(tenant=tenant, key=key, last_value=seed)
    except IntegrityError:
        pass
    return qs.get()


def next_running_number(tenant: Tenant, key: str, model: type[models.Model]) -> str:
    """Next free number for ``key`` in this shop; ``model`` holds the ``number`` field."""
    with transaction.atomic():
        row = _locked_counter(tenant, key, model)
        value = row.last_value + 1
        number = format_running_number(key, value)
        # Rows written with a number but not through this counter (old data, demo loads):
        # step past any number already taken instead of failing on the unique key.
        taken = model.objects.for_tenant(tenant)
        while taken.filter(number=number).exists():
            value += 1
            number = format_running_number(key, value)
        row.last_value = value
        row.save(update_fields=["last_value", "updated_at"])
        return number
