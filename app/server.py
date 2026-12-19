"""ZeroFee Local Shop — HTTP server (standard library only).

Public storefront + buyer flow + seller dashboard. Everything (products, orders,
download tokens) lives in this machine's SQLite file; the only outbound request
is the Pi Horizon lookup that verifies a payment hash.

Language
    Every page and message is available in ko / en / ja / zh / es. The request's
    language comes from ?lang=, then the zf_lang cookie, then Accept-Language
    (default English); /api/i18n hands the same table to the browser.

Routes
    GET  /                               storefront
    GET  /order                          order / payment page
    GET  /admin                          seller dashboard
    GET  /health                         healthcheck
    GET  /api/i18n                       the five-language string table
    GET  /api/rate                       live π → USD rate (OKX, 60 s cache)
    GET  /api/store                      catalogue + public settings
    POST /api/orders                     create an order
    GET  /api/orders/{ref}?key=          order status + download link
    POST /api/orders/{ref}/verify        re-check a transaction hash
    GET  /download/{token}               one-time delivery
    POST /api/admin/login | logout       session
    GET  /api/admin/overview             dashboard data
    POST /api/admin/products             create / update a product
    PUT  /api/admin/products/{id}/file   upload the product file
    POST /api/admin/products/{id}/delete remove a product
    POST /api/admin/orders/{id}/approve | reject | verify
    POST /api/admin/settings             store settings
    GET  /api/admin/orders.csv           orders export (CSV, admin cookie)
    POST /api/admin/notify/test          send a test order notification
"""

from __future__ import annotations

import html
import json
import mimetypes
import os
import re
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from . import i18n, notify, pi, rates, store

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
VERSION = "1.0.1"
STARTED = time.time()
MAX_JSON = 64 * 1024
MAX_UPLOAD = 200 * 1024 * 1024

store.init()
store.apply_env_defaults()


def public_settings() -> Dict[str, Any]:
    s = store.get_settings()
    return {
        "store_name": s.get("store_name", "ZeroFee Local Shop"),
        "tagline": s.get("tagline", ""),
        "wallet": s.get("wallet", ""),
        "currency": s.get("currency", "both"),
        "pi_usd": s.get("pi_usd", "0.0504"),
        "ttl_hours": s.get("ttl_hours", "24"),
        "network": s.get("horizon", "mainnet"),
        "auto_verify": s.get("auto_verify", "on") == "on",
        "links": {
            "pro": s.get("pro_url", ""),
            "support": s.get("support_url", ""),
            "studio": s.get("studio_url", ""),
        },
    }


def public_product(p: Dict[str, Any], rate_usd: float) -> Dict[str, Any]:
    mode = p.get("price_mode") or "pi"
    unit = store.price_in_pi(p, rate_usd)
    if mode == "usd":
        # The dollar price is what the seller set; the π figure moves with the rate.
        usd = round(float(p.get("price_usd") or 0), 2)
    else:
        usd = store.usd_value(unit, rate_usd)
    return {
        "id": p["id"],
        "title": p["title"],
        "description": p["description"],
        "price_pi": unit,
        "price_usd": usd,
        "price_mode": mode,
        "live": bool(rate_usd and mode == "usd"),
        "kind": p["kind"],
        "emoji": p["emoji"],
        "accent": p["accent"],
        "file_size": p["file_size"],
        "has_file": bool(p["file_name"]),
        "demo": bool(p["demo"]),
    }


def order_payload(order: Dict[str, Any]) -> Dict[str, Any]:
    s = store.get_settings()
    token = store.latest_token(order["id"])
    wallet = s.get("wallet", "")
    # An order keeps the rate it was quoted at; older orders fall back to the setting.
    rate_usd = float(order.get("rate_usd") or s.get("pi_usd") or 0)
    payload: Dict[str, Any] = {
        "ref": order["ref"],
        "status": order["status"],
        "product": {"id": order["product_id"], "title": order["product_title"]},
        "amount_pi": order["amount_pi"],
        "amount_usd": store.usd_value(order["amount_pi"], rate_usd),
        "rate_usd": round(rate_usd, 6) or None,
        "quote_expires_at": order.get("quote_expires_at"),
        "quote_minutes": rates.QUOTE_MINUTES,
        "price_mode": (store.get_product(order["product_id"]) or {}).get("price_mode", "pi"),
        "wallet": wallet,
        "memo": order["memo"],
        "network": s.get("horizon", "mainnet"),
        "created_at": order["created_at"],
        "paid_at": order["paid_at"],
        "txid": order["txid"],
        "verify_reason": order.get("verify_reason"),
        "download_url": f"/download/{token['token']}" if token and order["status"] == "paid" else None,
        "expires_at": token["expires_at"] if token else None,
    }
    if wallet and order["status"] != "paid":
        payload["qr_svg"] = pi.qr_svg(wallet, 176)
    if order["txid"]:
        payload["explorer"] = pi.explorer_url(s.get("horizon", "mainnet"), order["txid"])
    return payload


