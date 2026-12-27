import json
from typing import Any, Dict, List
import jsonschema
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from backend import commerce
from backend.db import get_user_by_token

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "search_restaurants",
        "description": "Search open restaurants in a city with optional cuisine, rating, ETA, and price filters. Automatically filters for user diet and allergens.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "city": {"type": "string"},
                "cuisine": {"type": "string"},
                "query": {"type": "string"},
                "min_rating": {"type": "number"},
                "max_eta_minutes": {"type": "integer"},
                "max_price": {"type": "integer"},
                "only_open": {"type": "boolean"},
                "limit": {"type": "integer"},
            },
        },
    },
    {
        "name": "get_menu",
        "description": "Get the menu for a restaurant, filtered by user diet and allergens, with optional price/spice/query filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string"},
                "max_price": {"type": "integer"},
                "min_spice": {"type": "integer"},
                "max_spice": {"type": "integer"},
                "query": {"type": "string"},
            },
            "required": ["restaurant_id"],
        },
    },
    {
        "name": "add_to_cart",
        "description": "Add a dish to the user's cart. Enforces diet, allergen, and open-restaurant guardrails.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string"},
                "quantity": {"type": "integer", "minimum": 1},
            },
            "required": ["dish_id"],
        },
    },
    {
        "name": "view_cart",
        "description": "View the user's current cart, total, and estimated delivery ETA.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "preview_order",
        "description": "Preview the current cart and generate a short-lived confirmation_id required by place_order.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "place_order",
        "description": "Place an order using a valid, unexpired confirmation_id from preview_order.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "confirmation_id": {"type": "string"},
                "high_value_confirmed": {"type": "boolean"},
            },
            "required": ["confirmation_id"],
        },
    },
    {
        "name": "track_order",
        "description": "Track an order's live status (PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED).",
        "inputSchema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel an order if it is not yet out for delivery or delivered.",
        "inputSchema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
]

TOOL_SCHEMAS = {t["name"]: t["inputSchema"] for t in MCP_TOOLS}


def execute_tool(user: Dict[str, Any], name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    schema = TOOL_SCHEMAS.get(name)
    if not schema:
        raise ValueError(f"Unknown tool: {name}")
    jsonschema.validate(instance=args, schema=schema)

    if name == "search_restaurants":
        return commerce.search_restaurants(user, **args)
    if name == "get_menu":
        return commerce.get_menu(user, **args)
    if name == "add_to_cart":
        return commerce.add_to_cart(user, **args)
    if name == "view_cart":
        return commerce.view_cart(user)
    if name == "preview_order":
        return commerce.preview_order(user)
    if name == "place_order":
        return commerce.place_order(user, **args)
    if name == "track_order":
        return commerce.track_order(user, **args)
    if name == "cancel_order":
        return commerce.cancel_order(user, **args)
    raise ValueError(f"Unhandled tool: {name}")


async def handle_mcp(request: Request) -> Response:
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "").strip() if auth.startswith("Bearer ") else ""
    user = get_user_by_token(token)
    if not user:
        return JSONResponse({"error": "Unauthorized: valid Bearer token required"}, status_code=401)

    if request.method == "GET":
        return JSONResponse(
            {
                "name": "twiggy-mcp",
                "version": "1.0.0",
                "protocolVersion": "2024-11-05",
                "tools": [t["name"] for t in MCP_TOOLS],
            }
        )

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            status_code=400,
        )

    req_id = body.get("id")
    method = body.get("method", "")
    params = body.get("params") or {}

    if method == "initialize":
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "twiggy-mcp", "version": "1.0.0"},
                },
            }
        )

    if method == "notifications/initialized":
        return Response(status_code=204)

    if method == "ping":
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    if method == "tools/list":
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}})

    if method == "tools/call":
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}
        try:
            result = execute_tool(user, tool_name, arguments)
            is_error = isinstance(result, dict) and "error" in result
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result)}],
                        "structuredContent": result,
                        "isError": is_error,
                    },
                }
            )
        except jsonschema.ValidationError as e:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"Invalid params: {e.message}"},
                }
            )
        except Exception as e:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32603, "message": str(e)},
                }
            )

    return JSONResponse(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    )
