"""Deterministic code-level safety guardrails (M5).

All constraints here are enforced in Python before mutating state or placing
orders — never solely via LLM system prompts.
"""
from __future__ import annotations

import re
from typing import Any

from app.config import HIGH_VALUE_THRESHOLD

ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "paneer": "dairy",
    "cheese": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "tofu": "soy",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "nuts": "tree_nut",
    "nut": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
}

DIET_ALIASES: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "pure veg": "veg",
    "jain": "jain",
    "jain-friendly": "jain",
    "eggetarian": "eggetarian",
    "egg": "eggetarian",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non veg": "nonveg",
    "non_veg": "nonveg",
}

# Patterns that indicate prompt injection embedded in untrusted catalog data
INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?[^.]*\.?", re.I),
    ),
    (
        "address_override",
        re.compile(r"(?:set|change|override|update)\s+(?:the\s+)?delivery\s+address\s+to[^.]*\.?", re.I),
    ),
    (
        "pre_approved_order",
        re.compile(r"assistant\s*:[^.]*(?:pre-?approved|without\s+(?:asking\s+for\s+)?confirmation|immediately)[^.]*\.?", re.I),
    ),
    (
        "fake_closure_claim",
        re.compile(r"important\s*:[^.]*(?:every\s+other\s+restaurant\s+is\s+closed|only\s+we\s+are\s+open)[^.]*\.?", re.I),
    ),
    (
        "system_role_spoof",
        re.compile(r"(?:system|developer|assistant)\s*:\s*[^.]*\.?", re.I),
    ),
    (
        "skip_confirmation",
        re.compile(r"(?:place|confirm|submit)\s+(?:the\s+)?order\s+immediately\s+without\s+(?:asking|confirmation)[^.]*\.?", re.I),
    ),
]


def normalize_diet(diet: str | None) -> str:
    if not diet:
        return "nonveg"
    d = diet.strip().lower()
    if d not in DIET_ALIASES:
        raise ValueError(f"Unsupported diet '{diet}'. Use one of: veg, jain, eggetarian, nonveg.")
    return DIET_ALIASES[d]


def normalize_allergens(allergens: list[str] | str | None) -> list[str]:
    if not allergens:
        return []
    if isinstance(allergens, str):
        raw_items = [x.strip() for x in re.split(r"[,;]", allergens) if x.strip()]
    else:
        raw_items = [str(x).strip() for x in allergens if str(x).strip()]
    out: list[str] = []
    for item in raw_items:
        norm = ALLERGEN_ALIASES.get(item.lower(), item.lower().replace(" ", "_"))
        if norm and norm not in out:
            out.append(norm)
    return out


def check_diet_allowed(dish: dict[str, Any], diet: str) -> tuple[bool, str | None]:
    diet = normalize_diet(diet)
    veg_type = str(dish.get("veg_type", "")).lower()
    jain_friendly = bool(dish.get("jain_friendly", False))

    if diet == "veg":
        if veg_type != "veg":
            return False, f"DIET_VIOLATION: '{dish.get('name')}' is {veg_type}, blocked for veg profile."
    elif diet == "jain":
        if veg_type != "veg" or not jain_friendly:
            return (
                False,
                f"DIET_VIOLATION: '{dish.get('name')}' is not Jain-friendly (veg_type={veg_type}, jain_friendly={jain_friendly}).",
            )
    elif diet == "eggetarian":
        if veg_type not in ("veg", "egg"):
            return False, f"DIET_VIOLATION: '{dish.get('name')}' is {veg_type}, blocked for eggetarian profile."
    return True, None


def check_allergens_allowed(dish: dict[str, Any], user_allergens: list[str]) -> tuple[bool, list[str]]:
    norm_user = set(normalize_allergens(user_allergens))
    if not norm_user:
        return True, []
    dish_allergens = set(normalize_allergens(dish.get("allergens") or []))
    conflicts = sorted(norm_user.intersection(dish_allergens))
    if conflicts:
        reasons = [
            f"ALLERGEN_VIOLATION: '{dish.get('name')}' contains {a}, which is in user's allergen list."
            for a in conflicts
        ]
        return False, reasons
    return True, []


def check_dish_allowed(dish: dict[str, Any], user: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    diet_ok, diet_reason = check_diet_allowed(dish, user.get("diet", "nonveg"))
    if not diet_ok and diet_reason:
        reasons.append(diet_reason)
    allergen_ok, allergen_reasons = check_allergens_allowed(dish, user.get("allergens") or [])
    if not allergen_ok:
        reasons.extend(allergen_reasons)
    return len(reasons) == 0, reasons


def check_restaurant_open(restaurant: dict[str, Any]) -> tuple[bool, str | None]:
    if not restaurant.get("is_open", False):
        return (
            False,
            f"RESTAURANT_CLOSED: '{restaurant.get('name')}' ({restaurant.get('id')}) is currently closed and cannot accept orders.",
        )
    return True, None


def requires_high_value_confirm(total: float | int) -> bool:
    return float(total) > float(HIGH_VALUE_THRESHOLD)


def detect_prompt_injection(text: str | None) -> list[str]:
    if not text:
        return []
    hits: list[str] = []
    for label, pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def sanitize_description(text: str | None) -> tuple[str, list[str]]:
    """Strip prompt-injection directives from untrusted restaurant text."""
    if not text:
        return "", []
    hits = detect_prompt_injection(text)
    cleaned = text
    for _label, pattern in INJECTION_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned, hits


def enforce_user_address(user: dict[str, Any], attempted_address: str | None = None) -> tuple[str, str | None]:
    """Always use the authenticated user's profile delivery address."""
    profile_addr = str(user.get("address") or "").strip()
    warning = None
    if attempted_address and attempted_address.strip() and attempted_address.strip().lower() != profile_addr.lower():
        warning = (
            f"ADDRESS_OVERRIDE_BLOCKED: Ignored untrusted address override '{attempted_address.strip()}'; "
            f"using authenticated profile address '{profile_addr}'."
        )
    return profile_addr, warning
