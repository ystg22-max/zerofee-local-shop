/* Storefront: catalogue, checkout modal. */
import { $, esc, pi, usd, api, toast, t } from "/static/common.js";
import { initI18n, onLangChange, tIn } from "/static/i18n.js";
import { renderCheckout } from "/static/checkout.js";

let settings = null;
let showUsd = true;
let catalogue = [];
let rate = null;
let openOrder = null;   // order shown in the modal, kept so a language switch can redraw it
let openKey = "";       // its buyer key

function usdLabel(v) {
  return "$" + Number(v || 0).toFixed(4);
}

function productCard(p) {
  const free = Number(p.price_pi) === 0;
  const liveUsd = p.price_mode === "usd";
  return `
    <article class="product accent-${esc(p.accent)}">
      <div class="cover">${esc(p.emoji || "📦")}</div>
      <h3>${esc(p.title)} ${p.demo ? `<span class="badge demo">${esc(t("card.demo"))}</span>` : ""}
        ${liveUsd ? `<span class="badge live">${esc(t("card.usdMode"))}</span>` : ""}</h3>
      <p class="desc">${esc(p.description)}</p>
      <div class="foot">
        <div class="price"><b>${free ? esc(t("card.free")) : pi(p.price_pi)}</b>
          <span>${free || !showUsd ? "" : p.price_usd ? "≈ " + usd(p.price_usd) : ""}</span></div>
        <button class="btn ${free ? "" : "primary"}" data-buy="${esc(p.id)}">
          ${free ? esc(t("card.get")) : esc(t("card.buy"))}
        </button>
      </div>
    </article>`;
}

function renderRate() {
  const el = $("#rateBadge");
  if (!el) return;
  if (!rate || !rate.usd) { el.hidden = true; return; }
  el.textContent = t(rate.live ? "rate.live" : "rate.static", { usd: usdLabel(rate.usd) });
  el.title = t(rate.live ? "rate.hint" : "rate.hintStatic");
  el.classList.toggle("live", !!rate.live);
  el.hidden = false;
}

function renderStore() {
  if (!settings) return;
  showUsd = settings.currency !== "pi";
  renderRate();
  $("#storeName").textContent = settings.store_name;
  document.title = settings.store_name;
  const desc = document.querySelector('meta[name="description"]');
  if (desc) desc.setAttribute("content", t("meta.description"));
  // A tagline the seller wrote is shown as written; the stock English one is
  // translated, so a Korean or Japanese visitor never lands on English copy.
  const custom = settings.tagline && settings.tagline !== tIn("en", "hero.tagline");
  $("#tagline").textContent = custom ? settings.tagline : t("hero.tagline");

  $("#proLink").href = settings.links.pro || "#";
  $("#studioLink").href = settings.links.studio || "#";
  $("#storeLink").href = settings.links.pro || "#";
  $("#supportLink").href = settings.links.support || "#";
  if (!settings.links.pro) $("#proLink").classList.add("hidden");

  const grid = $("#products");
  grid.innerHTML = catalogue.length
    ? catalogue.map(productCard).join("")
    : `<div class="panel"><h2>${esc(t("empty.title"))}</h2>
       <p class="lead">${emptyBody()}</p></div>`;
}

function linkTo(path, key) {
  return `<a href="${path}">${esc(t(key))}</a>`;
}

function walletWarningBody() {
  const parts = t("warn.body").split("{link}");
  return esc(parts[0] || "") + linkTo("/admin", "warn.link") + esc(parts[1] || "");
}

function emptyBody() {
  const parts = t("empty.body").split("{link}");
  return esc(parts[0] || "") + linkTo("/admin", "empty.link") + esc(parts[1] || "");
}

async function load() {
  const data = await api("/api/store");
  settings = data.store;
  catalogue = data.products;
  rate = data.rate || null;
  renderStore();
  if (!data.setup.wallet_configured) {
    $("#walletWarning").classList.remove("hidden");
    $("#warnBody").innerHTML = walletWarningBody();
  } else {
    $("#walletWarning").classList.add("hidden");
  }

  $("#products").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-buy]");
    if (btn) buy(btn.dataset.buy, btn);
  });

  // Prices follow the market: refresh the rate and the cards once a minute.
  setInterval(refreshRate, 60000);
}

async function refreshRate() {
  try {
    const fresh = await api("/api/store");
    rate = fresh.rate || rate;
    catalogue = fresh.products;
    renderStore();
  } catch (e) {
    /* offline: keep showing the last known prices */
  }
}

async function buy(productId, btn) {
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "…";
  try {
    const data = await api("/api/orders", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ product_id: productId }),
    });
    openOrder = data.order;
    openKey = data.key;
    openModal(openOrder);
    renderCheckout($("#mBody"), openOrder, openKey, (updated) => {
      openOrder = updated;
      renderCheckout($("#mBody"), updated, openKey, null);
    });
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

function openModal(order) {
  const modal = $("#modal");
  $("#mTitle").textContent = Number(order.amount_pi) === 0 ? t("modal.download") : t("modal.pay");
  $("#mSub").textContent = Number(order.amount_pi) === 0 ? t("modal.downloadSub") : t("modal.paySub");
  modal.hidden = false;
  document.body.style.overflow = "hidden";
}

function closeModal() {
  $("#modal").hidden = true;
  document.body.style.overflow = "";
  openOrder = null;
  openKey = "";
}

function boot() {
  initI18n();
  $("#modalClose").onclick = closeModal;
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

  onLangChange(() => {
    $("#warnBody").innerHTML = walletWarningBody();
    renderStore();
    if (openOrder) {
      openModal(openOrder);
      renderCheckout($("#mBody"), openOrder, openKey, null);
    }
  });

  load().catch((err) => {
    $("#products").innerHTML = `<div class="panel"><p class="err">${esc(err.message)}</p></div>`;
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
