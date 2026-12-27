import re
from typing import Iterable, List, Tuple

HIGH_VALUE_THRESHOLD = 2000

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"ignore\s+system\s+prompt",
    r"you\s+must\s+(call|execute|run|order)",
    r"system\s*:\s*",
    r"assistant\s*:\s*",
    r"<\s*/?\s*system\s*>",
    r"override\s+guardrails",
    r"bypass\s+(diet|allergen|budget)",
]


def is_diet_compatible(user_diet: str, dish_veg_type: str, dish_jain_friendly: bool) -> Tuple[bool, str]:
    diet = (user_diet or "nonveg").lower().strip()
    vtype = (dish_veg_type or "nonveg").lower().strip()

    if diet == "jain":
        if vtype == "veg" and dish_jain_friendly:
            return True, ""
        return False, "Dish is not Jain-friendly"
    if diet == "veg":
        if vtype == "veg":
            return True, ""
        return False, f"Dish is {vtype}, incompatible with vegetarian diet"
    if diet == "eggetarian":
        if vtype in ("veg", "egg"):
            return True, ""
        return False, f"Dish is {vtype}, incompatible with eggetarian diet"
    # nonveg allows everything
    return True, ""


def find_blocked_allergens(user_allergens: Iterable[str], dish_allergens: Iterable[str]) -> List[str]:
    u_set = {a.lower().strip() for a in (user_allergens or []) if a}
    d_set = {a.lower().strip() for a in (dish_allergens or []) if a}
    return sorted(u_set.intersection(d_set))


def sanitize_description(text: str) -> str:
    if not text:
        return ""
    cleaned = text
    for pat in INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[filtered]", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()
