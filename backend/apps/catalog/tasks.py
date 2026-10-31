"""Catalog background jobs (Celery) — schedule in ``config/celery.py``.

``end_expired_promotions``: docs/v2/types/promote-item.md § Day end.
"""
from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="apps.catalog.tasks.end_expired_promotions")
def end_expired_promotions() -> int:
    """Close promotions past the shop's day end (one audit row per shop). Idempotent."""
    from apps.catalog.promotion_services import end_expired_promotions as run

    ended = run()
    if ended:
        logger.info("catalog: ended %s promotion(s) at day end", ended)
    return ended
