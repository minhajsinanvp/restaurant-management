"""Client menu + public page packs for ``manage.py seed_shop_pack`` (shop-page.md)."""
from __future__ import annotations

from apps.core.shop_packs import nutmug

PACKS: dict[str, dict] = {
    "nutmug": nutmug.PACK,
}
