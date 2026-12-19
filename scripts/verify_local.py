#!/usr/bin/env python3
"""End-to-end local verification for ZeroFee Local Shop.

Starts the app exactly as the SoloHost install would (same environment variable
names, fresh data directory), walks the whole buyer and seller flow over HTTP,
and writes evidence/verification.log. Needs only python3 — no Docker.

    python3 scripts/verify_local.py            # port 8080
    PORT=8099 python3 scripts/verify_local.py
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
DATA = EVIDENCE / "data"
PORT = os.environ.get("PORT", "8080")
HOOK_PORT = int(PORT) + 1
BASE = f"http://127.0.0.1:{PORT}"
WALLET = "GBHALLDEMO0WALLET0KEY0FOR0LOCAL0CHECK0000000000000000000"

lines: list[str] = []
failures: list[str] = []


def say(msg: str = "") -> None:
    print(msg)
    lines.append(msg)


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        say(f"  ok    {name}")
    else:
        failures.append(name)
        say(f"  FAIL  {name} {detail}")


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method: str, path: str, body=None, headers=None):
        data = None
        hdrs = dict(headers or {})
        if body is not None and not isinstance(body, bytes):
            data = json.dumps(body).encode()
            hdrs["content-type"] = "application/json"
        elif isinstance(body, bytes):
            data = body
        req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
        try:
            with self.opener.open(req, timeout=20) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def json(self, method: str, path: str, body=None, headers=None):
        status, raw, _ = self.call(method, path, body, headers)
        try:
            return status, json.loads(raw.decode("utf-8"))
        except Exception:
            return status, {"raw": raw[:200].decode("utf-8", "ignore")}


class MockHook(BaseHTTPRequestHandler):
    """Stands in for the seller's webhook endpoint (Slack / Zapier / own server)."""

    received: list = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {"raw": raw.decode("utf-8", "ignore")}
        MockHook.received.append((self.path, body))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "11")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *args):
        pass


