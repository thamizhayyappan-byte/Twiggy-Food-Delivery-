"""Authentication, password hashing, bearer tokens, and profile management."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import default_city_location
from app.db import get_conn, row_to_user
from app.guardrails import normalize_allergens, normalize_diet


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_token(user_id: str, label: str = "session", db_path: str | None = None) -> str:
    raw = f"twg_{secrets.token_urlsafe(32)}"
    token_hash = _hash_token(raw)
    conn = get_conn(db_path)
    try:
        conn.execute(
            "INSERT INTO tokens (token_hash, user_id, label, created_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, label, utc_now_iso()),
        )
        conn.commit()
    finally:
        conn.close()
    return raw


def create_user(
    *,
    email: str,
    password: str,
    name: str,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    address: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    budget: int = 500,
    is_eval: bool = False,
    db_path: str | None = None,
) -> tuple[dict[str, Any], str]:
    norm_email = email.strip().lower()
    if not norm_email or "@" not in norm_email:
        raise ValueError("Valid email is required.")
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters.")

    norm_diet = normalize_diet(diet)
    norm_allergens = normalize_allergens(allergens)
    norm_city, def_lat, def_lng, def_addr = default_city_location(city)
    final_addr = (address or "").strip() or def_addr
    final_lat = float(lat) if lat is not None else def_lat
    final_lng = float(lng) if lng is not None else def_lng
    final_budget = max(50, int(budget))

    user_id = f"U_{uuid.uuid4().hex[:12]}"
    salt = secrets.token_hex(16)
    pwd_hash = _hash_password(password, salt)

    conn = get_conn(db_path)
    try:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
        if existing:
            raise ValueError("An account with this email already exists.")
        conn.execute(
            """
            INSERT INTO users
                (id, email, name, password_hash, password_salt, diet, allergens_json,
                 city, address, lat, lng, budget, is_eval, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                norm_email,
                name.strip() or "Twiggy User",
                pwd_hash,
                salt,
                norm_diet,
                json.dumps(norm_allergens),
                norm_city,
                final_addr,
                final_lat,
                final_lng,
                final_budget,
                1 if is_eval else 0,
                utc_now_iso(),
            ),
        )
        conn.commit()
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        conn.close()

    user = row_to_user(user_row)
    assert user is not None
    token = issue_token(user_id, label="eval" if is_eval else "signup", db_path=db_path)
    return user, token


def create_eval_user_and_token(profile: dict[str, Any], db_path: str | None = None) -> tuple[dict[str, Any], str]:
    """Create a fresh isolated user for POST /api/eval/token."""
    suffix = uuid.uuid4().hex[:10]
    email = f"eval-{suffix}@twiggy.local"
    password = secrets.token_urlsafe(16)
    name = profile.get("name") or f"Eval User {suffix[:4]}"
    diet = profile.get("diet", "nonveg")
    allergens = profile.get("allergens") or []
    city = profile.get("city", "Bengaluru")
    address = profile.get("address")
    lat = profile.get("lat")
    lng = profile.get("lng")
    budget = int(profile.get("budget", 500) or 500)
    return create_user(
        email=email,
        password=password,
        name=name,
        diet=diet,
        allergens=allergens,
        city=city,
        address=address,
        lat=lat,
        lng=lng,
        budget=budget,
        is_eval=True,
        db_path=db_path,
    )


def authenticate_user(email: str, password: str, db_path: str | None = None) -> tuple[dict[str, Any], str]:
    norm_email = email.strip().lower()
    conn = get_conn(db_path)
    try:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (norm_email,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise ValueError("Invalid email or password.")
    expected = row["password_hash"]
    actual = _hash_password(password, row["password_salt"])
    if not hmac.compare_digest(expected, actual):
        raise ValueError("Invalid email or password.")
    user = row_to_user(row)
    assert user is not None
    token = issue_token(user["id"], label="login", db_path=db_path)
    return user, token


def get_user_by_token(token: str | None, db_path: str | None = None) -> dict[str, Any] | None:
    if not token:
        return None
    token_hash = _hash_token(token.strip())
    conn = get_conn(db_path)
    try:
        row = conn.execute(
            """
            SELECT u.* FROM users u
            JOIN tokens t ON t.user_id = u.id
            WHERE t.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
    finally:
        conn.close()
    return row_to_user(row)


def update_user_profile(user_id: str, updates: dict[str, Any], db_path: str | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise ValueError("User not found.")
        current = row_to_user(row)
        assert current is not None

        name = str(updates.get("name", current["name"])).strip() or current["name"]
        diet = normalize_diet(updates["diet"]) if "diet" in updates and updates["diet"] is not None else current["diet"]
        allergens = (
            normalize_allergens(updates["allergens"])
            if "allergens" in updates and updates["allergens"] is not None
            else current["allergens"]
        )
        city_input = updates.get("city", current["city"])
        city, def_lat, def_lng, def_addr = default_city_location(city_input)
        city_changed = city != current["city"]

        if "address" in updates and updates["address"] is not None and str(updates["address"]).strip():
            address = str(updates["address"]).strip()
        elif city_changed:
            address = def_addr
        else:
            address = current["address"]

        lat = float(updates["lat"]) if updates.get("lat") is not None else (def_lat if city_changed else current["lat"])
        lng = float(updates["lng"]) if updates.get("lng") is not None else (def_lng if city_changed else current["lng"])
        budget = max(50, int(updates["budget"])) if updates.get("budget") is not None else current["budget"]

        conn.execute(
            """
            UPDATE users
            SET name = ?, diet = ?, allergens_json = ?, city = ?, address = ?, lat = ?, lng = ?, budget = ?
            WHERE id = ?
            """,
            (name, diet, json.dumps(allergens), city, address, lat, lng, budget, user_id),
        )
        conn.commit()
        updated_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        conn.close()
    user = row_to_user(updated_row)
    assert user is not None
    return user


def extract_bearer_token(auth_header: str | None) -> str | None:
    if not auth_header:
        return None
    parts = auth_header.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None
