(() => {
  const STATE = {
    token: localStorage.getItem("twiggy_token") || "",
    user: null,
    usual: null,
    cart: null,
    activeOrderSource: null,
    busy: false,
  };

  const $ = (id) => document.getElementById(id);

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.add("hidden"), 2600);
  }

  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdownLite(text) {
    let html = escapeHtml(text);
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    const lines = html.split("\n");
    const out = [];
    let inList = false;
    for (const line of lines) {
      if (line.trim().startsWith("- ")) {
        if (!inList) { out.push("<ul>"); inList = true; }
        out.push(`<li>${line.trim().slice(2)}</li>`);
      } else {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(line);
      }
    }
    if (inList) out.push("</ul>");
    return out.join("\n");
  }

  async function api(path, opts = {}) {
    const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    if (STATE.token) headers["Authorization"] = `Bearer ${STATE.token}`;
    const res = await fetch(path, { ...opts, headers });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || data.error || `HTTP ${res.status}`);
    return data;
  }

  async function bootstrap() {
    try {
      const h = await fetch("/health").then((r) => r.json());
      $("agent-mode-badge").textContent = h.agent_mode?.startsWith("llm:")
        ? `LLM: ${h.agent_mode.slice(4)}`
        : "Deterministic MCP Agent";
    } catch {
      $("agent-mode-badge").textContent = "Offline";
    }

    if (STATE.token) {
      try {
        const me = await api("/api/me");
        STATE.user = me.user;
        STATE.usual = me.usual;
        renderProfile();
        await Promise.all([loadCart(), loadOrders(), loadHistory()]);
        return;
      } catch {
        STATE.token = "";
        localStorage.removeItem("twiggy_token");
      }
    }
    openModal();
  }

  function renderProfile() {
    const u = STATE.user;
    if (!u) {
      $("btn-profile").textContent = "Sign In / Profile";
      $("profile-summary").innerHTML = `<span class="muted">Not signed in</span>`;
      $("usual-banner").classList.add("hidden");
      return;
    }
    $("btn-profile").textContent = `${u.name} · ${u.city}`;
    const allergens = (u.allergens || []).length
      ? u.allergens.map((a) => `<span class="pill pill-red">No ${escapeHtml(a)}</span>`).join("")
      : `<span class="pill pill-green">No allergens</span>`;
    $("profile-summary").innerHTML = `
      <div class="badge-row">
        <span class="pill pill-orange">${escapeHtml(u.diet.toUpperCase())}</span>
        <span class="pill pill-dark">${escapeHtml(u.city)}</span>
        <span class="pill pill-amber">Budget ₹${u.budget}</span>
      </div>
      <div class="badge-row">${allergens}</div>
      <div class="muted small">📍 ${escapeHtml(u.address)}</div>
      <div class="muted small">🧭 Approx coords: ${Number(u.lat).toFixed(4)}, ${Number(u.lng).toFixed(4)}</div>
    `;
    if (STATE.usual) {
      $("usual-text").textContent = `Welcome back! ${STATE.usual.prompt}`;
      $("usual-banner").classList.remove("hidden");
    } else {
      $("usual-banner").classList.add("hidden");
    }
  }

  async function loadCart() {
    if (!STATE.token) return;
    STATE.cart = await api("/api/cart");
    renderCart();
  }

  function renderCart() {
    const c = STATE.cart;
    const box = $("cart-content");
    const actions = $("cart-actions");
    if (!c || !c.items || c.items.length === 0) {
      box.className = "cart-empty";
      box.textContent = "Your cart is empty.";
      actions.classList.add("hidden");
      return;
    }
    box.className = "";
    const rest = c.restaurant || {};
    const itemsHtml = c.items.map((it) => `
      <div class="cart-item">
        <img class="food-thumb" src="${escapeHtml(it.image_url || rest.image_url || "/static/images/north_indian.jpg")}" alt="${escapeHtml(it.name)}" />
        <div class="cart-item-info">
          <div class="cart-item-name">${escapeHtml(it.name)}</div>
          <div class="cart-item-meta">₹${it.unit_price} · spice ${it.spice_level}/5 · ${escapeHtml(it.veg_type)}</div>
        </div>
        <div class="qty-ctrl">
          <button class="qty-btn" data-dish="${it.dish_id}" data-qty="${it.quantity - 1}">−</button>
          <span><strong>${it.quantity}</strong></span>
          <button class="qty-btn" data-dish="${it.dish_id}" data-qty="${it.quantity + 1}">+</button>
        </div>
      </div>
    `).join("");

    const hvHtml = c.requires_high_value_confirm
      ? `<div class="hv-alert">⚠️ Total exceeds ₹${c.high_value_threshold}. Explicit re-confirmation required before ordering.</div>`
      : "";

    const heroImg = rest.image_url || (c.items[0] && c.items[0].image_url) || "/static/images/north_indian.jpg";
    box.innerHTML = `
      <div class="cart-hero">
        <img src="${escapeHtml(heroImg)}" alt="${escapeHtml(rest.name || "Restaurant")}" />
        <div class="cart-hero-overlay">
          <div class="cart-rest">${escapeHtml(rest.name || "Restaurant")}</div>
          <div class="cart-eta">ETA ~${c.eta_minutes} min · ${escapeHtml(c.delivery_address)}</div>
        </div>
      </div>
      ${itemsHtml}
      <div class="cart-bill">
        <div class="bill-row"><span>Subtotal</span><span>₹${c.subtotal}</span></div>
        <div class="bill-row"><span>Delivery</span><span>₹${c.delivery_fee}</span></div>
        <div class="bill-row"><span>GST (5%)</span><span>₹${c.taxes}</span></div>
        <div class="bill-row bill-total"><span>Total</span><span>₹${c.total}</span></div>
      </div>
      ${hvHtml}
    `;
    actions.classList.remove("hidden");

    box.querySelectorAll(".qty-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          STATE.cart = await api(`/api/cart/items/${btn.dataset.dish}`, {
            method: "PATCH",
            body: JSON.stringify({ quantity: Number(btn.dataset.qty) }),
          });
          renderCart();
        } catch (err) {
          showToast(err.message);
        }
      });
    });
  }

  async function loadOrders() {
    if (!STATE.token) return;
    const data = await api("/api/orders");
    const box = $("orders-list");
    const orders = data.orders || [];
    if (!orders.length) {
      box.innerHTML = `<span class="muted">No orders yet.</span>`;
      return;
    }
    box.innerHTML = orders.slice(0, 6).map((o) => {
      const cls = o.status === "CANCELLED" ? "pill-red" : o.status === "DELIVERED" ? "pill-green" : "pill-amber";
      const thumb = o.image_url || ((o.items && o.items[0] && o.items[0].image_url) || "/static/images/biryani.jpg");
      return `
        <div class="order-row" data-oid="${o.order_id}">
          <div class="order-row-left">
            <img class="food-thumb-sm" src="${escapeHtml(thumb)}" alt="${escapeHtml(o.restaurant_name)}" />
            <div>
              <strong>${escapeHtml(o.order_id)}</strong><br/>
              <span class="muted">${escapeHtml(o.restaurant_name)} · ₹${o.total}</span>
            </div>
          </div>
          <span class="pill ${cls}">${escapeHtml(o.status)}</span>
        </div>
      `;
    }).join("");
    box.querySelectorAll(".order-row").forEach((row) => {
      row.addEventListener("click", () => startOrderTracking(row.dataset.oid));
    });
  }

  async function loadHistory() {
    if (!STATE.token) return;
    const data = await api("/api/chat/history");
    const container = $("chat-messages");
    if (!data.messages || !data.messages.length) return;
    container.innerHTML = "";
    for (const m of data.messages) {
      appendMessage(m.role, m.content, m.meta || null);
    }
  }

  function appendMessage(role, content, meta = null) {
    const container = $("chat-messages");
    const wrap = document.createElement("div");
    wrap.className = `msg-wrap ${role}`;
    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";
    bubble.innerHTML = role === "assistant" ? renderMarkdownLite(content) : escapeHtml(content);
    wrap.appendChild(bubble);

    if (role === "assistant" && meta) {
      if (meta.tool_trace && meta.tool_trace.length) {
        wrap.appendChild(buildTraceElement(meta.tool_trace, meta.injection_blocked));
      }
      if (meta.preview) {
        wrap.appendChild(buildPreviewCard(meta.preview));
      }
    }
    container.appendChild(wrap);
    container.scrollTop = container.scrollHeight;
    return { wrap, bubble };
  }

  function buildTraceElement(trace, injectionBlocked) {
    const det = document.createElement("details");
    det.className = "trace-details";
    const injBadge = injectionBlocked ? `<span class="pill pill-red">Injection Blocked</span>` : "";
    det.innerHTML = `
      <summary>🔧 ${trace.length} MCP tool call${trace.length === 1 ? "" : "s"} ${injBadge}</summary>
      <div class="trace-list">
        ${trace.map((t) => `
          <div class="trace-item ${t.is_error ? "err" : ""}">
            <div class="trace-head">
              <span>${escapeHtml(t.tool)}</span>
              <span class="muted">${t.latency_ms} ms</span>
            </div>
            <div class="trace-args">${escapeHtml(JSON.stringify(t.args))}</div>
            <div class="trace-sum">${escapeHtml(t.summary)}</div>
          </div>
        `).join("")}
      </div>
    `;
    return det;
  }

  function buildPreviewCard(preview) {
    const div = document.createElement("div");
    const hv = Boolean(preview.requires_high_value_confirm);
    const rest = preview.restaurant || {};
    const items = preview.items || [];
    const heroThumb = rest.image_url || (items[0] && items[0].image_url) || "/static/images/north_indian.jpg";
    const itemsRows = items.map((it) => `
      <div class="preview-item-row">
        <img class="food-thumb-sm" src="${escapeHtml(it.image_url || heroThumb)}" alt="${escapeHtml(it.name)}" />
        <div class="preview-item-info">
          <strong>${it.quantity}× ${escapeHtml(it.name)}</strong><br/>
          <span class="muted">spice ${it.spice_level}/5 · ${escapeHtml(it.veg_type)}</span>
        </div>
        <strong>₹${it.line_total}</strong>
      </div>
    `).join("");
    div.className = `preview-card ${hv ? "high-value" : ""}`;
    div.innerHTML = `
      <div class="preview-hero">
        <img class="food-thumb" src="${escapeHtml(heroThumb)}" alt="${escapeHtml(rest.name || "Order")}" />
        <div style="flex:1">
          <div class="preview-card-head" style="margin-bottom:2px">
            <span>Preview · ${escapeHtml(rest.name || "")}</span>
            <span>₹${preview.total}</span>
          </div>
          <div class="muted small">ETA ~${preview.eta_minutes} min · <code>${escapeHtml(preview.confirmation_id)}</code></div>
        </div>
      </div>
      ${itemsRows ? `<div class="preview-items">${itemsRows}</div>` : ""}
      <div class="muted">Deliver to: ${escapeHtml(preview.delivery_address)}</div>
      <div class="preview-actions">
        ${hv
          ? `<button class="btn btn-sm btn-amber" data-action="hv">Confirm High-Value Order (₹${preview.total})</button>`
          : `<button class="btn btn-sm btn-primary" data-action="confirm">Yes, Place Order</button>`
        }
        <span class="muted small">${hv ? "2nd explicit confirmation required (> ₹2,000)" : "Waits for your confirmation"}</span>
      </div>
    `;
    const btn = div.querySelector("button");
    if (btn) {
      btn.addEventListener("click", () => {
        if (hv) sendChat(`confirm high value order ${preview.total}`, true);
        else sendChat("yes");
      });
    }
    return div;
  }

  function renderLiveOrder(order) {
    const box = $("live-order-box");
    if (!order) { box.classList.add("hidden"); return; }
    const steps = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
    const idx = steps.indexOf(order.status);
    const cancelled = order.status === "CANCELLED";
    box.className = `live-order-box ${cancelled ? "cancelled" : ""}`;
    const latest = order.events && order.events.length ? order.events[order.events.length - 1].message : "";
    const canCancel = order.status === "PLACED" || order.status === "ACCEPTED";
    const orderThumb = order.image_url || ((order.items && order.items[0] && order.items[0].image_url) || "/static/images/biryani.jpg");
    box.innerHTML = `
      <div class="preview-hero">
        <img class="food-thumb" src="${escapeHtml(orderThumb)}" alt="${escapeHtml(order.restaurant_name || "Order")}" />
        <div style="flex:1">
          <div class="preview-card-head" style="margin-bottom:2px">
            <span>Live Order ${escapeHtml(order.order_id)} · ${escapeHtml(order.restaurant_name || "")}</span>
            <span class="pill ${cancelled ? "pill-red" : "pill-green"}">${escapeHtml(order.status)}</span>
          </div>
          <div class="muted small">₹${order.total} · ETA ~${order.eta_minutes} min</div>
        </div>
      </div>
      <div class="status-steps">
        ${steps.map((s, i) => `<div class="status-step ${!cancelled && i < idx ? "done" : !cancelled && i === idx ? "active" : ""}">${s.replaceAll("_", " ")}</div>`).join("")}
      </div>
      <div>${escapeHtml(latest)}</div>
      <div class="preview-actions">
        ${canCancel ? `<button class="btn btn-sm btn-danger" id="btn-live-cancel">Cancel Order</button>` : ""}
        <button class="btn btn-sm btn-ghost" id="btn-live-close">Hide</button>
      </div>
    `;
    const cancelBtn = box.querySelector("#btn-live-cancel");
    if (cancelBtn) {
      cancelBtn.addEventListener("click", async () => {
        try {
          const res = await api(`/api/orders/${order.order_id}/cancel`, { method: "POST", body: JSON.stringify({}) });
          renderLiveOrder(res);
          loadOrders();
          showToast("Order cancelled");
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    box.querySelector("#btn-live-close").addEventListener("click", () => {
      if (STATE.activeOrderSource) { STATE.activeOrderSource.close(); STATE.activeOrderSource = null; }
      box.classList.add("hidden");
    });
  }

  function startOrderTracking(orderId) {
    if (STATE.activeOrderSource) {
      STATE.activeOrderSource.close();
      STATE.activeOrderSource = null;
    }
    const url = `/api/orders/${encodeURIComponent(orderId)}/stream?token=${encodeURIComponent(STATE.token)}`;
    const es = new EventSource(url);
    STATE.activeOrderSource = es;
    let currentOrder = null;

    es.addEventListener("snapshot", (ev) => {
      currentOrder = JSON.parse(ev.data);
      renderLiveOrder(currentOrder);
    });
    es.addEventListener("status", (ev) => {
      const update = JSON.parse(ev.data);
      if (currentOrder) {
        currentOrder.status = update.status;
        currentOrder.events = [...(currentOrder.events || []), { status: update.status, message: update.message, created_at: update.timestamp }];
        renderLiveOrder(currentOrder);
      }
      loadOrders();
      if (update.status === "DELIVERED" || update.status === "CANCELLED") {
        es.close();
      }
    });
    es.onerror = () => { es.close(); };
  }

  async function sendChat(text, confirmHighValue = false) {
    if (!STATE.token) { openModal(); return; }
    if (!text.trim() || STATE.busy) return;
    STATE.busy = true;
    $("btn-send").disabled = true;
    $("chat-input").value = "";

    appendMessage("user", text);
    const { wrap, bubble } = appendMessage("assistant", "Thinking...");
    const liveTrace = [];
    let streamedText = "";

    try {
      const res = await fetch("/api/chat/stream", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${STATE.token}`,
        },
        body: JSON.stringify({ message: text, confirm_high_value: confirmHighValue }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";

        for (const chunk of parts) {
          const evMatch = chunk.match(/^event:\s*(.+)$/m);
          const dataMatch = chunk.match(/^data:\s*(.+)$/m);
          if (!evMatch || !dataMatch) continue;
          const evName = evMatch[1].trim();
          const data = JSON.parse(dataMatch[1]);

          if (evName === "tool_call") {
            liveTrace.push(data);
          } else if (evName === "token") {
            streamedText += data.delta;
            bubble.innerHTML = renderMarkdownLite(streamedText);
            $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
          } else if (evName === "done") {
            bubble.innerHTML = renderMarkdownLite(data.reply);
            if (data.tool_trace && data.tool_trace.length) {
              wrap.appendChild(buildTraceElement(data.tool_trace, data.injection_blocked));
            }
            if (data.preview) {
              wrap.appendChild(buildPreviewCard(data.preview));
            }
            if (data.cart) {
              STATE.cart = data.cart;
              renderCart();
            }
            if (data.order && data.order.order_id) {
              startOrderTracking(data.order.order_id);
              loadOrders();
              api("/api/me").then((me) => { STATE.usual = me.usual; renderProfile(); }).catch(() => {});
            }
          }
        }
      }
    } catch (err) {
      bubble.innerHTML = `<span class="error-text">Error: ${escapeHtml(err.message)}</span>`;
    } finally {
      STATE.busy = false;
      $("btn-send").disabled = false;
      $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
    }
  }

  // Modal helpers
  function openModal() {
    $("modal-error").classList.add("hidden");
    const signedIn = Boolean(STATE.user);
    $("auth-tabs").classList.toggle("hidden", signedIn);
    ["tab-demo", "tab-login", "tab-signup"].forEach((id) => $(id).classList.add("hidden"));
    $("profile-edit-pane").classList.toggle("hidden", !signedIn);
    if (signedIn) {
      $("modal-title").textContent = "Edit Dietary Profile & Address";
      $("pe-name").value = STATE.user.name;
      $("pe-city").value = STATE.user.city;
      $("pe-diet").value = STATE.user.diet;
      $("pe-budget").value = STATE.user.budget;
      $("pe-address").value = STATE.user.address;
      $("pe-allergens").querySelectorAll("input").forEach((cb) => {
        cb.checked = (STATE.user.allergens || []).includes(cb.value);
      });
    } else {
      $("modal-title").textContent = "Sign In or Start Quick Demo";
      $("tab-demo").classList.remove("hidden");
    }
    $("modal-backdrop").classList.remove("hidden");
  }

  function closeModal() { $("modal-backdrop").classList.add("hidden"); }

  function setSession(token, user) {
    STATE.token = token;
    STATE.user = user;
    STATE.usual = null;
    localStorage.setItem("twiggy_token", token);
    renderProfile();
    closeModal();
    loadCart();
    loadOrders();
    api("/api/me").then((me) => { STATE.usual = me.usual; renderProfile(); }).catch(() => {});
  }

  function getChecked(containerId) {
    return Array.from($(containerId).querySelectorAll("input:checked")).map((cb) => cb.value);
  }

  // Wire events
  $("chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendChat($("chat-input").value);
  });

  $("quick-prompts").querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => sendChat(chip.dataset.prompt));
  });

  document.querySelectorAll("#food-gallery .food-card").forEach((card) => {
    card.addEventListener("click", () => sendChat(card.dataset.prompt));
  });

  // View Switcher (Genie Chat vs Browse Restaurants)
  let currentCuisine = "";
  async function loadBrowseRestaurants(cuisine = "") {
    if (!STATE.token) return;
    currentCuisine = cuisine;
    const grid = $("browse-grid");
    grid.innerHTML = `<div class="muted small">Loading restaurants...</div>`;
    try {
      const qs = new URLSearchParams({ limit: "12" });
      if (cuisine) qs.set("cuisine", cuisine);
      const data = await api(`/api/restaurants?${qs.toString()}`);
      const list = data.restaurants || [];
      if (!list.length) {
        grid.innerHTML = `<div class="muted small">No matching open restaurants found for your dietary profile.</div>`;
        return;
      }
      grid.innerHTML = list.map((r) => `
        <div class="rest-card">
          <img class="rest-card-img" src="${escapeHtml(r.image_url || "/static/images/north_indian.jpg")}" alt="${escapeHtml(r.name)}" loading="lazy" />
          <div class="rest-card-body">
            <div class="rest-card-head">
              <span>${escapeHtml(r.name)}</span>
              <span class="pill pill-green">★ ${r.rating}</span>
            </div>
            <div class="rest-card-meta">${escapeHtml(r.cuisine)} · ~${r.estimated_eta_minutes} min · ${r.safe_dish_count} safe dishes</div>
            <div class="rest-card-meta">📍 ~${r.distance_km} km away (${Number(r.lat).toFixed(3)}, ${Number(r.lng).toFixed(3)})</div>
            <div class="rest-card-actions">
              <button class="btn btn-sm btn-primary rest-order-btn" data-rid="${escapeHtml(r.id)}">Ask Genie to Order</button>
            </div>
          </div>
        </div>
      `).join("");
      grid.querySelectorAll(".rest-order-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          document.querySelector('.view-tab[data-view="chat"]').click();
          sendChat(`order from ${btn.dataset.rid}`);
        });
      });
    } catch (err) {
      grid.innerHTML = `<div class="error-text">${escapeHtml(err.message)}</div>`;
    }
  }

  document.querySelectorAll(".view-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".view-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      const isBrowse = tab.dataset.view === "browse";
      $("chat-messages").classList.toggle("hidden", isBrowse);
      $("browse-view").classList.toggle("hidden", !isBrowse);
      if (isBrowse) loadBrowseRestaurants(currentCuisine);
    });
  });

  $("browse-filters").querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("browse-filters").querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      loadBrowseRestaurants(chip.dataset.cuisine || "");
    });
  });

  $("btn-order-usual").addEventListener("click", () => sendChat("order my usual"));
  $("btn-profile").addEventListener("click", openModal);
  $("btn-edit-profile").addEventListener("click", openModal);
  $("btn-close-modal").addEventListener("click", closeModal);
  $("btn-refresh-orders").addEventListener("click", loadOrders);

  $("btn-clear-chat").addEventListener("click", async () => {
    if (STATE.token) await api("/api/chat/history", { method: "DELETE" }).catch(() => {});
    $("chat-messages").innerHTML = `<div class="welcome-card"><h3>New Chat Ready</h3><p>Ask Genie what you'd like to order.</p></div>`;
  });

  $("btn-clear-cart").addEventListener("click", async () => {
    if (!STATE.token) return;
    STATE.cart = await api("/api/cart", { method: "DELETE" });
    renderCart();
    showToast("Cart cleared");
  });

  $("btn-preview-cart").addEventListener("click", async () => {
    if (!STATE.token) return;
    try {
      const preview = await api("/api/orders/preview", { method: "POST", body: JSON.stringify({}) });
      const { wrap } = appendMessage("assistant", `Prepared order preview \`${preview.confirmation_id}\` — please review and confirm below:`);
      wrap.appendChild(buildPreviewCard(preview));
    } catch (err) {
      showToast(err.message);
    }
  });

  $("btn-copy-mcp").addEventListener("click", () => {
    if (!STATE.token) { showToast("Sign in first to get your Bearer token"); return; }
    const cfg = JSON.stringify({
      mcpServers: {
        twiggy: {
          url: `${window.location.origin}/mcp`,
          headers: { Authorization: `Bearer ${STATE.token}` },
        },
      },
    }, null, 2);
    navigator.clipboard.writeText(cfg).then(
      () => showToast("Copied MCP client config JSON!"),
      () => showToast(`Token: ${STATE.token.slice(0, 18)}...`),
    );
  });

  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      ["tab-demo", "tab-login", "tab-signup"].forEach((id) => $(id).classList.add("hidden"));
      $(`tab-${tab.dataset.tab}`).classList.remove("hidden");
    });
  });

  $("btn-create-demo").addEventListener("click", async () => {
    $("modal-error").classList.add("hidden");
    try {
      const data = await api("/api/eval/token", {
        method: "POST",
        body: JSON.stringify({
          city: $("demo-city").value,
          diet: $("demo-diet").value,
          budget: Number($("demo-budget").value),
          allergens: getChecked("demo-allergens"),
        }),
      });
      setSession(data.token, data.user);
      showToast(`Started session for ${data.user.diet} user in ${data.user.city}`);
    } catch (err) {
      $("modal-error").textContent = err.message;
      $("modal-error").classList.remove("hidden");
    }
  });

  $("tab-login").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("modal-error").classList.add("hidden");
    try {
      const data = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: $("login-email").value, password: $("login-password").value }),
      });
      setSession(data.token, data.user);
      showToast("Logged in!");
    } catch (err) {
      $("modal-error").textContent = err.message;
      $("modal-error").classList.remove("hidden");
    }
  });

  $("tab-signup").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("modal-error").classList.add("hidden");
    try {
      const data = await api("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify({
          name: $("su-name").value,
          email: $("su-email").value,
          password: $("su-password").value,
          city: $("su-city").value,
          diet: $("su-diet").value,
          budget: Number($("su-budget").value),
          address: $("su-address").value || undefined,
        }),
      });
      setSession(data.token, data.user);
      showToast("Account created!");
    } catch (err) {
      $("modal-error").textContent = err.message;
      $("modal-error").classList.remove("hidden");
    }
  });

  $("profile-edit-pane").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("modal-error").classList.add("hidden");
    try {
      const data = await api("/api/me", {
        method: "PUT",
        body: JSON.stringify({
          name: $("pe-name").value,
          city: $("pe-city").value,
          diet: $("pe-diet").value,
          budget: Number($("pe-budget").value),
          address: $("pe-address").value,
          allergens: getChecked("pe-allergens"),
        }),
      });
      STATE.user = data.user;
      renderProfile();
      await loadCart();
      closeModal();
      showToast("Profile updated");
    } catch (err) {
      $("modal-error").textContent = err.message;
      $("modal-error").classList.remove("hidden");
    }
  });

  $("btn-logout").addEventListener("click", () => {
    STATE.token = "";
    STATE.user = null;
    STATE.cart = null;
    localStorage.removeItem("twiggy_token");
    renderProfile();
    renderCart();
    openModal();
  });

  bootstrap();
})();
