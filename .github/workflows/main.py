"""Starlette ASGI entrypoint for Twiggy Commerce API, MCP server (/mcp), and Genie web app."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from app.agent import clear_chat_history, get_chat_history, run_genie_turn
from app.auth import (
    authenticate_user,
    create_eval_user_and_token,
    create_user,
    extract_bearer_token,
    get_user_by_token,
    update_user_profile,
)
from app.commerce import (
    CommerceError,
    add_to_cart,
    cancel_order,
    clear_cart,
    event_bus,
    get_menu,
    get_usual_suggestion,
    list_orders,
    place_order,
    preview_order,
    search_restaurants,
    track_order,
    view_cart,
)
from app.config import KNOWN_ALLERGENS, SUPPORTED_CITIES, SUPPORTED_DIETS, detect_llm_provider
from app.db import init_db
from app.mcp_server import mcp_http_endpoint

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _require_user(request: Request) -> tuple[dict[str, Any] | None, Response | None]:
    token = extract_bearer_token(request.headers.get("authorization"))
    user = get_user_by_token(token)
    if not user:
        return None, JSONResponse(
            {"error": "UNAUTHORIZED", "message": "Valid Bearer token required."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user, None


def _error_response(exc: Exception) -> JSONResponse:
    if isinstance(exc, CommerceError):
        return JSONResponse(
            {"error": exc.code, "message": exc.message, "details": exc.details},
            status_code=exc.status_code,
        )
    if isinstance(exc, ValueError):
        return JSONResponse({"error": "INVALID_INPUT", "message": str(exc)}, status_code=400)
    return JSONResponse({"error": "INTERNAL_ERROR", "message": str(exc)}, status_code=500)


# ---------- Health & Metadata ----------

async def health(request: Request) -> Response:
    provider, _key, model = detect_llm_provider()
    return JSONResponse(
        {
            "status": "ok",
            "service": "twiggy-genie",
            "agent_mode": f"llm:{provider}:{model}" if provider else "deterministic",
            "cities": SUPPORTED_CITIES,
            "diets": SUPPORTED_DIETS,
            "allergens": KNOWN_ALLERGENS,
            "mcp_endpoint": "/mcp",
        }
    )


# ---------- Auth & Required Eval Token Contract ----------

async def eval_token(request: Request) -> Response:
    """Required automated test contract: POST /api/eval/token -> {"token": "..."}."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return JSONResponse({"error": "INVALID_INPUT", "message": "JSON object body required."}, status_code=400)
    try:
        user, token = create_eval_user_and_token(body)
        return JSONResponse({"token": token, "user": user}, status_code=201)
    except Exception as exc:
        return _error_response(exc)


async def auth_signup(request: Request) -> Response:
    try:
        body = await request.json()
        user, token = create_user(
            email=body.get("email", ""),
            password=body.get("password", ""),
            name=body.get("name", "Twiggy User"),
            diet=body.get("diet", "nonveg"),
            allergens=body.get("allergens") or [],
            city=body.get("city", "Bengaluru"),
            address=body.get("address"),
            lat=body.get("lat"),
            lng=body.get("lng"),
            budget=int(body.get("budget", 500) or 500),
        )
        return JSONResponse({"token": token, "user": user}, status_code=201)
    except Exception as exc:
        return _error_response(exc)


async def auth_login(request: Request) -> Response:
    try:
        body = await request.json()
        user, token = authenticate_user(body.get("email", ""), body.get("password", ""))
        return JSONResponse({"token": token, "user": user})
    except ValueError as exc:
        return JSONResponse({"error": "INVALID_CREDENTIALS", "message": str(exc)}, status_code=401)
    except Exception as exc:
        return _error_response(exc)


