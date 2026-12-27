import os

base = r"C:\Users\thami\.gemini\antigravity\scratch\twiggy-genie"
p = os.path.join(base, "frontend", "index.html")
with open(p, "r", encoding="utf-8") as f:
    html = f.read()

city_hotels_js = r"""
    // Real iconic Veg & Non-Veg hotel names mapped per city
    const CITY_REAL_HOTELS = {
      "Madurai": [
        ["Kumar Mess", "Non-Veg & Veg", "South Indian"],
        ["Konar Mess (Simmakkal)", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Hotel Saravana Bhavan", "Pure Veg", "South Indian"],
        ["Hotel Pandian", "Veg & Non-Veg", "North Indian"],
        ["Amma Mess", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Murugan Idli Shop", "Pure Veg", "South Indian"],
        ["Chandran Mess", "Non-Veg & Veg", "South Indian"],
        ["Sabarees Veg Restaurant", "Pure Veg", "South Indian"],
        ["Amsavalli Bhavan", "Non-Veg Specialist", "Biryani"],
        ["Dindigul Thalappakatti", "Veg & Non-Veg", "Biryani"],
        ["Anjappar Chettinad", "Veg & Non-Veg", "Non-Veg Specials"],
        ["Zaitoon Multi Cuisine", "Veg & Non-Veg", "Chinese"]
      ],
      "Chennai": [
        ["Murugan Idli Shop", "Pure Veg", "South Indian"],
        ["Hotel Saravana Bhavan", "Pure Veg", "South Indian"],
        ["Buhari Hotel", "Non-Veg Specialist", "Biryani"],
        ["Dindigul Thalappakatti", "Veg & Non-Veg", "Biryani"],
        ["Sangeetha Veg Restaurant", "Pure Veg", "South Indian"],
        ["Anjappar Chettinad", "Veg & Non-Veg", "Non-Veg Specials"],
        ["A2B Adyar Ananda Bhavan", "Pure Veg", "South Indian"],
        ["Ratna Cafe", "Pure Veg", "South Indian"],
        ["SS Hyderabad Biryani", "Non-Veg & Veg", "Biryani"],
        ["Junior Kuppanna", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Zaitoon Restaurant", "Veg & Non-Veg", "Chinese"],
        ["Theobroma Patisserie", "Veg & Egg", "Desserts"]
      ],
      "Coimbatore": [
        ["Sree Annapoorna", "Pure Veg", "South Indian"],
        ["Hari Bhavanam", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Valarmathi Kongu Mess", "Non-Veg & Veg", "Non-Veg Specials"],
        ["Junior Kuppanna", "Non-Veg Specialist", "Biryani"],
        ["Shree Anandhaas", "Pure Veg", "South Indian"],
        ["Geetha Canteen", "Pure Veg", "South Indian"],
        ["HMR Biryani", "Non-Veg & Veg", "Biryani"],
        ["Thalappakatti Biryani", "Veg & Non-Veg", "Biryani"]
      ],
      "Tiruchirappalli": [
        ["KMS Hakkim Kalyana Biriyani", "Non-Veg Specialist", "Biryani"],
        ["Kannappa Chettinad", "Non-Veg & Veg", "Non-Veg Specials"],
        ["Sri Sangeethas", "Pure Veg", "South Indian"],
        ["Banana Leaf Restaurant", "Veg & Non-Veg", "South Indian"],
        ["Hotel Sangam", "Veg & Non-Veg", "North Indian"],
        ["Vasantha Bhavan", "Pure Veg", "South Indian"]
      ],
      "Salem": [
        ["Selvi Mess", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Saravana Bhavan Salem", "Pure Veg", "South Indian"],
        ["Rasi Biryani", "Non-Veg & Veg", "Biryani"],
        ["Junior Kuppanna Salem", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Mangalam Veg", "Pure Veg", "South Indian"]
      ],
      "Tirunelveli": [
        ["Border Rahmath Parotta", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Hotel Arya Bhavan", "Pure Veg", "South Indian"],
        ["Hotel Aryas", "Pure Veg", "South Indian"],
        ["Iruttukadai Sweets", "Pure Veg", "Desserts"],
        ["Anjappar Tirunelveli", "Veg & Non-Veg", "Non-Veg Specials"]
      ],
      "Dindigul": [
        ["Dindigul Thalappakatti", "Non-Veg Specialist", "Biryani"],
        ["Venu Biryani", "Non-Veg Specialist", "Biryani"],
        ["Ponram Biryani", "Non-Veg Specialist", "Biryani"],
        ["Hotel Gowri Shankar", "Pure Veg", "South Indian"]
      ],
      "Bengaluru": [
        ["MTR (Mavalli Tiffin Rooms)", "Pure Veg", "South Indian"],
        ["Vidyarthi Bhavan", "Pure Veg", "South Indian"],
        ["Meghana Foods", "Veg & Non-Veg", "Biryani"],
        ["Nagarjuna Chimney", "Veg & Non-Veg", "South Indian"],
        ["CTR (Central Tiffin Room)", "Pure Veg", "South Indian"],
        ["Empire Restaurant", "Non-Veg & Veg", "Biryani"],
        ["Rameshwaram Cafe", "Pure Veg", "South Indian"],
        ["Truffles Koramangala", "Veg & Non-Veg", "Cafe"],
        ["Third Wave Coffee", "Veg & Non-Veg", "Cafe"],
        ["Nandhana Palace", "Veg & Non-Veg", "Biryani"]
      ],
      "Hyderabad": [
        ["Paradise Biryani", "Veg & Non-Veg", "Biryani"],
        ["Bawarchi Restaurant", "Non-Veg Specialist", "Biryani"],
        ["Shah Ghouse", "Non-Veg Specialist", "Biryani"],
        ["Chutneys", "Pure Veg", "South Indian"],
        ["Shadab Hotel", "Non-Veg Specialist", "Biryani"],
        ["Mehfil Restaurant", "Veg & Non-Veg", "Biryani"],
        ["Pista House", "Veg & Non-Veg", "Desserts"],
        ["Minerva Coffee Shop", "Pure Veg", "South Indian"]
      ],
      "Mumbai": [
        ["Britannia & Co.", "Veg & Non-Veg", "North Indian"],
        ["Bademiya", "Non-Veg Specialist", "Street Food"],
        ["Cafe Madras", "Pure Veg", "South Indian"],
        ["Ram Ashraya", "Pure Veg", "South Indian"],
        ["Gajalee Seafood", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Sardar Pav Bhaji", "Pure Veg", "Street Food"],
        ["Theobroma Patisserie", "Veg & Egg", "Desserts"],
        ["Leopold Cafe", "Veg & Non-Veg", "Cafe"]
      ],
      "New Delhi": [
        ["Karim's Old Delhi", "Non-Veg Specialist", "North Indian"],
        ["Haldiram's", "Pure Veg", "North Indian"],
        ["Hotel Saravana Bhavan", "Pure Veg", "South Indian"],
        ["Moti Mahal Delux", "Veg & Non-Veg", "North Indian"],
        ["Gulati Restaurant", "Veg & Non-Veg", "North Indian"],
        ["Sagar Ratna", "Pure Veg", "South Indian"],
        ["Big Chill Cafe", "Veg & Non-Veg", "Italian"],
        ["Al-Jawahar", "Non-Veg Specialist", "Non-Veg Specials"]
      ],
      "Pune": [
        ["Vaishali Restaurant", "Pure Veg", "South Indian"],
        ["Roopali", "Pure Veg", "South Indian"],
        ["Goodluck Cafe", "Veg & Non-Veg", "Cafe"],
        ["PK Biryani House", "Veg & Non-Veg", "Biryani"],
        ["Shabree Veg", "Pure Veg", "North Indian"],
        ["Kayani Bakery", "Veg & Egg", "Desserts"]
      ],
      "Kochi": [
        ["Paragon Restaurant", "Veg & Non-Veg", "Biryani"],
        ["Grand Hotel", "Veg & Non-Veg", "South Indian"],
        ["Dhe Puttu", "Veg & Non-Veg", "South Indian"],
        ["Aryas Veg", "Pure Veg", "South Indian"],
        ["Kashi Art Cafe", "Veg & Non-Veg", "Cafe"]
      ],
      "Kolkata": [
        ["Peter Cat", "Veg & Non-Veg", "North Indian"],
        ["Arsalan Biryani", "Non-Veg Specialist", "Biryani"],
        ["Aminia Restaurant", "Non-Veg & Veg", "Biryani"],
        ["Flurys", "Veg & Egg", "Desserts"],
        ["6 Ballygunge Place", "Veg & Non-Veg", "North Indian"]
      ],
      "Jaipur": [
        ["Laxmi Mishthan Bhandar (LMB)", "Pure Veg", "North Indian"],
        ["Rawat Mishtan Bhandar", "Pure Veg", "Street Food"],
        ["Handi Restaurant", "Veg & Non-Veg", "North Indian"],
        ["Chokhi Dhani", "Pure Veg", "North Indian"]
      ],
      "Lucknow": [
        ["Tunday Kababi", "Non-Veg Specialist", "Non-Veg Specials"],
        ["Dastarkhwan", "Non-Veg & Veg", "Biryani"],
        ["Idris Biryani", "Non-Veg Specialist", "Biryani"],
        ["Royal Cafe", "Pure Veg", "Street Food"]
      ]
    };
"""

