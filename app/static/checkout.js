/* Buyer checkout: payment instructions, Pi verification, one-time delivery. */
import { $, esc, pi, usd, copy, api, toast, left, badge, t } from "/static/common.js";

export function renderCheckout(box, order, key, onRefresh) {
  const paid = order.status === "paid";
  const missingWallet = !order.wallet;

  const quoteLine = () => {
    if (order.price_mode !== "usd" || !order.quote_expires_at) return "";
    const until = new Date(order.quote_expires_at).getTime();
    const text = (!isNaN(until) && until <= Date.now())
      ? t("co.quoteExpired")
      : t("co.quote", { time: left(order.quote_expires_at) });
    return `<p class="micro" style="margin:2px 0 8px">${esc(text)}</p>`;
  };

  const head = `
    <div class="row" style="align-items:center;margin-bottom:10px">
      <div>
        <div class="micro" style="margin:0 0 2px">${esc(t("co.order", { ref: order.ref }))}</div>
        <div class="lead" style="margin:0">${esc(order.product.title)} ${badge(order.status)}</div>
      </div>
      <div class="tRight">
        <div class="amount">${pi(order.amount_pi)}</div>
        <div class="micro" style="margin:0">${order.amount_usd ? "≈ " + usd(order.amount_usd) : ""}</div>
      </div>
    </div>`;

  if (paid) {
    const dl = order.download_url;
    box.innerHTML = `
      ${head}
      <div class="panel" style="margin:12px 0 0;background:rgba(98,210,154,.06);border-color:rgba(98,210,154,.3)">
        <p class="lead" style="margin:0 0 10px"><strong style="color:var(--green)">${esc(t("co.paidLead", { time: left(order.expires_at) }))}</strong></p>
        <a class="btn primary big" href="${esc(dl || "#")}" id="dlBtn">${esc(t("co.download"))}</a>
        <p class="micro">${esc(t("co.downloadHint"))}</p>
      </div>`;
    return;
  }

  if (missingWallet) {
    box.innerHTML = `${head}
      <p class="err">${esc(t("co.noWallet"))}</p>`;
    return;
  }

  box.innerHTML = `
    ${head}
    <div class="payBox" style="margin-top:6px">
      <div class="qr">${order.qr_svg || ""}</div>
      <div>
        <div class="micro" style="margin:0 0 4px">${esc(t("co.sendExactly"))}</div>
        <div class="amount">${pi(order.amount_pi)}</div>
        ${quoteLine()}
        <div class="copyField">
          <span class="mono">${esc(order.wallet)}</span>
          <button class="btn small" id="copyWallet">${esc(t("co.copy"))}</button>
        </div>
        <div class="copyField">
          <span class="mono">${esc(t("co.memo", { memo: order.memo }))}</span>
          <button class="btn small" id="copyMemo">${esc(t("co.copy"))}</button>
        </div>
        <p class="micro">${esc(t("co.qrHint"))}</p>
      </div>
    </div>

    <div class="panel" style="margin:14px 0 0;background:rgba(0,0,0,.18)">
      <label class="field" style="margin-bottom:8px">
        <span>${esc(t("co.txidLabel"))}</span>
        <input id="txid" class="input" placeholder="${esc(t("co.txidPlaceholder"))}" autocomplete="off" spellcheck="false">
      </label>
      <button class="btn primary big" id="verifyBtn">${esc(t("co.verify"))}</button>
      <p class="micro" id="vMsg">${esc(t("co.verifyHint", { network: order.network }))}</p>
    </div>`;

  $("#copyWallet").onclick = () => copy(order.wallet, t("co.copyWallet"));
  $("#copyMemo").onclick = () => copy(order.memo, t("co.copyMemo"));

  const verify = async () => {
    const txid = $("#txid").value.trim();
    const msg = $("#vMsg");
    if (txid.length < 32) { msg.className = "err"; msg.textContent = t("co.err.shortHash"); return; }
    $("#verifyBtn").disabled = true;
    $("#verifyBtn").textContent = t("co.verifying");
    try {
      const res = await api(`/api/orders/${encodeURIComponent(order.ref)}/verify`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ txid, key }),
      });
      if (res.ok && res.order.status === "paid") {
        toast(t("co.verified"));
        onRefresh ? onRefresh(res.order) : renderCheckout(box, res.order, key, onRefresh);
        return;
      }
      const reason = res.reason || "unknown";
      const localised = t("co.reason." + reason);
      msg.className = "err";
      msg.textContent = localised === "co.reason." + reason
        ? t("co.err.notVerified", { reason }) : localised;
    } catch (err) {
      msg.className = "err";
      msg.textContent = err.message || t("co.err.failed");
    } finally {
      const btn = $("#verifyBtn");
      if (btn) {
        btn.disabled = false;
        btn.textContent = t("co.verify");
      }
    }
  };

  $("#verifyBtn").onclick = verify;
  $("#txid").addEventListener("keydown", (e) => { if (e.key === "Enter") verify(); });
}
