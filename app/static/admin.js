/* Seller dashboard. */
import { $, $$, esc, pi, usd, api, toast, when, badge, t } from "/static/common.js";
import { initI18n, onLangChange } from "/static/i18n.js";

let state = { settings: {}, products: [], orders: [], stats: null, events: [], ready: false };
let editing = false;

function showLogin(show) {
  $("#loginPanel").classList.toggle("hidden", !show);
  $("#dash").classList.toggle("hidden", show);
  $("#logout").classList.toggle("hidden", show);
}

function storeName() {
  return (state.settings && state.settings.store_name) || "ZeroFee Local Shop";
}

function pageTitle() {
  document.title = t("admin.title", { store: storeName() });
}

async function load() {
  try {
    const data = await api("/api/admin/overview", { method: "POST" });
    state = { ...data, ready: true };
    showLogin(false);
    renderAll();
    fillSettings(data.settings);
  } catch (err) {
    if (err.status === 401) showLogin(true);
    else toast(err.message);
  }
}

function renderAll() {
  pageTitle();
  if (state.stats) renderOverview(state);
  if (state.products) renderProducts(state.products);
  if (state.orders) renderOrders(state.orders);
  $("#prodFormTitle").textContent = editing ? t("admin.editProduct") : t("admin.addProduct");
  togglePriceRows();
}

/* ---------------- overview ---------------- */
function renderOverview(data) {
  const s = data.stats;
  const stat = (k, v, sub = "") =>
    `<div class="stat"><div class="k">${k}</div><div class="v">${v}${sub ? ` <small>${sub}</small>` : ""}</div></div>`;
  $("#stats").innerHTML =
    stat(t("admin.revenue"), pi(s.revenue_pi), usd(s.revenue_usd)) +
    stat(t("admin.paidOrders"), s.paid_orders) +
    stat(t("admin.pending"), s.pending_orders) +
    stat(t("admin.products"), s.products) +
    stat(t("admin.downloads"), s.downloads, t("admin.ofLinks", { n: s.tokens }));

  $("#recentOrders").innerHTML = s.recent.length
    ? s.recent.map((o) => `<tr><td class="mono">${esc(o.ref)}</td><td>${esc(o.product_title)}</td>
        <td class="tRight">${pi(o.amount_pi)}</td><td>${badge(o.status)}</td><td>${when(o.created_at)}</td></tr>`).join("")
    : `<tr><td colspan="5" class="lead">${esc(t("admin.noOrders"))}</td></tr>`;

  $("#events").innerHTML = data.events.length
    ? data.events.map((e) => `<tr><td>${when(e.at)}</td><td>${esc(e.kind)}</td>
        <td class="mono">${esc(e.detail || "")}</td></tr>`).join("")
    : `<tr><td colspan="3" class="lead">${esc(t("admin.nothing"))}</td></tr>`;
}

/* ---------------- products ---------------- */
function renderProducts(products) {
  state.products = products;
  $("#prodRows").innerHTML = products.map((p) => `
    <tr>
      <td>${esc(p.emoji)} ${esc(p.title)} ${p.demo ? `<span class="badge demo">${esc(t("card.demo"))}</span>` : ""}
        ${p.price_mode === "usd" ? `<span class="badge live">${esc(t("card.usdMode"))}</span>` : ""}</td>
      <td class="tRight">${Number(p.price_pi) === 0 && p.price_mode !== "usd" ? esc(t("admin.free"))
        : pi(p.price_mode === "usd" ? usdToPi(p.price_usd, p.price_pi) : p.price_pi)}
        ${p.price_mode === "usd" ? `<br><small class="usd">$${Number(p.price_usd).toFixed(2)}</small>` : ""}</td>
      <td>${esc(t("admin.kind." + p.kind))}</td>
      <td>${p.file_name ? `<span class="mono">${esc(p.file_name.split("__").pop())} · ${(p.file_size / 1024).toFixed(0)} KB</span>` : p.link_url ? `<span class="mono">${esc(p.link_url.slice(0, 34))}…</span>` : "—"}</td>
      <td>${p.active ? esc(t("admin.live")) : esc(t("admin.hidden"))}</td>
      <td class="tRight">
        <button class="btn small" data-edit="${esc(p.id)}">${esc(t("admin.edit"))}</button>
        <button class="btn small danger" data-del="${esc(p.id)}">${esc(t("admin.delete"))}</button>
      </td>
    </tr>`).join("") || `<tr><td colspan="6" class="lead">${esc(t("admin.noProducts"))}</td></tr>`;

  $$("#prodRows [data-edit]").forEach((b) => b.onclick = () => editProduct(b.dataset.edit));
  $$("#prodRows [data-del]").forEach((b) => b.onclick = async () => {
    if (!confirm(t("admin.confirmDelete"))) return;
    await api(`/api/admin/products/${encodeURIComponent(b.dataset.del)}/delete`, { method: "POST" });
    toast(t("admin.deleted"));
    load();
  });
}

function editProduct(id) {
  const p = state.products.find((x) => x.id === id);
  if (!p) return;
  editing = true;
  $("#prodFormTitle").textContent = t("admin.editProduct");
  $("#pId").value = p.id;
  $("#pTitle").value = p.title;
  $("#pPrice").value = p.price_pi;
  $("#pMode").value = p.price_mode === "usd" ? "usd" : "pi";
  $("#pUsd").value = p.price_usd || 0;
  $("#pDesc").value = p.description;
  $("#pKind").value = p.kind;
  $("#pEmoji").value = p.emoji || "📦";
  $("#pLink").value = p.link_url || "";
  $("#pActive").checked = !!p.active;
  toggleKindRows();
  togglePriceRows();
  window.scrollTo({ top: $("#prodForm").offsetTop - 80, behavior: "smooth" });
}

