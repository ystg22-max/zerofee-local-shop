/* Standalone order page: /order?ref=ZF-XXXXXX&key=... */
import { $, esc, api } from "/static/common.js";
import { renderCheckout } from "/static/checkout.js";

const params = new URLSearchParams(location.search);
const ref = params.get("ref") || "";
const key = params.get("key") || "";
const box = $("#order");

function show(order) {
  box.innerHTML = "";
  $("#storeName").textContent = "Back to the shop";
  renderCheckout(box, order, key, show);
}

async function poll() {
  try {
    const data = await api(`/api/orders/${encodeURIComponent(ref)}?key=${encodeURIComponent(key)}`);
    show(data.order);
    if (data.order.status !== "paid") setTimeout(poll, 12000);
  } catch (err) {
    box.innerHTML = `<h1>Order not found</h1><p class="lead">${esc(err.message)}</p>
      <p><a class="btn" href="/">Back to the shop</a></p>`;
  }
}

if (!ref || !key) {
  box.innerHTML = `<h1>Missing order details</h1>
    <p class="lead">Open the link that was created when you bought the product.</p>
    <p><a class="btn" href="/">Back to the shop</a></p>`;
} else {
  poll();
}
