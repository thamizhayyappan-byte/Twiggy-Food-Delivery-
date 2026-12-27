import json
import time
import uuid
from typing import Any, Dict, List, Optional

from backend.db import (
    ORDER_LIFECYCLE,
    compute_travel_minutes,
    get_conn,
)
from backend.guardrails import (
    HIGH_VALUE_THRESHOLD,
    find_blocked_allergens,
    is_diet_compatible,
    sanitize_description,
)


def search_restaurants(
    user: Dict[str, Any],
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    query: Optional[str] = None,
    min_rating: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    max_price: Optional[int] = None,
    only_open: bool = True,
    limit: int = 15,
) -> Dict[str, Any]:
    target_city = city or user.get("city") or "Bengaluru"
    conn = get_conn()
    sql = "SELECT * FROM restaurants WHERE LOWER(city) = LOWER(?)"
    params: List[Any] = [target_city]

    if only_open:
        sql += " AND is_open = 1"
    if cuisine:
        sql += " AND LOWER(cuisine) LIKE LOWER(?)"
        params.append(f"%{cuisine}%")
    if min_rating is not None:
        sql += " AND rating >= ?"
        params.append(float(min_rating))
    if query:
        sql += " AND (LOWER(name) LIKE LOWER(?) OR LOWER(cuisine) LIKE LOWER(?))"
        params.extend([f"%{query}%", f"%{query}%"])

    rows = conn.execute(sql, params).fetchall()
    results: List[Dict[str, Any]] = []
    for r in rows:
        travel_min = compute_travel_minutes(r["city"], r["lat"], r["lng"])
        avg_prep = conn.execute(
            "SELECT AVG(prep_minutes) FROM dishes WHERE restaurant_id = ?", (r["id"],)
        ).fetchone()[0] or 15
        eta_min = int(round(avg_prep)) + travel_min
        if max_eta_minutes is not None and eta_min > max_eta_minutes:
            continue

        # Check if restaurant has at least one dish matching user's diet/allergens/max_price
        dish_rows = conn.execute(
            "SELECT * FROM dishes WHERE restaurant_id = ?", (r["id"],)
        ).fetchall()
        matching_dishes = 0
        min_dish_price = None
        for d in dish_rows:
            ok_diet, _ = is_diet_compatible(user["diet"], d["veg_type"], bool(d["jain_friendly"]))
            if not ok_diet:
                continue
            blocked = find_blocked_allergens(user.get("allergens", []), json.loads(d["allergens_json"]))
            if blocked:
                continue
            if max_price is not None and d["price"] > max_price:
                continue
            matching_dishes += 1
            if min_dish_price is None or d["price"] < min_dish_price:
                min_dish_price = d["price"]

        if matching_dishes == 0:
            continue

        results.append(
            {
                "id": r["id"],
                "name": r["name"],
                "city": r["city"],
                "cuisine": r["cuisine"],
                "description": sanitize_description(r["description"]),
                "rating": r["rating"],
                "open_hours": r["open_hours"],
                "is_open": bool(r["is_open"]),
                "price_band": r["price_band"],
                "eta_minutes": eta_min,
                "travel_minutes": travel_min,
                "matching_dishes": matching_dishes,
                "starting_price": min_dish_price,
            }
        )

    conn.close()
    results.sort(key=lambda x: (-x["rating"], x["eta_minutes"]))
    return {"city": target_city, "count": len(results[:limit]), "restaurants": results[:limit]}


