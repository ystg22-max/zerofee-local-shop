"""Tests for the five-language layer (ko, en, ja, zh, es).

Run:  python3 tests/test_i18n.py

Checks that every language carries the whole table, that placeholders match, that
the language is negotiated the way the brief asks (?lang= -> cookie ->
Accept-Language -> English), and that no page or script asks for a key that does
not exist.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="zfshop-i18n-"))
os.environ.setdefault("ADMIN_PASSWORD", "test-password")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import i18n  # noqa: E402

failures: list[str] = []
STATIC = ROOT / "app" / "static"


def check(name, got, want):
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")
    else:
        print(f"  ok  {name}")


def truthy(name, cond, detail=""):
    if not cond:
        failures.append(f"{name}: {detail}")
    else:
        print(f"  ok  {name}")


def placeholders(text: str) -> list:
    return sorted(re.findall(r"\{(\w+)\}", text))


def test_languages():
    print("languages")
    check("five languages", list(i18n.LANGS), ["ko", "en", "ja", "zh", "es"])
    check("default is English", i18n.DEFAULT_LANG, "en")
    for code in i18n.LANGS:
        check(f"{code} present", code in i18n.STRINGS, True)
        check(f"{code} has a locale tag", bool(i18n.LOCALES.get(code)), True)
        check(f"{code} has a switcher label", i18n.LABELS.get(code), code.upper())


def test_key_parity():
    print("key parity")
    base = set(i18n.EN)
    truthy("a real table", len(base) > 150, str(len(base)))
    for code in i18n.LANGS:
        keys = set(i18n.STRINGS[code])
        check(f"{code} missing keys", sorted(base - keys), [])
        check(f"{code} stray keys", sorted(keys - base), [])
        check(f"{code} empty values", [k for k in keys if not i18n.STRINGS[code][k].strip()], [])


def test_placeholders():
    print("placeholders survive translation")
    for code in i18n.LANGS:
        mismatch = [k for k in i18n.EN
                    if placeholders(i18n.STRINGS[code][k]) != placeholders(i18n.EN[k])]
        check(f"{code} placeholder mismatches", mismatch, [])


def test_translation_coverage():
    print("translation coverage")
    shared = {"admin.col.pi", "card.demo", "co.memo", "admin.mainnet", "admin.testnet"}
    for code in ("ko", "ja", "zh", "es"):
        same = {k for k in i18n.EN if i18n.STRINGS[code][k] == i18n.EN[k]} - shared
        check(f"{code} has no English left over", sorted(same), [])


def test_negotiation():
    print("language negotiation")
    check("query wins", i18n.resolve("ko", "ja", "en-US"), "ko")
    check("cookie next", i18n.resolve(None, "ja", "en-US"), "ja")
    check("accept-language next", i18n.resolve(None, None, "zh-CN,zh;q=0.9,en;q=0.4"), "zh")
    check("english at the end", i18n.resolve(None, None, "en-GB,en;q=0.8"), "en")
    check("nothing -> default", i18n.resolve(None, None, None), "en")
    check("unsupported falls through", i18n.resolve("fr", "es", "fr-FR"), "es")
    check("q weights respected", i18n.from_accept_language("en;q=0.4, ja;q=0.9, ko;q=0.5"), "ja")
    check("regional tag", i18n.from_accept_language("ko-KR"), "ko")
    check("traditional chinese folds to zh", i18n.from_accept_language("zh-Hant-TW"), "zh")
    check("spanish latin america", i18n.from_accept_language("es-419"), "es")
    check("japanese japan", i18n.from_accept_language("ja-JP"), "ja")
    for raw in ("ko", "ko-KR", "KO_kr", "ko-KP", " ko "):
        check(f"normalize {raw!r}", i18n.normalize(raw), "ko")
    truthy("normalize rejects", i18n.normalize("de-DE") is None)
    truthy("normalize empty", i18n.normalize("") is None)


def test_render():
    print("rendering")
    for code in i18n.LANGS:
        page = i18n.t(code, "dl.unknown.title")
        truthy(f"{code} delivery title", bool(page))
        check(f"{code} says something in its own words",
              page == i18n.t("en", "dl.unknown.title"), code == "en")
    check("placeholder fills", i18n.t("ko", "co.order", ref="ZF-1"), "주문 ZF-1")
    saved = i18n.STRINGS["ko"].pop("card.get", None)
    check("a missing translation falls back to English",
          i18n.t("ko", "card.get"), i18n.EN["card.get"])
    if saved is not None:
        i18n.STRINGS["ko"]["card.get"] = saved
    truthy("missing key returns itself", i18n.t("ko", "nope.key") == "nope.key")
    check("unknown language falls back to English",
          i18n.t("fr", "card.get"), i18n.EN["card.get"])

    payload = i18n.browser_payload()
    check("payload languages", payload["langs"], list(i18n.LANGS))
    check("payload is complete",
          {c: len(payload["strings"][c]) for c in i18n.LANGS},
          {c: len(i18n.EN) for c in i18n.LANGS})

    from app import server  # noqa: E402  (import opens the throwaway data dir)
    body = server.lang_switch_html("zh")
    truthy("switcher has all five labels", all(label in body for label in ("KO", "EN", "JA", "ZH", "ES")), body)
    truthy("switcher marks the current language", 'aria-current="true"' in body)
    truthy("switcher links to ?lang=", "?lang=ko" in body and "?lang=es" in body)
    page = server.delivery_page("t", "<p>x</p>", {"store_name": "S"}, "ja").decode()
    truthy("delivery page declares its language", '<html lang="ja"' in page)
    truthy("delivery page footer is translated", "ZeroFee Local Shop" in page)


def test_markup_keys():
    print("pages and scripts only ask for keys that exist")
    known = set(i18n.EN)
    for name in ("index.html", "admin.html", "order.html"):
        html = (STATIC / name).read_text(encoding="utf-8")
        used = set(re.findall(r'data-i18n(?:-html|-ph|-title)?="([^"]+)"', html))
        check(f"{name} unknown keys", sorted(used - known), [])
        truthy(f"{name} carries a switcher", 'class="langSwitch"' in html, name)
    for name in ("store.js", "checkout.js", "admin.js", "order.js", "common.js"):
        js = (STATIC / name).read_text(encoding="utf-8")
        used = set(re.findall(r'\bt\(\s*"([a-z][\w.]*)"', js))
        # Dynamic lookups such as t("co.reason." + reason) name a prefix, not a key.
        prefixes = set(re.findall(r'\bt\(\s*"([\w.]+)\."\s*\+', js))
        used = {k for k in used if k.rstrip(".") not in prefixes}
        unknown = sorted(k for k in used if k not in known)
        check(f"{name} unknown keys", unknown, [])
        for prefix in sorted(prefixes):
            truthy(f"{name} prefix {prefix}. has entries",
                   any(k.startswith(prefix + ".") for k in known), prefix)
        if name in ("store.js", "admin.js", "order.js"):
            truthy(f"{name} initialises translations", "initI18n" in js, name)


def test_switch_wiring():
    print("the 🌐 switch is wired on every page")
    js = (STATIC / "i18n.js").read_text(encoding="utf-8")
    truthy("globe in the switcher", "🌐" in js)
    truthy("cookie is persisted", "document.cookie" in js and "Max-Age" in js)
    truthy("the cookie name comes from the server", 'DATA.cookie || "zf_lang"' in js)
    truthy("fetch of the shared table", "/api/i18n" in js)
    truthy("pages are told to redraw", "zf:lang" in js)
    for name in ("index.html", "admin.html", "order.html"):
        html = (STATIC / name).read_text(encoding="utf-8")
        truthy(f"{name} includes i18n.js or a module that does",
               'i18n.js' in html or '/static/store.js' in html or '/static/admin.js' in html
               or '/static/order.js' in html)


def main() -> int:
    for fn in (test_languages, test_key_parity, test_placeholders, test_translation_coverage,
               test_negotiation, test_render, test_markup_keys, test_switch_wiring):
        fn()
    print()
    if failures:
        print(f"FAILED {len(failures)}")
        for f in failures:
            print(" -", f)
        return 1
    print("ALL I18N TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
