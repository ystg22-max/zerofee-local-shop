"""ZeroFee Local Shop — HTTP server (standard library only).

Public storefront + buyer flow + seller dashboard. Everything (products, orders,
download tokens) lives in this machine's SQLite file; the only outbound request
is the Pi Horizon lookup that verifies a payment hash.

Routes
    GET  /                               storefront
    GET  /order                          order / payment page
    GET  /admin                          seller dashboard
    GET  /health                         healthcheck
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

from . import pi, store

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
VERSION = "1.0.0"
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


def public_product(p: Dict[str, Any]) -> Dict[str, Any]:
    s = store.get_settings()
    return {
        "id": p["id"],
        "title": p["title"],
        "description": p["description"],
        "price_pi": round(float(p["price_pi"]), 4),
        "price_usd": store.usd_value(p["price_pi"], s.get("pi_usd", "0")),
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
    payload: Dict[str, Any] = {
        "ref": order["ref"],
        "status": order["status"],
        "product": {"id": order["product_id"], "title": order["product_title"]},
        "amount_pi": order["amount_pi"],
        "amount_usd": store.usd_value(order["amount_pi"], s.get("pi_usd", "0")),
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


def delivery_page(title: str, body_html: str, settings: Dict[str, Any]) -> bytes:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><link rel="stylesheet" href="/static/style.css"></head>
<body class="delivery"><main class="shell narrow">
<div class="brand small"><span class="mark">π</span><span>{html.escape(settings.get("store_name", "ZeroFee Local Shop"))}</span></div>
{body_html}
<p class="micro">Powered by ZeroFee Local Shop — self-hosted, no platform fee.</p>
</main></body></html>""".encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "ZeroFeeLocalShop/" + VERSION
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # ---------- plumbing ----------
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        sys_stderr = __import__("sys").stderr
        sys_stderr.write("%s %s %s\n" % (
            time.strftime("%H:%M:%S"), self.command, urlparse(self.path).path))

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
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj: Any, status: int = 200, extra: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        headers.update(extra or {})
        self._send(status, "application/json; charset=utf-8", body, headers)

    def _err(self, status: int, code: str, message: str = "") -> None:
        self._json({"ok": False, "error": code, "message": message or code}, status)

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

            if path == "/health":
                self._json({
                    "status": "ok",
                    "version": VERSION,
                    "uptime_s": round(time.time() - STARTED, 1),
                    "products": len(store.list_products()),
                    "wallet_configured": bool(store.get_settings().get("wallet")),
                    "network": store.get_settings().get("horizon", "mainnet"),
                })
                return

            if path == "/api/store":
                s = public_settings()
                self._json({
                    "ok": True,
                    "store": s,
                    "products": [public_product(p) for p in store.list_products(active_only=True)],
                    "setup": {"wallet_configured": bool(s["wallet"])},
                })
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
                self._static("index.html")
                return
            if path in ("/admin", "/admin/"):
                self._static("admin.html")
                return
            if path in ("/order", "/order/"):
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

    def _download(self, token: str) -> None:
        result = store.redeem(token)
        settings = store.get_settings()
        if not result.get("ok"):
            reason = result.get("reason", "unknown")
            messages = {
                "already_used": ("Link already used",
                                 "<h1>This link has been used</h1><p>Download links work once. "
                                 "Ask the seller for a new one if something went wrong.</p>"),
                "expired": ("Link expired",
                            "<h1>This link has expired</h1><p>The download window has closed. "
                            "Ask the seller to re-issue it.</p>"),
                "unknown": ("Unknown link",
                            "<h1>Link not found</h1><p>Check the address, or contact the seller.</p>"),
            }
            title, body = messages.get(reason, messages["unknown"])
            self._send(410, "text/html; charset=utf-8",
                       delivery_page(title, f"<section class='panel'>{body}</section>", settings))
            return

        product = result["product"]
        if product.get("kind") == "link" and product.get("link_url"):
            url = html.escape(product["link_url"])
            body = (
                "<section class='panel'><h1>Your download</h1>"
                f"<p class='lead'>{html.escape(product['title'])}</p>"
                "<p>Your order is paid. The product is delivered on the creator's page — "
                "open it now; this link will not open twice.</p>"
                f"<a class='btn primary big' href='{url}' rel='noopener'>{url}</a>"
                "<p class='micro'>Bookmark the destination page once it opens.</p></section>"
            )
            self._send(200, "text/html; charset=utf-8", delivery_page("Your download", body, settings))
            return

        path = store.product_file(product["id"])
        if not path:
            self._send(410, "text/html; charset=utf-8", delivery_page(
                "File missing",
                "<section class='panel'><h1>File missing</h1><p>The seller has not attached a "
                "file to this product yet.</p></section>", settings))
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
            path = urlparse(self.path).path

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
                self._json({
                    "ok": True,
                    "stats": store.stats(),
                    "settings": store.get_settings(),
                    "products": store.list_products(),
                    "orders": store.list_orders(),
                    "events": store.events(),
                    "env": {
                        "password_set": bool(os.environ.get("ADMIN_PASSWORD")),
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
                    self._json({"ok": True, "order": order_payload(store.get_order_by_id(oid))})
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

            self._err(404, "not_found")
        except ValueError as exc:
            self._err(400, "bad_request", str(exc))
        except BrokenPipeError:
            pass
        except Exception:
            traceback.print_exc()
            self._err(500, "server_error")

    # ---------- shop logic ----------
    def _create_order(self, body: Dict[str, Any]) -> None:
        settings = store.get_settings()
        product = store.get_product(str(body.get("product_id", "")))
        if product and float(product["price_pi"]) > 0 and not settings.get("wallet"):
            self._err(409, "no_wallet",
                      "This shop has no Pi wallet configured yet, so it cannot take payment.")
            return
        try:
            order = store.create_order(
                str(body.get("product_id", "")),
                str(body.get("contact", "")),
                str(body.get("txid", "")),
            )
        except ValueError as exc:
            code = str(exc)
            self._err(400, code, "This product is not available."
                      if code == "product_unavailable" else code)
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
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    wallet = store.get_settings().get("wallet") or "(not set)"
    print(f"ZeroFee Local Shop {VERSION} on http://{host}:{port} — wallet: {wallet}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