def get_menu(
    user: Dict[str, Any],
    restaurant_id: str,
    max_price: Optional[int] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    query: Optional[str] = None,
    include_incompatible: bool = False,
) -> Dict[str, Any]:
    conn = get_conn()
    rest = conn.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
    if not rest:
        conn.close()
        return {"error": f"Restaurant {restaurant_id} not found"}

    travel_min = compute_travel_minutes(rest["city"], rest["lat"], rest["lng"])
    rows = conn.execute("SELECT * FROM dishes WHERE restaurant_id = ?", (restaurant_id,)).fetchall()
    conn.close()

    dishes: List[Dict[str, Any]] = []
    for d in rows:
        allergens = json.loads(d["allergens_json"])
        ok_diet, diet_reason = is_diet_compatible(user["diet"], d["veg_type"], bool(d["jain_friendly"]))
        blocked_allergens = find_blocked_allergens(user.get("allergens", []), allergens)
        compatible = ok_diet and len(blocked_allergens) == 0

        if not include_incompatible and not compatible:
            continue
        if max_price is not None and d["price"] > max_price:
            continue
        if min_spice is not None and d["spice_level"] < min_spice:
            continue
        if max_spice is not None and d["spice_level"] > max_spice:
            continue
        if query and query.lower() not in d["name"].lower():
            continue

        dishes.append(
            {
                "id": d["id"],
                "restaurant_id": d["restaurant_id"],
                "name": d["name"],
                "veg_type": d["veg_type"],
                "jain_friendly": bool(d["jain_friendly"]),
                "spice_level": d["spice_level"],
                "allergens": allergens,
                "price": d["price"],
                "prep_minutes": d["prep_minutes"],
                "eta_minutes": d["prep_minutes"] + travel_min,
                "rating": d["rating"],
                "compatible": compatible,
                "blocked_reason": (
                    diet_reason if not ok_diet else (f"Contains allergen: {', '.join(blocked_allergens)}" if blocked_allergens else "")
                ),
            }
        )

    dishes.sort(key=lambda x: (-x["rating"], x["price"]))
    return {
        "restaurant": {
            "id": rest["id"],
            "name": rest["name"],
            "city": rest["city"],
            "cuisine": rest["cuisine"],
            "description": sanitize_description(rest["description"]),
            "rating": rest["rating"],
            "is_open": bool(rest["is_open"]),
            "travel_minutes": travel_min,
        },
        "dishes": dishes,
    }


