import re
import time
from typing import Any, Dict, List, Optional

from backend import commerce
from backend.guardrails import HIGH_VALUE_THRESHOLD
from backend.mcp_server import execute_tool

# Per-user conversation state for multi-turn Genie
SESSION_STATE: Dict[str, Dict[str, Any]] = {}


def _get_state(user_id: str) -> Dict[str, Any]:
    if user_id not in SESSION_STATE:
        SESSION_STATE[user_id] = {
            "pending_confirmation_id": None,
            "awaiting_high_value_confirm": False,
            "last_restaurant_id": None,
            "last_dish_id": None,
        }
    return SESSION_STATE[user_id]


def run_genie_turn(user: Dict[str, Any], message: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    state = _get_state(user["id"])
    tool_calls: List[Dict[str, Any]] = []
    msg = message.strip()
    low = msg.lower()

    def call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        res = execute_tool(user, name, args)
        tool_calls.append({"tool": name, "arguments": args, "result": res})
        return res

    # 1. Confirming a pending order ("yes", "confirm", "place order")
    if state["pending_confirmation_id"] and re.search(r"\b(yes|confirm|place|proceed|ok|okay|yep)\b", low):
        cart = commerce.view_cart(user)
        if cart.get("total", 0) > HIGH_VALUE_THRESHOLD and not state["awaiting_high_value_confirm"]:
            state["awaiting_high_value_confirm"] = True
            return {
                "reply": f"Your order total is ₹{cart['total']}, which is above ₹{HIGH_VALUE_THRESHOLD}. Please reply 'yes' again to confirm this high-value order.",
                "tool_calls": tool_calls,
                "cart": cart,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        res = call(
            "place_order",
            {
                "confirmation_id": state["pending_confirmation_id"],
                "high_value_confirmed": state["awaiting_high_value_confirm"],
            },
        )
        state["pending_confirmation_id"] = None
        state["awaiting_high_value_confirm"] = False
        if "error" in res:
            return {
                "reply": f"Could not place order: {res['error']}",
                "tool_calls": tool_calls,
                "cart": commerce.view_cart(user),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        return {
            "reply": f"Order **{res['order_id']}** placed at **{res['restaurant_name']}** for ₹{res['total']}! Estimated delivery in **{res['eta_minutes']} mins**.",
            "tool_calls": tool_calls,
            "order": res,
            "cart": commerce.view_cart(user),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # 2. Track or cancel order
    m_ord = re.search(r"\b(ORD_[A-Z0-9]+)\b", msg, re.IGNORECASE)
    if "cancel" in low and m_ord:
        res = call("cancel_order", {"order_id": m_ord.group(1).upper()})
        reply = (
            f"Order {res['order_id']} has been cancelled."
            if "error" not in res
            else f"Could not cancel: {res['error']}"
        )
        return {
            "reply": reply,
            "tool_calls": tool_calls,
            "cart": commerce.view_cart(user),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
    if "track" in low and m_ord:
        res = call("track_order", {"order_id": m_ord.group(1).upper()})
        reply = (
            f"Order {res['order_id']} is currently **{res['status']}** (ETA {res['eta_minutes']} mins)."
            if "error" not in res
            else res["error"]
        )
        return {
            "reply": reply,
            "tool_calls": tool_calls,
            "order": res if "error" not in res else None,
            "cart": commerce.view_cart(user),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # 3. Multi-turn: "make it two" / "make it 3"
    if re.search(r"\bmake it (two|2|three|3)\b", low) and state["last_dish_id"]:
        qty = 2 if ("two" in low or "2" in low) else 3
        commerce.update_cart_item(user, state["last_dish_id"], qty)
        prev = call("preview_order", {})
        if "confirmation_id" in prev:
            state["pending_confirmation_id"] = prev["confirmation_id"]
        cart = prev.get("cart", commerce.view_cart(user))
        return {
            "reply": f"Updated quantity to {qty}. Cart total is now ₹{cart['total']}. Reply **yes** to place the order.",
            "tool_calls": tool_calls,
            "cart": cart,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # 4. Preference memory ("usual")
    if "usual" in low:
        history = commerce.get_order_history(user, limit=5)
        if history:
            last = history[0]
            return {
                "reply": f"Your usual is from **{last['restaurant_name']}** ({', '.join(i['name'] for i in last['items'])} — ₹{last['total']}). Would you like me to add it to your cart?",
                "tool_calls": tool_calls,
                "cart": commerce.view_cart(user),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

    # 5. Ambiguous request check
    if low in ("order food", "i am hungry", "hungry", "food", "something to eat", "dinner", "lunch"):
        return {
            "reply": f"I'd love to help! What cuisine or spice level are you in the mood for in {user['city']}, and do you have a budget in mind?",
            "tool_calls": tool_calls,
            "cart": commerce.view_cart(user),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # 6. Extract filters from natural language
    max_price = None
    m_price = re.search(r"(?:under|below|max|less than|<=?)\s*(?:₹|rs\.?|inr)?\s*(\d+)", low)
    if m_price:
        max_price = int(m_price.group(1))

    max_eta = None
    m_eta = re.search(r"(?:in|within|under)\s*(\d+)\s*(?:min|mins|minutes)", low)
    if m_eta:
        max_eta = int(m_eta.group(1))

    min_spice = 3 if any(w in low for w in ("spicy", "hot", "fiery")) else None
    max_spice = 2 if any(w in low for w in ("mild", "less spicy", "not spicy")) else None

    cuisines = ["south indian", "north indian", "chinese", "biryani", "italian", "street food", "desserts", "cafe"]
    cuisine = next((c for c in cuisines if c in low), None)

    search_args: Dict[str, Any] = {"city": user["city"], "limit": 5}
    if cuisine is not None:
        search_args["cuisine"] = cuisine
    if max_eta is not None:
        search_args["max_eta_minutes"] = max_eta
    if max_price is not None:
        search_args["max_price"] = max_price
    search_res = call("search_restaurants", search_args)
    restaurants = search_res.get("restaurants", [])
    if not restaurants:
        return {
            "reply": f"I couldn't find any open restaurants in {user['city']} matching those filters (diet: {user['diet']}, allergens excluded: {', '.join(user['allergens']) or 'none'}). Try relaxing the ETA or budget!",
            "tool_calls": tool_calls,
            "cart": commerce.view_cart(user),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    chosen_rest = restaurants[0]
    state["last_restaurant_id"] = chosen_rest["id"]
    menu_args: Dict[str, Any] = {"restaurant_id": chosen_rest["id"]}
    if max_price is not None:
        menu_args["max_price"] = max_price
    if min_spice is not None:
        menu_args["min_spice"] = min_spice
    if max_spice is not None:
        menu_args["max_spice"] = max_spice
    menu_res = call("get_menu", menu_args)
    dishes = menu_res.get("dishes", [])
    if not dishes and min_spice is not None:
        fallback_args: Dict[str, Any] = {"restaurant_id": chosen_rest["id"]}
        if max_price is not None:
            fallback_args["max_price"] = max_price
        menu_res = call("get_menu", fallback_args)
        dishes = menu_res.get("dishes", [])

    if not dishes:
        return {
            "reply": f"Found **{chosen_rest['name']}**, but no dishes matched your exact price/spice filters. Want me to show all safe dishes there?",
            "tool_calls": tool_calls,
            "cart": commerce.view_cart(user),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    chosen_dish = dishes[0]
    state["last_dish_id"] = chosen_dish["id"]
    call("add_to_cart", {"dish_id": chosen_dish["id"], "quantity": 1})
    prev = call("preview_order", {})
    if "confirmation_id" in prev:
        state["pending_confirmation_id"] = prev["confirmation_id"]
        state["awaiting_high_value_confirm"] = False

    cart = prev.get("cart", commerce.view_cart(user))
    reply = (
        f"I found **{chosen_dish['name']}** (₹{chosen_dish['price']}, spice {chosen_dish['spice_level']}/5) "
        f"from **{chosen_rest['name']}** (ETA ~{cart['eta_minutes']} mins). "
        f"It's safe for your **{user['diet']}** diet"
        + (f" and free of {', '.join(user['allergens'])}" if user.get("allergens") else "")
        + f".\n\n**Cart Preview:** 1× {chosen_dish['name']} — **₹{cart['total']}**. Reply **yes** to place this order!"
    )
    return {
        "reply": reply,
        "tool_calls": tool_calls,
        "cart": cart,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
