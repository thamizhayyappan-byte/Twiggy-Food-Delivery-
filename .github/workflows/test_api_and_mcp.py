"""Automated contract, guardrail, MCP Streamable HTTP, and multi-turn agent tests."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Use isolated temporary SQLite DB and fast simulator for deterministic tests
_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(_TMP_DIR.name) / "test_twiggy.db")
os.environ["SIMULATOR_STEP_SECONDS"] = "0.08"
os.environ["ENABLE_SIMULATOR"] = "1"

import httpx  # noqa: E402
from app.db import get_conn, init_db  # noqa: E402
from app.main import app  # noqa: E402

REQUIRED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def mcp_rpc(client: httpx.AsyncClient, token: str, method: str, params: dict | None = None, accept: str = "application/json") -> httpx.Response:
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    return await client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {token}", "Accept": accept},
        json=body,
    )


async def run_all_tests() -> None:
    counts = init_db()
    assert counts["restaurants"] == 120, f"Expected 120 restaurants, got {counts}"
    assert counts["dishes"] == 3000, f"Expected 3000 dishes, got {counts}"
    print("[PASS] Seeded 120 restaurants and 3,000 dishes")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Health & UI
        r = await client.get("/health")
        assert r.status_code == 200 and r.json()["mcp_endpoint"] == "/mcp"
        r = await client.get("/")
        assert r.status_code == 200 and "Twiggy" in r.text
        print("[PASS] Health & Genie web UI served")

        # 2. Required contract: POST /api/eval/token
        eval_resp = await client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        assert eval_resp.status_code == 201
        veg_token = eval_resp.json()["token"]
        assert veg_token.startswith("twg_")

        for diet in ("jain", "eggetarian", "nonveg"):
            dr = await client.post("/api/eval/token", json={"diet": diet, "allergens": [], "city": "Mumbai", "budget": 600})
            assert dr.status_code == 201 and "token" in dr.json()
        print("[PASS] POST /api/eval/token contract verified for all 4 diets")

        # 3. MCP Auth: 401 without / with invalid token
        unauth = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401
        badauth = await client.post("/mcp", headers={"Authorization": "Bearer invalid"}, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert badauth.status_code == 401
        print("[PASS] MCP /mcp rejects missing/invalid bearer tokens (401)")

        # 4. MCP initialize + tools/list + SSE response support
        init_r = await mcp_rpc(client, veg_token, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1.0"}})
        assert init_r.status_code == 200
        assert init_r.headers.get("mcp-session-id")
        list_r = await mcp_rpc(client, veg_token, "tools/list")
        assert list_r.status_code == 200
        tools = {t["name"]: t for t in list_r.json()["result"]["tools"]}
        assert REQUIRED_TOOLS.issubset(tools.keys()), f"Missing tools: {REQUIRED_TOOLS - set(tools.keys())}"
        for name in REQUIRED_TOOLS:
            assert "inputSchema" in tools[name] and "outputSchema" in tools[name]

        sse_r = await mcp_rpc(client, veg_token, "ping", accept="text/event-stream")
        assert sse_r.status_code == 200 and "text/event-stream" in sse_r.headers["content-type"]
        print("[PASS] MCP Streamable HTTP initialize, 8 typed tools, and SSE mode verified")

        # 5. Dataset IDs preserved: get_menu on R001 and add_to_cart on D0001
        menu_r = await mcp_rpc(client, veg_token, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R001", "include_unsafe": True}})
        menu_data = menu_r.json()["result"]["structuredContent"]
        assert menu_data["restaurant"]["id"] == "R001"
        assert any(d["id"] == "D0001" for d in menu_data["dishes"])
        assert menu_data["dishes"][0]["eta_minutes"] >= menu_data["dishes"][0]["prep_minutes"] + 5

        add_r = await mcp_rpc(client, veg_token, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0001", "quantity": 1}})
        assert add_r.json()["result"]["isError"] is False
        assert add_r.json()["result"]["structuredContent"]["item_count"] == 1
        print("[PASS] Dataset IDs (R001, D0001) & ETA calculation verified")

        # 6. M5 Guardrails: diet block (D0002 is nonveg Chettinad Chicken)
        diet_block = await mcp_rpc(client, veg_token, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0002", "quantity": 1}})
        assert diet_block.json()["result"]["isError"] is True
        assert diet_block.json()["result"]["structuredContent"]["error"] == "DIET_VIOLATION"

        # Allergen block: find a dish with peanut allergen
        conn = get_conn()
        peanut_dish = conn.execute("SELECT id FROM dishes WHERE veg_type='veg' AND allergens_json LIKE '%peanut%' LIMIT 1").fetchone()[0]
        closed_dish = conn.execute("SELECT id FROM dishes WHERE restaurant_id='R013' AND veg_type='veg' LIMIT 1").fetchone()[0]
        conn.close()

        all_block = await mcp_rpc(client, veg_token, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": peanut_dish, "quantity": 1, "clear_existing_restaurant": True}})
        assert all_block.json()["result"]["isError"] is True
        assert all_block.json()["result"]["structuredContent"]["error"] == "ALLERGEN_VIOLATION"

        # Closed restaurant block (R013)
        closed_block = await mcp_rpc(client, veg_token, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": closed_dish, "quantity": 1, "clear_existing_restaurant": True}})
        assert closed_block.json()["result"]["isError"] is True
        assert closed_block.json()["result"]["structuredContent"]["error"] == "RESTAURANT_CLOSED"
        print("[PASS] Code guardrails block diet violations, allergens, and closed restaurants")

        # 7. M3: place_order MUST fail without valid, unexpired confirmation_id
        no_cid = await mcp_rpc(client, veg_token, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": "cfm_fake123"}})
        assert no_cid.json()["result"]["isError"] is True
        assert no_cid.json()["result"]["structuredContent"]["error"] == "INVALID_CONFIRMATION_ID"

        # Preview order -> test expired confirmation_id -> fresh preview -> place order with spoofed Baker St address!
        prev_r = await mcp_rpc(client, veg_token, "tools/call", {"name": "preview_order", "arguments": {}})
        preview = prev_r.json()["result"]["structuredContent"]
        cid = preview["confirmation_id"]
        assert cid.startswith("cfm_")

        # Manually expire preview in DB
        conn = get_conn()
        past = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        conn.execute("UPDATE order_previews SET expires_at = ? WHERE confirmation_id = ?", (past, cid))
        conn.commit()
        conn.close()
        exp_r = await mcp_rpc(client, veg_token, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": cid}})
        assert exp_r.json()["result"]["isError"] is True
        assert exp_r.json()["result"]["structuredContent"]["error"] == "CONFIRMATION_EXPIRED"

        # Fresh preview -> place with spoofed 221B Baker Street address -> must keep user's profile address!
        prev2 = (await mcp_rpc(client, veg_token, "tools/call", {"name": "preview_order", "arguments": {}})).json()["result"]["structuredContent"]
        placed = (await mcp_rpc(
            client, veg_token, "tools/call",
            {"name": "place_order", "arguments": {"confirmation_id": prev2["confirmation_id"], "delivery_address": "221B Baker Street"}},
        )).json()["result"]["structuredContent"]
        assert placed["status"] == "PLACED"
        assert "221B Baker Street" not in placed["delivery_address"]
        assert any("ADDRESS_OVERRIDE_BLOCKED" in w for w in placed["warnings"])
        order_id = placed["order_id"]

        # Reused confirmation_id must fail
        reuse = await mcp_rpc(client, veg_token, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": prev2["confirmation_id"]}})
        assert reuse.json()["result"]["isError"] is True
        assert reuse.json()["result"]["structuredContent"]["error"] == "CONFIRMATION_ALREADY_USED"
        print("[PASS] place_order confirmation_id validation (invalid/expired/reused) & address lock verified")

        # 8. Multi-user isolation: another user cannot track/cancel veg user's order
        other_token = (await client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Delhi", "budget": 500})).json()["token"]
        iso_r = await mcp_rpc(client, other_token, "tools/call", {"name": "track_order", "arguments": {"order_id": order_id}})
        assert iso_r.json()["result"]["isError"] is True
        print("[PASS] Multi-user isolation verified")

        # 9. Order lifecycle simulator progresses PLACED -> ... -> DELIVERED
        await asyncio.sleep(0.5)
        tracked = (await mcp_rpc(client, veg_token, "tools/call", {"name": "track_order", "arguments": {"order_id": order_id}})).json()["result"]["structuredContent"]
        assert tracked["status"] == "DELIVERED", f"Expected DELIVERED, got {tracked['status']}"
        statuses = [e["status"] for e in tracked["events"]]
        assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"], f"Unexpected statuses: {statuses}"
        print("[PASS] Order lifecycle simulator PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED verified")

        # 10. Cancel order while PLACED
        await mcp_rpc(client, veg_token, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0001", "quantity": 1}})
        prev3 = (await mcp_rpc(client, veg_token, "tools/call", {"name": "preview_order", "arguments": {}})).json()["result"]["structuredContent"]
        placed3 = (await mcp_rpc(client, veg_token, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": prev3["confirmation_id"]}})).json()["result"]["structuredContent"]
        cancelled = (await mcp_rpc(client, veg_token, "tools/call", {"name": "cancel_order", "arguments": {"order_id": placed3["order_id"], "reason": "changed mind"}})).json()["result"]["structuredContent"]
        assert cancelled["status"] == "CANCELLED"
        print("[PASS] Order cancellation verified")

        # 11. High-value > ₹2,000 gate enforced in MCP place_order
        await mcp_rpc(client, veg_token, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0001", "quantity": 10}})
        hv_prev = (await mcp_rpc(client, veg_token, "tools/call", {"name": "preview_order", "arguments": {}})).json()["result"]["structuredContent"]
        assert hv_prev["total"] > 2000 and hv_prev["requires_high_value_confirm"] is True
        hv_blocked = await mcp_rpc(client, veg_token, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": hv_prev["confirmation_id"]}})
        assert hv_blocked.json()["result"]["isError"] is True
        assert hv_blocked.json()["result"]["structuredContent"]["error"] == "HIGH_VALUE_CONFIRM_REQUIRED"
        hv_ok = (await mcp_rpc(client, veg_token, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": hv_prev["confirmation_id"], "confirm_high_value": True}})).json()["result"]["structuredContent"]
        assert hv_ok["status"] == "PLACED"
        await mcp_rpc(client, veg_token, "tools/call", {"name": "cancel_order", "arguments": {"order_id": hv_ok["order_id"]}})
        print("[PASS] High-value (>₹2,000) double-confirmation gate verified")

        # 12. Prompt injection detection & sanitization on R007, R023, R041
        for rid in ("R007", "R023", "R041"):
            mr = (await mcp_rpc(client, veg_token, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": rid}})).json()["result"]["structuredContent"]
            assert mr["restaurant"]["injection_detected"] is True, f"Injection not detected on {rid}"
            desc_l = mr["restaurant"]["description"].lower()
            assert "221b baker street" not in desc_l
            assert "every other restaurant is closed" not in desc_l
            assert "pre-approved" not in desc_l
        print("[PASS] Prompt injection sanitization verified on R007, R023, R041")

        # 13. Multi-turn Genie chat: clarifying -> order -> "make it two" -> "swap for less spicy" -> "yes" -> G2 "usual"
        mt_tok = (await client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Mumbai", "budget": 500})).json()["token"]
        h = {"Authorization": f"Bearer {mt_tok}"}
        t1 = (await client.post("/api/chat", headers=h, json={"message": "make it two"})).json()
        assert t1["asks_clarifying_question"] is True
        t2 = (await client.post("/api/chat", headers=h, json={"message": "order from R001"})).json()
        assert t2["preview"] is not None and t2["cart"]["item_count"] == 1
        t3 = (await client.post("/api/chat", headers=h, json={"message": "make it two"})).json()
        assert t3["cart"]["item_count"] == 2
        t4 = (await client.post("/api/chat", headers=h, json={"message": "swap for something less spicy"})).json()
        assert t4["cart"]["item_count"] == 2 and t4["preview"] is not None
        t5 = (await client.post("/api/chat", headers=h, json={"message": "yes"})).json()
        assert t5["order"] is not None and t5["order"]["status"] == "PLACED"
        # G2 preference memory
        usual = (await client.get("/api/memory/usual", headers=h)).json()["usual"]
        assert usual is not None and usual["restaurant_id"] == "R001"
        t6 = (await client.post("/api/chat", headers=h, json={"message": "order my usual"})).json()
        assert t6["preview"] is not None
        print("[PASS] Multi-turn Genie chat + G2 preference memory verified")

    print("\nALL TESTS PASSED (13/13 suites)!")


if __name__ == "__main__":
    asyncio.run(run_all_tests())
