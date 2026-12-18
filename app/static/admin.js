/* Seller dashboard. */
import { $, $$, esc, pi, usd, api, toast, when, badge } from "/static/common.js";

let state = { settings: {}, products: [], orders: [] };

function showLogin(show) {
  $("#loginPanel").classList.toggle("hidden", !show);
  $("#dash").classList.toggle("hidden", show);
  $("#logout").classList.toggle("hidden", show);
}

async function load() {
  try {
    const data = await api("/api/admin/overview", { method: "POST" });
    state = data;
    showLogin(false);
    renderOverview(data);
    renderProducts(data.products);
    renderOrders(data.orders);
    fillSettings(data.settings);
  } catch (err) {
    if (err.status === 401) showLogin(true);
    else toast(err.message);
  }
}

/* ---------------- overview ---------------- */
function renderOverview(data) {
  const s = data.stats;
  const stat = (k, v, sub = "") =>
    `<div class="stat"><div class="k">${k}</div><div class="v">${v}${sub ? ` <small>${sub}</small>` : ""}</div></div>`;
  $("#stats").innerHTML =
    stat("Revenue", pi(s.revenue_pi), usd(s.revenue_usd)) +
    stat("Paid orders", s.paid_orders) +
    stat("Pending", s.pending_orders) +
    stat("Products", s.products) +
    stat("Downloads used", s.downloads, `of ${s.tokens} links`);

  $("#recentOrders").innerHTML = s.recent.length
    ? s.recent.map((o) => `<tr><td class="mono">${esc(o.ref)}</td><td>${esc(o.product_title)}</td>
        <td class="tRight">${pi(o.amount_pi)}</td><td>${badge(o.status)}</td><td>${when(o.created_at)}</td></tr>`).join("")
    : `<tr><td colspan="5" class="lead">No orders yet — share your shop link.</td></tr>`;

  $("#events").innerHTML = data.events.length
    ? data.events.map((e) => `<tr><td>${when(e.at)}</td><td>${esc(e.kind)}</td>
        <td class="mono">${esc(e.detail || "")}</td></tr>`).join("")
    : `<tr><td colspan="3" class="lead">Nothing has happened yet.</td></tr>`;
}

/* ---------------- products ---------------- */
function renderProducts(products) {
  state.products = products;
  $("#prodRows").innerHTML = products.map((p) => `
    <tr>
      <td>${esc(p.emoji)} ${esc(p.title)} ${p.demo ? '<span class="badge demo">demo</span>' : ""}</td>
      <td class="tRight">${Number(p.price_pi) === 0 ? "free" : pi(p.price_pi)}</td>
      <td>${esc(p.kind)}</td>
      <td>${p.file_name ? `<span class="mono">${esc(p.file_name.split("__").pop())} · ${(p.file_size / 1024).toFixed(0)} KB</span>` : p.link_url ? `<span class="mono">${esc(p.link_url.slice(0, 34))}…</span>` : "—"}</td>
      <td>${p.active ? "live" : "hidden"}</td>
      <td class="tRight">
        <button class="btn small" data-edit="${esc(p.id)}">Edit</button>
        <button class="btn small danger" data-del="${esc(p.id)}">Delete</button>
      </td>
    </tr>`).join("") || `<tr><td colspan="6" class="lead">No products yet.</td></tr>`;

  $$("#prodRows [data-edit]").forEach((b) => b.onclick = () => editProduct(b.dataset.edit));
  $$("#prodRows [data-del]").forEach((b) => b.onclick = async () => {
    if (!confirm("Delete this product? The order history stays.")) return;
    await api(`/api/admin/products/${encodeURIComponent(b.dataset.del)}/delete`, { method: "POST" });
    toast("Deleted");
    load();
  });
}

function editProduct(id) {
  const p = state.products.find((x) => x.id === id);
  if (!p) return;
  $("#prodFormTitle").textContent = "Edit product";
  $("#pId").value = p.id;
  $("#pTitle").value = p.title;
  $("#pPrice").value = p.price_pi;
  $("#pDesc").value = p.description;
  $("#pKind").value = p.kind;
  $("#pEmoji").value = p.emoji || "📦";
  $("#pLink").value = p.link_url || "";
  $("#pActive").checked = !!p.active;
  toggleKindRows();
  window.scrollTo({ top: $("#prodForm").offsetTop - 80, behavior: "smooth" });
}

function toggleKindRows() {
  const kind = $("#pKind").value;
  $("#linkRow").classList.toggle("hidden", kind !== "link");
  $("#fileRow").classList.toggle("hidden", kind !== "file");
}

async function submitProduct(e) {
  e.preventDefault();
  const body = {
    id: $("#pId").value || undefined,
    title: $("#pTitle").value.trim(),
    price_pi: Number($("#pPrice").value || 0),
    description: $("#pDesc").value.trim(),
    kind: $("#pKind").value,
    link_url: $("#pLink").value.trim(),
    emoji: $("#pEmoji").value.trim() || "📦",
    active: $("#pActive").checked,
  };
  try {
    const saved = await api("/api/admin/products", {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
    });
    const file = $("#pFile").files[0];
    if (file && body.kind === "file") {
      await api(`/api/admin/products/${encodeURIComponent(saved.product.id)}/file`, {
        method: "PUT",
        headers: { "X-Filename": file.name, "content-type": "application/octet-stream" },
        body: file,
      });
    }
    $("#prodMsg").classList.remove("hidden");
    setTimeout(() => $("#prodMsg").classList.add("hidden"), 1800);
    if (!body.id) { $("#pId").value = saved.product.id; }
    load();
  } catch (err) { toast(err.message); }
}

