"""Order notifications for ZeroFee Local Shop (optional, off by default).

Two channels, both plain HTTPS POSTs sent from this machine and both silent
until the seller configures them (dashboard → Settings, or the install form):

  * Telegram — ``TELEGRAM_BOT_TOKEN`` + ``TELEGRAM_CHAT_ID`` (Bot API sendMessage)
  * Webhook  — ``NOTIFY_WEBHOOK_URL``: a JSON POST that suits Slack incoming
    webhooks, Zapier / Make / n8n and your own endpoint.

A paid order triggers one message through every configured channel in a
background thread, so a slow or broken endpoint never delays the buyer's
download link. Failures are written to the activity log — never the token.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

TIMEOUT = 6.0
TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"


def _setting(settings: Dict[str, Any], key: str) -> str:
    return str(settings.get(key) or "").strip()


def telegram_configured(settings: Dict[str, Any]) -> bool:
    return bool(_setting(settings, "telegram_token") and _setting(settings, "telegram_chat"))


def webhook_configured(settings: Dict[str, Any]) -> bool:
    url = _setting(settings, "webhook_url")
    return url.startswith("https://") or url.startswith("http://")


def is_configured(settings: Dict[str, Any]) -> bool:
    return telegram_configured(settings) or webhook_configured(settings)


def order_text(order: Dict[str, Any], settings: Dict[str, Any]) -> str:
    amount = float(order.get("amount_pi") or 0)
    rate = float(order.get("rate_usd") or settings.get("pi_usd") or 0)
    usd = round(amount * rate, 2) if rate else 0
    lines = [
        f"💸 Paid order · {settings.get('store_name') or 'ZeroFee Local Shop'}",
        f"{order.get('ref', '')} — {order.get('product_title', '')}",
        f"{amount:g} π" + (f" (≈ ${usd:.2f})" if usd else ""),
    ]
    if order.get("txid"):
        lines.append(f"TXID: {order['txid']}")
    if order.get("buyer_contact"):
        lines.append(f"Buyer: {order['buyer_contact']}")
    when = order.get("paid_at") or order.get("created_at")
    if when:
        lines.append(f"At: {when}")
    return "\n".join(lines)


def build_payloads(order: Dict[str, Any],
                   settings: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """(url, json-body) pairs for every configured channel — pure, easy to test."""
    text = order_text(order, settings)
    out: List[Tuple[str, Dict[str, Any]]] = []
    if telegram_configured(settings):
        out.append((TELEGRAM_API.format(token=_setting(settings, "telegram_token")),
                    {"chat_id": _setting(settings, "telegram_chat"), "text": text,
                     "disable_web_page_preview": True}))
    if webhook_configured(settings):
        amount = float(order.get("amount_pi") or 0)
        rate = float(order.get("rate_usd") or settings.get("pi_usd") or 0)
        out.append((_setting(settings, "webhook_url"), {
            "event": "order_paid",
            "store": settings.get("store_name") or "ZeroFee Local Shop",
            "ref": order.get("ref"),
            "product": order.get("product_title"),
            "amount_pi": amount,
            "rate_usd": round(rate, 6) or None,
            "amount_usd": round(amount * rate, 2) if rate else None,
            "txid": order.get("txid"),
            "buyer_contact": order.get("buyer_contact"),
            "paid_at": order.get("paid_at") or order.get("created_at"),
            "text": text,
        }))
    return out


def _post_json(url: str, payload: Dict[str, Any],
               timeout: float = TIMEOUT) -> Tuple[bool, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "ZeroFeeLocalShop/1.1 (+self-hosted shop)",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ok = 200 <= resp.status < 300
            if ok:
                return True, "ok"
            body = resp.read(200).decode("utf-8", "replace")
            return False, f"http {resp.status}: {body[:140]}"
    except urllib.error.HTTPError as exc:
        body = exc.read(200).decode("utf-8", "replace")
        return False, f"http {exc.code}: {body[:140]}"
    except Exception as exc:  # noqa: BLE001 - network errors are reported, not raised
        return False, f"{type(exc).__name__}: {exc}"[:160]


def _channel_name(url: str) -> str:
    return "telegram" if "api.telegram.org" in url else "webhook"


def _send_all(payloads: List[Tuple[str, Dict[str, Any]]]) -> Dict[str, Any]:
    results = []
    for url, payload in payloads:
        ok, detail = _post_json(url, payload)
        # Never echo the URL back: a Telegram URL contains the bot token.
        results.append({"channel": _channel_name(url), "ok": ok, "detail": detail})
    return {"ok": bool(results) and all(r["ok"] for r in results), "results": results}


def send_test(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Send a test message now (used by the dashboard button)."""
    payloads = build_payloads({
        "ref": "ZF-TEST", "product_title": "Test notification",
        "amount_pi": 0, "txid": None, "buyer_contact": None,
        "paid_at": None, "created_at": None,
    }, settings)
    if not payloads:
        return {"ok": False, "reason": "not_configured", "results": []}
    out = _send_all(payloads)
    out["channels"] = [r["channel"] for r in out["results"]]
    return out


def order_paid_async(order: Dict[str, Any], settings: Dict[str, Any],
                     log_event: Optional[Callable[[str, str], None]] = None) -> None:
    """Notify in the background after a paid order; never blocks the response."""
    payloads = build_payloads(order, settings)
    if not payloads:
        return

    def run() -> None:
        out = _send_all(payloads)
        if log_event is None:
            return
        try:
            if out["ok"]:
                channels = ",".join(r["channel"] for r in out["results"])
                log_event("notified", f"{order.get('ref', '')} {channels}")
            else:
                bad = "; ".join(f"{r['channel']} {r['detail']}"
                                for r in out["results"] if not r["ok"])
                log_event("notify_failed", f"{order.get('ref', '')} {bad}"[:280])
        except Exception:  # noqa: BLE001 - logging must never crash the thread
            pass

    threading.Thread(target=run, name="zf-notify", daemon=True).start()
