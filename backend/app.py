import asyncio
import json
import os
from typing import Any, Dict, Optional

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.routing import Route

from backend import commerce, db
from backend.genie import run_genie_turn
from backend.mcp_server import handle_mcp

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_INDEX = os.path.join(BASE_DIR, "frontend", "index.html")


def _get_auth_user(request: Request) -> Optional[Dict[str, Any]]:
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "").strip() if auth.startswith("Bearer ") else ""
    if not token:
        token = request.query_params.get("token", "")
    return db.get_user_by_token(token)


async def index(request: Request):
    return FileResponse(FRONTEND_INDEX)


async def eval_token(request: Request):
    body = await request.json()
    diet = body.get("diet", "veg")
    allergens = body.get("allergens", [])
    city = body.get("city", "Bengaluru")
    budget = int(body.get("budget", 500))
    user = db.create_eval_user(diet=diet, allergens=allergens, city=city, budget=budget)
    return JSONResponse({"token": user["token"], "user": user})


async def signup(request: Request):
    body = await request.json()
    try:
        user = db.signup_user(
            email=body["email"],
            password=body["password"],
            name=body.get("name", "Twiggy User"),
            address=body.get("address", "Central"),
            city=body.get("city", "Bengaluru"),
            diet=body.get("diet", "veg"),
            allergens=body.get("allergens", []),
            budget=int(body.get("budget", 500)),
        )
        return JSONResponse({"token": user["token"], "user": user})
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


async def login(request: Request):
    body = await request.json()
    user = db.login_user(body.get("email", ""), body.get("password", ""))
    if not user:
        return JSONResponse({"error": "Invalid credentials"}, status_code=401)
    return JSONResponse({"token": user["token"], "user": user})


async def me(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    if request.method == "PUT":
        body = await request.json()
        user = db.update_user_profile(user["id"], body)
    return JSONResponse({"user": user})


async def list_restaurants(request: Request):
    user = _get_auth_user(request) or db.get_user_by_token("twiggy_demo_token")
    q = request.query_params
    res = commerce.search_restaurants(
        user,
        city=q.get("city"),
        cuisine=q.get("cuisine"),
        query=q.get("query"),
        min_rating=float(q["min_rating"]) if q.get("min_rating") else None,
        max_eta_minutes=int(q["max_eta"]) if q.get("max_eta") else None,
        max_price=int(q["max_price"]) if q.get("max_price") else None,
        only_open=q.get("only_open", "true").lower() == "true",
        limit=int(q.get("limit", 24)),
    )
    return JSONResponse(res)


async def restaurant_menu(request: Request):
    user = _get_auth_user(request) or db.get_user_by_token("twiggy_demo_token")
    rid = request.path_params["restaurant_id"]
    q = request.query_params
    res = commerce.get_menu(
        user,
        restaurant_id=rid,
        max_price=int(q["max_price"]) if q.get("max_price") else None,
        include_incompatible=q.get("include_incompatible", "false").lower() == "true",
    )
    return JSONResponse(res)


async def cart_view(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    return JSONResponse(commerce.view_cart(user))


async def cart_add(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    body = await request.json()
    res = commerce.add_to_cart(user, body["dish_id"], int(body.get("quantity", 1)))
    status = 400 if "error" in res else 200
    return JSONResponse(res, status_code=status)


async def cart_update(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    body = await request.json()
    return JSONResponse(commerce.update_cart_item(user, body["dish_id"], int(body["quantity"])))


async def cart_clear(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    return JSONResponse(commerce.clear_cart(user))


async def order_preview(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    res = commerce.preview_order(user)
    return JSONResponse(res, status_code=400 if "error" in res else 200)


async def order_place(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    body = await request.json()
    res = commerce.place_order(
        user,
        confirmation_id=body.get("confirmation_id", ""),
        high_value_confirmed=bool(body.get("high_value_confirmed", False)),
    )
    return JSONResponse(res, status_code=400 if "error" in res else 200)


async def order_list(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    return JSONResponse({"orders": commerce.get_order_history(user)})


async def order_track(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    oid = request.path_params["order_id"]
    res = commerce.track_order(user, oid)
    return JSONResponse(res, status_code=404 if "error" in res else 200)


async def order_cancel(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    oid = request.path_params["order_id"]
    res = commerce.cancel_order(user, oid)
    return JSONResponse(res, status_code=400 if "error" in res else 200)


async def order_stream(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    oid = request.path_params["order_id"]

    async def event_gen():
        last_status = None
        for _ in range(30):
            data = commerce.track_order(user, oid)
            if "error" in data:
                yield f"data: {json.dumps(data)}\n\n"
                break
            if data["status"] != last_status:
                last_status = data["status"]
                yield f"data: {json.dumps(data)}\n\n"
            if data["status"] in ("DELIVERED", "CANCELLED"):
                break
            await asyncio.sleep(2)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


async def genie_chat(request: Request):
    user = _get_auth_user(request)
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    body = await request.json()
    res = run_genie_turn(user, body.get("message", ""))
    return JSONResponse(res)


db.init_db()

routes = [
    Route("/", index, methods=["GET"]),
    Route("/api/eval/token", eval_token, methods=["POST"]),
    Route("/api/auth/signup", signup, methods=["POST"]),
    Route("/api/auth/login", login, methods=["POST"]),
    Route("/api/auth/me", me, methods=["GET", "PUT"]),
    Route("/api/restaurants", list_restaurants, methods=["GET"]),
    Route("/api/restaurants/{restaurant_id}/menu", restaurant_menu, methods=["GET"]),
    Route("/api/cart", cart_view, methods=["GET"]),
    Route("/api/cart/add", cart_add, methods=["POST"]),
    Route("/api/cart/update", cart_update, methods=["POST"]),
    Route("/api/cart/clear", cart_clear, methods=["POST"]),
    Route("/api/orders/preview", order_preview, methods=["POST"]),
    Route("/api/orders/place", order_place, methods=["POST"]),
    Route("/api/orders", order_list, methods=["GET"]),
    Route("/api/orders/{order_id}", order_track, methods=["GET"]),
    Route("/api/orders/{order_id}/cancel", order_cancel, methods=["POST"]),
    Route("/api/orders/{order_id}/stream", order_stream, methods=["GET"]),
    Route("/api/genie/chat", genie_chat, methods=["POST"]),
    Route("/mcp", handle_mcp, methods=["GET", "POST"]),
]

app = Starlette(routes=routes)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