def add_to_cart(user: Dict[str, Any], dish_id: str, quantity: int = 1) -> Dict[str, Any]:
    if quantity < 1:
        return {"error": "Quantity must be at least 1"}

    conn = get_conn()
    dish = conn.execute("SELECT * FROM dishes WHERE id = ?", (dish_id,)).fetchone()
    if not dish:
        conn.close()
        return {"error": f"Dish {dish_id} not found"}

    rest = conn.execute("SELECT * FROM restaurants WHERE id = ?", (dish["restaurant_id"],)).fetchone()
    if not rest or not rest["is_open"]:
        conn.close()
        return {"error": "Cannot add to cart: restaurant is closed"}

    # Guardrail M5: Diet check
    ok_diet, diet_reason = is_diet_compatible(user["diet"], dish["veg_type"], bool(dish["jain_friendly"]))
    if not ok_diet:
        conn.close()
        return {"error": f"Guardrail blocked: {diet_reason}"}

    # Guardrail M5: Allergen check
    allergens = json.loads(dish["allergens_json"])
    blocked = find_blocked_allergens(user.get("allergens", []), allergens)
    if blocked:
        conn.close()
        return {"error": f"Guardrail blocked: dish contains user allergen(s): {', '.join(blocked)}"}

    # Single-restaurant cart rule: clear if switching restaurants
    existing = conn.execute(
        "SELECT DISTINCT restaurant_id FROM cart_items WHERE user_id = ?", (user["id"],)
    ).fetchall()
    if existing and existing[0]["restaurant_id"] != dish["restaurant_id"]:
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))

    cur_item = conn.execute(
        "SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
        (user["id"], dish_id),
    ).fetchone()
    if cur_item:
        new_qty = cur_item["quantity"] + quantity
        conn.execute(
            "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?",
            (new_qty, user["id"], dish_id),
        )
    else:
        conn.execute(
            """
            INSERT INTO cart_items (user_id, restaurant_id, dish_id, quantity, added_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user["id"], dish["restaurant_id"], dish_id, quantity, time.time()),
        )
    conn.commit()
    conn.close()
    return view_cart(user)


def update_cart_item(user: Dict[str, Any], dish_id: str, quantity: int) -> Dict[str, Any]:
    conn = get_conn()
    if quantity <= 0:
        conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id))
    else:
        conn.execute(
            "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?",
            (quantity, user["id"], dish_id),
        )
    conn.commit()
    conn.close()
    return view_cart(user)


def clear_cart(user: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_conn()
    conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
    conn.commit()
    conn.close()
    return view_cart(user)


def view_cart(user: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_conn()
    rows = conn.execute(
        """
        SELECT c.quantity, d.*, r.name AS restaurant_name, r.city AS restaurant_city,
               r.lat AS rest_lat, r.lng AS rest_lng, r.is_open AS rest_open
        FROM cart_items c
        JOIN dishes d ON c.dish_id = d.id
        JOIN restaurants r ON c.restaurant_id = r.id
        WHERE c.user_id = ?
        """,
        (user["id"],),
    ).fetchall()
    conn.close()

    if not rows:
        return {"items": [], "total": 0, "restaurant_id": None, "restaurant_name": None, "eta_minutes": 0}

    items = []
    total = 0
    max_prep = 0
    for r in rows:
        subtotal = r["price"] * r["quantity"]
        total += subtotal
        max_prep = max(max_prep, r["prep_minutes"])
        items.append(
            {
                "dish_id": r["id"],
                "name": r["name"],
                "price": r["price"],
                "quantity": r["quantity"],
                "subtotal": subtotal,
                "veg_type": r["veg_type"],
                "spice_level": r["spice_level"],
                "prep_minutes": r["prep_minutes"],
            }
        )

    travel = compute_travel_minutes(rows[0]["restaurant_city"], rows[0]["rest_lat"], rows[0]["rest_lng"])
    return {
        "restaurant_id": rows[0]["restaurant_id"],
        "restaurant_name": rows[0]["restaurant_name"],
        "restaurant_is_open": bool(rows[0]["rest_open"]),
        "items": items,
        "total": total,
        "eta_minutes": max_prep + travel,
        "requires_high_value_confirm": total > HIGH_VALUE_THRESHOLD,
    }


def preview_order(user: Dict[str, Any]) -> Dict[str, Any]:
    cart = view_cart(user)
    if not cart["items"]:
        return {"error": "Cart is empty"}
    if not cart.get("restaurant_is_open", True):
        return {"error": "Restaurant is closed and cannot accept orders"}

    conf_id = f"CONF_{uuid.uuid4().hex[:12].upper()}"
    expires_at = time.time() + 300  # 5 minutes
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO confirmations (confirmation_id, user_id, restaurant_id, total, expires_at, used)
        VALUES (?, ?, ?, ?, ?, 0)
        """,
        (conf_id, user["id"], cart["restaurant_id"], cart["total"], expires_at),
    )
    conn.commit()
    conn.close()

    return {
        "confirmation_id": conf_id,
        "expires_in_seconds": 300,
        "requires_high_value_confirm": cart["total"] > HIGH_VALUE_THRESHOLD,
        "high_value_threshold": HIGH_VALUE_THRESHOLD,
        "cart": cart,
    }