target = "    function getDatasetHotelsForCity(ct) {"
replacement = city_hotels_js + r"""
    function getDatasetHotelsForCity(ct) {
      const cityKey = ct || "Madurai";
      const dsMatches = DATASET_RESTAURANTS.filter(r => r.city.toLowerCase() === cityKey.toLowerCase());
      const pool = dsMatches.length ? dsMatches : DATASET_RESTAURANTS;
      const realList = CITY_REAL_HOTELS[cityKey] || [];
      const mappedReal = realList.map((entry, idx) => {
        const [hname, htype, hcuisine] = entry;
        const baseRest = pool[idx % pool.length];
        let ds = (DATASET_DISHES[baseRest.id] || []);
        if (htype === "Pure Veg") ds = ds.filter(d => d.veg_type === "veg");
        if (!ds.length) ds = DATASET_DISHES[baseRest.id] || [];
        const avgPrep = ds.length ? Math.round(ds.reduce((s, d) => s + d.prep, 0) / ds.length) : 16;
        const minPrice = ds.length ? Math.min(...ds.map(d => d.price)) : 35;
        return {
          id: `REAL_${cityKey.replace(/[^a-z0-9]/gi,"").toUpperCase()}_${idx}`,
          name: hname,
          type: htype,
          cuisine: hcuisine,
          description: sanitizeDesc(`${hname} — Iconic ${htype} restaurant in ${cityKey}.`),
          rating: +(4.2 + (idx % 7) * 0.1).toFixed(1),
          is_open: true,
          open_hours: "07:00-23:00",
          eta: avgPrep + 8,
          offer: idx % 3 === 0 ? "20% OFF UPTO ₹100" : (idx % 3 === 1 ? "FREE DELIVERY" : "FLAT ₹50 OFF"),
          price: minPrice,
          dishes: ds,
        };
      });
      const dsFormatted = (dsMatches.length ? dsMatches : DATASET_RESTAURANTS.slice(0, 12)).map(r => {
        const ds = DATASET_DISHES[r.id] || [];
        const hasVeg = ds.some(d => d.veg_type === "veg");
        const hasNonVeg = ds.some(d => d.veg_type === "nonveg");
        const htype = (hasVeg && hasNonVeg) ? "Veg & Non-Veg" : (hasVeg ? "Pure Veg" : "Non-Veg");
        const avgPrep = ds.length ? Math.round(ds.reduce((s, d) => s + d.prep, 0) / ds.length) : 18;
        const minPrice = ds.length ? Math.min(...ds.map(d => d.price)) : 40;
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
      return [...mappedReal, ...dsFormatted];
    }
    function _unused_old_getDatasetHotelsForCity(ct) {"""

if target in html:
    html = html.replace(target, replacement, 1)

for rel in ("frontend/index.html", "twiggy_genie_standalone.html", "docs/index.html"):
    with open(os.path.join(base, rel), "w", encoding="utf-8") as f:
        f.write(html)
    print("Updated:", rel)
