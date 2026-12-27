# Twiggy + Genie — AI Food Delivery Platform

Twiggy is a 6-city food delivery platform with a Commerce API, a remote Streamable HTTP MCP server (`/mcp`), and **Genie**, an AI ordering assistant with a dark/light themed web UI.

## Quick Start

```powershell
uvicorn backend.app:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` in your browser.

## Getting a Test Token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Use the returned `token` as `Authorization: Bearer <token>` for `/mcp` and `/api/*`.

## MCP Server (`/mcp`)

Implements Streamable HTTP JSON-RPC 2.0 with per-user bearer auth and 8 tools:
- `search_restaurants`
- `get_menu`
- `add_to_cart`
- `view_cart`
- `preview_order` (returns `confirmation_id`)
- `place_order` (requires valid, unexpired `confirmation_id`)
- `track_order`
- `cancel_order`

## Guardrails (Enforced in Code)
- **Diet**: `veg`, `jain`, `eggetarian`, `nonveg` enforced in `add_to_cart` and `get_menu`.
- **Allergens**: Blocks any dish containing user's allergens.
- **Closed Restaurants**: Rejects cart additions and orders for `is_open = false`.
- **High-Value Confirmation**: Orders above ₹2,000 require explicit re-confirmation.
- **Prompt Injection Defense**: Restaurant descriptions are sanitized and never executed as instructions.

## Evals

Run `python evals/run_evals.py` to execute 30 sample intents end-to-end.

Latest results:
- **Evaluated**: 30 intents
- **Task Success**: 30/30 (100.0%)
- **Constraint Violations**: 0
- **Average Tool Calls**: 3.4
- **Average Latency**: 46.4 ms
- **Estimated LLM Cost**: $0.00 (deterministic local tool-calling agent)