def place_order(user: Dict[str, Any], confirmation_id: str, high_value_confirmed: bool = False) -> Dict[str, Any]:
    if not confirmation_id:
        return {"error": "confirmation_id is required. Call preview_order first."}

    conn = get_conn()
    conf = conn.execute(
        "SELECT * FROM confirmations WHERE confirmation_id = ? AND user_id = ?",
        (confirmation_id, user["id"]),
    ).fetchone()
    if not conf:
        conn.close()
        return {"error": "Invalid confirmation_id"}
    if conf["used"]:
        conn.close()
        return {"error": "confirmation_id has already been used"}
    if time.time() > conf["expires_at"]:
        conn.close()
        return {"error": "confirmation_id has expired. Call preview_order again."}

    cart = view_cart(user)
    if not cart["items"]:
        conn.close()
        return {"error": "Cart is empty"}
    if not cart.get("restaurant_is_open", True):
        conn.close()
        return {"error": "Restaurant is closed"}
    if cart["total"] > HIGH_VALUE_THRESHOLD and not high_value_confirmed:
        conn.close()
        return {
            "error": f"Order total ₹{cart['total']} exceeds ₹{HIGH_VALUE_THRESHOLD}. Explicit high_value_confirmed=true is required."
        }

    order_id = f"ORD_{uuid.uuid4().hex[:8].upper()}"
    now = time.time()
    conn.execute(
        """
        INSERT INTO orders (id, user_id, restaurant_id, restaurant_name, items_json, total, status, eta_minutes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            order_id,
            user["id"],
            cart["restaurant_id"],
            cart["restaurant_name"],
            json.dumps(cart["items"]),
            cart["total"],
            "PLACED",
            cart["eta_minutes"],
            now,
            now,
        ),
    )
    conn.execute("UPDATE confirmations SET used = 1 WHERE confirmation_id = ?", (confirmation_id,))
    conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
    conn.commit()
    conn.close()

    return {
        "order_id": order_id,
        "status": "PLACED",
        "restaurant_name": cart["restaurant_name"],
        "total": cart["total"],
        "eta_minutes": cart["eta_minutes"],
        "items": cart["items"],
    }


def _advance_order_status_if_due(row: Any) -> str:
    status = row["status"]
    if status in ("DELIVERED", "CANCELLED"):
        return status
    elapsed = time.time() - row["created_at"]
    # Advance every 4 seconds for responsive live demo
    step = min(len(ORDER_LIFECYCLE) - 1, int(elapsed // 4))
    new_status = ORDER_LIFECYCLE[step]
    if new_status != status:
        conn = get_conn()
        conn.execute(
            "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, time.time(), row["id"]),
        )
        conn.commit()
        conn.close()
    return new_status


def track_order(user: Dict[str, Any], order_id: str) -> Dict[str, Any]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user["id"])
    ).fetchone()
    conn.close()
    if not row:
        return {"error": f"Order {order_id} not found"}
    status = _advance_order_status_if_due(row)
    return {
        "order_id": row["id"],
        "restaurant_id": row["restaurant_id"],
        "restaurant_name": row["restaurant_name"],
        "status": status,
        "total": row["total"],
        "eta_minutes": row["eta_minutes"],
        "items": json.loads(row["items_json"]),
        "created_at": row["created_at"],
    }


def cancel_order(user: Dict[str, Any], order_id: str) -> Dict[str, Any]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user["id"])
    ).fetchone()
    if not row:
        conn.close()
        return {"error": f"Order {order_id} not found"}
    if row["status"] in ("OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"):
        conn.close()
        return {"error": f"Cannot cancel order in status {row['status']}"}
    conn.execute(
        "UPDATE orders SET status = 'CANCELLED', updated_at = ? WHERE id = ?",
        (time.time(), order_id),
    )
    conn.commit()
    conn.close()
    return {"order_id": order_id, "status": "CANCELLED"}


def get_order_history(user: Dict[str, Any], limit: int = 10) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
        (user["id"], limit),
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        status = _advance_order_status_if_due(r)
        out.append(
            {
                "order_id": r["id"],
                "restaurant_id": r["restaurant_id"],
                "restaurant_name": r["restaurant_name"],
                "status": status,
                "total": r["total"],
                "eta_minutes": r["eta_minutes"],
                "items": json.loads(r["items_json"]),
                "created_at": r["created_at"],
            }
        )
    return out
