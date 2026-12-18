/* Storefront: catalogue, checkout modal. */
import { $, esc, pi, usd, api, toast } from "/static/common.js";
import { renderCheckout } from "/static/checkout.js";

let settings = null;
let showUsd = true;

function productCard(p) {
  const free = Number(p.price_pi) === 0;
  return `
    <article class="product accent-${esc(p.accent)}">
      <div class="cover">${esc(p.emoji || "📦")}</div>
      <h3>${esc(p.title)} ${p.demo ? '<span class="badge demo">demo</span>' : ""}</h3>
      <p class="desc">${esc(p.description)}</p>
      <div class="foot">
        <div class="price"><b>${free ? "Free" : pi(p.price_pi)}</b>
          <span>${free || !showUsd ? "" : p.price_usd ? "≈ " + usd(p.price_usd) : ""}</span></div>
        <button class="btn ${free ? "" : "primary"}" data-buy="${esc(p.id)}">
          ${free ? "Get it" : "Buy with π"}
        </button>
      </div>
    </article>`;
}

async function load() {
  const data = await api("/api/store");
  settings = data.store;
  showUsd = settings.currency !== "pi";
  $("#storeName").textContent = settings.store_name;
  document.title = settings.store_name;
  if (settings.tagline) $("#tagline").textContent = settings.tagline;

  $("#proLink").href = settings.links.pro || "#";
  $("#studioLink").href = settings.links.studio || "#";
  $("#storeLink").href = settings.links.pro || "#";
  $("#supportLink").href = settings.links.support || "#";
  if (!settings.links.pro) $("#proLink").classList.add("hidden");

  if (!data.setup.wallet_configured) $("#walletWarning").classList.remove("hidden");

  const grid = $("#products");
  grid.innerHTML = data.products.length
    ? data.products.map(productCard).join("")
    : `<div class="panel"><h2>No products yet</h2>
       <p class="lead">Add your first file in the <a href="/admin">seller dashboard</a>.</p></div>`;

  grid.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-buy]");
    if (btn) buy(btn.dataset.buy, btn);
  });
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
    const order = data.order;
    const key = data.key;
    openModal(order);
    renderCheckout($("#mBody"), order, key, (updated) => {
      renderCheckout($("#mBody"), updated, key, null);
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
  $("#mTitle").textContent = Number(order.amount_pi) === 0 ? "Your download" : "Pay with Pi";
  $("#mSub").textContent = Number(order.amount_pi) === 0
    ? "This one is free — here is your one-time link."
    : "Send the exact amount, then paste the transaction hash.";
  modal.hidden = false;
  document.body.style.overflow = "hidden";
}

function closeModal() {
  $("#modal").hidden = true;
  document.body.style.overflow = "";
}

document.addEventListener("DOMContentLoaded", () => {
  $("#modalClose").onclick = closeModal;
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
  load().catch((err) => {
    $("#products").innerHTML = `<div class="panel"><p class="err">${esc(err.message)}</p></div>`;
  });
});
