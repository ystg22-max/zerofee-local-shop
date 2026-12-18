/* Language for every page: ko / en / ja / zh / es.
 *
 * The string table lives on the server (app/i18n.py) and arrives once from
 * /api/i18n, so the server-rendered pages and the browser use exactly the same
 * wording. Resolution order matches the server:
 *      ?lang=  ->  zf_lang cookie  ->  navigator.languages  ->  English
 *
 * Pages call initI18n() on load, mark static text with data-i18n /
 * data-i18n-html / data-i18n-ph, and listen for the "zf:lang" event to redraw
 * anything they render themselves.
 */

export const FALLBACK = { langs: ["en"], default: "en", cookie: "zf_lang",
  locales: { en: "en-US" }, labels: { en: "EN" }, strings: { en: {} } };

let DATA = FALLBACK;
try {
  const res = await fetch("/api/i18n", { cache: "force-cache" });
  if (res.ok) DATA = await res.json();
} catch (e) {
  /* the shop itself is unreachable — nothing left to translate */
}

export const LANGS = DATA.langs || ["en"];
const COOKIE = DATA.cookie || "zf_lang";
const PARAM = new URLSearchParams(location.search).get("lang");

function readCookie(name) {
  const m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
  return m ? decodeURIComponent(m[1]) : "";
}

function norm(code) {
  if (!code) return "";
  const base = String(code).trim().toLowerCase().replace("_", "-").split("-")[0];
  return LANGS.indexOf(base) >= 0 ? base : "";
}

function fromBrowser() {
  const list = (navigator.languages && navigator.languages.length)
    ? navigator.languages : [navigator.language || ""];
  for (const tag of list) { const c = norm(tag); if (c) return c; }
  return "";
}

function detect() {
  return norm(PARAM) || norm(readCookie(COOKIE)) || fromBrowser() || DATA.default || "en";
}

export let LANG = detect();

/** The chosen language as a BCP-47 tag, for Intl formatting. */
export function locale() {
  return (DATA.locales && DATA.locales[LANG]) || LANG;
}

/** Translate `key`, filling {placeholders}. Falls back to English, then the key. */
export function t(key, vars) {
  const table = DATA.strings[LANG] || {};
  let s = table[key];
  if (s == null) s = (DATA.strings[DATA.default] || {})[key];
  if (s == null) return key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return s;
}

/** Translate a key in a specific language (used to spot the stock English text). */
export function tIn(code, key, vars) {
  let s = (DATA.strings[code] || {})[key];
  if (s == null) s = (DATA.strings[DATA.default] || {})[key];
  if (s == null) return key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return s;
}

function persist(code) {
  document.cookie = COOKIE + "=" + encodeURIComponent(code) +
    "; Path=/; Max-Age=31536000; SameSite=Lax";
}

/** Apply data-i18n attributes inside `root` (defaults to the whole document). */
export function applyDom(root) {
  root = root || document;
  root.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.getAttribute("data-i18n"));
  });
  root.querySelectorAll("[data-i18n-html]").forEach((el) => {
    el.innerHTML = t(el.getAttribute("data-i18n-html"));
  });
  root.querySelectorAll("[data-i18n-ph]").forEach((el) => {
    el.setAttribute("placeholder", t(el.getAttribute("data-i18n-ph")));
  });
  root.querySelectorAll("[data-i18n-title]").forEach((el) => {
    el.setAttribute("title", t(el.getAttribute("data-i18n-title")));
  });
}

/** 🌐 KO / EN / JA / ZH / ES — rendered into every header. */
export function renderLangSwitch() {
  document.querySelectorAll(".langSwitch").forEach((box) => {
    const buttons = LANGS.map((code) => {
      const label = (DATA.labels && DATA.labels[code]) || code.toUpperCase();
      const on = code === LANG ? " on" : "";
      return `<button type="button" class="langBtn${on}" data-lang="${code}" lang="${code}"`
        + ` aria-pressed="${code === LANG}" title="${label}">${label}</button>`;
    }).join("");
    box.innerHTML = `<span class="globe" aria-hidden="true">🌐</span>${buttons}`;
    box.setAttribute("aria-label", t("nav.lang"));
    box.querySelectorAll("[data-lang]").forEach((b) => {
      b.onclick = () => setLang(b.dataset.lang);
    });
  });
}

/** Switch language in place: cookie, <html lang>, static text, then notify pages. */
export function setLang(code) {
  const next = norm(code);
  if (!next || next === LANG) return;
  LANG = next;
  persist(next);
  document.documentElement.lang = next;
  try {
    const url = new URL(location.href);
    url.searchParams.set("lang", next);
    history.replaceState(null, "", url.toString());
  } catch (e) { /* history is optional */ }
  applyDom();
  renderLangSwitch();
  document.dispatchEvent(new CustomEvent("zf:lang", { detail: { lang: next } }));
}

/** Redraw callback, registered for the current page. */
export function onLangChange(fn) {
  document.addEventListener("zf:lang", () => fn(LANG));
}

/** Call once per page, before the first render. */
export function initI18n() {
  document.documentElement.lang = LANG;
  if (PARAM && norm(PARAM)) persist(LANG);
  applyDom();
  renderLangSwitch();
}
