/* Buyer checkout: payment instructions, Pi verification, one-time delivery. */
import { $, esc, pi, usd, copy, api, toast, left, badge } from "/static/common.js";

export function renderCheckout(box, order, key, onRefresh) {
  const paid = order.status === "paid";
  const missingWallet = !order.wallet;

  const head = `
    <div class="row" style="align-items:center;margin-bottom:10px">
      <div>
        <div class="micro" style="margin:0 0 2px">Order ${esc(order.ref)}</div>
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
        <p class="lead" style="margin:0 0 10px"><strong style="color:var(--green)">Payment confirmed.</strong>
          Your link works once and expires in <strong>${esc(left(order.expires_at))}</strong>.</p>
        <a class="btn primary big" href="${esc(dl || "#")}" id="dlBtn">Download now</a>
        <p class="micro">Save the file — the same link will refuse a second download.</p>
      </div>`;
    return;
  }

  if (missingWallet) {
    box.innerHTML = `${head}
      <p class="err">This shop has no Pi wallet configured yet, so it cannot take payment.
      The seller needs to add one in the dashboard.</p>`;
    return;
  }

  box.innerHTML = `
    ${head}
    <div class="payBox" style="margin-top:6px">
      <div class="qr">${order.qr_svg || ""}</div>
      <div>
        <div class="micro" style="margin:0 0 4px">Send exactly</div>
        <div class="amount">${pi(order.amount_pi)}</div>
        <div class="copyField">
          <span class="mono">${esc(order.wallet)}</span>
          <button class="btn small" id="copyWallet">Copy</button>
        </div>
        <div class="copyField">
          <span class="mono">memo: ${esc(order.memo)}</span>
          <button class="btn small" id="copyMemo">Copy</button>
        </div>
        <p class="micro">Scan the QR with the Pi Browser wallet, or copy the public key.
          The memo ties the transfer to this order — without it the seller has to approve by hand.</p>
      </div>
    </div>

    <div class="panel" style="margin:14px 0 0;background:rgba(0,0,0,.18)">
      <label class="field" style="margin-bottom:8px">
        <span>Transaction hash (TXID) after you send</span>
        <input id="txid" class="input" placeholder="e.g. 8f2c…  (64 characters)" autocomplete="off" spellcheck="false">
      </label>
      <button class="btn primary big" id="verifyBtn">Verify payment &amp; get my link</button>
      <p class="micro" id="vMsg">Checked against ${esc(order.network)} Horizon. If the network is
        unreachable, the seller can approve the order manually.</p>
    </div>`;

  $("#copyWallet").onclick = () => copy(order.wallet, "Wallet address copied");
  $("#copyMemo").onclick = () => copy(order.memo, "Memo copied");

  const verify = async () => {
    const txid = $("#txid").value.trim();
    const msg = $("#vMsg");
    if (txid.length < 32) { msg.className = "err"; msg.textContent = "That does not look like a transaction hash."; return; }
    $("#verifyBtn").disabled = true;
    $("#verifyBtn").textContent = "Checking the Pi blockchain…";
    try {
      const res = await api(`/api/orders/${encodeURIComponent(order.ref)}/verify`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ txid, key }),
      });
      if (res.ok && res.order.status === "paid") {
        toast("Payment verified");
        onRefresh ? onRefresh(res.order) : renderCheckout(box, res.order, key, onRefresh);
        return;
      }
      const reasons = {
        not_found: "No such transaction yet. Give it a minute and try again.",
        wrong_destination: "That transfer did not reach this wallet.",
        short_amount: "The amount received is less than the price.",
        wrong_memo: "The memo does not match this order.",
        unreachable: "Pi Horizon is unreachable from this machine — ask the seller to approve manually.",
        bad_hash: "That does not look like a transaction hash.",
        failed: "That transaction failed on chain.",
      };
      msg.className = "err";
      msg.textContent = reasons[res.reason] || `Not verified (${res.reason}).`;
    } catch (err) {
      msg.className = "err";
      msg.textContent = err.message;
    } finally {
      $("#verifyBtn").disabled = false;
      $("#verifyBtn").textContent = "Verify payment & get my link";
    }
  };

  $("#verifyBtn").onclick = verify;
  $("#txid").addEventListener("keydown", (e) => { if (e.key === "Enter") verify(); });
}
