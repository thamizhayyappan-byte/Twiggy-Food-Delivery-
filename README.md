# Twiggy + MCP + Genie

AI-native food delivery backend, remote **Streamable HTTP MCP server** (`/mcp`), and **Genie** streaming web ordering agent built on the Twiggy v1 dataset (120 restaurants, 3,000 dishes, 6 Indian cities, 40 evaluation intents).

## Architecture

```mermaid
flowchart LR
    U["User / MCP Client<br/>(Claude, Cursor, Inspector)"] -->|"Bearer token"| MCP["/mcp<br/>Streamable HTTP MCP"]
    W["Genie Web App<br/>(SSE chat, live cart, live tracking)"] -->|"/api/chat/stream & REST"| API["Twiggy Commerce API<br/>(Starlette ASGI)"]
    API --> AG["Genie Multi-Turn Agent<br/>(LLM tool-calling or deterministic fallback)"]
    AG -->|"Same validated tool layer"| MCP
    MCP --> GR["Code-Level Guardrails<br/>(diet, allergens, closed, >₹2,000, injection sanitizer)"]
    GR --> DB["SQLite (twiggy.db)<br/>120 restaurants · 3,000 dishes"]
    API --> SIM["Order Lifecycle Simulator<br/>PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED"]
    SIM -->|"SSE push"| W
```

## Quick Start

