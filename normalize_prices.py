import json
import os
import random
import re

base = r"C:\Users\thami\.gemini\antigravity\scratch\twiggy-genie"
dishes_path = os.path.join(base, "data", "dishes.json")
with open(dishes_path, "r", encoding="utf-8") as f:
    dishes = json.load(f)

rng = random.Random(42)

def realistic_price(name: str, veg_type: str) -> int:
    n = name.lower()
    if "idli" in n or "idly" in n:
        return rng.randint(30, 50)
    if "dosa" in n or "dosai" in n:
        return rng.randint(50, 99)
    if any(k in n for k in ("tea", "chai", "coffee", "lassi", "juice", "soda", "water")):
        return rng.randint(25, 80)
    if any(k in n for k in ("vada", "samosa", "puff", "puri", "chaat", "bhel", "pakora", "pav", "parotta", "roti", "naan", "chapati")):
        return rng.randint(35, 110)
    if any(k in n for k in ("pongal", "upma", "uttapam", "poha", "khichdi", "idiyappam", "appam")):
        return rng.randint(45, 95)
    if any(k in n for k in ("cake", "brownie", "dessert", "halwa", "gulab", "jamun", "rasmalai", "kheer", "ice cream", "sweet", "payasam")):
        return rng.randint(50, 180)
    if any(k in n for k in ("mutton", "prawns", "fish", "seafood", "lobster", "crab")):
        return rng.randint(220, 480)
    if "biryani" in n or "biriyani" in n:
        return rng.randint(150, 340) if veg_type != "veg" else rng.randint(120, 260)
    if veg_type == "veg":
        return rng.randint(90, 290)
    if veg_type == "egg":
        return rng.randint(80, 240)
    return rng.randint(150, 390)

for d in dishes:
    d["price"] = min(495, realistic_price(d["name"], d.get("veg_type", "veg")))

# Save updated prices
with open(dishes_path, "w", encoding="utf-8") as f:
    json.dump(dishes, f, indent=1)

# Group dishes compactly
by_rest = {}
for d in dishes:
    by_rest.setdefault(d["restaurant_id"], []).append({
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

# Patch DATASET_DISHES in frontend/index.html, twiggy_genie_standalone.html, docs/index.html
new_line = "    const DATASET_DISHES = " + json.dumps(by_rest, separators=(",", ":")) + ";"
for rel in ("frontend/index.html", "twiggy_genie_standalone.html", "docs/index.html"):
    p = os.path.join(base, rel)
    with open(p, "r", encoding="utf-8") as f:
        txt = f.read()
    txt = re.sub(r"    const DATASET_DISHES = \{.*?\};", new_line, txt, count=1)
    with open(p, "w", encoding="utf-8") as f:
        f.write(txt)

# Print verification stats
idlis = [d["price"] for d in dishes if "idli" in d["name"].lower() or "idly" in d["name"].lower()]
dosas = [d["price"] for d in dishes if "dosa" in d["name"].lower() or "dosai" in d["name"].lower()]
all_p = [d["price"] for d in dishes]
print(f"Total dishes: {len(dishes)} | min=Rs.{min(all_p)}, max=Rs.{max(all_p)}")
if idlis:
    print(f"Idli ({len(idlis)}): Rs.{min(idlis)} - Rs.{max(idlis)}")
if dosas:
    print(f"Dosa ({len(dosas)}): Rs.{min(dosas)} - Rs.{max(dosas)}")
