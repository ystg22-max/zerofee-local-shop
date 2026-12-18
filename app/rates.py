"""Live Pi price for ZeroFee Local Shop.

The shop can price a product in π (fixed) or in USD, converting to π at the
current market rate. The rate comes from OKX's public ticker
(https://www.okx.com/api/v5/market/ticker?instId=PI-USDT) and is cached for 60
seconds, so a busy storefront never waits on the network:

  * a daemon thread refreshes the cache every minute,
  * ``snapshot()`` only reads the cache and never blocks a request,
  * when OKX cannot be reached the rate falls back to the PI_PRICE_USD setting,
    and the shop keeps selling — it just says the price is not live.

Every order snapshots the rate it was quoted at together with a 15 minute quote
window, so the π amount a buyer is told to send never moves under them.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

OKX_URL = "https://www.okx.com/api/v5/market/ticker?instId=PI-USDT"
CACHE_SECONDS = 60          # a price younger than this counts as live
STALE_SECONDS = 300         # older than this, stop using the last OKX price
QUOTE_MINUTES = 15          # how long an order's π quote stays fixed
TIMEOUT = 5.0

_lock = threading.Lock()
_state: Dict[str, Any] = {
    "usd": None,          # last good OKX price
    "at": 0.0,            # when it arrived (epoch seconds)
    "checked_at": None,   # ISO of that moment
    "error": None,        # last failure, for /health
    "fetches": 0,
}
_thread: Optional[threading.Thread] = None
_fallback: Callable[[], float] = lambda: 0.0


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).replace(microsecond=0).isoformat()


def fetch_okx(timeout: float = TIMEOUT) -> Optional[float]:
    """One call to OKX. Returns the last traded price in USD (USDT ≈ USD)."""
    req = urllib.request.Request(OKX_URL, headers={
        "Accept": "application/json",
        "User-Agent": "ZeroFeeLocalShop/1.1 (+self-hosted shop)",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if str(data.get("code")) != "0":
        raise ValueError(f"okx code {data.get('code')}")
    rows = data.get("data") or []
    if not rows:
        raise ValueError("okx returned no rows")
    last = float(rows[0].get("last") or 0)
    if not last > 0:
        raise ValueError("okx price was not positive")
    return last


def refresh(timeout: float = TIMEOUT) -> Dict[str, Any]:
    """Fetch now and update the cache (used by the thread and by tests)."""
    try:
        price = fetch_okx(timeout)
        now_ = time.time()
        with _lock:
            _state.update({"usd": price, "at": now_, "checked_at": _iso(now_),
                           "error": None, "fetches": _state["fetches"] + 1})
    except Exception as exc:  # noqa: BLE001 - any failure means "not live"
        with _lock:
            _state["error"] = f"{type(exc).__name__}: {exc}"[:160]
    return snapshot()


def snapshot() -> Dict[str, Any]:
    """The rate to use right now. Never makes a network call."""
    with _lock:
        price = _state["usd"]
        at = _state["at"]
        checked_at = _state["checked_at"]
        error = _state["error"]
    fallback = 0.0
    try:
        fallback = float(_fallback() or 0)
    except Exception:  # noqa: BLE001 - a broken setting must not break selling
        fallback = 0.0

    age = (time.time() - at) if at else None
    if price and age is not None and age <= STALE_SECONDS:
        live = age <= CACHE_SECONDS
        return {
            "usd": round(float(price), 6),
            "source": "okx" if live else "okx-cached",
            "live": live,
            "age_s": int(age),
            "checked_at": checked_at,
            "fallback_usd": round(fallback, 6),
            "error": error,
            "quote_minutes": QUOTE_MINUTES,
            "cache_seconds": CACHE_SECONDS,
        }
    return {
        "usd": round(fallback, 6),
        "source": "fallback",
        "live": False,
        "age_s": None if age is None else int(age),
        "checked_at": checked_at,
        "fallback_usd": round(fallback, 6),
        "error": error or "no live price yet",
        "quote_minutes": QUOTE_MINUTES,
        "cache_seconds": CACHE_SECONDS,
    }


def _loop() -> None:
    while True:
        refresh()
        time.sleep(CACHE_SECONDS)


def start(fallback_provider: Callable[[], float]) -> None:
    """Begin refreshing in the background (idempotent)."""
    global _thread, _fallback
    _fallback = fallback_provider
    if _thread and _thread.is_alive():
        return
    _thread = threading.Thread(target=_loop, name="pi-rate", daemon=True)
    _thread.start()


def price_in_pi(price_mode: str, price_pi: float, price_usd: float,
                rate_usd: float) -> float:
    """What a buyer pays for one unit, in π.

    ``usd`` products follow the market: the dollar price stays put and the π
    amount moves with the rate. ``pi`` products are the fixed classic price.
    """
    if (price_mode or "pi") == "usd":
        usd = float(price_usd or 0)
        rate = float(rate_usd or 0)
        if usd <= 0:
            return 0.0
        if rate <= 0:
            return round(float(price_pi or 0), 4)
        return round(usd / rate, 2)
    return round(float(price_pi or 0), 4)
