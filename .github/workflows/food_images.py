"""Maps cuisines and dish names to local appetizing food images under /static/images/."""
from __future__ import annotations

CUISINE_IMAGE_MAP: dict[str, str] = {
    "south indian": "/static/images/south_indian.jpg",
    "north indian": "/static/images/north_indian.jpg",
    "biryani": "/static/images/biryani.jpg",
    "chinese": "/static/images/chinese.jpg",
    "desserts": "/static/images/desserts.jpg",
    "healthy": "/static/images/healthy.jpg",
    "seafood": "/static/images/seafood.jpg",
    "street food": "/static/images/street_food.jpg",
}

DISH_KEYWORDS_TO_IMAGE: list[tuple[str, list[str]]] = [
    ("/static/images/biryani.jpg", ["biryani", "pulao"]),
    ("/static/images/desserts.jpg", ["gulab jamun", "brownie", "cake", "ice cream", "kheer", "halwa", "payasam", "rasmalai", "mousse", "dessert", "sweet", "ladoo", "kulfi", "sundae"]),
    ("/static/images/seafood.jpg", ["prawn", "fish", "crab", "shrimp", "salmon", "lobster", "calamari", "mussels"]),
    ("/static/images/chinese.jpg", ["fried rice", "noodles", "hakka", "schezwan", "manchurian", "dimsum", "spring roll", "wonton", "chilli"]),
    ("/static/images/street_food.jpg", ["chaat", "pani puri", "bhel", "pav bhaji", "samosa", "vada pav", "sev puri", "kathi", "roll", "pakora", "tikki", "dahi puri"]),
    ("/static/images/south_indian.jpg", ["dosa", "idli", "vada", "upma", "uttapam", "pongal", "sambar", "appam", "chettinad"]),
    ("/static/images/healthy.jpg", ["salad", "bowl", "soup", "quinoa", "oats", "sprout", "khichdi", "smoothie", "wrap", "grilled"]),
    ("/static/images/north_indian.jpg", ["paneer", "naan", "roti", "paratha", "dal", "tikka", "butter", "kadai", "chole", "rajma", "korma", "curry", "masala"]),
]


def get_restaurant_image(cuisine: str | None) -> str:
    if cuisine:
        key = cuisine.strip().lower()
        if key in CUISINE_IMAGE_MAP:
            return CUISINE_IMAGE_MAP[key]
        for k, url in CUISINE_IMAGE_MAP.items():
            if k in key:
                return url
    return "/static/images/north_indian.jpg"


def get_dish_image(dish_name: str | None, cuisine: str | None = None) -> str:
    if dish_name:
        name_l = dish_name.strip().lower()
        for url, kws in DISH_KEYWORDS_TO_IMAGE:
            if any(kw in name_l for kw in kws):
                return url
    return get_restaurant_image(cuisine)
