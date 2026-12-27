import json
import math
import os
import secrets
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "twiggy.db")

CITY_CENTERS: Dict[str, Tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

ORDER_LIFECYCLE = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def compute_travel_minutes(city: str, rest_lat: float, rest_lng: float) -> int:
    clat, clng = CITY_CENTERS.get(city, (12.9716, 77.5946))
    dist_km = haversine_km(clat, clng, rest_lat, rest_lng)
    # ~3 min per km, clamped between 6 and 28 minutes
    return max(6, min(28, int(round(dist_km * 2.5)) + 5))


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = get_conn()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS restaurants (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            city TEXT NOT NULL,
            cuisine TEXT NOT NULL,
            description TEXT NOT NULL,
            lat REAL NOT NULL,
            lng REAL NOT NULL,
            rating REAL NOT NULL,
            open_hours TEXT NOT NULL,
            is_open INTEGER NOT NULL,
            price_band INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dishes (
            id TEXT PRIMARY KEY,
            restaurant_id TEXT NOT NULL,
            name TEXT NOT NULL,
            veg_type TEXT NOT NULL,
            jain_friendly INTEGER NOT NULL,
            spice_level INTEGER NOT NULL,
            allergens_json TEXT NOT NULL,
            price INTEGER NOT NULL,
            prep_minutes INTEGER NOT NULL,
            rating REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            name TEXT NOT NULL,
            address TEXT NOT NULL,
            city TEXT NOT NULL,
            diet TEXT NOT NULL,
            allergens_json TEXT NOT NULL,
            budget INTEGER NOT NULL,
            token TEXT UNIQUE NOT NULL,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cart_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            restaurant_id TEXT NOT NULL,
            dish_id TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            added_at REAL NOT NULL,
            UNIQUE(user_id, dish_id)
        );

        CREATE TABLE IF NOT EXISTS confirmations (
            confirmation_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            restaurant_id TEXT NOT NULL,
            total INTEGER NOT NULL,
            expires_at REAL NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            restaurant_id TEXT NOT NULL,
            restaurant_name TEXT NOT NULL,
            items_json TEXT NOT NULL,
            total INTEGER NOT NULL,
            status TEXT NOT NULL,
            eta_minutes INTEGER NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        """
    )

    # Seed restaurants & dishes if empty
    count = cur.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
    if count == 0:
        with open(os.path.join(DATA_DIR, "restaurants.json"), "r", encoding="utf-8") as f:
            restaurants = json.load(f)
        cur.executemany(
            """
            INSERT INTO restaurants (id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["id"],
                    r["name"],
                    r["city"],
                    r["cuisine"],
                    r["description"],
                    r["lat"],
                    r["lng"],
                    r["rating"],
                    r["open_hours"],
                    1 if r["is_open"] else 0,
                    r["price_band"],
                )
                for r in restaurants
            ],
        )

        with open(os.path.join(DATA_DIR, "dishes.json"), "r", encoding="utf-8") as f:
            dishes = json.load(f)
        cur.executemany(
            """
            INSERT INTO dishes (id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens_json, price, prep_minutes, rating)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    d["id"],
                    d["restaurant_id"],
                    d["name"],
                    d["veg_type"],
                    1 if d["jain_friendly"] else 0,
                    d["spice_level"],
                    json.dumps(d.get("allergens", [])),
                    d["price"],
                    d["prep_minutes"],
                    d["rating"],
                )
                for d in dishes
            ],
        )

    # Seed default demo user if not exists
    demo = cur.execute("SELECT id FROM users WHERE email = ?", ("demo@twiggy.in",)).fetchone()
    if not demo:
        cur.execute(
            """
            INSERT INTO users (id, email, password_hash, name, address, city, diet, allergens_json, budget, token, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "U_DEMO",
                "demo@twiggy.in",
                "demo123",
                "Aarav Sharma",
                "12th Main, Indiranagar, Bengaluru",
                "Bengaluru",
                "veg",
                json.dumps(["peanut"]),
                500,
                "twiggy_demo_token",
                time.time(),
            ),
        )
    conn.commit()
    conn.close()


def _row_to_user(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "address": row["address"],
        "city": row["city"],
        "diet": row["diet"],
        "allergens": json.loads(row["allergens_json"]),
        "budget": row["budget"],
        "token": row["token"],
    }


def create_eval_user(diet: str, allergens: List[str], city: str, budget: int) -> Dict[str, Any]:
    uid = f"U_{uuid.uuid4().hex[:10]}"
    token = f"twg_{secrets.token_urlsafe(24)}"
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO users (id, email, password_hash, name, address, city, diet, allergens_json, budget, token, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            uid,
            f"{uid.lower()}@eval.twiggy.in",
            "eval",
            f"Eval User ({city})",
            f"Central {city}",
            city,
            diet,
            json.dumps([a.lower() for a in allergens]),
            budget,
            token,
            time.time(),
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    conn.close()
    return _row_to_user(row)


def signup_user(email: str, password: str, name: str, address: str, city: str, diet: str, allergens: List[str], budget: int) -> Dict[str, Any]:
    uid = f"U_{uuid.uuid4().hex[:10]}"
    token = f"twg_{secrets.token_urlsafe(24)}"
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO users (id, email, password_hash, name, address, city, diet, allergens_json, budget, token, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                email.lower().strip(),
                password,
                name,
                address,
                city,
                diet,
                json.dumps([a.lower() for a in allergens]),
                budget,
                token,
                time.time(),
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise ValueError("Email already registered")
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    conn.close()
    return _row_to_user(row)


def login_user(email: str, password: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM users WHERE email = ? AND password_hash = ?",
        (email.lower().strip(), password),
    ).fetchone()
    conn.close()
    return _row_to_user(row) if row else None


def get_user_by_token(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE token = ?", (token,)).fetchone()
    conn.close()
    return _row_to_user(row) if row else None


def update_user_profile(user_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_conn()
    fields = []
    vals: List[Any] = []
    for k in ("name", "address", "city", "diet", "budget"):
        if k in updates and updates[k] is not None:
            fields.append(f"{k} = ?")
            vals.append(updates[k])
    if "allergens" in updates and updates["allergens"] is not None:
        fields.append("allergens_json = ?")
        vals.append(json.dumps([a.lower() for a in updates["allergens"]]))
    if fields:
        vals.append(user_id)
        conn.execute(f"UPDATE users SET {', '.join(fields)} WHERE id = ?", vals)
        conn.commit()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return _row_to_user(row)
