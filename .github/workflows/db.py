"""SQLite database initialization and idempotent dataset seeding."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.config import DB_PATH, DISHES_FILE, RESTAURANTS_FILE

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    diet TEXT NOT NULL DEFAULT 'nonveg',
    allergens_json TEXT NOT NULL DEFAULT '[]',
    city TEXT NOT NULL DEFAULT 'Bengaluru',
    address TEXT NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    budget INTEGER NOT NULL DEFAULT 500,
    is_eval INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    label TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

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
    rating REAL NOT NULL,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_restaurants_city ON restaurants(city);
CREATE INDEX IF NOT EXISTS idx_restaurants_cuisine ON restaurants(cuisine);
CREATE INDEX IF NOT EXISTS idx_dishes_restaurant ON dishes(restaurant_id);

CREATE TABLE IF NOT EXISTS carts (
    user_id TEXT PRIMARY KEY,
    restaurant_id TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id)
);

CREATE TABLE IF NOT EXISTS cart_items (
    user_id TEXT NOT NULL,
    dish_id TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    note TEXT,
    PRIMARY KEY (user_id, dish_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (dish_id) REFERENCES dishes(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS order_previews (
    confirmation_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    items_json TEXT NOT NULL,
    subtotal INTEGER NOT NULL,
    delivery_fee INTEGER NOT NULL,
    taxes INTEGER NOT NULL,
    total INTEGER NOT NULL,
    eta_minutes INTEGER NOT NULL,
    delivery_address TEXT NOT NULL,
    delivery_note TEXT,
    requires_high_value_confirm INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    restaurant_name TEXT NOT NULL,
    confirmation_id TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL,
    items_json TEXT NOT NULL,
    subtotal INTEGER NOT NULL,
    delivery_fee INTEGER NOT NULL,
    taxes INTEGER NOT NULL,
    total INTEGER NOT NULL,
    eta_minutes INTEGER NOT NULL,
    delivery_address TEXT NOT NULL,
    delivery_note TEXT,
    cancel_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS order_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_memory (
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    restaurant_name TEXT NOT NULL,
    dish_id TEXT NOT NULL,
    dish_name TEXT NOT NULL,
    order_count INTEGER NOT NULL DEFAULT 1,
    last_ordered_at TEXT NOT NULL,
    PRIMARY KEY (user_id, dish_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
"""


def get_conn(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: str | None = None) -> dict[str, int]:
    """Create tables and idempotently seed restaurants and dishes."""
    conn = get_conn(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        rest_count = conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
        dish_count = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]

        if rest_count == 0 and RESTAURANTS_FILE.exists():
            restaurants = json.loads(RESTAURANTS_FILE.read_text(encoding="utf-8"))
            conn.executemany(
                """
                INSERT INTO restaurants
                    (id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["id"],
                        r["name"],
                        r["city"],
                        r["cuisine"],
                        r["description"],
                        float(r["lat"]),
                        float(r["lng"]),
                        float(r["rating"]),
                        r["open_hours"],
                        1 if r["is_open"] else 0,
                        int(r["price_band"]),
                    )
                    for r in restaurants
                ],
            )
            rest_count = len(restaurants)

        if dish_count == 0 and DISHES_FILE.exists():
            dishes = json.loads(DISHES_FILE.read_text(encoding="utf-8"))
            conn.executemany(
                """
                INSERT INTO dishes
                    (id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens_json, price, prep_minutes, rating)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        d["id"],
                        d["restaurant_id"],
                        d["name"],
                        d["veg_type"],
                        1 if d.get("jain_friendly") else 0,
                        int(d["spice_level"]),
                        json.dumps(d.get("allergens") or []),
                        int(d["price"]),
                        int(d["prep_minutes"]),
                        float(d["rating"]),
                    )
                    for d in dishes
                ],
            )
            dish_count = len(dishes)

        conn.commit()
        return {"restaurants": rest_count, "dishes": dish_count}
    finally:
        conn.close()


def row_to_restaurant(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "city": row["city"],
        "cuisine": row["cuisine"],
        "description": row["description"],
        "lat": float(row["lat"]),
        "lng": float(row["lng"]),
        "rating": float(row["rating"]),
        "open_hours": row["open_hours"],
        "is_open": bool(row["is_open"]),
        "price_band": int(row["price_band"]),
    }


def row_to_dish(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "restaurant_id": row["restaurant_id"],
        "name": row["name"],
        "veg_type": row["veg_type"],
        "jain_friendly": bool(row["jain_friendly"]),
        "spice_level": int(row["spice_level"]),
        "allergens": json.loads(row["allergens_json"]),
        "price": int(row["price"]),
        "prep_minutes": int(row["prep_minutes"]),
        "rating": float(row["rating"]),
    }


def row_to_user(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "diet": row["diet"],
        "allergens": json.loads(row["allergens_json"]),
        "city": row["city"],
        "address": row["address"],
        "lat": float(row["lat"]),
        "lng": float(row["lng"]),
        "budget": int(row["budget"]),
        "is_eval": bool(row["is_eval"]),
        "created_at": row["created_at"],
    }
