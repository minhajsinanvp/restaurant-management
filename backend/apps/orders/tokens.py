"""Daily takeaway token numbers — docs/v2/types/takeaway-tokens.md.

One counter per (shop, branch, business date). The business date is the day-close rule
(``cashdesk.services.business_date_for``: tenant-local time minus the day cut-off), so a
late-night shift keeps counting past midnight. Tokens start at 1, go up by one and
restart at 1 after ``Tenant.token_max`` (0 = never). Not a fiscal series: gaps are fine.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import Branch, Tenant
from apps.orders.models import TokenSequence


@dataclass(frozen=True)
class Token:
    number: int
    business_date: date


def token_business_date(tenant: Tenant, at: datetime | None = None) -> date:
    """Business date a token created at ``at`` (default now) belongs to."""
    from apps.cashdesk.services import business_date_for

    return business_date_for(tenant, at or timezone.now())


def next_token_value(last_value: int, token_max: int) -> int:
    """``last_value + 1``, back to 1 after ``token_max`` (0 = no wrap)."""
    value = int(last_value or 0) + 1
    if token_max and value > int(token_max):
        return 1
    return value


def lock_token_sequence(*, tenant: Tenant, branch: Branch, business_date: date) -> TokenSequence:
    """The day's counter row, locked (``select_for_update``) until the caller's
    transaction ends. Created in a savepoint: a concurrent creator wins the race and this
    call re-reads its row under the lock."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("lock_token_sequence must run inside transaction.atomic()")
    qs = TokenSequence.objects.select_for_update().filter(
        tenant=tenant, branch=branch, business_date=business_date
    )
    seq = qs.first()
    if seq is not None:
        return seq
    try:
        with transaction.atomic():  # savepoint
            TokenSequence.objects.create(
                tenant=tenant, branch=branch, business_date=business_date, last_value=0
            )
    except IntegrityError:
        pass
    return qs.get()


def take_token(seq: TokenSequence, *, token_max: int) -> Token:
    """Hand out the next token from a locked ``seq`` (see ``lock_token_sequence``)."""
    value = next_token_value(seq.last_value, token_max)
    seq.last_value = value
    seq.save(update_fields=["last_value", "updated_at"])
    return Token(number=value, business_date=seq.business_date)


def allocate_token(
    *, tenant: Tenant, branch: Branch, at: datetime | None = None
) -> Token:
    """Next token for ``branch`` on the business date of ``at`` (default now). MUST run
    inside the caller's ``transaction.atomic`` (the counter stays locked until commit)."""
    seq = lock_token_sequence(
        tenant=tenant, branch=branch, business_date=token_business_date(tenant, at)
    )
    return take_token(seq, token_max=int(getattr(tenant, "token_max", 0) or 0))
