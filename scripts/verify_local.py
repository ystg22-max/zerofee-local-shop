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
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
DATA = EVIDENCE / "data"
PORT = os.environ.get("PORT", "8080")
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

    def json(self, method: str, path: str, body=None):
        status, raw, _ = self.call(method, path, body)
        try:
            return status, json.loads(raw.decode("utf-8"))
        except Exception:
            return status, {"raw": raw[:200].decode("utf-8", "ignore")}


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
        "PRO_PACK_URL": "https://studiolimai.gumroad.com",
        "SUPPORT_URL": "https://ko-fi.com/studiolimai",
        "STUDIO_URL": "https://www.fiverr.com/s/p3lgwDR",
        "PI_OPERATOR": "limtaesun5",
    })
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
                     "/nope"):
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
