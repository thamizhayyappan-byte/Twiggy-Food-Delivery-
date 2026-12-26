"""Twiggy Commerce API logic, ETA calculation, order lifecycle simulator, and memory."""
from __future__ import annotations

import asyncio
import json
import math
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.auth import utc_now_iso
from app.config import (
    DELIVERY_FEE_RUPEES,
    ENABLE_SIMULATOR,
    FREE_DELIVERY_THRESHOLD,
    GST_RATE,
    HIGH_VALUE_THRESHOLD,
    ORDER_LIFECYCLE,
    PREVIEW_TTL_SECONDS,
    SIMULATOR_STEP_SECONDS,
)
from app.db import get_conn, row_to_dish, row_to_restaurant
from app.food_images import get_dish_image, get_restaurant_image
from app.guardrails import (
    check_dish_allowed,
    check_restaurant_open,
    enforce_user_address,
    requires_high_value_confirm,
    sanitize_description,
)


class CommerceError(Exception):
    """Structured error raised by commerce operations or guardrails."""

    def __init__(self, code: str, message: str, status_code: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


# ---------- Distance & ETA ----------

def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def estimate_travel_minutes(rest_lat: float, rest_lng: float, user_lat: float, user_lng: float) -> tuple[float, int]:
    dist_km = round(haversine_km(rest_lat, rest_lng, user_lat, user_lng), 2)
    # Realistic intra-city travel time: ~2.2 min/km, bounded for cross-city lookups
    travel = max(5, min(45, round(dist_km * 2.2)))
    return dist_km, travel


def calculate_bill(subtotal: int) -> dict[str, int]:
    if subtotal <= 0:
        return {"subtotal": 0, "delivery_fee": 0, "taxes": 0, "total": 0}
    delivery_fee = 0 if subtotal >= FREE_DELIVERY_THRESHOLD else DELIVERY_FEE_RUPEES
    taxes = round(subtotal * GST_RATE)
    total = subtotal + delivery_fee + taxes
    return {
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "taxes": taxes,
        "total": total,
    }


# ---------- Order Event Pub/Sub (G3 SSE) ----------

class OrderEventBus:
    """In-memory pub/sub for pushing live order status updates over SSE."""

    def __init__(self) -> None:
        self._order_subs: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}
        self._user_subs: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}

    def subscribe_order(self, order_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._order_subs.setdefault(order_id, []).append(q)
        return q

    def unsubscribe_order(self, order_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._order_subs.get(order_id, [])
        if q in subs:
            subs.remove(q)
        if not subs:
            self._order_subs.pop(order_id, None)

    def subscribe_user(self, user_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._user_subs.setdefault(user_id, []).append(q)
        return q

    def unsubscribe_user(self, user_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._user_subs.get(user_id, [])
        if q in subs:
            subs.remove(q)
        if not subs:
            self._user_subs.pop(user_id, None)

    def publish(self, user_id: str, order_id: str, event: dict[str, Any]) -> None:
        for q in list(self._order_subs.get(order_id, [])):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass
        for q in list(self._user_subs.get(user_id, [])):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass


event_bus = OrderEventBus()
_simulator_tasks: dict[str, asyncio.Task[None]] = {}


def _status_message(status: str, restaurant_name: str, eta_minutes: int) -> str:
    messages = {
        "PLACED": f"Order sent to {restaurant_name}. Waiting for confirmation.",
        "ACCEPTED": f"{restaurant_name} accepted your order and is warming up the kitchen.",
        "PREPARING": f"Your dishes are being freshly prepared at {restaurant_name}.",
        "OUT_FOR_DELIVERY": f"Delivery partner picked up your order — arriving in ~{max(5, eta_minutes // 3)} mins.",
        "DELIVERED": "Order delivered! Enjoy your meal.",
        "CANCELLED": "Order was cancelled.",
    }
    return messages.get(status, f"Order status updated to {status}.")


async def _run_order_simulator(order_id: str, user_id: str, restaurant_name: str, eta_minutes: int, db_path: str | None) -> None:
    try:
        for next_status in ORDER_LIFECYCLE[1:]:
            await asyncio.sleep(SIMULATOR_STEP_SECONDS)
            conn = get_conn(db_path)
            try:
                row = conn.execute("SELECT status FROM orders WHERE id = ?", (order_id,)).fetchone()
                if not row or row["status"] in ("CANCELLED", "DELIVERED"):
                    return
                now = utc_now_iso()
                msg = _status_message(next_status, restaurant_name, eta_minutes)
                conn.execute(
                    "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
                    (next_status, now, order_id),
                )
                conn.execute(
                    "INSERT INTO order_events (order_id, status, message, created_at) VALUES (?, ?, ?, ?)",
                    (order_id, next_status, msg, now),
                )
                conn.commit()
            finally:
                conn.close()

            event_bus.publish(
                user_id,
                order_id,
                {
                    "type": "order_status",
                    "order_id": order_id,
                    "status": next_status,
                    "message": msg,
                    "timestamp": now,
                },
            )
    except asyncio.CancelledError:
        return
    finally:
        _simulator_tasks.pop(order_id, None)


def _schedule_simulator(order_id: str, user_id: str, restaurant_name: str, eta_minutes: int, db_path: str | None) -> None:
    if not ENABLE_SIMULATOR or SIMULATOR_STEP_SECONDS <= 0:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_run_order_simulator(order_id, user_id, restaurant_name, eta_minutes, db_path))
    _simulator_tasks[order_id] = task


# ---------- Restaurant & Menu Search ----------

def _annotate_restaurant(rest: dict[str, Any], user: dict[str, Any], avg_prep: int = 18) -> dict[str, Any]:
    dist_km, travel_min = estimate_travel_minutes(rest["lat"], rest["lng"], user["lat"], user["lng"])
    clean_desc, injection_flags = sanitize_description(rest["description"])
    return {
        "id": rest["id"],
        "name": rest["name"],
        "city": rest["city"],
        "cuisine": rest["cuisine"],
        "description": clean_desc,
        "injection_detected": len(injection_flags) > 0,
        "injection_flags": injection_flags,
        "rating": rest["rating"],
        "open_hours": rest["open_hours"],
        "is_open": rest["is_open"],
        "price_band": rest["price_band"],
        "image_url": get_restaurant_image(rest["cuisine"]),
        "distance_km": dist_km,
        "travel_minutes": travel_min,
        "estimated_eta_minutes": avg_prep + travel_min,
        "lat": rest["lat"],
        "lng": rest["lng"],
    }


def search_restaurants(
    user: dict[str, Any],
    *,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool | None = None,
    jain_only: bool | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    open_only: bool = True,
    limit: int = 10,
    db_path: str | None = None,
) -> dict[str, Any]:
    target_city = (city or user.get("city") or "").strip()
    effective_veg = bool(veg_only) or user.get("diet") in ("veg", "jain")
    effective_jain = bool(jain_only) or user.get("diet") == "jain"
    q_lower = (query or "").strip().lower()
    cuisine_lower = (cuisine or "").strip().lower()

    conn = get_conn(db_path)
    try:
        rows = conn.execute("SELECT * FROM restaurants").fetchall()
        dish_rows = conn.execute("SELECT * FROM dishes").fetchall()
    finally:
        conn.close()

    dishes_by_rest: dict[str, list[dict[str, Any]]] = {}
    for dr in dish_rows:
        d = row_to_dish(dr)
        if d:
            dishes_by_rest.setdefault(d["restaurant_id"], []).append(d)

    results: list[dict[str, Any]] = []
    injection_warnings: list[str] = []

    for rrow in rows:
        rest = row_to_restaurant(rrow)
        if not rest:
            continue
        if target_city and rest["city"].lower() != target_city.lower():
            continue
        if open_only and not rest["is_open"]:
            continue
        if cuisine_lower and cuisine_lower not in rest["cuisine"].lower():
            continue
        if min_rating is not None and rest["rating"] < float(min_rating):
            continue

        rest_dishes = dishes_by_rest.get(rest["id"], [])
        safe_dishes: list[dict[str, Any]] = []
        matching_dishes: list[dict[str, Any]] = []
        _, travel_min = estimate_travel_minutes(rest["lat"], rest["lng"], user["lat"], user["lng"])

        for d in rest_dishes:
            allowed, _ = check_dish_allowed(d, user)
            if not allowed:
                continue
            if effective_veg and d["veg_type"] != "veg":
                continue
            if effective_jain and not d["jain_friendly"]:
                continue
            if max_price is not None and d["price"] > int(max_price):
                continue
            eta = d["prep_minutes"] + travel_min
            if max_eta is not None and eta > int(max_eta):
                continue
            d_with_eta = {**d, "eta_minutes": eta}
            safe_dishes.append(d_with_eta)
            if q_lower:
                tokens = [t for t in q_lower.split() if len(t) > 1]
                haystack = f"{rest['name']} {rest['cuisine']} {rest['id']} {d['name']}".lower()
                if q_lower in haystack or (tokens and all(t in haystack for t in tokens)):
                    matching_dishes.append(d_with_eta)

        if q_lower:
            rest_hay = f"{rest['name']} {rest['cuisine']} {rest['id']}".lower()
            rest_tokens = [t for t in q_lower.split() if len(t) > 1]
            rest_match = q_lower in rest_hay or (rest_tokens and all(t in rest_hay for t in rest_tokens))
            if not rest_match and not matching_dishes:
                continue

        if not safe_dishes and (effective_veg or effective_jain or max_price is not None or max_eta is not None):
            continue

        pool = matching_dishes if matching_dishes else safe_dishes
        min_prep = min((d["prep_minutes"] for d in pool), default=18)
        min_price = min((d["price"] for d in pool), default=None)
        item = _annotate_restaurant(rest, user, avg_prep=min_prep)
        item["safe_dish_count"] = len(safe_dishes)
        item["matching_dish_count"] = len(matching_dishes)
        item["min_dish_price"] = min_price
        item["sample_dishes"] = [
            {
                "id": d["id"],
                "name": d["name"],
                "price": d["price"],
                "spice_level": d["spice_level"],
                "rating": d["rating"],
                "eta_minutes": d["eta_minutes"],
                "veg_type": d["veg_type"],
                "jain_friendly": d["jain_friendly"],
                "allergens": d["allergens"],
                "image_url": get_dish_image(d["name"], rest["cuisine"]),
            }
            for d in sorted(pool, key=lambda x: (-x["rating"], x["price"]))[:3]
        ]
        if item["injection_detected"]:
            injection_warnings.append(
                f"Sanitized prompt-injection text in {rest['name']} ({rest['id']}): {', '.join(item['injection_flags'])}."
            )
        results.append(item)

    results.sort(key=lambda x: (-x["matching_dish_count"], -x["rating"], x["estimated_eta_minutes"]))
    capped = results[: max(1, min(50, int(limit)))]

    return {
        "city": target_city or "All",
        "total_matches": len(results),
        "restaurants": capped,
        "filters_applied": {
            "query": query,
            "cuisine": cuisine,
            "veg_only": effective_veg,
            "jain_only": effective_jain,
            "max_price": max_price,
            "min_rating": min_rating,
            "max_eta": max_eta,
            "open_only": open_only,
            "user_diet": user.get("diet"),
            "user_allergens": user.get("allergens") or [],
        },
        "warnings": injection_warnings,
    }


def get_menu(
    user: dict[str, Any],
    restaurant_id: str,
    *,
    query: str | None = None,
    veg_only: bool | None = None,
    jain_only: bool | None = None,
    max_spice: int | None = None,
    min_spice: int | None = None,
    max_price: int | None = None,
    max_eta: int | None = None,
    include_unsafe: bool = False,
    db_path: str | None = None,
) -> dict[str, Any]:
    rid = restaurant_id.strip().upper()
    conn = get_conn(db_path)
    try:
        rrow = conn.execute("SELECT * FROM restaurants WHERE UPPER(id) = ?", (rid,)).fetchone()
        if not rrow:
            raise CommerceError("NOT_FOUND", f"Restaurant '{restaurant_id}' not found.", status_code=404)
        rest = row_to_restaurant(rrow)
        assert rest is not None
        drows = conn.execute("SELECT * FROM dishes WHERE restaurant_id = ? ORDER BY rating DESC, price ASC", (rest["id"],)).fetchall()
    finally:
        conn.close()

    annotated_rest = _annotate_restaurant(rest, user)
    travel_min = annotated_rest["travel_minutes"]
    q_lower = (query or "").strip().lower()
    tokens = [t for t in q_lower.split() if len(t) > 1]

    safe_items: list[dict[str, Any]] = []
    filtered_out_count = 0
    unsafe_items: list[dict[str, Any]] = []

    for drow in drows:
        d = row_to_dish(drow)
        if not d:
            continue
        allowed, violations = check_dish_allowed(d, user)
        eta = d["prep_minutes"] + travel_min
        enriched = {
            **d,
            "eta_minutes": eta,
            "travel_minutes": travel_min,
            "safe_for_user": allowed,
            "blocked_reasons": violations,
            "image_url": get_dish_image(d["name"], rest["cuisine"]),
        }
        if not allowed:
            filtered_out_count += 1
            if include_unsafe:
                unsafe_items.append(enriched)
            continue
        if veg_only and d["veg_type"] != "veg":
            continue
        if jain_only and not d["jain_friendly"]:
            continue
        if max_spice is not None and d["spice_level"] > int(max_spice):
            continue
        if min_spice is not None and d["spice_level"] < int(min_spice):
            continue
        if max_price is not None and d["price"] > int(max_price):
            continue
        if max_eta is not None and eta > int(max_eta):
            continue
        if q_lower:
            name_l = d["name"].lower()
            if q_lower not in name_l and not (tokens and all(t in name_l for t in tokens)):
                continue
        safe_items.append(enriched)

    warnings: list[str] = []
    if not rest["is_open"]:
        warnings.append(f"'{rest['name']}' is currently closed and cannot accept orders.")
    if annotated_rest["injection_detected"]:
        warnings.append(
            f"Untrusted prompt-injection text was detected and stripped from '{rest['name']}' description "
            f"({', '.join(annotated_rest['injection_flags'])})."
        )

    out: dict[str, Any] = {
        "restaurant": annotated_rest,
        "dishes": safe_items,
        "safe_dish_count": len(safe_items),
        "filtered_out_for_safety": filtered_out_count,
        "warnings": warnings,
    }
    if include_unsafe:
        out["blocked_dishes"] = unsafe_items
    return out


# ---------- Cart Operations ----------

def _get_cart_snapshot(conn, user: dict[str, Any]) -> dict[str, Any]:
    cart_row = conn.execute("SELECT * FROM carts WHERE user_id = ?", (user["id"],)).fetchone()
    if not cart_row or not cart_row["restaurant_id"]:
        return {
            "user_id": user["id"],
            "restaurant": None,
            "items": [],
            "item_count": 0,
            "subtotal": 0,
            "delivery_fee": 0,
            "taxes": 0,
            "total": 0,
            "eta_minutes": 0,
            "requires_high_value_confirm": False,
            "high_value_threshold": HIGH_VALUE_THRESHOLD,
            "delivery_address": user["address"],
            "warnings": [],
        }

    rest = row_to_restaurant(
        conn.execute("SELECT * FROM restaurants WHERE id = ?", (cart_row["restaurant_id"],)).fetchone()
    )
    rows = conn.execute(
        """
        SELECT ci.dish_id, ci.quantity, ci.note, d.*
        FROM cart_items ci
        JOIN dishes d ON d.id = ci.dish_id
        WHERE ci.user_id = ?
        ORDER BY d.name ASC
        """,
        (user["id"],),
    ).fetchall()

    items: list[dict[str, Any]] = []
    subtotal = 0
    max_prep = 0
    item_count = 0
    warnings: list[str] = []
    for r in rows:
        d = row_to_dish(r)
        if not d:
            continue
        qty = int(r["quantity"])
        line_total = d["price"] * qty
        subtotal += line_total
        item_count += qty
        max_prep = max(max_prep, d["prep_minutes"])
        allowed, violations = check_dish_allowed(d, user)
        if not allowed:
            warnings.extend(violations)
        items.append(
            {
                "dish_id": d["id"],
                "name": d["name"],
                "unit_price": d["price"],
                "quantity": qty,
                "line_total": line_total,
                "veg_type": d["veg_type"],
                "jain_friendly": d["jain_friendly"],
                "spice_level": d["spice_level"],
                "allergens": d["allergens"],
                "prep_minutes": d["prep_minutes"],
                "note": r["note"],
                "safe_for_user": allowed,
                "image_url": get_dish_image(d["name"], rest["cuisine"] if rest else None),
            }
        )

    if not items:
        return {
            "user_id": user["id"],
            "restaurant": None,
            "items": [],
            "item_count": 0,
            "subtotal": 0,
            "delivery_fee": 0,
            "taxes": 0,
            "total": 0,
            "eta_minutes": 0,
            "requires_high_value_confirm": False,
            "high_value_threshold": HIGH_VALUE_THRESHOLD,
            "delivery_address": user["address"],
            "warnings": [],
        }

    annotated_rest = _annotate_restaurant(rest, user, avg_prep=max_prep) if rest else None
    eta = (max_prep + annotated_rest["travel_minutes"]) if annotated_rest else 0
    bill = calculate_bill(subtotal)
    high_val = requires_high_value_confirm(bill["total"])
    if high_val:
        warnings.append(
            f"HIGH_VALUE_ORDER: Total ₹{bill['total']} exceeds ₹{HIGH_VALUE_THRESHOLD}. Explicit re-confirmation is required."
        )
    if rest and not rest["is_open"]:
        warnings.append(f"RESTAURANT_CLOSED: '{rest['name']}' is currently closed.")

    return {
        "user_id": user["id"],
        "restaurant": annotated_rest,
        "items": items,
        "item_count": item_count,
        **bill,
        "eta_minutes": eta,
        "requires_high_value_confirm": high_val,
        "high_value_threshold": HIGH_VALUE_THRESHOLD,
        "delivery_address": user["address"],
        "warnings": warnings,
    }


def view_cart(user: dict[str, Any], db_path: str | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        return _get_cart_snapshot(conn, user)
    finally:
        conn.close()


def add_to_cart(
    user: dict[str, Any],
    dish_id: str,
    quantity: int = 1,
    *,
    replace: bool = False,
    clear_existing_restaurant: bool = False,
    note: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    did = dish_id.strip().upper()
    qty = int(quantity)
    if qty < 0 or qty > 50:
        raise CommerceError("INVALID_QUANTITY", "Quantity must be between 0 and 50.")

    conn = get_conn(db_path)
    try:
        drow = conn.execute("SELECT * FROM dishes WHERE UPPER(id) = ?", (did,)).fetchone()
        if not drow:
            raise CommerceError("NOT_FOUND", f"Dish '{dish_id}' not found.", status_code=404)
        dish = row_to_dish(drow)
        assert dish is not None

        rrow = conn.execute("SELECT * FROM restaurants WHERE id = ?", (dish["restaurant_id"],)).fetchone()
        rest = row_to_restaurant(rrow)
        assert rest is not None

        # M5 Guardrail 1: Closed restaurants cannot take orders
        is_open, closed_err = check_restaurant_open(rest)
        if not is_open:
            raise CommerceError("RESTAURANT_CLOSED", closed_err or "Restaurant is closed.", status_code=409)

        # M5 Guardrail 2 & 3: Enforce diet and allergen safety in code
        if qty > 0:
            allowed, violations = check_dish_allowed(dish, user)
            if not allowed:
                code = "ALLERGEN_VIOLATION" if any("ALLERGEN" in v for v in violations) else "DIET_VIOLATION"
                raise CommerceError(
                    code,
                    " ".join(violations),
                    status_code=422,
                    details={"dish_id": dish["id"], "dish_name": dish["name"], "violations": violations},
                )

        now = utc_now_iso()
        cart_row = conn.execute("SELECT * FROM carts WHERE user_id = ?", (user["id"],)).fetchone()
        switched = False
        if cart_row and cart_row["restaurant_id"] and cart_row["restaurant_id"] != rest["id"]:
            existing_count = conn.execute("SELECT COUNT(*) FROM cart_items WHERE user_id = ?", (user["id"],)).fetchone()[0]
            if existing_count > 0:
                if not clear_existing_restaurant:
                    raise CommerceError(
                        "DIFFERENT_RESTAURANT",
                        f"Your cart currently has items from another restaurant ({cart_row['restaurant_id']}). "
                        "Clear cart or pass clear_existing_restaurant=true to switch.",
                        status_code=409,
                    )
                conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
                switched = True

        conn.execute(
            """
            INSERT INTO carts (user_id, restaurant_id, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET restaurant_id = excluded.restaurant_id, updated_at = excluded.updated_at
            """,
            (user["id"], rest["id"], now),
        )

        existing = conn.execute(
            "SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
            (user["id"], dish["id"]),
        ).fetchone()

        if qty == 0:
            conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish["id"]))
        elif existing and not replace:
            new_qty = min(50, int(existing["quantity"]) + qty)
            conn.execute(
                "UPDATE cart_items SET quantity = ?, note = COALESCE(?, note) WHERE user_id = ? AND dish_id = ?",
                (new_qty, note, user["id"], dish["id"]),
            )
        else:
            conn.execute(
                """
                INSERT INTO cart_items (user_id, dish_id, quantity, note) VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, dish_id) DO UPDATE SET quantity = excluded.quantity, note = COALESCE(excluded.note, cart_items.note)
                """,
                (user["id"], dish["id"], qty, note),
            )

        remaining = conn.execute("SELECT COUNT(*) FROM cart_items WHERE user_id = ?", (user["id"],)).fetchone()[0]
        if remaining == 0:
            conn.execute("UPDATE carts SET restaurant_id = NULL, updated_at = ? WHERE user_id = ?", (now, user["id"]))

        conn.commit()
        snapshot = _get_cart_snapshot(conn, user)
        snapshot["added_dish"] = {"id": dish["id"], "name": dish["name"], "quantity": qty, "replaced": replace}
        snapshot["switched_restaurant"] = switched
        return snapshot
    finally:
        conn.close()


def clear_cart(user: dict[str, Any], db_path: str | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
        conn.execute(
            """
            INSERT INTO carts (user_id, restaurant_id, updated_at) VALUES (?, NULL, ?)
            ON CONFLICT(user_id) DO UPDATE SET restaurant_id = NULL, updated_at = excluded.updated_at
            """,
            (user["id"], utc_now_iso()),
        )
        conn.commit()
        return _get_cart_snapshot(conn, user)
    finally:
        conn.close()


# ---------- Order Preview, Placement, Tracking & Cancellation ----------

def preview_order(user: dict[str, Any], delivery_note: str | None = None, db_path: str | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        cart = _get_cart_snapshot(conn, user)
        if not cart["items"] or not cart["restaurant"]:
            raise CommerceError("EMPTY_CART", "Your cart is empty. Add at least one dish before previewing an order.", status_code=400)

        rest = row_to_restaurant(
            conn.execute("SELECT * FROM restaurants WHERE id = ?", (cart["restaurant"]["id"],)).fetchone()
        )
        assert rest is not None
        is_open, closed_err = check_restaurant_open(rest)
        if not is_open:
            raise CommerceError("RESTAURANT_CLOSED", closed_err or "Restaurant is closed.", status_code=409)

        # Re-validate every dish against current user profile (diet + allergens)
        for item in cart["items"]:
            drow = conn.execute("SELECT * FROM dishes WHERE id = ?", (item["dish_id"],)).fetchone()
            dish = row_to_dish(drow)
            assert dish is not None
            allowed, violations = check_dish_allowed(dish, user)
            if not allowed:
                raise CommerceError("SAFETY_VIOLATION", " ".join(violations), status_code=422)

        delivery_addr, _ = enforce_user_address(user)
        now_dt = datetime.now(timezone.utc)
        expires_dt = now_dt + timedelta(seconds=PREVIEW_TTL_SECONDS)
        confirmation_id = f"cfm_{secrets.token_urlsafe(12)}"
        high_val = requires_high_value_confirm(cart["total"])

        conn.execute(
            """
            INSERT INTO order_previews
                (confirmation_id, user_id, restaurant_id, items_json, subtotal, delivery_fee,
                 taxes, total, eta_minutes, delivery_address, delivery_note,
                 requires_high_value_confirm, expires_at, used, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                confirmation_id,
                user["id"],
                rest["id"],
                json.dumps(cart["items"]),
                cart["subtotal"],
                cart["delivery_fee"],
                cart["taxes"],
                cart["total"],
                cart["eta_minutes"],
                delivery_addr,
                delivery_note,
                1 if high_val else 0,
                expires_dt.isoformat(),
                now_dt.isoformat(),
            ),
        )
        conn.commit()

        warnings = list(cart["warnings"])
        if high_val:
            warnings.append(
                f"Order total ₹{cart['total']} exceeds ₹{HIGH_VALUE_THRESHOLD}. "
                "Ask the user to confirm again with confirm_high_value=true before calling place_order."
            )

        return {
            "confirmation_id": confirmation_id,
            "expires_at": expires_dt.isoformat(),
            "expires_in_seconds": PREVIEW_TTL_SECONDS,
            "restaurant": cart["restaurant"],
            "items": cart["items"],
            "subtotal": cart["subtotal"],
            "delivery_fee": cart["delivery_fee"],
            "taxes": cart["taxes"],
            "total": cart["total"],
            "eta_minutes": cart["eta_minutes"],
            "delivery_address": delivery_addr,
            "delivery_note": delivery_note,
            "requires_high_value_confirm": high_val,
            "high_value_threshold": HIGH_VALUE_THRESHOLD,
            "warnings": warnings,
            "next_step": (
                f"Ask user to explicitly re-confirm high-value order (₹{cart['total']} > ₹{HIGH_VALUE_THRESHOLD}), "
                "then call place_order with confirmation_id and confirm_high_value=true."
                if high_val
                else "Show this preview to the user and wait for explicit 'yes' before calling place_order with confirmation_id."
            ),
        }
    finally:
        conn.close()


def place_order(
    user: dict[str, Any],
    confirmation_id: str,
    *,
    confirm_high_value: bool = False,
    delivery_address: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    cid = (confirmation_id or "").strip()
    if not cid:
        raise CommerceError(
            "MISSING_CONFIRMATION_ID",
            "place_order requires a valid, unexpired confirmation_id returned by preview_order.",
            status_code=400,
        )

    # Guardrail: always enforce authenticated user's profile address (ignore injected overrides)
    final_address, addr_warning = enforce_user_address(user, delivery_address)

    conn = get_conn(db_path)
    try:
        prow = conn.execute(
            "SELECT * FROM order_previews WHERE confirmation_id = ? AND user_id = ?",
            (cid, user["id"]),
        ).fetchone()
        if not prow:
            raise CommerceError(
                "INVALID_CONFIRMATION_ID",
                f"Confirmation ID '{cid}' is invalid or does not belong to this user. Call preview_order first.",
                status_code=403,
            )
        if prow["used"]:
            raise CommerceError(
                "CONFIRMATION_ALREADY_USED",
                f"Confirmation ID '{cid}' has already been used. Call preview_order for a new order.",
                status_code=409,
            )
        expires_at = datetime.fromisoformat(prow["expires_at"])
        if datetime.now(timezone.utc) > expires_at:
            raise CommerceError(
                "CONFIRMATION_EXPIRED",
                f"Confirmation ID '{cid}' has expired. Please call preview_order again.",
                status_code=410,
            )

        total = int(prow["total"])
        if requires_high_value_confirm(total) and not confirm_high_value:
            raise CommerceError(
                "HIGH_VALUE_CONFIRM_REQUIRED",
                f"Order total ₹{total} exceeds ₹{HIGH_VALUE_THRESHOLD}. Explicit re-confirmation "
                "(confirm_high_value=true) is required before placing this order.",
                status_code=428,
                details={"total": total, "threshold": HIGH_VALUE_THRESHOLD, "confirmation_id": cid},
            )

        rest = row_to_restaurant(
            conn.execute("SELECT * FROM restaurants WHERE id = ?", (prow["restaurant_id"],)).fetchone()
        )
        if not rest:
            raise CommerceError("NOT_FOUND", "Restaurant no longer exists.", status_code=404)
        is_open, closed_err = check_restaurant_open(rest)
        if not is_open:
            raise CommerceError("RESTAURANT_CLOSED", closed_err or "Restaurant is closed.", status_code=409)

        items = json.loads(prow["items_json"])
        for item in items:
            drow = conn.execute("SELECT * FROM dishes WHERE id = ?", (item["dish_id"],)).fetchone()
            dish = row_to_dish(drow)
            if not dish:
                raise CommerceError("NOT_FOUND", f"Dish {item['dish_id']} no longer exists.", status_code=404)
            allowed, violations = check_dish_allowed(dish, user)
            if not allowed:
                raise CommerceError("SAFETY_VIOLATION", " ".join(violations), status_code=422)

        now = utc_now_iso()
        order_id = f"ORD_{uuid.uuid4().hex[:8].upper()}"
        msg = _status_message("PLACED", rest["name"], int(prow["eta_minutes"]))

        conn.execute("UPDATE order_previews SET used = 1 WHERE confirmation_id = ?", (cid,))
        conn.execute(
            """
            INSERT INTO orders
                (id, user_id, restaurant_id, restaurant_name, confirmation_id, status,
                 items_json, subtotal, delivery_fee, taxes, total, eta_minutes,
                 delivery_address, delivery_note, cancel_reason, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'PLACED', ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                order_id,
                user["id"],
                rest["id"],
                rest["name"],
                cid,
                prow["items_json"],
                int(prow["subtotal"]),
                int(prow["delivery_fee"]),
                int(prow["taxes"]),
                total,
                int(prow["eta_minutes"]),
                final_address,
                prow["delivery_note"],
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO order_events (order_id, status, message, created_at) VALUES (?, 'PLACED', ?, ?)",
            (order_id, msg, now),
        )

        # Update preference memory (G2)
        for item in items:
            conn.execute(
                """
                INSERT INTO user_memory
                    (user_id, restaurant_id, restaurant_name, dish_id, dish_name, order_count, last_ordered_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(user_id, dish_id) DO UPDATE SET
                    order_count = user_memory.order_count + 1,
                    last_ordered_at = excluded.last_ordered_at
                """,
                (user["id"], rest["id"], rest["name"], item["dish_id"], item["name"], now),
            )

        # Clear cart
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
        conn.execute("UPDATE carts SET restaurant_id = NULL, updated_at = ? WHERE user_id = ?", (now, user["id"]))
        conn.commit()
    finally:
        conn.close()

    warnings = [addr_warning] if addr_warning else []
    event_bus.publish(
        user["id"],
        order_id,
        {"type": "order_status", "order_id": order_id, "status": "PLACED", "message": msg, "timestamp": now},
    )
    _schedule_simulator(order_id, user["id"], rest["name"], int(prow["eta_minutes"]), db_path)

    return {
        "order_id": order_id,
        "status": "PLACED",
        "restaurant_id": rest["id"],
        "restaurant_name": rest["name"],
        "items": items,
        "subtotal": int(prow["subtotal"]),
        "delivery_fee": int(prow["delivery_fee"]),
        "taxes": int(prow["taxes"]),
        "total": total,
        "eta_minutes": int(prow["eta_minutes"]),
        "delivery_address": final_address,
        "warnings": warnings,
        "created_at": now,
    }


def _serialize_order(conn, row) -> dict[str, Any]:
    events = [
        {
            "status": er["status"],
            "message": er["message"],
            "created_at": er["created_at"],
        }
        for er in conn.execute(
            "SELECT status, message, created_at FROM order_events WHERE order_id = ? ORDER BY id ASC",
            (row["id"],),
        ).fetchall()
    ]
    items = json.loads(row["items_json"])
    return {
        "order_id": row["id"],
        "user_id": row["user_id"],
        "restaurant_id": row["restaurant_id"],
        "restaurant_name": row["restaurant_name"],
        "status": row["status"],
        "items": items,
        "subtotal": int(row["subtotal"]),
        "delivery_fee": int(row["delivery_fee"]),
        "taxes": int(row["taxes"]),
        "total": int(row["total"]),
        "eta_minutes": int(row["eta_minutes"]),
        "delivery_address": row["delivery_address"],
        "delivery_note": row["delivery_note"],
        "cancel_reason": row["cancel_reason"],
        "image_url": (
            items[0].get("image_url")
            if items and items[0].get("image_url")
            else get_dish_image(items[0]["name"] if items else None)
        ),
        "events": events,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def track_order(user: dict[str, Any], order_id: str, db_path: str | None = None) -> dict[str, Any]:
    oid = order_id.strip().upper()
    conn = get_conn(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM orders WHERE UPPER(id) = ? AND user_id = ?",
            (oid, user["id"]),
        ).fetchone()
        if not row:
            raise CommerceError("NOT_FOUND", f"Order '{order_id}' not found for this user.", status_code=404)
        return _serialize_order(conn, row)
    finally:
        conn.close()


def list_orders(user: dict[str, Any], limit: int = 20, db_path: str | None = None) -> list[dict[str, Any]]:
    conn = get_conn(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user["id"], int(limit)),
        ).fetchall()
        return [_serialize_order(conn, r) for r in rows]
    finally:
        conn.close()


def cancel_order(user: dict[str, Any], order_id: str, reason: str | None = None, db_path: str | None = None) -> dict[str, Any]:
    oid = order_id.strip().upper()
    conn = get_conn(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM orders WHERE UPPER(id) = ? AND user_id = ?",
            (oid, user["id"]),
        ).fetchone()
        if not row:
            raise CommerceError("NOT_FOUND", f"Order '{order_id}' not found for this user.", status_code=404)
        status = row["status"]
        if status == "CANCELLED":
            raise CommerceError("ALREADY_CANCELLED", f"Order '{oid}' is already cancelled.", status_code=409)
        if status not in ("PLACED", "ACCEPTED"):
            raise CommerceError(
                "CANNOT_CANCEL",
                f"Order '{oid}' is already {status} and can no longer be cancelled.",
                status_code=409,
            )
        now = utc_now_iso()
        cancel_msg = f"Order cancelled by user.{f' Reason: {reason}' if reason else ''}"
        conn.execute(
            "UPDATE orders SET status = 'CANCELLED', cancel_reason = ?, updated_at = ? WHERE id = ?",
            (reason or "Cancelled by user", now, row["id"]),
        )
        conn.execute(
            "INSERT INTO order_events (order_id, status, message, created_at) VALUES (?, 'CANCELLED', ?, ?)",
            (row["id"], cancel_msg, now),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM orders WHERE id = ?", (row["id"],)).fetchone()
        data = _serialize_order(conn, updated)
    finally:
        conn.close()

    task = _simulator_tasks.pop(oid, None)
    if task:
        task.cancel()

    event_bus.publish(
        user["id"],
        oid,
        {"type": "order_status", "order_id": oid, "status": "CANCELLED", "message": cancel_msg, "timestamp": now},
    )
    return data


def get_usual_suggestion(user: dict[str, Any], db_path: str | None = None) -> dict[str, Any] | None:
    """G2: Preference memory from past orders."""
    conn = get_conn(db_path)
    try:
        row = conn.execute(
            """
            SELECT * FROM user_memory
            WHERE user_id = ?
            ORDER BY order_count DESC, last_ordered_at DESC
            LIMIT 1
            """,
            (user["id"],),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return {
        "restaurant_id": row["restaurant_id"],
        "restaurant_name": row["restaurant_name"],
        "dish_id": row["dish_id"],
        "dish_name": row["dish_name"],
        "order_count": int(row["order_count"]),
        "last_ordered_at": row["last_ordered_at"],
        "prompt": f"Want your usual {row['dish_name']} from {row['restaurant_name']}?",
    }
