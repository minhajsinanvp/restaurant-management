"""Bundled category images for Kerala / sample seed packs."""
from __future__ import annotations

from pathlib import Path

from django.core.files import File

from apps.catalog.models import Category

SEED_CATEGORY_DIR = Path(__file__).resolve().parent / "seed_assets" / "categories"

# slug → filename under seed_assets/categories/
CATEGORY_SEED_IMAGES: dict[str, str] = {
    "breakfast": "category-breakfast.png",
    "starters": "category-starters.png",
    "mains": "category-mains.png",
    "rice-meals": "category-rice-meals.png",
    "beverages": "category-beverages.png",
    "desserts": "category-desserts.png",
}


def ensure_category_seed_image(category: Category) -> bool:
    """Attach bundled demo image when the category has none. Returns True if set."""
    if category.image:
        return False
    filename = CATEGORY_SEED_IMAGES.get(category.slug)
    if not filename:
        return False
    path = SEED_CATEGORY_DIR / filename
    if not path.is_file():
        return False
    with path.open("rb") as fh:
        category.image.save(filename, File(fh), save=True)
    return True
