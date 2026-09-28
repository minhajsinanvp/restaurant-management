"""Bundled menu item images for Kerala / sample seed packs."""
from __future__ import annotations

from pathlib import Path

from django.core.files import File

from apps.catalog.models import MenuItem

SEED_MENU_ITEM_DIR = Path(__file__).resolve().parent / "seed_assets" / "menu-items"

# Active Kerala demo dishes (slug → bundled PNG).
MENU_ITEM_SEED_IMAGES: dict[str, str] = {
    "puttu-kadala": "item-puttu-kadala.png",
    "palappam": "item-palappam.png",
    "idiyappam": "item-idiyappam.png",
    "dosa": "item-dosa.png",
    "idli-sambar": "item-idli-sambar.png",
    "parippu-vada": "item-parippu-vada.png",
    "uzhunnu-vada": "item-uzhunnu-vada.png",
    "banana-chips": "item-banana-chips.png",
    "kerala-fish-curry": "item-kerala-fish-curry.png",
    "beef-fry": "item-beef-fry.png",
    "chicken-roast": "item-chicken-roast.png",
    "vegetable-stew": "item-vegetable-stew.png",
    "chicken-biryani": "item-chicken-biryani.png",
    "ghee-rice": "item-ghee-rice.png",
    "kerala-meals": "item-kerala-meals.png",
    "lime-soda": "item-lime-soda.png",
    "tender-coconut": "item-tender-coconut.png",
    "ada-pradhaman": "item-ada-pradhaman.png",
}

# Dropped from Kerala demo (no approved image). Soft-deactivated on seed/clear.
REMOVED_KERALA_MENU_SLUGS: frozenset[str] = frozenset(
    {
        "pazhampori",
        "masala-peanuts",
        "kerala-matta-rice",
        "sulaimani",
        "filter-coffee",
        "palada-payasam",
    }
)

# Every slug the demo pack has ever owned (active + removed) — used by clear.
ALL_KERALA_MENU_SLUGS: frozenset[str] = frozenset(MENU_ITEM_SEED_IMAGES) | REMOVED_KERALA_MENU_SLUGS

KERALA_CATEGORY_SLUGS: frozenset[str] = frozenset(
    {
        "breakfast",
        "starters",
        "mains",
        "rice-meals",
        "beverages",
        "desserts",
    }
)

KERALA_TABLE_CODES: frozenset[str] = frozenset(
    {f"T{i}" for i in range(1, 9)}
)

KERALA_STOCK_SKUS: frozenset[str] = frozenset(
    {
        "kerala-matta-rice",
        "coconut-oil",
        "chicken",
        "fish",
        "tea-dust",
        "coconut",
    }
)

KERALA_DEMO_STAFF_LOGINS: frozenset[str] = frozenset(
    {"cashier", "kitchen", "waiter"}
)

KERALA_SUPPLIER_NAME = "Kozhikode market"


def ensure_menu_item_seed_image(item: MenuItem) -> bool:
    """Attach bundled demo image when the item has none. Returns True if set."""
    if item.image:
        return False
    filename = MENU_ITEM_SEED_IMAGES.get(item.slug)
    if not filename:
        return False
    path = SEED_MENU_ITEM_DIR / filename
    if not path.is_file():
        return False
    with path.open("rb") as fh:
        item.image.save(filename, File(fh), save=True)
    return True
