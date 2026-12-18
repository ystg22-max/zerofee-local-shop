/* Shared helpers for ZeroFee Local Shop pages. */
import { t, locale } from "/static/i18n.js";

export { t };
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

export function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function pi(n) {
  const v = Number(n || 0);
  return (v % 1 === 0 ? v.toFixed(0) : v.toFixed(2)) + " π";
}

export function usd(n) {
  return "$" + Number(n || 0).toFixed(2);
}

export function when(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  try {
    return d.toLocaleString(locale(), { month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit" });
  } catch (e) {
    return d.toLocaleString(undefined, { month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit" });
  }
}

export function left(iso) {
  if (!iso) return "";
  const ms = new Date(iso).getTime() - Date.now();
  if (ms <= 0) return t("co.left.expired");
  const h = Math.floor(ms / 3600000);
  const m = Math.floor((ms % 3600000) / 60000);
  return h > 0 ? t("co.left.hm", { h, m }) : t("co.left.m", { m });
}

export async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (e) { /* not json */ }
  if (res.status === 401) {
    const err = new Error(t("err.unauthorized"));
    err.status = 401;
    throw err;
  }
  if (!res.ok || !data || data.ok === false) {
    const msg = (data && (data.message || data.error)) || `request failed (${res.status})`;
    const err = new Error(msg);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

export function toast(msg, ms = 2200) {
  let e = $("#toast");
  if (!e) {
    e = document.createElement("div");
    e.id = "toast";
    e.className = "toast";
    document.body.appendChild(e);
  }
  e.textContent = msg;
  e.hidden = false;
  clearTimeout(e._h);
  e._h = setTimeout(() => { e.hidden = true; }, ms);
}

export async function copy(text, label) {
  const ok = label || t("co.copied");
  try {
    await navigator.clipboard.writeText(text);
    toast(ok);
  } catch (e) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); toast(ok); } catch (_) { toast(t("co.copyFailed")); }
    ta.remove();
  }
}

export function badge(status) {
  const map = { paid: "paid", pending: "pending", rejected: "rejected" };
  const key = "co.badge." + status;
  const label = map[status] ? t(key) : status;
  return `<span class="badge ${map[status] || ""}">${esc(label === key ? status : label)}</span>`;
}
