/* Standalone order page: /order?ref=ZF-XXXXXX&key=... */
import { $, esc, api, t } from "/static/common.js";
import { initI18n, onLangChange } from "/static/i18n.js";
import { renderCheckout } from "/static/checkout.js";

const params = new URLSearchParams(location.search);
const ref = params.get("ref") || "";
const key = params.get("key") || "";
const box = $("#order");
let current = null;
let failure = "";

function show(order) {
  current = order;
  failure = "";
  box.innerHTML = "";
  $("#storeName").textContent = t("order.back");
  document.title = t("order.title", { store: $("#storeName").textContent });
  renderCheckout(box, order, key, show);
}

function showError(message, title) {
  current = null;
  failure = message;
  box.innerHTML = `<h1>${esc(title)}</h1><p class="lead">${esc(message)}</p>
    <p><a class="btn" href="/">${esc(t("order.back"))}</a></p>`;
}

async function poll() {
  try {
    const data = await api(`/api/orders/${encodeURIComponent(ref)}?key=${encodeURIComponent(key)}`);
    show(data.order);
    if (data.order.status !== "paid") setTimeout(poll, 12000);
  } catch (err) {
    showError(err.message || t("order.notFound"), t("order.notFound"));
  }
}

function boot() {
  initI18n();
  onLangChange(() => {
    if (current) show(current);
    else if (failure) showError(failure, t("order.notFound"));
  });

  if (!ref || !key) {
    showError(t("order.missingBody"), t("order.missing"));
  } else {
    poll();
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