def lang_switch_html(lang: str) -> str:
    """🌐 KO / EN / JA / ZH / ES as plain links (this page is server-rendered)."""
    links = []
    for code in i18n.LANGS:
        on = " on" if code == lang else ""
        links.append(f'<a class="langBtn{on}" href="?lang={code}" hreflang="{code}" '
                     f'lang="{code}" aria-current="{"true" if code == lang else "false"}">'
                     f'{i18n.LABELS[code]}</a>')
    return ('<nav class="langSwitch" aria-label="' + html.escape(i18n.t(lang, "nav.lang"))
            + '"><span class="globe" aria-hidden="true">🌐</span>' + "".join(links) + "</nav>")


def delivery_page(title: str, body_html: str, settings: Dict[str, Any],
                  lang: str = i18n.DEFAULT_LANG, switcher: bool = True) -> bytes:
    """A server-rendered page in the buyer's language.

    ``switcher=False`` on the page shown *after* a one-time token was spent: its
    language links would re-request the URL and look like a second use.
    """
    switch = lang_switch_html(lang) if switcher else ""
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><link rel="stylesheet" href="/static/style.css"></head>
<body class="delivery"><main class="shell narrow">
<div class="deliveryTop">
<div class="brand small"><span class="mark">π</span><span>{html.escape(settings.get("store_name", "ZeroFee Local Shop"))}</span></div>
{switch}
</div>
{body_html}
<p class="micro">{html.escape(i18n.t(lang, "dl.powered"))}</p>
</main></body></html>""".encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "ZeroFeeLocalShop/" + VERSION
    sys_version = ""
    protocol_version = "HTTP/1.1"
    lang: str = i18n.DEFAULT_LANG
    _cookies_out: list = []
    query: Dict[str, str] = {}

    # ---------- plumbing ----------
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        sys_stderr = __import__("sys").stderr
        sys_stderr.write("%s %s %s\n" % (
            time.strftime("%H:%M:%S"), self.command, urlparse(self.path).path))

    # ---------- language ----------
    def _begin(self, query: Optional[Dict[str, str]] = None) -> str:
        """Resolve this request's language; remember an explicit ?lang= choice."""
        query = query or {}
        self.query = query
        self._cookies_out = []
        cookie_lang = self._cookies().get(i18n.COOKIE)
        self.lang = i18n.resolve(query.get("lang"), cookie_lang,
                                 self.headers.get("Accept-Language"))
        wanted = i18n.normalize(query.get("lang"))
        if wanted:
            self._cookies_out.append(self._lang_cookie(wanted))
        self._had_lang_cookie = bool(cookie_lang)
        return self.lang

    def _lang_cookie(self, code: str) -> str:
        return (f"{i18n.COOKIE}={code}; Path=/; Max-Age={i18n.COOKIE_MAX_AGE}; "
                "SameSite=Lax")

    def _remember_lang(self) -> None:
        """First visit to an HTML page: pin the detected language in a cookie so the
        browser and the server-rendered pages agree."""
        if not getattr(self, "_had_lang_cookie", False) and self.lang:
            if not any(i18n.COOKIE + "=" in c for c in self._cookies_out):
                self._cookies_out.append(self._lang_cookie(self.lang))

    def _t(self, key: str, **vars: Any) -> str:
        return i18n.t(self.lang, key, **vars)

    def _send(self, status: int, ctype: str, body: bytes,
              extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'",
        )
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        for c in getattr(self, "_cookies_out", []):
            self.send_header("Set-Cookie", c)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj: Any, status: int = 200, extra: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        headers.update(extra or {})
        self._send(status, "application/json; charset=utf-8", body, headers)

    def _err(self, status: int, code: str, message: str = "") -> None:
        if not message:
            key = "err." + code
            message = self._t(key) if key in i18n.EN else code
        self._json({"ok": False, "error": code, "message": message}, status)

    def _redirect(self, location: str) -> None:
        self._send(302, "text/plain; charset=utf-8", b"", {"Location": location})

    def _body(self, limit: int = MAX_JSON) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("bad_content_length")
        if length <= 0:
            return {}
        if length > limit:
            raise ValueError("payload_too_large")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("body_must_be_object")
        return data

    def _drain(self) -> None:
        """Read and discard a request body we are not going to parse."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if 0 < length <= MAX_UPLOAD:
            try:
                self.rfile.read(length)
            except Exception:
                pass

    def _static(self, rel: str) -> None:
        rel = rel.lstrip("/") or "index.html"
        target = (STATIC_DIR / rel).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._err(404, "not_found")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        body = target.read_bytes()
        cache = "no-cache" if rel.endswith((".html", ".js", ".css")) else "public, max-age=3600"
        self._send(200, ctype, body, {"Cache-Control": cache})

    def _cookies(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k.strip()] = v.strip()
        return out

    def _is_admin(self) -> bool:
        cookie = self._cookies().get("zf_admin", "")
        expected = store.admin_cookie_value()
        return bool(cookie) and bool(expected) and \
            __import__("hmac").compare_digest(cookie, expected)

    # ---------- GET ----------
    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            path, query = parsed.path, {k: v[0] for k, v in parse_qs(parsed.query).items()}
            self._begin(query)

            if path == "/health":
                rate = rates.snapshot()
                self._json({
                    "status": "ok",
                    "version": VERSION,
                    "uptime_s": round(time.time() - STARTED, 1),
                    "products": len(store.list_products()),
                    "wallet_configured": bool(store.get_settings().get("wallet")),
                    "network": store.get_settings().get("horizon", "mainnet"),
                    "pi_usd": rate["usd"],
                    "rate_source": rate["source"],
                    "rate_live": rate["live"],
                    "features": ["i18n:ko,en,ja,zh,es", "live-rate:okx", "price-mode:pi,usd",
                                 "orders:csv", "notify:telegram,webhook", "settings:form-sync"],
                })
                return

            if path == "/api/i18n":
                self._json(i18n.browser_payload(), extra={
                    "Cache-Control": "public, max-age=3600",
                    "Content-Language": self.lang,
                })
                return

            if path == "/api/rate":
                self._json({"ok": True, "rate": rates.snapshot()}, extra={
                    "Cache-Control": "no-store",
                })
                return

            if path == "/api/store":
                s = public_settings()
                rate = rates.snapshot()
                self._json({
                    "ok": True,
                    "store": s,
                    "rate": rate,
                    "products": [public_product(p, rate["usd"]) for p in
                                 store.list_products(active_only=True)],
                    "setup": {"wallet_configured": bool(s["wallet"])},
                })
                return

            if path == "/api/admin/orders.csv":
                self._orders_csv()
                return

            if re.fullmatch(r"/api/orders/[A-Za-z0-9\-]+", path):
                ref = path.rsplit("/", 1)[-1]
                order = store.get_order_by_ref(ref)
                if not order or query.get("key") != order["order_key"]:
                    self._err(404, "order_not_found")
                    return
                self._json({"ok": True, "order": order_payload(order)})
                return

            if re.fullmatch(r"/download/[A-Za-z0-9_\-]+", path):
                self._download(path.rsplit("/", 1)[-1])
                return

            if path in ("/", "/index.html"):
                self._remember_lang()
                self._static("index.html")
                return
            if path in ("/admin", "/admin/"):
                self._remember_lang()
                self._static("admin.html")
                return
            if path in ("/order", "/order/"):
                self._remember_lang()
                self._static("order.html")
                return
            if path.startswith("/static/"):
                self._static(path[len("/static/"):])
                return
            if path == "/favicon.svg":
                self._static("favicon.svg")
                return
            self._err(404, "not_found")
        except Exception:
            traceback.print_exc()
            self._err(500, "server_error")

    def _orders_csv(self) -> None:
        """Seller-only CSV export of every order (BOM so Excel reads UTF-8)."""
        if not self._is_admin():
            self._err(401, "unauthorized")
            return
        body = ("\ufeff" + store.export_orders_csv()).encode("utf-8")
        self._send(200, "text/csv; charset=utf-8", body, {
            "Content-Disposition": 'attachment; filename="zerofee-orders.csv"',
            "Cache-Control": "no-store",
        })

    def _download(self, token: str) -> None:
        result = store.redeem(token)
        settings = store.get_settings()
        if not result.get("ok"):
            reason = result.get("reason", "unknown")
            page = {"already_used": "used", "expired": "expired"}.get(reason, "unknown")
            title = self._t(f"dl.{page}.title")
            body = (f"<h1>{html.escape(title)}</h1>"
                    f"<p>{html.escape(self._t(f'dl.{page}.body'))}</p>")
            self._send(410, "text/html; charset=utf-8",
                       delivery_page(title, f"<section class='panel'>{body}</section>",
                                     settings, self.lang))
            return

        product = result["product"]
        if product.get("kind") == "link" and product.get("link_url"):
            url = html.escape(product["link_url"])
            body = (
                f"<section class='panel'><h1>{html.escape(self._t('dl.yourDownload'))}</h1>"
                f"<p class='lead'>{html.escape(product['title'])}</p>"
                f"<p>{html.escape(self._t('dl.linkBody'))}</p>"
                f"<a class='btn primary big' href='{url}' rel='noopener'>{url}</a>"
                f"<p class='micro'>{html.escape(self._t('dl.bookmark'))}</p></section>"
            )
            self._send(200, "text/html; charset=utf-8",
                       delivery_page(self._t("dl.yourDownload"), body, settings, self.lang,
                                     switcher=False))
            return

        path = store.product_file(product["id"])
        if not path:
            title = self._t("dl.fileMissing.title")
            body = (f"<section class='panel'><h1>{html.escape(title)}</h1>"
                    f"<p>{html.escape(self._t('dl.fileMissing.body'))}</p></section>")
            self._send(410, "text/html; charset=utf-8",
                       delivery_page(title, body, settings, self.lang))
            return

        payload = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self._send(200, ctype, payload, {
            "Content-Disposition": f'attachment; filename="{path.name.split("__")[-1]}"',
            "Cache-Control": "no-store",
        })

    # ---------- POST / PUT / DELETE ----------
    def do_POST(self) -> None:  # noqa: N802
        self._write("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._write("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._write("DELETE")

    def _write(self, method: str) -> None:
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            self._begin({k: v[0] for k, v in parse_qs(parsed.query).items()})

            if path == "/api/orders" and method == "POST":
                body = self._body()
                self._create_order(body)
                return

            if re.fullmatch(r"/api/orders/[A-Za-z0-9\-]+/verify", path) and method == "POST":
                ref = path.split("/")[3]
                self._verify_order(ref, self._body())
                return

            if path == "/api/admin/login" and method == "POST":
                body = self._body()
                if not store.password_ok(str(body.get("password", ""))):
                    time.sleep(0.6)
                    self._err(401, "bad_password")
                    return
                cookie = store.admin_cookie_value()
                self._json({"ok": True}, extra={
                    "Set-Cookie": f"zf_admin={cookie}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200",
                })
                return

            if path == "/api/admin/logout" and method == "POST":
                self._json({"ok": True}, extra={
                    "Set-Cookie": "zf_admin=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"})
                return

            if not self._is_admin():
                self._drain()
                self._err(401, "unauthorized")
                return

            if path == "/api/admin/overview" and method == "POST":
                rate = rates.snapshot()
                stats = store.stats()
                if rate.get("usd"):
                    # Show revenue at the live rate, not only the fallback setting.
                    stats["revenue_usd"] = store.usd_value(stats.get("revenue_pi", 0), rate["usd"])
                settings = store.get_settings()
                self._json({
                    "ok": True,
                    "rate": rate,
                    "stats": stats,
                    "settings": settings,
                    "products": store.list_products(),
                    "orders": store.list_orders(),
                    "events": store.events(),
                    "env": {
                        "password_set": bool(os.environ.get("ADMIN_PASSWORD")),
                        "notify_configured": notify.is_configured(settings),
                    },
                })
                return

            if path == "/api/admin/products" and method == "POST":
                body = self._body()
                product = store.save_product(body)
                self._json({"ok": True, "product": product})
                return

            m = re.fullmatch(r"/api/admin/products/([A-Za-z0-9\-_]+)/file", path)
            if m and method == "PUT":
                pid = m.group(1)
                if not store.get_product(pid):
                    self._err(404, "product_not_found")
                    return
                filename = self.headers.get("X-Filename") or "product.bin"
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > MAX_UPLOAD:
                    self._err(413, "bad_upload")
                    return
                payload = self.rfile.read(length)
                product = store.save_file(pid, filename, payload)
                self._json({"ok": True, "product": product})
                return

            m = re.fullmatch(r"/api/admin/products/([A-Za-z0-9\-_]+)/delete", path)
            if m and method == "POST":
                store.delete_product(m.group(1))
                self._json({"ok": True})
                return

            m = re.fullmatch(r"/api/admin/orders/([A-Za-z0-9\-_]+)/(approve|reject|verify)", path)
            if m and method == "POST":
                oid, action = m.group(1), m.group(2)
                order = store.get_order_by_id(oid)
                if not order:
                    self._err(404, "order_not_found")
                    return
                if action == "approve":
                    store.mark_paid(oid, order.get("txid") or "manual", "manual-approval")
                    paid = store.get_order_by_id(oid) or order
                    if float(paid.get("amount_pi") or 0) > 0:
                        notify.order_paid_async(paid, store.get_settings(), log_event=store.add_event)
                    self._json({"ok": True, "order": order_payload(paid)})
                elif action == "reject":
                    body = self._body()
                    store.reject(oid, str(body.get("note", "")))
                    self._json({"ok": True})
                else:
                    body = self._body()
                    txid = str(body.get("txid") or order.get("txid") or "")
                    self._json(self._verdict(order, txid))
                return

            if path == "/api/admin/settings" and method == "POST":
                body = self._body()
                values = {k: v for k, v in body.items() if isinstance(v, (str, int, float))}
                self._json({"ok": True, "settings": store.set_settings(values)})
                return

            if path == "/api/admin/notify/test" and method == "POST":
                body = self._body()
                # Test the values currently in the form, even before they are saved.
                settings = dict(store.get_settings())
                for key in ("telegram_token", "telegram_chat", "webhook_url"):
                    if isinstance(body.get(key), str):
                        settings[key] = body[key].strip()
                result = notify.send_test(settings)
                self._json(result, 200 if result.get("ok") else 400)
                return

            self._err(404, "not_found")
        except ValueError as exc:
            code = str(exc)
            self._err(400, code if ("err." + code) in i18n.EN else "bad_request")
        except BrokenPipeError:
            pass
        except Exception:
            traceback.print_exc()
            self._err(500, "server_error")

    # ---------- shop logic ----------
    def _create_order(self, body: Dict[str, Any]) -> None:
        settings = store.get_settings()
        rate = rates.snapshot()
        product = store.get_product(str(body.get("product_id", "")))
        unit = store.price_in_pi(product, rate["usd"]) if product else 0.0
        if product and unit > 0 and not settings.get("wallet"):
            self._err(409, "no_wallet")
            return
        try:
            order = store.create_order(
                str(body.get("product_id", "")),
                str(body.get("contact", "")),
                str(body.get("txid", "")),
                rate["usd"],
            )
        except ValueError as exc:
            self._err(400, str(exc))
            return

        txid = (order.get("txid") or "").strip()
        if txid and settings.get("auto_verify", "on") == "on":
            verdict = self._verdict(order, txid)
            order = store.get_order_by_id(order["id"]) or order
            payload = order_payload(order)
            payload["verification"] = verdict
            self._json({"ok": True, "key": order["order_key"], "order": payload})
            return

        self._json({"ok": True, "key": order["order_key"], "order": order_payload(order)})

    def _verdict(self, order: Dict[str, Any], txid: str) -> Dict[str, Any]:
        settings = store.get_settings()
        if not txid:
            return {"ok": False, "reason": "no_txid"}
        result = pi.verify_payment(
            settings.get("horizon", "mainnet"), txid,
            settings.get("wallet", ""), float(order["amount_pi"]), order["memo"],
        )
        if result.get("ok") and order["status"] != "paid":
            store.mark_paid(order["id"], txid, result.get("reason", "ok"))
            paid = store.get_order_by_id(order["id"]) or order
            if float(paid.get("amount_pi") or 0) > 0:
                notify.order_paid_async(paid, settings, log_event=store.add_event)
        elif not result.get("ok"):
            store.note_attempt(order["id"], txid, result.get("reason") or "unknown")
        return {
            "ok": bool(result.get("ok")),
            "reason": result.get("reason"),
            "amount": result.get("amount"),
            "source": result.get("source"),
            "order": order_payload(store.get_order_by_id(order["id"]) or order),
        }

    def _verify_order(self, ref: str, body: Dict[str, Any]) -> None:
        order = store.get_order_by_ref(ref)
        if not order:
            self._err(404, "order_not_found")
            return
        if body.get("key") != order["order_key"]:
            self._err(403, "forbidden")
            return
        txid = str(body.get("txid") or order.get("txid") or "")
        verdict = self._verdict(order, txid)
        verdict.pop("order", None)
        verdict["key"] = order["order_key"]
        verdict["order"] = order_payload(store.get_order_by_id(order["id"]) or order)
        self._json(verdict)


def main() -> None:
    host = os.environ.get("BIND_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    # The live Pi price refreshes itself every minute in the background; the
    # dashboard's π → USD setting is the fallback when OKX cannot be reached.
    rates.start(lambda: float(store.get_settings().get("pi_usd") or 0))
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    wallet = store.get_settings().get("wallet") or "(not set)"
    print(f"ZeroFee Local Shop {VERSION} on http://{host}:{port} — wallet: {wallet}", flush=True)
    print(f"Pi rate: {rates.snapshot()['usd']} USD ({rates.snapshot()['source']})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
