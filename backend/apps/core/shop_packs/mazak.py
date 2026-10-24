"""Mazak Arabic Restaurant — Kalankavu, Pandikad Road (Malappuram), Kerala. shop-page.md § Seed packs.

Enquiry 2026-10-24: a small restaurant that wants cashier billing and reports only (counter
preset: no kitchen screen, tables or stock). They sell Mandhi, Chicken Madhooth and Alfaham in a
few varieties. Name, slogan, phone and address come from their poster and shop sign.

**Prices are estimates, not the shop's.** We have no menu card yet, so prices follow Nut.Mug's
printed card (same district) where it has the dish, and a guess otherwise. The variety list is
also a guess. Confirm both with the owner, then re-run with ``--update``. The public page ships
switched off with prices hidden, so nothing guessed goes public.
"""
from __future__ import annotations

PACK: dict = {
    "label": "Mazak Arabic Restaurant (Kalankavu)",
    "page": {
        "enabled": False,
        "tagline": "The Aroma of Arabia. The Taste of MAZAK.",
        "about": (
            "Arabic restaurant on Pandikad Road, Kalankavu: mandhi, madhooth and alfaham, "
            "freshly prepared."
        ),
        "hours": "",
        "instagram": "",
        "maps_url": "",
        "show_prices": False,
        "accent": "#6B1420",
    },
    # Filled only where the shop profile is still blank (they print on bills).
    "profile": {
        "address_line1": "Kalankavu, Pandikad Road",
        "state_code": "32",
        "phone": "8848821631",
    },
    # (name, base price, is_veg, description, variants [(name, price)] | None)
    "categories": [
        {
            "name": "Mandhi",
            "items": [
                (
                    "Chicken mandhi",
                    "160.00",
                    False,
                    "",
                    [("Quarter", "160.00"), ("Half", "310.00"), ("Full", "600.00")],
                ),
                (
                    "Alfaham mandhi",
                    "220.00",
                    False,
                    "",
                    [("Quarter", "220.00"), ("Half", "400.00"), ("Full", "750.00")],
                ),
                (
                    "Peri peri alfaham mandhi",
                    "240.00",
                    False,
                    "",
                    [("Quarter", "240.00"), ("Half", "440.00"), ("Full", "820.00")],
                ),
                (
                    "Kanthari alfaham mandhi",
                    "240.00",
                    False,
                    "",
                    [("Quarter", "240.00"), ("Half", "440.00"), ("Full", "820.00")],
                ),
                (
                    "Mandhi rice",
                    "75.00",
                    None,
                    "",
                    [("Quarter", "75.00"), ("Half", "150.00"), ("Full", "300.00")],
                ),
            ],
        },
        {
            "name": "Madhooth",
            "items": [
                (
                    "Chicken madhooth",
                    "170.00",
                    False,
                    "",
                    [("Quarter", "170.00"), ("Half", "330.00"), ("Full", "640.00")],
                ),
            ],
        },
        {
            "name": "Alfaham",
            "items": [
                (
                    "Alfaham",
                    "140.00",
                    False,
                    "Charcoal grilled chicken",
                    [("Quarter", "140.00"), ("Half", "270.00"), ("Full", "520.00")],
                ),
                (
                    "Peri peri alfaham",
                    "160.00",
                    False,
                    "",
                    [("Quarter", "160.00"), ("Half", "300.00"), ("Full", "560.00")],
                ),
                (
                    "Kanthari alfaham",
                    "160.00",
                    False,
                    "",
                    [("Quarter", "160.00"), ("Half", "300.00"), ("Full", "560.00")],
                ),
            ],
        },
        {
            "name": "Extras",
            "items": [
                ("Khubus", "10.00", True, "", None),
                ("Mayonnaise", "20.00", None, "", None),
                ("Green salad", "40.00", True, "", None),
            ],
        },
        {
            "name": "Drinks",
            "items": [
                ("Sulaimani tea", "15.00", True, "", None),
                ("Lime juice", "25.00", True, "", None),
                ("Mint lime", "35.00", True, "", None),
                ("Water bottle 1 L", "20.00", True, "", None),
            ],
        },
    ],
    # No kitchen notes: cashier billing only, so no KOT goes to the kitchen.
}
