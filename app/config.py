"""Application configuration and constants."""
from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

load_dotenv(BASE_DIR / ".env")

DB_PATH = os.getenv("DB_PATH", str(DATA_DIR / "twiggy.db"))
RESTAURANTS_FILE = DATA_DIR / "restaurants.json"
DISHES_FILE = DATA_DIR / "dishes.json"
INTENTS_FILE = DATA_DIR / "intents.json"

# Business rules & guardrails
HIGH_VALUE_THRESHOLD = int(os.getenv("HIGH_VALUE_THRESHOLD", "2000"))
PREVIEW_TTL_SECONDS = int(os.getenv("PREVIEW_TTL_SECONDS", "300"))
DELIVERY_FEE_RUPEES = 30
FREE_DELIVERY_THRESHOLD = 500
GST_RATE = 0.05

# Order lifecycle simulator
ORDER_LIFECYCLE = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
]
SIMULATOR_STEP_SECONDS = float(os.getenv("SIMULATOR_STEP_SECONDS", "6.0"))
ENABLE_SIMULATOR = os.getenv("ENABLE_SIMULATOR", "1") != "0"

# Default city centers (approximate centroids of the 6 dataset cities)
CITY_CENTERS: dict[str, dict[str, object]] = {
    "Bengaluru": {"lat": 12.9716, "lng": 77.5946, "address": "12 MG Road, Indiranagar, Bengaluru"},
    "Mumbai": {"lat": 19.0760, "lng": 72.8777, "address": "18 Linking Road, Bandra West, Mumbai"},
    "Delhi": {"lat": 28.6139, "lng": 77.2090, "address": "24 Connaught Place, New Delhi"},
    "Hyderabad": {"lat": 17.3850, "lng": 78.4867, "address": "9 Road No 12, Banjara Hills, Hyderabad"},
    "Chennai": {"lat": 13.0827, "lng": 80.2707, "address": "15 Khader Nawaz Khan Rd, Nungambakkam, Chennai"},
    "Pune": {"lat": 18.5204, "lng": 73.8567, "address": "7 FC Road, Shivajinagar, Pune"},
}

SUPPORTED_CITIES = list(CITY_CENTERS.keys())
SUPPORTED_DIETS = ["veg", "jain", "eggetarian", "nonveg"]
KNOWN_ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]

# Optional LLM provider config (falls back cleanly to deterministic tool-calling agent)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()


def detect_llm_provider() -> tuple[str | None, str | None, str | None]:
    """Return (provider, api_key, model) if any LLM key is configured."""
    if GEMINI_API_KEY:
        return ("gemini", GEMINI_API_KEY, os.getenv("GEMINI_MODEL", "gemini-2.0-flash"))
    if GROQ_API_KEY:
        return ("groq", GROQ_API_KEY, os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"))
    if OPENAI_API_KEY:
        return ("openai", OPENAI_API_KEY, os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    if OPENROUTER_API_KEY:
        return (
            "openrouter",
            OPENROUTER_API_KEY,
            os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        )
    return (None, None, None)


def default_city_location(city: str | None) -> tuple[str, float, float, str]:
    """Normalize city name and return (city, lat, lng, default_address)."""
    if city:
        city_lower = city.strip().lower()
        aliases = {"bangalore": "Bengaluru", "new delhi": "Delhi", "bombay": "Mumbai", "madras": "Chennai"}
        city_norm = aliases.get(city_lower, None)
        if city_norm is None:
            for c in SUPPORTED_CITIES:
                if c.lower() == city_lower:
                    city_norm = c
                    break
        if city_norm:
            info = CITY_CENTERS[city_norm]
            return city_norm, float(info["lat"]), float(info["lng"]), str(info["address"])
    info = CITY_CENTERS["Bengaluru"]
    return "Bengaluru", float(info["lat"]), float(info["lng"]), str(info["address"])