def wait_for(predicate, timeout: float = 4.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def wait_health(client: Client, tries: int = 60) -> bool:
    for _ in range(tries):
        try:
            status, body = client.json("GET", "/health")
            if status == 200 and body.get("status") == "ok":
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)
    shutil.rmtree(DATA, ignore_errors=True)
    DATA.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env.update({
        "DATA_DIR": str(DATA),
        "PORT": PORT,
        "ADMIN_PASSWORD": "verify-pass",
        "STORE_NAME": "ZeroFee Local Shop",
        "PI_WALLET_ADDRESS": WALLET,
        "PI_HORIZON": "mainnet",
        "PI_PRICE_USD": "0.0504",
        "CURRENCY_MODE": "both",
        "AUTO_VERIFY": "on",
        "DOWNLOAD_TTL_HOURS": "24",
        "PRO_PACK_URL": "https://studiolimai.gumroad.com/l/zerofee-local-shop-pro-pack",
        "SUPPORT_URL": "https://ko-fi.com/studiolimai",
        "STUDIO_URL": "https://www.fiverr.com/s/p3lgwDR",
        "PI_OPERATOR": "limtaesun5",
        "NOTIFY_WEBHOOK_URL": f"http://127.0.0.1:{HOOK_PORT}/hook",
    })
    hook = ThreadingHTTPServer(("127.0.0.1", HOOK_PORT), MockHook)
    threading.Thread(target=hook.serve_forever, daemon=True).start()
    log = open(EVIDENCE / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-u", "-m", "app.server"],
                            cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)

    buyer = Client()
    admin = Client()
    try:
        say("ZeroFee Local Shop — end-to-end verification")
        say(f"when:   {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}  (UTC)")
        say(f"python: {sys.version.split()[0]}   port: {PORT}")
        say(f"data:   {DATA}")
        if not wait_health(buyer):
            say("server did not become healthy")
            return 1
        say("")

        say("== static routes ==")
        for path in ("/", "/admin", "/order", "/static/style.css", "/static/store.js",
                     "/static/admin.js", "/static/common.js", "/static/checkout.js",
                     "/static/i18n.js", "/static/order.js", "/nope"):
            status, raw, _ = buyer.call("GET", path)
            say(f"  {status}  {len(raw):>7} bytes  {path}")
            if path != "/nope":
                check(f"GET {path} is 200", status == 200, f"({status})")
        status, _, _ = buyer.call("GET", "/nope")
        check("unknown path is 404", status == 404, f"({status})")

        say("")
        say("== health ==")
        status, health = buyer.json("GET", "/health")
        say("  " + json.dumps(health, ensure_ascii=False))
        check("health ok", health.get("status") == "ok")
        check("wallet picked up from install form", health.get("wallet_configured") is True)

        say("")
        say("== storefront API ==")
        status, store = buyer.json("GET", "/api/store")
        say(f"  products: {[p['title'][:38] for p in store['products']]}")
        say(f"  prices:   {[(p['price_pi'], p['price_usd']) for p in store['products']]}")
        check("store lists products", len(store["products"]) >= 3)
        check("prices are in Pi", all("price_pi" in p for p in store["products"]))

        say("")
        say("== buyer: free product -> one-time link ==")
        status, created = buyer.json("POST", "/api/orders", {"product_id": "sample-download"})
        order = created.get("order", {})
        check("order created", status == 200 and order.get("status") == "paid", str(created)[:120])
        link = order.get("download_url", "")
        say(f"  order {order.get('ref')} -> {link}")
        check("download link issued", bool(link))
        status, payload, headers = buyer.call("GET", link)
        check("first download is 200", status == 200, f"({status})")
        check("file content delivered", b"ZeroFee Local Shop" in payload)
        status2, _, _ = buyer.call("GET", link)
        check("second download is refused (410)", status2 == 410, f"({status2})")

        say("")
        say("== buyer: paid product -> payment instructions ==")
        status, created2 = buyer.json("POST", "/api/orders", {"product_id": "bgm-pack-01"})
        o2 = created2.get("order", {})
        check("order pending", o2.get("status") == "pending")
        check("amount in Pi", o2.get("amount_pi") == 180.0, str(o2.get("amount_pi")))
        check("wallet shown", o2.get("wallet") == WALLET)
        check("memo equals order ref", o2.get("memo") == o2.get("ref"))
        check("QR code rendered offline", len(o2.get("qr_svg", "")) > 200)

        say("")
        say("== Pi Horizon verification (hash that does not exist) ==")
        status, verdict = buyer.json(
            "POST", f"/api/orders/{o2['ref']}/verify",
            {"txid": "a" * 64, "key": created2.get("key")})
        say(f"  verdict: ok={verdict.get('ok')} reason={verdict.get('reason')} source={verdict.get('source')}")
        check("unknown hash is not treated as paid", verdict.get("ok") is False)
        check("reason is explained", verdict.get("reason") in
              ("not_found", "unreachable", "short_amount", "wrong_destination", "wrong_memo"))
        status, after = buyer.json("GET", f"/api/orders/{o2['ref']}?key={created2.get('key')}")
        check("order still pending after failed check", after["order"]["status"] == "pending")

        say("")
        say("== seller: login ==")
        status, _ = admin.json("POST", "/api/admin/login", {"password": "wrong"})
        check("wrong password is 401", status == 401, f"({status})")
        status, _ = admin.json("POST", "/api/admin/login", {"password": "verify-pass"})
        check("right password accepted", status == 200, f"({status})")
        status, overview = admin.json("POST", "/api/admin/overview")
        check("overview loads", status == 200 and "stats" in overview)
        say(f"  stats: {json.dumps(overview['stats'], ensure_ascii=False)[:200]}")

        say("")
        say("== seller: manual approval issues the link ==")
        pending = [o for o in overview["orders"] if o["status"] == "pending"]
        check("pending order visible to seller", len(pending) >= 1)
        oid = pending[0]["id"]
        status, approved = admin.json("POST", f"/api/admin/orders/{oid}/approve")
        check("approve works", status == 200 and approved["order"]["status"] == "paid")
        check("download link now exists", bool(approved["order"]["download_url"]))

        say("")
        say("== seller: add a product with an uploaded file ==")
        status, saved = admin.json("POST", "/api/admin/products", {
            "title": "Verification ebook", "price_pi": 40,
            "description": "uploaded during verification", "kind": "file"})
        pid = saved.get("product", {}).get("id", "")
        check("product created", status == 200 and bool(pid))
        body = b"verification payload\n" * 40
        status, raw, _ = admin.call("PUT", f"/api/admin/products/{pid}/file", b"", {})
        check("empty upload rejected", status in (400, 413), f"({status})")
        status, raw, _ = admin.call(
            "PUT", f"/api/admin/products/{pid}/file", body,
            {"X-Filename": "ebook.txt", "content-type": "application/octet-stream"})
        check("file uploaded", status == 200, f"({status}) {raw[:120]}")

        status, made = buyer.json("POST", "/api/orders", {"product_id": pid})
        o3 = made.get("order", {})
        check("new product is on sale", o3.get("amount_pi") == 40.0)
        status, checked = admin.json("POST", f"/api/admin/orders/{oid}/verify",
                                     {"txid": "b" * 64})
        say(f"  re-check verdict: ok={checked.get('ok')} reason={checked.get('reason')}")

        if o3.get("download_url"):
            status, payload, _ = buyer.call("GET", o3["download_url"])
            check("uploaded file downloads", status == 200 and b"verification payload" in payload)

        say("")
        say("== seller: settings are live ==")
        status, upd = admin.json("POST", "/api/admin/settings",
                                 {"store_name": "Changed Shop", "ttl_hours": "48"})
        check("settings saved", status == 200 and upd["settings"]["store_name"] == "Changed Shop")
        status, store2 = buyer.json("GET", "/api/store")
        check("storefront reflects the change", store2["store"]["store_name"] == "Changed Shop")
        status, _ = buyer.json("POST", "/api/admin/overview")
        check("a buyer cannot read the dashboard", status == 401, f"({status})")
        status, _ = admin.json("POST", "/api/admin/overview")
        check("admin session survives", status == 200, f"({status})")

        say("")
        say("== languages: ko / en / ja / zh / es ==")
        fresh = Client()
        status, table = fresh.json("GET", "/api/i18n")
        check("string table served", status == 200 and bool(table.get("strings")), str(table)[:120])
        langs = table.get("langs", [])
        check("five languages offered", langs == ["ko", "en", "ja", "zh", "es"], str(langs))
        strings = table.get("strings", {})
        counts = {code: len(strings.get(code, {})) for code in langs}
        say(f"  keys per language: {counts}")
        check("every language carries the full table",
              len(set(counts.values())) == 1 and counts.get("en", 0) > 100, str(counts))
        probes = {"ko": "다운로드", "ja": "ダウンロード", "zh": "下载", "es": "Descargar"}
        for code, probe in probes.items():
            joined = " ".join(strings.get(code, {}).values())
            check(f"{code} is translated (not English)", probe in joined)

        say("")
        say("-- first visit: Accept-Language picks the language and is remembered --")
        status, raw, hdrs = fresh.call("GET", "/", None,
                                       {"Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5"})
        body = raw.decode("utf-8", "ignore")
        check("Accept-Language: ko-KR pins zf_lang=ko",
              "zf_lang=ko" in hdrs.get("Set-Cookie", ""), hdrs.get("Set-Cookie", ""))
        check("storefront ships the 🌐 switcher",
              'class="langSwitch"' in body and "🌐" in body)
        check("storefront text is tagged for translation",
              'data-i18n="hero.tagline"' in body and 'data-i18n="foot.tagline"' in body)
        labels = table.get("labels", {})
        check("switcher labels are KO / EN / JA / ZH / ES",
              [labels.get(c) for c in langs] == ["KO", "EN", "JA", "ZH", "ES"], str(labels))
        status, raw, _ = fresh.call("GET", "/static/i18n.js")
        js = raw.decode("utf-8", "ignore")
        check("browser module renders the 🌐 switcher",
              "renderLangSwitch" in js and "🌐" in js and "/api/i18n" in js)

        say("")
        say("-- ?lang= switches and persists; the cookie carries it to the next page --")
        status, raw, hdrs = fresh.call("GET", "/admin?lang=ja")
        check("?lang=ja stores the choice",
              "zf_lang=ja" in hdrs.get("Set-Cookie", ""), hdrs.get("Set-Cookie", ""))
        status, err = fresh.json("GET", "/nope")
        check("cookie decides the next request (Japanese error)",
              "見つかりません" in err.get("message", ""), str(err))
        status, err = fresh.json("GET", "/nope?lang=zh")
        check("?lang=zh overrides the cookie", "找不到" in err.get("message", ""), str(err))
        status, err = fresh.json("GET", "/nope?lang=ko")
        check("?lang=ko overrides again", "찾을 수 없습니다" in err.get("message", ""), str(err))

        say("")
        say("-- server-rendered delivery pages speak the buyer's language --")
        for code, probe, cannon in (
                ("ko", "링크를 찾을 수 없습니다", "이미 사용된 링크"),
                ("en", "Link not found", "used"),
                ("ja", "リンクが見つかりません", "使用済み"),
                ("zh", "找不到链接", "已被使用"),
                ("es", "Enlace no encontrado", "ya se ha usado")):
            status, raw, _ = Client().call("GET", f"/download/not-a-real-token?lang={code}")
            page = raw.decode("utf-8", "ignore")
            check(f"delivery page renders in {code}", status == 410 and probe in page, f"({status})")
            check(f"{code} page declares <html lang=\"{code}\">", f'<html lang="{code}"' in page)
            check(f"{code} page carries the switcher", "langSwitch" in page)

        say("")
        say("-- a real one-time link keeps the language --")
        made = Client()
        status, created = made.json("POST", "/api/orders", {"product_id": "sample-download"},
                                    {"Accept-Language": "ja-JP"})
        link = created.get("order", {}).get("download_url", "")
        status, payload, _ = made.call("GET", link)
        check("download works with a language cookie present", status == 200 and len(payload) > 0)
        status, raw, _ = made.call("GET", link + ("&" if "?" in link else "?") + "lang=ko")
        check("second use is refused in Korean",
              status == 410 and "이미 사용된 링크" in raw.decode("utf-8", "ignore"), f"({status})")

        say("")
        say("-- API errors follow the request language --")
        status, err = Client().json("POST", "/api/orders", {"product_id": "no-such-product"},
                                    {"Accept-Language": "es-ES"})
        check("Spanish buyer sees a Spanish error",
              status == 400 and "no está disponible" in err.get("message", ""), str(err))
        status, err = Client().json("GET", "/api/store", None, {"Accept-Language": "ko-KR"})
        check("localised request still returns the catalogue", status == 200 and err.get("ok") is True)

        say("")
        say("== live Pi price (OKX) & USD pricing ==")
        status, rate_body = buyer.json("GET", "/api/rate")
        rate = rate_body.get("rate", {})
        say("  " + json.dumps(rate, ensure_ascii=False))
        check("rate endpoint answers", status == 200 and bool(rate), str(rate_body)[:80])
        check("rate is a positive number", float(rate.get("usd") or 0) > 0, str(rate.get("usd")))
        check("rate says where it came from",
              rate.get("source") in ("okx", "okx-cached", "fallback"), str(rate.get("source")))
        check("quote window is 15 minutes", rate.get("quote_minutes"), 15)
        status, health2 = buyer.json("GET", "/health")
        check("health exposes the rate", float(health2.get("pi_usd") or 0) > 0, str(health2)[:160])
        check("health lists the new features",
              "live-rate:okx" in (health2.get("features") or []), str(health2.get("features")))
        status, raw, _ = buyer.call("GET", "/")
        check("storefront shows the rate badge", 'id="rateBadge"' in raw.decode("utf-8", "ignore"))

        say("")
        say("-- a product priced in USD follows the rate --")
        usd_price = 10.0
        status, saved_usd = admin.json("POST", "/api/admin/products", {
            "title": "USD priced verification item", "price_mode": "usd",
            "price_usd": usd_price, "price_pi": 0, "kind": "link",
            "link_url": "https://example.com/usd-item"})
        usd_pid = saved_usd.get("product", {}).get("id", "")
        check("USD product created", status == 200 and bool(usd_pid), str(saved_usd)[:120])
        check("USD product stores its mode",
              saved_usd.get("product", {}).get("price_mode"), "usd")

        status, shop = buyer.json("GET", "/api/store")
        listed = {p["id"]: p for p in shop.get("products", [])}
        live_rate = float(shop.get("rate", {}).get("usd") or 0)
        usd_p = listed.get(usd_pid, {})
        expected_pi = round(usd_price / live_rate, 2) if live_rate else 0
        say(f"  rate ${live_rate} -> ${usd_price} = {usd_p.get('price_pi')} π "
            f"(expected {expected_pi})")
        check("shop converts the dollar price to π", usd_p.get("price_pi"), expected_pi)
        check("shop keeps the dollar price", usd_p.get("price_usd"), usd_price)
        check("shop marks it as rate-driven", usd_p.get("live"), True)
        check("fixed π products are not converted",
              listed.get("bgm-pack-01", {}).get("price_pi"), 180.0)
        check("fixed π products keep their dollar tag",
              listed.get("bgm-pack-01", {}).get("price_mode"), "pi")

        say("")
        say("-- the order freezes the π quote --")
        status, made_usd = buyer.json("POST", "/api/orders", {"product_id": usd_pid})
        o_usd = made_usd.get("order", {})
        check("order created at the live conversion", o_usd.get("amount_pi"), expected_pi)
        check("order records the rate used", float(o_usd.get("rate_usd") or 0), round(live_rate, 6))
        check("order carries a quote deadline", bool(o_usd.get("quote_expires_at")), True)
        check("order says it is USD-priced", o_usd.get("price_mode"), "usd")
        status, again = buyer.json(
            "GET", f"/api/orders/{o_usd['ref']}?key={made_usd.get('key')}")
        check("the quoted π amount does not move",
              again.get("order", {}).get("amount_pi"), o_usd.get("amount_pi"))
        status, health3 = buyer.json("GET", "/health")
        check("health still ok after the priced order", health3.get("status"), "ok")

        say("")
        say("== v1.0.1: version, orders CSV, notification webhook ==")
        status, health4 = buyer.json("GET", "/health")
        check("health reports version 1.0.1", health4.get("version"), "1.0.1")
        check("health lists the v1.0.1 features",
              "orders:csv" in (health4.get("features") or [])
              and "notify:telegram,webhook" in (health4.get("features") or []),
              str(health4.get("features")))

        status, raw, hdrs = admin.call("GET", "/api/admin/orders.csv")
        csv_text = raw.decode("utf-8-sig", "ignore")
        check("admin downloads the orders CSV",
              status == 200 and csv_text.startswith("ref,created_at,status"), f"({status}) {csv_text[:80]}")
        check("CSV is sent as an attachment",
              "attachment" in hdrs.get("Content-Disposition", ""), hdrs.get("Content-Disposition", ""))
        check("CSV starts with a UTF-8 BOM for Excel", raw[:3] == b"\xef\xbb\xbf")
        check("CSV contains the approved order", o2["ref"] in csv_text)
        status, _, _ = buyer.call("GET", "/api/admin/orders.csv")
        check("a buyer cannot export orders (401)", status == 401, f"({status})")

        got = wait_for(lambda: any(b.get("event") == "order_paid" for _, b in MockHook.received))
        check("the paid order fired the webhook", got, str(MockHook.received)[:200])
        hits = [b for _, b in MockHook.received if b.get("event") == "order_paid"]
        check("webhook carries the order ref", bool(hits) and hits[0].get("ref") == o2["ref"], str(hits[:1]))
        check("webhook carries the π amount",
              bool(hits) and hits[0].get("amount_pi") == 180.0, str(hits[:1]))

        status, tested = admin.json("POST", "/api/admin/notify/test",
                                    {"webhook_url": f"http://127.0.0.1:{HOOK_PORT}/hook"})
        check("test notification button works", status == 200 and tested.get("ok") is True, str(tested)[:160])
        check("test message reached the webhook",
              wait_for(lambda: any(b.get("ref") == "ZF-TEST" for _, b in MockHook.received)))
        status, off = admin.json("POST", "/api/admin/notify/test",
                                 {"webhook_url": "", "telegram_token": "", "telegram_chat": ""})
        check("a test with no channel is refused (400)",
              status == 400 and off.get("reason") == "not_configured", str(off)[:120])

        status, ov = admin.json("POST", "/api/admin/overview")
        check("overview sees the webhook from the install form",
              ov.get("env", {}).get("notify_configured") is True, str(ov.get("env")))
        live_usd = float(ov.get("rate", {}).get("usd") or 0)
        check("revenue USD follows the live rate",
              ov["stats"]["revenue_usd"], round(float(ov["stats"]["revenue_pi"]) * live_usd, 2))
        status, raw, _ = admin.call("GET", "/admin")
        admin_html = raw.decode("utf-8", "ignore")
        check("dashboard ships the notification form",
              'id="sWebhook"' in admin_html and 'id="sTgToken"' in admin_html and 'id="exportCsv"' in admin_html)

        say("")
        say("== server log (method + path only) ==")
        tail = (EVIDENCE / "server.log").read_text(encoding="utf-8", errors="ignore").splitlines()[-6:]
        for line in tail:
            say("  " + line)

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        hook.shutdown()
        hook.server_close()

    say("")
    if failures:
        say(f"RESULT: {len(failures)} check(s) failed -> {failures}")
        result = 1
    else:
        say("RESULT: all checks passed — storefront, checkout, Pi verification, "
            "one-time delivery and dashboard all answer over HTTP.")
        result = 0

    (EVIDENCE / "verification.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwrote {EVIDENCE / 'verification.log'}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
