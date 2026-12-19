"""Tests for order notifications (v1.0.1): Telegram payload + webhook POST.

Run:  python3 tests/test_notify.py

No real network: a throwaway local HTTP server stands in for the endpoint, so
the tests prove the JSON that leaves this machine without calling anyone.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="zfshop-notify-"))
os.environ.setdefault("ADMIN_PASSWORD", "test-password")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import notify  # noqa: E402

failures: list[str] = []

ORDER = {
    "ref": "ZF-ABC123", "product_title": "BGM Pack", "amount_pi": 180.0,
    "rate_usd": 0.05, "txid": "f" * 64, "buyer_contact": "buyer@example.com",
    "paid_at": "2026-12-19T00:00:00+00:00", "created_at": "2026-12-19T00:00:00+00:00",
}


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


def test_payloads():
    print("notification payloads")
    check("off by default", notify.build_payloads(ORDER, {"store_name": "S"}), [])
    check("nothing configured", notify.is_configured({}), False)

    tg = notify.build_payloads(ORDER, {"store_name": "Test Shop",
                                       "telegram_token": "123:abc", "telegram_chat": "-100999"})
    check("one Telegram request", len(tg), 1)
    url, body = tg[0]
    check("Telegram Bot API url", url, "https://api.telegram.org/bot123:abc/sendMessage")
    check("Telegram chat", body["chat_id"], "-100999")
    text = body["text"]
    truthy("message names the order", "ZF-ABC123" in text and "BGM Pack" in text, text)
    truthy("message shows π and USD", "180 π" in text and "$9.00" in text, text)
    truthy("message carries the TXID", "f" * 64 in text, text)

    wh = notify.build_payloads(ORDER, {"store_name": "Test Shop",
                                       "webhook_url": "http://127.0.0.1:9/hook"})
    check("one webhook request", len(wh), 1)
    _, wbody = wh[0]
    check("webhook event", wbody["event"], "order_paid")
    check("webhook amount π", wbody["amount_pi"], 180.0)
    check("webhook amount USD", wbody["amount_usd"], 9.0)
    check("webhook ref", wbody["ref"], "ZF-ABC123")
    truthy("webhook carries text for Slack-style hooks", "ZF-ABC123" in wbody.get("text", ""), wbody)

    both = notify.build_payloads(ORDER, {"telegram_token": "t", "telegram_chat": "c",
                                         "webhook_url": "https://example.com/h"})
    check("both channels fire", len(both), 2)
    truthy("Telegram first", both[0][0].startswith("https://api.telegram.org/"))
    check("webhook second", both[1][0], "https://example.com/h")


def test_delivery():
    print("delivery (local mock endpoint)")
    received: list = []

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            received.append((self.path, json.loads(self.rfile.read(n).decode("utf-8"))))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *args):  # noqa: D401 - quiet test server
            pass

    srv = HTTPServer(("127.0.0.1", 0), Hook)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        settings = {"store_name": "Notify Test", "webhook_url": f"http://127.0.0.1:{port}/hook"}

        out = notify.send_test(settings)
        check("test notification succeeds", out["ok"], True)
        check("test names the channel", out.get("channels"), ["webhook"])
        truthy("mock received the POST", len(received) == 1 and received[0][0] == "/hook", str(received))
        check("test payload is marked as a test", received[0][1]["ref"], "ZF-TEST")

        events: list = []
        notify.order_paid_async(ORDER, settings, log_event=lambda k, d: events.append((k, d)))
        for _ in range(50):
            if events:
                break
            time.sleep(0.05)
        truthy("paid order sent a notification", len(received) == 2, str(received))
        check("background log records the success", events[0][0] if events else None, "notified")
        truthy("log line has no secret", "127.0.0.1" not in (events[0][1] if events else ""), str(events))

        none = notify.send_test({"store_name": "Notify Test"})
        check("test without a channel is refused", none.get("reason"), "not_configured")

        broke = notify.send_test({"webhook_url": "http://127.0.0.1:1/nope"})
        check("a dead endpoint reports failure", broke["ok"], False)
        truthy("failure explains itself", bool(broke["results"][0]["detail"]), str(broke))
        truthy("failure does not leak the URL path", "nope" not in broke["results"][0]["detail"], str(broke))
    finally:
        srv.shutdown()
        srv.server_close()


def main() -> int:
    test_payloads()
    test_delivery()
    print()
    if failures:
        print(f"FAILED {len(failures)}")
        for f in failures:
            print(" -", f)
        return 1
    print("ALL NOTIFY TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