async def get_me(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    return JSONResponse({"user": user, "usual": get_usual_suggestion(user)})


async def put_me(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        body = await request.json()
        updated = update_user_profile(user["id"], body)
        return JSONResponse({"user": updated})
    except Exception as exc:
        return _error_response(exc)


# ---------- Commerce REST API ----------

async def api_restaurants(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    q = request.query_params
    try:
        res = search_restaurants(
            user,
            query=q.get("query") or None,
            city=q.get("city") or None,
            cuisine=q.get("cuisine") or None,
            veg_only=(q.get("veg_only", "").lower() == "true") if "veg_only" in q else None,
            jain_only=(q.get("jain_only", "").lower() == "true") if "jain_only" in q else None,
            max_price=int(q["max_price"]) if q.get("max_price") else None,
            min_rating=float(q["min_rating"]) if q.get("min_rating") else None,
            max_eta=int(q["max_eta"]) if q.get("max_eta") else None,
            open_only=q.get("open_only", "true").lower() != "false",
            limit=int(q.get("limit", "20")),
        )
        return JSONResponse(res)
    except Exception as exc:
        return _error_response(exc)


async def api_menu(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    rid = request.path_params["restaurant_id"]
    q = request.query_params
    try:
        res = get_menu(
            user,
            rid,
            query=q.get("query") or None,
            veg_only=(q.get("veg_only", "").lower() == "true") if "veg_only" in q else None,
            jain_only=(q.get("jain_only", "").lower() == "true") if "jain_only" in q else None,
            max_spice=int(q["max_spice"]) if q.get("max_spice") else None,
            min_spice=int(q["min_spice"]) if q.get("min_spice") else None,
            max_price=int(q["max_price"]) if q.get("max_price") else None,
            max_eta=int(q["max_eta"]) if q.get("max_eta") else None,
            include_unsafe=q.get("include_unsafe", "false").lower() == "true",
        )
        return JSONResponse(res)
    except Exception as exc:
        return _error_response(exc)


async def api_get_cart(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    return JSONResponse(view_cart(user))


async def api_add_cart_item(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        body = await request.json()
        res = add_to_cart(
            user,
            body.get("dish_id", ""),
            int(body.get("quantity", 1)),
            replace=bool(body.get("replace", False)),
            clear_existing_restaurant=bool(body.get("clear_existing_restaurant", False)),
            note=body.get("note"),
        )
        return JSONResponse(res)
    except Exception as exc:
        return _error_response(exc)


async def api_update_cart_item(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    dish_id = request.path_params["dish_id"]
    try:
        body = await request.json()
        res = add_to_cart(user, dish_id, int(body.get("quantity", 1)), replace=True)
        return JSONResponse(res)
    except Exception as exc:
        return _error_response(exc)


async def api_clear_cart(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    return JSONResponse(clear_cart(user))


async def api_preview_order(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        body = await request.json() if (await request.body()) else {}
        res = preview_order(user, delivery_note=body.get("delivery_note"))
        return JSONResponse(res)
    except Exception as exc:
        return _error_response(exc)


async def api_place_order(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        body = await request.json()
        res = place_order(
            user,
            body.get("confirmation_id", ""),
            confirm_high_value=bool(body.get("confirm_high_value", False)),
            delivery_address=body.get("delivery_address"),
        )
        return JSONResponse(res, status_code=201)
    except Exception as exc:
        return _error_response(exc)


async def api_list_orders(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    return JSONResponse({"orders": list_orders(user)})


async def api_get_order(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        return JSONResponse(track_order(user, request.path_params["order_id"]))
    except Exception as exc:
        return _error_response(exc)


async def api_cancel_order(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        body = await request.json() if (await request.body()) else {}
        return JSONResponse(cancel_order(user, request.path_params["order_id"], reason=body.get("reason")))
    except Exception as exc:
        return _error_response(exc)


async def api_order_stream(request: Request) -> Response:
    """G3: SSE live order tracking stream pushed from order simulator."""
    token = extract_bearer_token(request.headers.get("authorization")) or request.query_params.get("token")
    user = get_user_by_token(token)
    if not user:
        return JSONResponse({"error": "UNAUTHORIZED", "message": "Valid Bearer token required."}, status_code=401)
    order_id = request.path_params["order_id"].strip().upper()
    try:
        current = track_order(user, order_id)
    except Exception as exc:
        return _error_response(exc)

    queue = event_bus.subscribe_order(order_id)

    async def event_gen():
        try:
            yield f"event: snapshot\ndata: {json.dumps(current)}\n\n"
            if current["status"] in ("DELIVERED", "CANCELLED"):
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: status\ndata: {json.dumps(ev)}\n\n"
                    if ev.get("status") in ("DELIVERED", "CANCELLED"):
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe_order(order_id, queue)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


async def api_usual(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    return JSONResponse({"usual": get_usual_suggestion(user)})


# ---------- Genie Agent Chat & Streaming SSE (G1) ----------

async def api_chat(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        body = await request.json()
        msg = str(body.get("message") or "").strip()
        if not msg:
            return JSONResponse({"error": "EMPTY_MESSAGE", "message": "Message is required."}, status_code=400)
        res = run_genie_turn(user, msg, confirm_high_value=bool(body.get("confirm_high_value", False)))
        return JSONResponse(res)
    except Exception as exc:
        return _error_response(exc)


async def api_chat_stream(request: Request) -> Response:
    """G1: Stream tool calls, reply tokens, cart updates, and order preview via SSE."""
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    try:
        body = await request.json()
        msg = str(body.get("message") or "").strip()
        confirm_hv = bool(body.get("confirm_high_value", False))
    except Exception:
        return JSONResponse({"error": "INVALID_INPUT", "message": "Valid JSON body with 'message' required."}, status_code=400)
    if not msg:
        return JSONResponse({"error": "EMPTY_MESSAGE", "message": "Message is required."}, status_code=400)

    async def sse_gen():
        yield f"event: status\ndata: {json.dumps({'text': 'Genie is thinking...'})}\n\n"
        result = await asyncio.to_thread(run_genie_turn, user, msg, confirm_high_value=confirm_hv)
        # Emit each tool call trace step
        for step in result.get("tool_trace", []):
            yield f"event: tool_call\ndata: {json.dumps(step, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.03)
        # Stream reply text in readable word chunks
        words = result["reply"].split(" ")
        chunk_size = 4
        for i in range(0, len(words), chunk_size):
            chunk = (" " if i > 0 else "") + " ".join(words[i : i + chunk_size])
            yield f"event: token\ndata: {json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.015)
        yield f"event: done\ndata: {json.dumps(result, ensure_ascii=False)}\n\n"

    return StreamingResponse(sse_gen(), media_type="text/event-stream")


async def api_chat_history(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    return JSONResponse({"messages": get_chat_history(user["id"])})


async def api_clear_chat(request: Request) -> Response:
    user, err = _require_user(request)
    if err or not user:
        return err or Response(status_code=401)
    clear_chat_history(user["id"])
    return JSONResponse({"cleared": True})


# ---------- MCP Streamable HTTP Endpoint (/mcp) ----------

async def mcp_route(request: Request) -> Response:
    return await mcp_http_endpoint(request)


# ---------- Frontend ----------

async def index_page(request: Request) -> Response:
    return FileResponse(STATIC_DIR / "index.html")


@asynccontextmanager
async def lifespan(app: Starlette):
    init_db()
    yield


routes = [
    Route("/", index_page, methods=["GET"]),
    Route("/health", health, methods=["GET"]),
    # Required automated test contract
    Route("/api/eval/token", eval_token, methods=["POST"]),
    # Auth & Profile (M1)
    Route("/api/auth/signup", auth_signup, methods=["POST"]),
    Route("/api/auth/login", auth_login, methods=["POST"]),
    Route("/api/me", get_me, methods=["GET"]),
    Route("/api/me", put_me, methods=["PUT"]),
    # Commerce API (M2)
    Route("/api/restaurants", api_restaurants, methods=["GET"]),
    Route("/api/restaurants/{restaurant_id}/menu", api_menu, methods=["GET"]),
    Route("/api/cart", api_get_cart, methods=["GET"]),
    Route("/api/cart/items", api_add_cart_item, methods=["POST"]),
    Route("/api/cart/items/{dish_id}", api_update_cart_item, methods=["PATCH"]),
    Route("/api/cart", api_clear_cart, methods=["DELETE"]),
    Route("/api/orders/preview", api_preview_order, methods=["POST"]),
    Route("/api/orders", api_place_order, methods=["POST"]),
    Route("/api/orders", api_list_orders, methods=["GET"]),
    Route("/api/orders/{order_id}", api_get_order, methods=["GET"]),
    Route("/api/orders/{order_id}/cancel", api_cancel_order, methods=["POST"]),
    Route("/api/orders/{order_id}/stream", api_order_stream, methods=["GET"]),
    # Preference memory (G2)
    Route("/api/memory/usual", api_usual, methods=["GET"]),
    # Genie Agent (M4, G1)
    Route("/api/chat", api_chat, methods=["POST"]),
    Route("/api/chat/stream", api_chat_stream, methods=["POST"]),
    Route("/api/chat/history", api_chat_history, methods=["GET"]),
    Route("/api/chat/history", api_clear_chat, methods=["DELETE"]),
    # Remote Streamable HTTP MCP endpoint (M3)
    Route("/mcp", mcp_route, methods=["POST", "GET", "DELETE"]),
    Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"),
]

app = Starlette(routes=routes, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)
