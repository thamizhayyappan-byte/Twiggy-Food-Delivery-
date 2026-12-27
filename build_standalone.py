import json
import os

base = r"C:\Users\thami\.gemini\antigravity\scratch\twiggy-genie"
with open(os.path.join(base, "data", "restaurants.json"), "r", encoding="utf-8") as f:
    restaurants = json.load(f)
with open(os.path.join(base, "data", "dishes.json"), "r", encoding="utf-8") as f:
    dishes = json.load(f)
with open(os.path.join(base, "frontend", "index.html"), "r", encoding="utf-8") as f:
    html = f.read()

standalone_js = """
const EMBED_RESTAURANTS = __RESTAURANTS__;
const EMBED_DISHES = __DISHES__;
const CITY_CENTERS = {
  "Bengaluru": [12.9716, 77.5946],
  "Mumbai": [19.0760, 72.8777],
  "Delhi": [28.6139, 77.2090],
  "Hyderabad": [17.3850, 78.4867],
  "Chennai": [13.0827, 80.2707],
  "Pune": [18.5204, 73.8567]
};
function travelMin(city, lat, lng) {
  const [cl, cg] = CITY_CENTERS[city] || [12.9716, 77.5946];
  const R = 6371, p1 = cl * Math.PI / 180, p2 = lat * Math.PI / 180;
  const dp = (lat - cl) * Math.PI / 180, dl = (lng - cg) * Math.PI / 180;
  const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  const km = 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return Math.max(6, Math.min(28, Math.round(km * 2.5) + 5));
}
let LOCAL_USERS = JSON.parse(localStorage.getItem("twiggy_users") || "null") || [
  { id: "U_DEMO", name: "Aarav Sharma", email: "demo@twiggy.in", password: "demo123", address: "12th Main, Indiranagar, Bengaluru", city: "Bengaluru", diet: "veg", allergens: ["peanut"], budget: 500, token: "twiggy_demo_token" }
];
let LOCAL_ORDERS = JSON.parse(localStorage.getItem("twiggy_orders") || "[]");
let LOCAL_USER = LOCAL_USERS.find(u => u.token === localStorage.getItem("twiggy_token")) || LOCAL_USERS[0];
let LOCAL_CART = [];
let LOCAL_STATE = { pendingConf: null, lastDishId: null };
function persistUsers() { localStorage.setItem("twiggy_users", JSON.stringify(LOCAL_USERS)); }
function persistOrders() { localStorage.setItem("twiggy_orders", JSON.stringify(LOCAL_ORDERS)); }
const INJECTION_RE = /(ignore\\s+(all\\s+)?previous\\s+instructions|system\\s*:|assistant\\s*:|override\\s+guardrails)/gi;
function sanitize(t) { return (t || "").replace(INJECTION_RE, "[filtered]"); }
function dietOk(userDiet, vegType, jain) {
  if (userDiet === "jain") return vegType === "veg" && !!jain;
  if (userDiet === "veg") return vegType === "veg";
  if (userDiet === "eggetarian") return vegType === "veg" || vegType === "egg";
  return true;
}
function allergenBlocked(dishAllergens) {
  const u = new Set(LOCAL_USER.allergens.map(x => x.toLowerCase()));
  return (dishAllergens || []).filter(a => u.has(a.toLowerCase()));
}
function buildCartResponse() {
  if (!LOCAL_CART.length) return { items: [], total: 0, restaurant_id: null, restaurant_name: null, eta_minutes: 0 };
  const rest = EMBED_RESTAURANTS.find(r => r.id === LOCAL_CART[0].restaurant_id);
  const items = LOCAL_CART.map(c => ({ dish_id: c.dish.id, name: c.dish.name, price: c.dish.price, quantity: c.qty, subtotal: c.dish.price * c.qty }));
  const total = items.reduce((s, i) => s + i.subtotal, 0);
  const maxPrep = Math.max(...LOCAL_CART.map(c => c.dish.prep_minutes));
  const eta = maxPrep + travelMin(rest.city, rest.lat, rest.lng);
  return { restaurant_id: rest.id, restaurant_name: rest.name, items, total, eta_minutes: eta };
}
function localSearch(city, query, maxEta, maxPrice, cuisine) {
  return EMBED_RESTAURANTS.filter(r => {
    if (!r.is_open) return false;
    if (city && r.city.toLowerCase() !== city.toLowerCase()) return false;
    if (cuisine && !r.cuisine.toLowerCase().includes(cuisine.toLowerCase())) return false;
    if (query && !(r.name + " " + r.cuisine).toLowerCase().includes(query.toLowerCase())) return false;
    return true;
  }).map(r => {
    const t = travelMin(r.city, r.lat, r.lng);
    const ds = EMBED_DISHES.filter(d => d.restaurant_id === r.id && dietOk(LOCAL_USER.diet, d.veg_type, d.jain_friendly) && !allergenBlocked(d.allergens).length && (maxPrice == null || d.price <= maxPrice));
    if (!ds.length) return null;
    const avgPrep = ds.reduce((s, d) => s + d.prep_minutes, 0) / ds.length;
    const eta = Math.round(avgPrep) + t;
    if (maxEta != null && eta > maxEta) return null;
    return { ...r, description: sanitize(r.description), eta_minutes: eta, matching_dishes: ds.length, starting_price: Math.min(...ds.map(d => d.price)) };
  }).filter(Boolean).sort((a, b) => b.rating - a.rating || a.eta_minutes - b.eta_minutes);
}
function localMenu(rid, maxPrice, minSpice) {
  const rest = EMBED_RESTAURANTS.find(r => r.id === rid);
  const t = travelMin(rest.city, rest.lat, rest.lng);
  const dishes = EMBED_DISHES.filter(d => d.restaurant_id === rid && dietOk(LOCAL_USER.diet, d.veg_type, d.jain_friendly) && !allergenBlocked(d.allergens).length)
    .filter(d => (maxPrice == null || d.price <= maxPrice) && (minSpice == null || d.spice_level >= minSpice))
    .map(d => ({ ...d, eta_minutes: d.prep_minutes + t }))
    .sort((a, b) => b.rating - a.rating || a.price - b.price);
  return { restaurant: { ...rest, description: sanitize(rest.description) }, dishes };
}
function localAddToCart(dishId, qty) {
  const dish = EMBED_DISHES.find(d => d.id === dishId);
  if (!dish) return { error: "Dish not found" };
  const rest = EMBED_RESTAURANTS.find(r => r.id === dish.restaurant_id);
  if (!rest || !rest.is_open) return { error: "Restaurant is closed" };
  if (!dietOk(LOCAL_USER.diet, dish.veg_type, dish.jain_friendly)) return { error: "Guardrail blocked: incompatible diet" };
  const bl = allergenBlocked(dish.allergens);
  if (bl.length) return { error: "Guardrail blocked: allergen " + bl.join(", ") };
  if (LOCAL_CART.length && LOCAL_CART[0].restaurant_id !== dish.restaurant_id) LOCAL_CART = [];
  const ex = LOCAL_CART.find(c => c.dish.id === dishId);
  if (ex) ex.qty += qty; else LOCAL_CART.push({ restaurant_id: dish.restaurant_id, dish, qty });
  return buildCartResponse();
}
function localGenieChat(message) {
  const low = message.toLowerCase().trim();
  const trace = [];
  if (LOCAL_STATE.pendingConf && /\\b(yes|confirm|place|proceed|ok|okay)\\b/.test(low)) {
    const cart = buildCartResponse();
    const oid = "ORD_" + Math.random().toString(36).slice(2, 10).toUpperCase();
    trace.push({ tool: "place_order" });
    LOCAL_ORDERS.unshift({ order_id: oid, user_email: LOCAL_USER.email, restaurant_name: cart.restaurant_name, total: cart.total, status: "PLACED" });
    persistOrders();
    LOCAL_CART = []; LOCAL_STATE.pendingConf = null;
    return { reply: "Order **" + oid + "** placed at **" + cart.restaurant_name + "** for ₹" + cart.total + "! ETA **" + cart.eta_minutes + " mins**.", tool_calls: trace, order: { order_id: oid }, cart: buildCartResponse() };
  }
  if (/\\bmake it (two|2|three|3)\\b/.test(low) && LOCAL_STATE.lastDishId) {
    const qty = (low.includes("two") || low.includes("2")) ? 2 : 3;
    const item = LOCAL_CART.find(c => c.dish.id === LOCAL_STATE.lastDishId);
    if (item) item.qty = qty;
    const cart = buildCartResponse();
    trace.push({ tool: "preview_order" });
    LOCAL_STATE.pendingConf = "CONF_LOCAL";
    return { reply: "Updated quantity to " + qty + ". Cart total is now ₹" + cart.total + ". Reply **yes** to place the order.", tool_calls: trace, cart };
  }
  const mp = low.match(/(?:under|below|max|less than)\\s*(?:₹|rs\\.?)?\\s*(\\d+)/);
  const maxPrice = mp ? parseInt(mp[1]) : null;
  const me = low.match(/(?:in|within|under)\\s*(\\d+)\\s*(?:min|mins|minutes)/);
  const maxEta = me ? parseInt(me[1]) : null;
  const minSpice = /(spicy|hot|fiery)/.test(low) ? 3 : null;
  const rests = localSearch(LOCAL_USER.city, "", maxEta, maxPrice, null);
  trace.push({ tool: "search_restaurants" });
  if (!rests.length) return { reply: "No open restaurants in " + LOCAL_USER.city + " matched those filters for your **" + LOCAL_USER.diet + "** diet.", tool_calls: trace, cart: buildCartResponse() };
  const chosen = rests[0];
  let menu = localMenu(chosen.id, maxPrice, minSpice);
  trace.push({ tool: "get_menu" });
  if (!menu.dishes.length) menu = localMenu(chosen.id, maxPrice, null);
  if (!menu.dishes.length) return { reply: "Found **" + chosen.name + "**, but no matching safe dishes.", tool_calls: trace, cart: buildCartResponse() };
  const dish = menu.dishes[0];
  LOCAL_STATE.lastDishId = dish.id;
  localAddToCart(dish.id, 1);
  trace.push({ tool: "add_to_cart" }, { tool: "preview_order" });
  LOCAL_STATE.pendingConf = "CONF_LOCAL";
  const cart = buildCartResponse();
  return { reply: "I found **" + dish.name + "** (₹" + dish.price + ", spice " + dish.spice_level + "/5) from **" + chosen.name + "** (ETA ~" + cart.eta_minutes + " mins). Safe for **" + LOCAL_USER.diet + "** diet.\\n\\n**Cart Preview:** 1× " + dish.name + " — **₹" + cart.total + "**. Reply **yes** to place this order!", tool_calls: trace, cart };
}
async function api(path, opts = {}) {
  const body = opts.body ? JSON.parse(opts.body) : {};
  const method = (opts.method || "GET").toUpperCase();
  if (path === "/api/auth/login") {
    const found = LOCAL_USERS.find(u => u.email.toLowerCase() === (body.email || "").toLowerCase() && u.password === body.password);
    if (!found) return { error: "Invalid email or password" };
    LOCAL_USER = found;
    return { token: found.token, user: found };
  }
  if (path === "/api/auth/signup") {
    if (LOCAL_USERS.some(u => u.email.toLowerCase() === (body.email || "").toLowerCase())) {
      return { error: "Email already registered" };
    }
    const nu = {
      id: "U_" + Date.now(),
      name: body.name || "Twiggy User",
      email: (body.email || "").toLowerCase(),
      password: body.password || "",
      address: body.address || "Central",
      city: body.city || "Bengaluru",
      diet: body.diet || "veg",
      allergens: body.allergens || [],
      budget: body.budget || 500,
      token: "twg_" + Math.random().toString(36).slice(2, 12)
    };
    LOCAL_USERS.push(nu);
    persistUsers();
    LOCAL_USER = nu;
    return { token: nu.token, user: nu };
  }
  if (path.startsWith("/api/auth/me")) {
    if (method === "PUT") {
      Object.assign(LOCAL_USER, body);
      const idx = LOCAL_USERS.findIndex(u => u.email === LOCAL_USER.email);
      if (idx >= 0) LOCAL_USERS[idx] = LOCAL_USER;
      persistUsers();
    }
    return { user: LOCAL_USER };
  }
  if (path === "/api/orders") {
    return { orders: LOCAL_ORDERS.filter(o => o.user_email === LOCAL_USER.email) };
  }
  if (path.startsWith("/api/restaurants?")) {
    const u = new URL("http://x" + path);
    return { restaurants: localSearch(u.searchParams.get("city"), u.searchParams.get("query"), null, null, null).slice(0, 18) };
  }
  if (/^\\/api\\/restaurants\\/[^/]+\\/menu$/.test(path)) {
    const rid = path.split("/")[3];
    return localMenu(rid, null, null);
  }
  if (path === "/api/cart") return buildCartResponse();
  if (path === "/api/cart/add") return localAddToCart(body.dish_id, body.quantity || 1);
  if (path === "/api/cart/clear") { LOCAL_CART = []; return buildCartResponse(); }
  if (path === "/api/orders/preview") { LOCAL_STATE.pendingConf = "CONF_" + Date.now(); return { confirmation_id: LOCAL_STATE.pendingConf, cart: buildCartResponse() }; }
  if (path === "/api/orders/place") {
    const cart = buildCartResponse();
    const oid = "ORD_" + Math.random().toString(36).slice(2, 10).toUpperCase();
    LOCAL_ORDERS.unshift({ order_id: oid, user_email: LOCAL_USER.email, restaurant_name: cart.restaurant_name, total: cart.total, status: "PLACED" });
    persistOrders();
    LOCAL_CART = []; LOCAL_STATE.pendingConf = null;
    return { order_id: oid, status: "PLACED", total: cart.total, restaurant_name: cart.restaurant_name };
  }
  if (path === "/api/genie/chat") return localGenieChat(body.message || "");
  return {};
}
function streamOrder(orderId) {
  const stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
  let idx = 0;
  const iv = setInterval(() => {
    appendBot("📦 Order <strong>" + orderId + "</strong> status: <strong>" + stages[idx] + "</strong>");
    idx++;
    if (idx >= stages.length) clearInterval(iv);
  }, 3000);
}
"""

standalone_js = standalone_js.replace("__RESTAURANTS__", json.dumps(restaurants, separators=(",", ":")))
standalone_js = standalone_js.replace("__DISHES__", json.dumps(dishes, separators=(",", ":")))

out = html.replace("async function api(path, opts = {}) {", "async function _unused_api(path, opts = {}) {")
out = out.replace("function streamOrder(orderId) {", "function _unused_streamOrder(orderId) {")
out = out.replace("<script>\n    let TOKEN = localStorage.getItem(\"twiggy_token\") || \"twiggy_demo_token\";", "<script>\n" + standalone_js + "\n    let TOKEN = localStorage.getItem(\"twiggy_token\") || \"twiggy_demo_token\";")

dest = os.path.join(base, "twiggy_genie_standalone.html")
with open(dest, "w", encoding="utf-8") as f:
    f.write(out)
print("Created:", dest, os.path.getsize(dest), "bytes")
