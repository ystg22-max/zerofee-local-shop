"""Pi Network payment helpers: Horizon lookups, QR codes, order memos.

Verification asks Pi's public Horizon API whether a given transaction hash
really sent at least the order amount to the seller's wallet, with the order's
memo. It needs no API key and no account.

Mainnet: https://api.mainnet.minepi.com
Testnet: https://api.testnet.minepi.com

If Horizon is unreachable (offline install, blocked network) the order simply
stays "pending" and the seller can approve it from the dashboard — the shop
never loses an order because a third party was down.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

TIMEOUT = 12

HORIZONS = {
    "mainnet": "https://api.mainnet.minepi.com",
    "testnet": "https://api.testnet.minepi.com",
}


class HorizonError(Exception):
    pass


def _get(url: str) -> Tuple[int, Any]:
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "ZeroFeeLocalShop/1.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception as exc:
        raise HorizonError(f"unreachable: {type(exc).__name__}")


def verify_payment(network: str, txid: str, address: str, min_amount: float,
                   memo: str = "") -> Dict[str, Any]:
    """Check one transaction against an order.

    Returns {ok, reason, amount, from, memo, source:"horizon"}.
    reason is one of: ok, bad_hash, not_found, failed, wrong_destination,
    short_amount, wrong_memo, no_payments, unreachable.
    """
    base = HORIZONS.get(network or "mainnet", HORIZONS["mainnet"])
    txid = (txid or "").strip()
    if len(txid) < 32 or not all(c in "0123456789abcdefABCDEF" for c in txid):
        return {"ok": False, "reason": "bad_hash", "source": "local"}

    try:
        status, tx = _get(f"{base}/transactions/{txid}")
        if status == 404:
            return {"ok": False, "reason": "not_found", "source": "horizon"}
        if status != 200 or not isinstance(tx, dict):
            return {"ok": False, "reason": "not_found", "source": "horizon"}

        if tx.get("successful") is False:
            return {"ok": False, "reason": "failed", "source": "horizon", "memo": tx.get("memo")}

        memo_value = (tx.get("memo") or "").strip()
        if memo and memo_value and memo_value.upper() != memo.upper():
            return {"ok": False, "reason": "wrong_memo", "source": "horizon",
                    "memo": memo_value}

        status_p, payments = _get(f"{base}/transactions/{txid}/payments")
        if status_p != 200 or not isinstance(payments, dict):
            return {"ok": False, "reason": "no_payments", "source": "horizon"}

        received = 0.0
        sender = ""
        destination_hit = False
        for rec in payments.get("_embedded", {}).get("records", []):
            if rec.get("type") not in ("payment", "create_account", "path_payment_strict_send",
                                       "path_payment_strict_receive"):
                continue
            to = rec.get("to") or rec.get("account") or ""
            asset_type = rec.get("asset_type", "native")
            if to == address and asset_type == "native":
                destination_hit = True
                received += float(rec.get("amount") or 0)
                sender = rec.get("from") or sender

        if not destination_hit:
            return {"ok": False, "reason": "wrong_destination", "source": "horizon"}
        if received + 1e-9 < float(min_amount):
            return {"ok": False, "reason": "short_amount", "source": "horizon",
                    "amount": round(received, 7)}

        return {"ok": True, "reason": "ok", "amount": round(received, 7),
                "from": sender, "memo": memo_value, "source": "horizon"}
    except HorizonError:
        return {"ok": False, "reason": "unreachable", "source": "horizon"}


def qr_svg(text: str, size: int = 180) -> str:
    """A QR code as inline SVG (no external service, no image files)."""
    try:
        import qrcode
        import qrcode.image.svg

        img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage,
                          box_size=10, border=2)
        buf = io.BytesIO()
        img.save(buf)
        svg = buf.getvalue().decode("utf-8")
        svg = svg.replace("15mm", f"{size}px")
        if "width=" in svg:
            svg = svg.replace('width="15mm"', f'width="{size}"').replace('height="15mm"', f'height="{size}"')
        return svg
    except Exception:
        return ""


def explorer_url(network: str, txid: str) -> str:
    if network == "testnet":
        return f"https://blockexplorer.minepi.com/testnet/transactions/{txid}"
    return f"https://blockexplorer.minepi.com/transactions/{txid}"