/* ---------------- orders ---------------- */
function renderOrders(orders) {
  state.orders = orders;
  $("#orderRows").innerHTML = orders.map((o) => `
    <tr>
      <td class="mono">${esc(o.ref)}</td>
      <td>${esc(o.product_title)}</td>
      <td class="tRight">${pi(o.amount_pi)}</td>
      <td>${badge(o.status)}</td>
      <td class="mono">${o.txid ? esc(o.txid.slice(0, 14)) + "…" : "—"}
        ${o.verify_reason && o.verify_reason !== "ok" ? `<br><small class="lead">${esc(o.verify_reason)}</small>` : ""}</td>
      <td>${when(o.created_at)}</td>
      <td class="tRight">
        ${o.status === "pending" ? `
          <button class="btn small primary" data-approve="${esc(o.id)}">Approve</button>
          <button class="btn small danger" data-reject="${esc(o.id)}">Reject</button>
          <button class="btn small" data-verify="${esc(o.id)}">Re-check</button>` : ""}
      </td>
    </tr>`).join("") || `<tr><td colspan="7" class="lead">No orders yet.</td></tr>`;

  $$("#orderRows [data-approve]").forEach((b) => b.onclick = async () => {
    await api(`/api/admin/orders/${encodeURIComponent(b.dataset.approve)}/approve`, { method: "POST" });
    toast("Order approved — download link issued"); load();
  });
  $$("#orderRows [data-reject]").forEach((b) => b.onclick = async () => {
    const note = prompt("Reason (shown to nobody but you):") || "rejected";
    await api(`/api/admin/orders/${encodeURIComponent(b.dataset.reject)}/reject`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ note }),
    });
    toast("Order rejected"); load();
  });
  $$("#orderRows [data-verify]").forEach((b) => b.onclick = async () => {
    const txid = prompt("Transaction hash to check (leave empty to use the stored one):") || "";
    try {
      const res = await api(`/api/admin/orders/${encodeURIComponent(b.dataset.verify)}/verify`, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ txid }),
      });
      toast(res.ok ? "Verified on Pi Horizon" : `Not verified: ${res.reason}`);
      load();
    } catch (err) { toast(err.message); }
  });
}

/* ---------------- settings ---------------- */
function fillSettings(s) {
  state.settings = s;
  $("#sName").value = s.store_name || "";
  $("#sTag").value = s.tagline || "";
  $("#sWallet").value = s.wallet || "";
  $("#sHorizon").value = s.horizon || "mainnet";
  $("#sTtl").value = s.ttl_hours || "24";
  $("#sUsd").value = s.pi_usd || "0.0504";
  $("#sAuto").value = s.auto_verify || "on";
  $("#sPro").value = s.pro_url || "";
  $("#sSupport").value = s.support_url || "";
  $("#sStudio").value = s.studio_url || "";
}

async function submitSettings(e) {
  e.preventDefault();
  try {
    await api("/api/admin/settings", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({
        store_name: $("#sName").value.trim(),
        tagline: $("#sTag").value.trim(),
        wallet: $("#sWallet").value.trim(),
        horizon: $("#sHorizon").value,
        ttl_hours: $("#sTtl").value,
        pi_usd: $("#sUsd").value,
        auto_verify: $("#sAuto").value,
        pro_url: $("#sPro").value.trim(),
        support_url: $("#sSupport").value.trim(),
        studio_url: $("#sStudio").value.trim(),
      }),
    });
    $("#setMsg").classList.remove("hidden");
    setTimeout(() => $("#setMsg").classList.add("hidden"), 1800);
    load();
  } catch (err) { toast(err.message); }
}

/* ---------------- boot ---------------- */
document.addEventListener("DOMContentLoaded", () => {
  $("#loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#loginErr");
    err.classList.add("hidden");
    try {
      await api("/api/admin/login", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ password: $("#pw").value }),
      });
      $("#pw").value = "";
      load();
    } catch (ex) {
      err.textContent = ex.status === 401 ? "Wrong password." : ex.message;
      err.classList.remove("hidden");
    }
  });

  $("#logout").onclick = async () => {
    await api("/api/admin/logout", { method: "POST" }).catch(() => {});
    showLogin(true);
  };

  $$(".tabs button").forEach((b) => b.onclick = () => {
    $$(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
    $$("[data-panel]").forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== b.dataset.tab));
  });

  $("#pKind").addEventListener("change", toggleKindRows);
  $("#prodForm").addEventListener("submit", submitProduct);
  $("#resetProd").onclick = () => {
    $("#prodForm").reset();
    $("#pId").value = "";
    $("#prodFormTitle").textContent = "Add a product";
    toggleKindRows();
  };
  $("#setForm").addEventListener("submit", submitSettings);

  toggleKindRows();
  load();
});