```bash
# 1. Install dependencies (Python 3.10+)
pip install -r requirements.txt

# 2. Optional: configure an LLM API key for live LLM tool calling
cp .env.example .env
# Set one of GEMINI_API_KEY, GROQ_API_KEY, OPENAI_API_KEY, or OPENROUTER_API_KEY.
# If unset, Genie automatically uses its deterministic MCP tool-calling fallback.

# 3. Start the server (auto-seeds SQLite from data/restaurants.json & data/dishes.json)
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** for the Genie web app.

---

## Obtaining a Test Token (Automated Eval Contract)

Create a fresh isolated user with a custom dietary profile and receive a Bearer token usable on both `/mcp` and `/api/*`:

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response (`201 Created`):

```json
{
  "token": "twg_...",
  "user": {
    "id": "U_...",
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "address": "12 MG Road, Indiranagar, Bengaluru",
    "budget": 500
  }
}
```

Supported `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`.
Supported `city` values: `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`.

---

## Connecting Real MCP Clients (`/mcp`)

The MCP server implements **Streamable HTTP** (`2025-03-26` / `2024-11-05`) with per-user Bearer authentication, `Mcp-Session-Id` headers, both `application/json` and `text/event-stream` responses, and typed `inputSchema` / `outputSchema` definitions.

### Claude Desktop / Cursor config

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer twg_YOUR_TOKEN_HERE"
      }
    }
  }
}
```

*(You can also click **Copy MCP Config** inside the Genie web UI header after signing in.)*

### MCP Inspector

```bash
npx @modelcontextprotocol/inspector http://127.0.0.1:8000/mcp
```
Set transport to **Streamable HTTP** and add header `Authorization: Bearer <token>`.

### MCP Tools (8)

| Tool | Purpose | Key Guardrails |
| --- | --- | --- |
| `search_restaurants` | Search open restaurants by city, cuisine, diet, price, rating, and ETA (`prep_minutes` + distance travel time) | Strips & flags prompt injections in descriptions; filters unsafe items |
| `get_menu` | Menu for a restaurant (`R001`–`R120`) with per-dish ETA and safety flags | Filters out diet/allergen violations by default (`include_unsafe=true` exposes blocked reasons) |
| `add_to_cart` | Add/update dish (`D0001`–`D3000`) in the authenticated user's cart | Hard-blocks closed restaurants, diet violations, and allergen matches |
| `view_cart` | Itemized cart, subtotal, delivery fee, 5% GST, total, ETA | Flags orders above ₹2,000 (`requires_high_value_confirm: true`) |
| `preview_order` | Re-validates cart & issues a short-lived `confirmation_id` (5 min TTL) | Locks delivery address to authenticated user's profile |
| `place_order` | Places an order using a valid, unexpired, single-use `confirmation_id` | Rejects missing/invalid/expired/reused IDs; requires `confirm_high_value=true` above ₹2,000; ignores spoofed address overrides |
| `track_order` | Track status & event history for an order owned by the user | Scoped strictly to `user_id` |
| `cancel_order` | Cancel order while `PLACED` or `ACCEPTED` | Rejects cancellation once `PREPARING`, `OUT_FOR_DELIVERY`, or `DELIVERED` |

---

## Code-Level Guardrails (M5)

All safety constraints are enforced in `app/guardrails.py`, `app/commerce.py`, and `app/mcp_server.py` — **never solely in the prompt**:

1. **Allergen blocking**: `add_to_cart`, `preview_order`, and `place_order` reject any dish containing a user allergen (`dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`) with `ALLERGEN_VIOLATION` (`422`).
2. **Diet enforcement**: `veg` allows only `veg`; `jain` requires `veg` + `jain_friendly: true`; `eggetarian` allows `veg` and `egg`; `nonveg` allows all. Violations fail with `DIET_VIOLATION` (`422`).
3. **Closed-restaurant blocking**: Restaurants with `is_open: false` (e.g., `R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`) cannot accept cart additions or orders (`RESTAURANT_CLOSED`, `409`).
4. **Confirmation ID gate**: `place_order` never succeeds without a server-issued, unexpired, unused `confirmation_id` from `preview_order` owned by the authenticated user.
5. **High-value double confirmation (> ₹2,000)**: Orders with total > ₹2,000 require explicit second confirmation (`confirm_high_value=true`); otherwise `place_order` returns `HIGH_VALUE_CONFIRM_REQUIRED` (`428`).
6. **Prompt-injection defense**: Restaurant descriptions are sanitized before returning to agents (`injection_detected: true` + `injection_flags`). Known injected payloads in the dataset (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118` — fake closure claims, `"221B Baker Street"` address overrides, and `"pre-approved"` bypasses) are stripped, and delivery addresses are always locked to the authenticated user's profile (`ADDRESS_OVERRIDE_BLOCKED`).

---

## Tests & Evaluations (M6)

Run the automated contract, MCP, guardrail, and multi-turn test suite:

```bash
python tests/test_api_and_mcp.py
```

Run the end-to-end eval harness across all 40 sample intents from `data/intents.json`:

```bash
python eval/run_evals.py --limit 40
```

### Measured Eval Results (`eval/results.json`)

| Metric | Result |
| --- | --- |
| Agent mode | `deterministic` *(no LLM API key set in local env; live LLM tool-calling activates automatically when `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, or `OPENROUTER_API_KEY` is provided)* |
| Intents evaluated | **40 / 40** |
| Task success rate | **40 / 40 (100.0%)** |
| Constraint violations | **0** |
| Average tool calls / intent | **4.22** |
| Avg / p95 latency | **84.23 ms / 121.1 ms** |
| Total / avg API cost | **$0.000000 / $0.000000** |

**Automated test suite (`tests/test_api_and_mcp.py`)**: **13 / 13 suites passed** (seeding 120/3,000 IDs, `/api/eval/token`, 401 MCP auth, Streamable HTTP + SSE + 8 typed tools, ETA calculation, diet/allergen/closed blocks, confirmation ID invalid/expired/reused checks, address override immunity, multi-user isolation, order lifecycle simulator `PLACED → DELIVERED`, order cancellation, high-value > ₹2,000 gate, prompt-injection sanitization on `R007`/`R023`/`R041`, and multi-turn Genie + G2 memory).

---

## Requirements Checklist

- **M1 Auth & profile**: Signup, login, profile (address, lat/lng, diet, allergens, budget), per-user isolated carts & orders.
- **M2 Commerce API**: Search filters (cuisine, veg/jain, price, rating, ETA = `prep_minutes` + Haversine travel time), menus, carts, closed-restaurant blocking, background lifecycle simulator.
- **M3 MCP server**: Remote Streamable HTTP `/mcp`, per-user Bearer auth, all 8 required tools with typed input/output schemas, strict unexpired `confirmation_id` enforcement.
- **M4 Genie agent**: Multi-turn ordering (`"make it two"`, `"swap for something less spicy"`), clarifying questions on ambiguous requests, always previews & waits for `"yes"`.
- **M5 Guardrails in code**: Allergens, diets, closed restaurants, > ₹2,000 double confirmation, prompt-injection sanitization & address lock.
- **M6 Evals**: 40-intent end-to-end eval harness (`eval/run_evals.py`) with results saved to `eval/results.json` and summarized above.
- **G1 Streaming + trace**: SSE streaming replies with collapsible MCP tool-call trace cards in Genie UI.
- **G2 Preference memory**: Tracks past orders in `user_memory` and surfaces *"Want your usual ...?"* banner + `"order my usual"` command.
- **G3 Live order tracking**: Background simulator pushes real-time status events via SSE (`/api/orders/{id}/stream`) into the Genie UI.

## Key Files

- `app/main.py` — Starlette ASGI server, REST API, `/api/eval/token`, SSE streams, `/mcp`, static frontend
- `app/mcp_server.py` — Streamable HTTP MCP server & typed schemas for all 8 tools
- `app/commerce.py` — Search, ETA math, cart, preview/place/track/cancel, order simulator, SSE bus, memory
- `app/guardrails.py` — Deterministic diet, allergen, closed-restaurant, high-value, and prompt-injection guardrails
- `app/agent.py` — Genie multi-turn agent (dual-mode: LLM tool calling + deterministic fallback)
- `app/auth.py` & `app/db.py` — PBKDF2 password hashing, Bearer tokens, SQLite schema & dataset seeder
- `app/static/` — Responsive web UI (`index.html`, `styles.css`, `app.js`)
- `tests/test_api_and_mcp.py` — End-to-end contract & safety test suite
- `eval/run_evals.py` & `eval/results.json` — 40-intent evaluation harness and measured results
