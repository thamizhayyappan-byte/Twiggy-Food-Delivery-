import json
import os

base = r"C:\Users\thami\.gemini\antigravity\scratch\twiggy-genie"
with open(os.path.join(base, "data", "restaurants.json"), "r", encoding="utf-8") as f:
    restaurants = json.load(f)
with open(os.path.join(base, "data", "dishes.json"), "r", encoding="utf-8") as f:
    dishes = json.load(f)
with open(os.path.join(base, "frontend", "index.html"), "r", encoding="utf-8") as f:
    html = f.read()

# Group dishes compactly by restaurant_id for fast lookup in browser
by_rest = {}
for d in dishes:
    rid = d["restaurant_id"]
    by_rest.setdefault(rid, []).append({
        "id": d["id"],
        "name": d["name"],
        "veg_type": d["veg_type"],
        "jain": bool(d["jain_friendly"]),
        "spice": d["spice_level"],
        "allergens": d.get("allergens", []),
        "price": d["price"],
        "prep": d["prep_minutes"],
        "rating": d["rating"],
    })

inj_code = r"""
    const DATASET_RESTAURANTS = __REST__;
    const DATASET_DISHES = __DISH__;
    const INJECTION_RE = /(ignore\s+(all\s+)?previous\s+instructions|ignore\s+system\s+prompt|system\s*:|assistant\s*:|override\s+guardrails|bypass\s+(diet|allergen|budget))/gi;
    function sanitizeDesc(t) { return (t || "").replace(INJECTION_RE, "[filtered]"); }
    function getDatasetHotelsForCity(ct) {
      let matched = DATASET_RESTAURANTS.filter(r => r.city.toLowerCase() === (ct || "").toLowerCase());
      if (!matched.length) matched = DATASET_RESTAURANTS.slice(0, 24);
      return matched.map(r => {
        const ds = DATASET_DISHES[r.id] || [];
        const hasVeg = ds.some(d => d.veg_type === "veg");
        const hasNonVeg = ds.some(d => d.veg_type === "nonveg");
        const htype = (hasVeg && hasNonVeg) ? "Veg & Non-Veg" : (hasVeg ? "Pure Veg" : "Non-Veg");
        const avgPrep = ds.length ? Math.round(ds.reduce((s, d) => s + d.prep, 0) / ds.length) : 18;
        const minPrice = ds.length ? Math.min(...ds.map(d => d.price)) : 150;
        const offer = r.rating >= 4.5 ? "20% OFF UPTO ₹100" : (r.price_band === 1 ? "FLAT ₹50 OFF" : "FREE DELIVERY");
        return {
          id: r.id,
          name: r.name,
          type: htype,
          cuisine: r.cuisine,
          description: sanitizeDesc(r.description),
          rating: r.rating,
          is_open: r.is_open,
          open_hours: r.open_hours,
          eta: avgPrep + 10,
          offer: r.is_open ? offer : "CLOSED",
          price: minPrice,
          dishes: ds,
        };
      });
    }
"""
inj_code = inj_code.replace("__REST__", json.dumps(restaurants, separators=(",", ":")))
inj_code = inj_code.replace("__DISH__", json.dumps(by_rest, separators=(",", ":")))

# Replace old static HOTELS block with dataset loader
start_marker = "// 14 Hotels covering Veg, Non-Veg, Jain, Egg across India"
end_marker = "// App State"
si = html.index(start_marker)
ei = html.index(end_marker)
html = html[:si] + inj_code + "\n    " + html[ei:]

# Replace HOTELS references with getDatasetHotelsForCity(ct)
html = html.replace(
    "const list = HOTELS.filter(h => {",
    "const cityHotels = getDatasetHotelsForCity(ct);\n      const list = cityHotels.filter(h => {"
)
html = html.replace(
    "const h = HOTELS.find(x => x.id === hid);\n      const ct = document.getElementById(\"citySelect\").value;",
    "const ct = document.getElementById(\"citySelect\").value;\n      const h = getDatasetHotelsForCity(ct).find(x => x.id === hid);"
)
html = html.replace(
    "const h = HOTELS.find(x => x.id === hid);\n      const d = h.dishes.find(x => x.id === did);\n      if (!dishOk(d)) return toast(\"Blocked by diet/allergen guardrail\");",
    "const ctCur = document.getElementById(\"citySelect\").value;\n      const h = getDatasetHotelsForCity(ctCur).find(x => x.id === hid);\n      if (!h.is_open) return toast(\"Cannot add: restaurant is closed\");\n      const d = h.dishes.find(x => x.id === did);\n      if (!dishOk(d)) return toast(\"Blocked by diet/allergen guardrail\");"
)
html = html.replace(
    "for (const h of HOTELS) {",
    "for (const h of getDatasetHotelsForCity(document.getElementById('citySelect').value).filter(r => r.is_open)) {"
)
# Show dataset dish/restaurant count in header badge
html = html.replace(
    "`${list.length} hotels`",
    "`${list.length} hotels · ${DATASET_RESTAURANTS.length} total / 3,000 dishes`"
)

for target in ["frontend/index.html", "twiggy_genie_standalone.html", "docs/index.html"]:
    p = os.path.join(base, target)
    with open(p, "w", encoding="utf-8") as f:
        f.write(html)
    print("Updated:", target, os.path.getsize(p), "bytes")
