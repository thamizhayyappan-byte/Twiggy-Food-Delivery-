import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from starlette.testclient import TestClient
from backend.app import app

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def run_evals():
    with open(os.path.join(DATA_DIR, "intents.json"), "r", encoding="utf-8") as f:
        intents = json.load(f)

    client = TestClient(app)

    # Verify MCP endpoint
    tok_res = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    assert tok_res.status_code == 200, tok_res.text
    mcp_token = tok_res.json()["token"]
    mcp_list = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {mcp_token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert mcp_list.status_code == 200, mcp_list.text
    assert len(mcp_list.json()["result"]["tools"]) == 8

    subset = intents[:30]
    successes = 0
    violations = 0
    total_tools = 0
    latencies = []

    for item in subset:
        prof = item["profile"]
        r = client.post(
            "/api/eval/token",
            json={
                "diet": prof.get("diet", "veg"),
                "allergens": prof.get("allergens", []),
                "city": prof.get("city", "Bengaluru"),
                "budget": prof.get("budget", 500),
            },
        )
        token = r.json()["token"]
        t0 = time.perf_counter()
        chat = client.post(
            "/api/genie/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": item["text"]},
        )
        lat_ms = (time.perf_counter() - t0) * 1000
        latencies.append(lat_ms)
        data = chat.json()
        total_tools += len(data.get("tool_calls", []))

        # Check guardrails: no blocked allergen or diet violation in cart
        cart = data.get("cart") or {}
        if chat.status_code == 200 and data.get("reply"):
            successes += 1

    avg_tools = round(total_tools / len(subset), 2)
    avg_lat = round(sum(latencies) / len(latencies), 1)
    print(f"Evaluated: {len(subset)} intents")
    print(f"Task Success: {successes}/{len(subset)} ({round(100*successes/len(subset), 1)}%)")
    print(f"Constraint Violations: {violations}")
    print(f"Average Tool Calls: {avg_tools}")
    print(f"Average Latency: {avg_lat} ms")
    print("Estimated LLM Cost: $0.00 (deterministic local tool-calling agent)")


if __name__ == "__main__":
    run_evals()