function rateUsd() {
  return (state.rate && state.rate.usd) || 0;
}

function usdToPi(usdAmount, fallbackPi = 0) {
  const r = rateUsd();
  if (r > 0) return Math.round((Number(usdAmount) / r) * 100) / 100;
  return Number(fallbackPi || 0);
}

/** Show the field the chosen pricing mode needs, plus what buyers will pay now. */
function togglePriceRows() {
  const usdMode = $("#pMode").value === "usd";
  $("#piPriceRow").classList.toggle("hidden", usdMode);
  $("#usdPriceRow").classList.toggle("hidden", !usdMode);
  const box = $("#ratePreview");
  if (!box) return;
  const r = rateUsd();
  if (!r) { box.textContent = t("admin.rateOffline"); return; }
  const rateLabel = "$" + Number(r).toFixed(4);
  const piNow = usdMode ? usdToPi($("#pUsd").value || 0) : Number($("#pPrice").value || 0);
  box.textContent = t("admin.rateNow", { usd: rateLabel, pi: `${piNow} π` });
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
    price_mode: $("#pMode").value,
    price_usd: Number($("#pUsd").value || 0),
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
    if (!body.id) { $("#pId").value = saved.product.id; editing = true; }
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
          <button class="btn small primary" data-approve="${esc(o.id)}">${esc(t("admin.approve"))}</button>
          <button class="btn small danger" data-reject="${esc(o.id)}">${esc(t("admin.reject"))}</button>
          <button class="btn small" data-verify="${esc(o.id)}">${esc(t("admin.recheck"))}</button>` : ""}
      </td>
    </tr>`).join("") || `<tr><td colspan="7" class="lead">${esc(t("admin.noOrders"))}</td></tr>`;

  $$("#orderRows [data-approve]").forEach((b) => b.onclick = async () => {
    await api(`/api/admin/orders/${encodeURIComponent(b.dataset.approve)}/approve`, { method: "POST" });
    toast(t("admin.approved")); load();
  });
  $$("#orderRows [data-reject]").forEach((b) => b.onclick = async () => {
    const note = prompt(t("admin.rejectReason")) || "rejected";
    await api(`/api/admin/orders/${encodeURIComponent(b.dataset.reject)}/reject`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ note }),
    });
    toast(t("admin.rejected")); load();
  });
  $$("#orderRows [data-verify]").forEach((b) => b.onclick = async () => {
    const txid = prompt(t("admin.txidPrompt")) || "";
    try {
      const res = await api(`/api/admin/orders/${encodeURIComponent(b.dataset.verify)}/verify`, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ txid }),
      });
      toast(res.ok ? t("admin.verified") : t("admin.notVerified", { reason: res.reason }));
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
  $("#sTgToken").value = s.telegram_token || "";
  $("#sTgChat").value = s.telegram_chat || "";
  $("#sWebhook").value = s.webhook_url || "";
  pageTitle();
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
        telegram_token: $("#sTgToken").value.trim(),
        telegram_chat: $("#sTgChat").value.trim(),
        webhook_url: $("#sWebhook").value.trim(),
      }),
    });
    $("#setMsg").classList.remove("hidden");
    setTimeout(() => $("#setMsg").classList.add("hidden"), 1800);
    load();
  } catch (err) { toast(err.message); }
}

/* ---------------- boot ---------------- */
function boot() {
  initI18n();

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
      err.textContent = ex.status === 401 ? t("admin.wrongPassword") : ex.message;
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
  $("#pMode").addEventListener("change", togglePriceRows);
  $("#pUsd").addEventListener("input", togglePriceRows);
  $("#pPrice").addEventListener("input", togglePriceRows);
  $("#prodForm").addEventListener("submit", submitProduct);
  $("#resetProd").onclick = () => {
    $("#prodForm").reset();
    $("#pId").value = "";
    editing = false;
    $("#prodFormTitle").textContent = t("admin.addProduct");
    toggleKindRows();
    togglePriceRows();
  };
  $("#setForm").addEventListener("submit", submitSettings);
  $("#testNotify").onclick = async () => {
    const btn = $("#testNotify");
    const out = $("#notifyMsg");
    btn.disabled = true;
    out.className = "micro";
    out.textContent = "…";
    try {
      const res = await fetch("/api/admin/notify/test", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({
          telegram_token: $("#sTgToken").value.trim(),
          telegram_chat: $("#sTgChat").value.trim(),
          webhook_url: $("#sWebhook").value.trim(),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.ok) {
        out.className = "micro ok";
        out.textContent = t("admin.notifySent");
        toast(t("admin.notifySent"));
      } else if (data.reason === "not_configured") {
        out.className = "micro err";
        out.textContent = t("admin.notifyNotConfigured");
      } else {
        const bad = (data.results || []).filter((r) => !r.ok)
          .map((r) => r.channel + " " + r.detail).join("; ");
        out.className = "micro err";
        out.textContent = t("admin.notifyFailed", { reason: bad || data.message || res.status });
      }
    } catch (err) {
      out.className = "micro err";
      out.textContent = t("admin.notifyFailed", { reason: err.message });
    } finally { btn.disabled = false; }
  };

  onLangChange(() => { if (state.ready) renderAll(); });
  if (state.ready) renderAll();
  else pageTitle();

  toggleKindRows();
  togglePriceRows();
  load();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
