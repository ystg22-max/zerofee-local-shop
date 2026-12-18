"""Tests for live Pi pricing: OKX rate cache, USD-priced products, order quotes.

Run:  python3 tests/test_rates.py

The OKX call itself is exercised when the network allows it; everything else
(cache, fallback, conversion, quote snapshot) is checked offline.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="zfshop-rate-"))
os.environ.setdefault("ADMIN_PASSWORD", "test-password")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import rates, store  # noqa: E402

store.init()
store.apply_env_defaults()

failures: list[str] = []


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


def reset_state(price=None, age=0.0):
    with rates._lock:  # noqa: SLF001 - test-only cache inspection
        rates._state.update({  # noqa: SLF001
            "usd": price, "at": (time.time() - age) if price else 0.0,
            "checked_at": None, "error": None, "fetches": 1,
        })


def test_conversion():
    print("π conversion")
    fixed = {"price_mode": "pi", "price_pi": 180.0, "price_usd": 0}
    check("fixed π stays put", store.price_in_pi(fixed, 0.05), 180.0)
    check("fixed π ignores the rate", store.price_in_pi(fixed, 1.0), 180.0)

    usd = {"price_mode": "usd", "price_pi": 0, "price_usd": 10.0}
    check("$10 at 0.05 is 200 π", store.price_in_pi(usd, 0.05), 200.0)
    check("$10 at 0.05077 rounds to π", store.price_in_pi(usd, 0.05077), 196.97)
    check("rate doubles, π halves", store.price_in_pi(usd, 0.10), 100.0)
    check("no rate falls back to the stored π", store.price_in_pi(
        {"price_mode": "usd", "price_pi": 180.0, "price_usd": 10.0}, 0.0), 180.0)
    check("free stays free", store.price_in_pi({"price_mode": "pi", "price_pi": 0}, 0.05), 0.0)
    check("no product", store.price_in_pi(None, 0.05), 0.0)

    check("rates helper agrees", rates.price_in_pi("usd", 0, 10.0, 0.05), 200.0)
    check("rates helper fixed", rates.price_in_pi("pi", 180, 0, 0.05), 180.0)


def test_snapshot_fallback():
    print("rate cache and fallback")
    rates._fallback = lambda: 0.0504  # noqa: SLF001 - injected settings provider
    reset_state(None)
    snap = rates.snapshot()
    check("no OKX data -> fallback price", snap["usd"], 0.0504)
    check("no OKX data -> not live", snap["live"], False)
    check("no OKX data -> source", snap["source"], "fallback")
    check("quote window is 15 minutes", snap["quote_minutes"], 15)

    reset_state(0.05077, age=5)
    snap = rates.snapshot()
    check("fresh OKX price is live", snap["live"], True)
    check("fresh OKX price is used", snap["usd"], 0.05077)
    check("source says okx", snap["source"], "okx")

    reset_state(0.05077, age=120)
    snap = rates.snapshot()
    check("an old price is not claimed live", snap["live"], False)
    check("but it is still used briefly", snap["usd"], 0.05077)
    check("source says cached", snap["source"], "okx-cached")

    reset_state(0.05077, age=rates.STALE_SECONDS + 5)
    snap = rates.snapshot()
    check("a very old price falls back", snap["usd"], 0.0504)
    check("and is marked fallback", snap["source"], "fallback")


def test_live_fetch():
    print("OKX ticker (skipped when the network is unavailable)")
    try:
        price = rates.fetch_okx(timeout=6)
    except Exception as exc:  # noqa: BLE001 - offline is a valid environment
        print(f"  ..  skipped: {type(exc).__name__}")
        return
    truthy("OKX returned a positive price", bool(price and price > 0), str(price))
    print(f"  ..  live PI-USDT = {price}")


def test_usd_product_order():
    print("USD-priced product -> π quote -> snapshot")
    product = store.save_product({
        "id": "usd-test", "title": "USD priced item", "price_mode": "usd",
        "price_usd": 10, "price_pi": 0, "kind": "file", "active": True,
    })
    check("mode stored", product["price_mode"], "usd")
    check("dollar price stored", float(product["price_usd"]), 10.0)

    store.set_settings({"wallet": "GABCDEF1234567890"})
    order = store.create_order("usd-test", "", "", 0.05)
    check("order snapshots the π amount", order["amount_pi"], 200.0)
    check("order keeps the rate", float(order["rate_usd"]), 0.05)
    truthy("order is pending (needs payment)", order["status"] == "pending")

    quote = datetime.fromisoformat(order["quote_expires_at"].replace("Z", "+00:00"))
    minutes = (quote - datetime.now(timezone.utc)).total_seconds() / 60
    truthy("quote is ~15 minutes out", 13.5 <= minutes <= 15.5, f"{minutes:.1f} min")

    # A new order at a different rate gets a new amount, while the first one
    # keeps the amount the buyer was told to send.
    later = store.create_order("usd-test", "", "", 0.10)
    check("new order follows the new rate", later["amount_pi"], 100.0)
    check("the first order did not move", store.get_order_by_id(order["id"])["amount_pi"], 200.0)

    # Fixed-π products are untouched by the rate.
    fixed = store.create_order("bgm-pack-01", "", "", 0.10)
    check("fixed π order", fixed["amount_pi"], 180.0)

    free = store.save_product({"id": "usd-free", "title": "Free usd", "price_mode": "usd",
                               "price_usd": 0, "price_pi": 0})
    check("a $0 product is free", store.price_in_pi(free, 0.05), 0.0)

    # Old databases get the new columns on start.
    with store._connect() as conn:  # noqa: SLF001 - test-only schema check
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(products)")}
        order_cols = {r["name"] for r in conn.execute("PRAGMA table_info(orders)")}
    truthy("products.price_mode exists", "price_mode" in cols, str(cols))
    truthy("products.price_usd exists", "price_usd" in cols, str(cols))
    truthy("orders.rate_usd exists", "rate_usd" in order_cols, str(order_cols))
    truthy("orders.quote_expires_at exists", "quote_expires_at" in order_cols, str(order_cols))


def test_old_database_upgrade():
    """A shop that already sold something must keep its data when it updates."""
    print("upgrading an existing database")
    import sqlite3
    old = Path(tempfile.mkdtemp(prefix="zfshop-old-")) / "shop.db"
    conn = sqlite3.connect(old)
    conn.executescript("""
        CREATE TABLE products (id TEXT PRIMARY KEY, title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '', price_pi REAL NOT NULL DEFAULT 0,
            kind TEXT NOT NULL DEFAULT 'file', file_name TEXT, file_size INTEGER DEFAULT 0,
            link_url TEXT, emoji TEXT DEFAULT '📦', accent TEXT DEFAULT 'violet',
            active INTEGER NOT NULL DEFAULT 1, demo INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL, sort INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE orders (id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE,
            product_id TEXT NOT NULL, product_title TEXT NOT NULL,
            amount_pi REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending', txid TEXT,
            memo TEXT NOT NULL, buyer_contact TEXT, order_key TEXT NOT NULL,
            verify_reason TEXT, created_at TEXT NOT NULL, paid_at TEXT, note TEXT);
        INSERT INTO products(id,title,price_pi,kind,created_at) VALUES('old','Old product',50,'file','2026-12-01T00:00:00+00:00');
        INSERT INTO orders(id,ref,product_id,product_title,amount_pi,status,memo,order_key,created_at)
            VALUES('o1','ZF-OLD111','old','Old product',50,'paid','ZF-OLD111','k','2026-12-01T00:00:00+00:00');
    """)
    conn.commit()
    conn.row_factory = sqlite3.Row
    store._migrate(conn)  # noqa: SLF001 - the upgrade path itself
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(products)")}
    ocols = {r["name"] for r in conn.execute("PRAGMA table_info(orders)")}
    truthy("products gained price_mode", "price_mode" in cols, str(cols))
    truthy("orders gained rate_usd", "rate_usd" in ocols, str(ocols))
    row = conn.execute("SELECT * FROM products WHERE id='old'").fetchone()
    check("the old row is still there", row["title"], "Old product")
    check("old products default to fixed π", row["price_mode"], "pi")
    check("old orders are untouched", conn.execute(
        "SELECT amount_pi FROM orders WHERE id='o1'").fetchone()["amount_pi"], 50.0)
    store._migrate(conn)  # noqa: SLF001 - running twice must be harmless
    check("migrating twice is safe", len(
        {r["name"] for r in conn.execute("PRAGMA table_info(products)")}), len(cols))
    conn.close()


def main() -> int:
    for fn in (test_conversion, test_snapshot_fallback, test_live_fetch,
               test_usd_product_order, test_old_database_upgrade):
        fn()
    print()
    if failures:
        print(f"FAILED {len(failures)}")
        for f in failures:
            print(" -", f)
        return 1
    print("ALL RATE TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
