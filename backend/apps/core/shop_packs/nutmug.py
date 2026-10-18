"""Nut.Mug Restaurant — Kooriyad, Valamboor (Malappuram), Kerala. shop-page.md § Seed packs.

Menu and prices are transcribed from the shop's printed menu card (two sides, photos shared
2026-10-18). Page text and hours come from instagram.com/_nut.mug_ and the Google Maps listing.

Left out because the card gives no price: Malabar snacks (Chattipathiri, Kalmas, Unnakkaya,
Mutta mala), ice cream single scoops (strawberry, vanilla, chocolate, butterscotch, pista) and
the evening counter snacks from Instagram (kilikkoodu, bread pocket, kaipola, samosa).
The card lists "Strawberry" mojito twice (kept once) and the butterscotch mojito at "68",
read as 60 like every other mojito.
"""
from __future__ import annotations

PACK: dict = {
    "label": "Nut.Mug Restaurant (Valamboor)",
    "page": {
        "enabled": True,
        "tagline": "Tasty bites & fresh brews",
        "about": (
            "A garden café in Valamboor where family, friends and conversations come "
            "together over chaya, Malabar snacks, mandhi and shakes.\n"
            "Good food, better moods."
        ),
        "hours": "Every day · 4 pm – 12 am",
        "instagram": "_nut.mug_",
        "maps_url": (
            "https://www.google.com/maps/place/Nut.Mug+Restaurant/@11.00812,76.2051151,17z/"
            "data=!4m6!3m5!1s0x3ba7cd0015445855:0x50301e0226d316f6!8m2!3d11.00812!4d76.2051151"
        ),
        "show_prices": True,
        "accent": "#7A3E1D",
    },
    # Filled only where the shop profile is still blank (they print on bills). The card also
    # lists 9846377668; one number keeps the page's Call button a valid tel: link.
    "profile": {
        "address_line1": "Vattamparambil (H), Kooriyad",
        "city": "Valamboor",
        "pincode": "679325",
        "state_code": "32",
        "phone": "7306809124",
    },
    # (name, base price, is_veg, description, variants [(name, price)] | None)
    "categories": [
        {
            "name": "Tea & coffee",
            "items": [
                ("Tea", "10.00", True, "", None),
                ("Lemon tea", "12.00", True, "", None),
                ("Special tea", "15.00", True, "", None),
                ("Nut.mug special", "25.00", True, "", None),
                ("Coffee", "15.00", True, "", None),
                ("Horlicks", "22.00", True, "", None),
                ("Boost", "22.00", True, "", None),
                ("Bournvita", "22.00", True, "", None),
            ],
        },
        {
            "name": "Dosa & porotta",
            "items": [
                ("Porotta", "10.00", True, "", None),
                ("Dosai", "20.00", True, "", None),
                ("Ghee roast", "50.00", True, "", None),
                ("Masala dosai", "60.00", True, "", None),
                ("Egg dosai", "70.00", False, "", None),
                ("Beef special dosa", "130.00", False, "", None),
                ("Chicken special dosa", "130.00", False, "", None),
                (
                    "Kothu porotta",
                    "100.00",
                    False,
                    "",
                    [("Egg", "100.00"), ("Chicken", "130.00"), ("Beef", "130.00")],
                ),
            ],
        },
        {
            "name": "Mandhi & biriyani",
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
                    "Mandhi rice",
                    "75.00",
                    None,
                    "",
                    [("Quarter", "75.00"), ("Half", "150.00"), ("Full", "300.00")],
                ),
                (
                    "Chicken biriyani",
                    "120.00",
                    False,
                    "",
                    [("Half", "70.00"), ("Full", "120.00")],
                ),
            ],
        },
        {
            "name": "Beef",
            "items": [
                ("Beef biriyani", "120.00", False, "", [("Half", "70.00"), ("Full", "120.00")]),
                ("Beef varattiyathu", "130.00", False, "Kerala-style dry roasted beef", None),
                ("Beef roast", "120.00", False, "", None),
                ("Beef curry", "110.00", False, "", None),
                ("Dry BDF", "140.00", False, "Beef dry fry", None),
            ],
        },
        {
            "name": "Chicken",
            "items": [
                ("Chicken curry", "110.00", False, "", None),
                ("Chicken kadai", "140.00", False, "", None),
                ("Butter chicken", "150.00", False, "", None),
            ],
        },
        {
            "name": "Veg",
            "items": [
                ("Kadai veg", "100.00", True, "", None),
                ("Kadai paneer", "120.00", True, "", None),
                ("Paneer butter", "120.00", True, "", None),
                ("Mix veg masala", "50.00", True, "", None),
                ("Punjabi dal tadka", "70.00", True, "", None),
                ("Veg green salad", "70.00", True, "", None),
                ("Nut.mug garden salad", "90.00", None, "", None),
            ],
        },
        {
            "name": "Chinese",
            "items": [
                ("Chicken fried rice", "130.00", False, "", None),
                ("Mixed fried rice", "140.00", False, "", None),
                ("Egg fried rice", "110.00", False, "", None),
                ("Veg fried rice", "100.00", True, "", None),
                ("Chicken manchurian (gravy)", "140.00", False, "", None),
                ("Chicken 65 (dry)", "130.00", False, "", None),
                ("Gobi 65 (dry)", "100.00", True, "", None),
                ("Dragon chicken (dry)", "150.00", False, "", None),
                ("Chicken kondattam (dry)", "150.00", False, "", None),
                ("Chilly gobi (gravy)", "110.00", True, "", None),
                ("Gobi manchurian (gravy)", "120.00", True, "", None),
            ],
        },
        {
            "name": "Noodles",
            "items": [
                ("Chicken noodles", "120.00", False, "", None),
                ("Mixed noodles", "130.00", False, "", None),
                ("Veg noodles", "100.00", True, "", None),
                ("Egg noodles", "110.00", False, "", None),
            ],
        },
        {
            "name": "Soup",
            "items": [
                ("Sweet corn chicken soup", "90.00", False, "", None),
                ("Hot and sour chicken soup", "80.00", False, "", None),
                ("Hot and sour veg soup", "60.00", True, "", None),
                ("Cream of chicken soup", "80.00", False, "", None),
                ("Cream of veg soup", "60.00", True, "", None),
            ],
        },
        {
            "name": "Fresh juice",
            "items": [
                ("Orange juice", "50.00", True, "", None),
                ("Pineapple juice", "50.00", True, "", None),
                ("Grape juice", "50.00", True, "", None),
                ("Musambi juice", "50.00", True, "", None),
                ("Watermelon juice", "50.00", True, "", None),
            ],
        },
        {
            "name": "Shakes",
            "items": [
                ("Pista shake", "80.00", True, "", None),
                ("Vanilla shake", "60.00", True, "", None),
                ("Strawberry shake", "60.00", True, "", None),
                ("Kitkat shake", "70.00", True, "", None),
                ("Oreo shake", "80.00", True, "", None),
                ("Butterscotch shake", "80.00", True, "", None),
                ("Sharjah shake", "60.00", True, "", None),
            ],
        },
        {
            "name": "Mojito",
            "items": [
                ("Strawberry mojito", "60.00", True, "", None),
                ("Passion fruit mojito", "60.00", True, "", None),
                ("Pineapple mojito", "60.00", True, "", None),
                ("Green apple mojito", "60.00", True, "", None),
                ("Vanilla mojito", "60.00", True, "", None),
                ("Chocolate mojito", "60.00", True, "", None),
                ("Butterscotch mojito", "60.00", True, "", None),
            ],
        },
        {
            "name": "Falooda",
            "items": [
                ("Falooda", "150.00", None, "", None),
            ],
        },
    ],
    # Preset kitchen notes (kitchen-notes.md): (text, category names) — [] = every item.
    "kitchen_notes": [
        ("Less sugar", ["Tea & coffee", "Fresh juice", "Shakes", "Mojito"]),
        ("No sugar", ["Tea & coffee", "Fresh juice", "Shakes", "Mojito"]),
        ("Strong", ["Tea & coffee"]),
        ("Less spicy", []),
        ("Parcel", []),
    ],
}
