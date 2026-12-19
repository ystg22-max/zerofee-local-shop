"""Storage and business logic for ZeroFee Local Shop.

SQLite (standard library) keeps every product, order and download token on this
machine. Uploaded files sit next to the database in DATA_DIR/files, so a single
named volume makes the whole shop portable.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

APP_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("DATA_DIR") or (APP_ROOT / "data"))
FILES_DIR = DATA_DIR / "files"
DB_PATH = DATA_DIR / "shop.db"

DEFAULTS: Dict[str, str] = {
    "store_name": "ZeroFee Local Shop",
    "tagline": "Digital goods, paid in Pi. No platform fee, no middleman.",
    "wallet": "",
    "horizon": "mainnet",
    "ttl_hours": "24",
    "pi_usd": "0.0504",
    "currency": "both",
    "auto_verify": "on",
    "pro_url": "https://studiolimai.gumroad.com/l/zerofee-local-shop-pro-pack",
    "support_url": "https://ko-fi.com/studiolimai",
    "studio_url": "https://www.fiverr.com/s/p3lgwDR",
    "operator": "",
    # Optional order notifications (off while empty) — see app/notify.py.
    "telegram_token": "",
    "telegram_chat": "",
    "webhook_url": "",
}
MASKED_WALLET = "G..."  # only used for validation messages
ENV_SEEN = "env_seen:"  # settings prefix: the install-form value last applied


# --------------------------------------------------------------------------
# Connection
# --------------------------------------------------------------------------

def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def init() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                price_pi REAL NOT NULL DEFAULT 0,
                kind TEXT NOT NULL DEFAULT 'file'      -- file | link
                ,
                file_name TEXT,
                file_size INTEGER DEFAULT 0,
                link_url TEXT,
                emoji TEXT DEFAULT '📦',
                accent TEXT DEFAULT 'violet',
                active INTEGER NOT NULL DEFAULT 1,
                demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                sort INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                ref TEXT NOT NULL UNIQUE,
                product_id TEXT NOT NULL,
                product_title TEXT NOT NULL,
                amount_pi REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',  -- pending | paid | rejected
                txid TEXT,
                memo TEXT NOT NULL,
                buyer_contact TEXT,
                order_key TEXT NOT NULL,
                verify_reason TEXT,
                created_at TEXT NOT NULL,
                paid_at TEXT,
                note TEXT
            );
            CREATE TABLE IF NOT EXISTS tokens (
                token TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                product_id TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                max_uses INTEGER NOT NULL DEFAULT 1,
                uses INTEGER NOT NULL DEFAULT 0,
                used_at TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                at TEXT NOT NULL,
                kind TEXT NOT NULL,
                detail TEXT
            );
            """
        )
        for key, value in DEFAULTS.items():
            conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))
        if not conn.execute("PRAGMA table_info(products)").fetchall():
            raise RuntimeError("schema error")
        if not conn.execute("SELECT value FROM settings WHERE key='session_secret'").fetchone():
            conn.execute("INSERT INTO settings(key, value) VALUES ('session_secret', ?)",
                         (secrets.token_hex(32),))
        row = conn.execute("SELECT value FROM settings WHERE key='seeded'").fetchone()
        if not row:
            _seed(conn)
            conn.execute("INSERT INTO settings(key, value) VALUES ('seeded', '1')")
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Add the columns later versions need, in place, without losing data.

    price_mode / price_usd on products let a product be priced in USD and
    converted at the live rate; rate_usd / quote_expires_at on orders keep the
    quote the buyer was given.
    """
    wanted = {
        "products": {
            "price_mode": "TEXT NOT NULL DEFAULT 'pi'",   # pi | usd
            "price_usd": "REAL NOT NULL DEFAULT 0",
        },
        "orders": {
            "rate_usd": "REAL",
            "quote_expires_at": "TEXT",
        },
    }
    for table, columns in wanted.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, decl in columns.items():
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def _env_default(key: str, env_name: str) -> Optional[str]:
    value = os.environ.get(env_name)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _put_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def apply_env_defaults() -> None:
    """The install form (environment) seeds settings without undoing dashboard edits.

    v1.0.0 overwrote the install-time settings on every start, so a change saved
    in the dashboard (store name, wallet, promo links…) silently went back to
    the .env value after a container restart. v1.0.1 remembers, per key, the
    value the install form last sent (``env_seen:<key>``):

      * first start, empty value, or untouched default -> the form value applies
      * the form value did not change                   -> the dashboard value stays
      * the seller edits the form in SoloHost           -> the new value applies
    """
    mapping = {
        "store_name": "STORE_NAME",
        "wallet": "PI_WALLET_ADDRESS",
        "horizon": "PI_HORIZON",
        "ttl_hours": "DOWNLOAD_TTL_HOURS",
        "pi_usd": "PI_PRICE_USD",
        "currency": "CURRENCY_MODE",
        "auto_verify": "AUTO_VERIFY",
        "pro_url": "PRO_PACK_URL",
        "support_url": "SUPPORT_URL",
        "studio_url": "STUDIO_URL",
        "operator": "PI_OPERATOR",
        "telegram_token": "TELEGRAM_BOT_TOKEN",
        "telegram_chat": "TELEGRAM_CHAT_ID",
        "webhook_url": "NOTIFY_WEBHOOK_URL",
    }
    with _connect() as conn:
        for key, env_name in mapping.items():
            value = _env_default(key, env_name)
            if value is None:
                continue
            current = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            seen_row = conn.execute("SELECT value FROM settings WHERE key=?",
                                    (ENV_SEEN + key,)).fetchone()
            seen = seen_row["value"] if seen_row else None
            has_value = bool(current and current["value"])
            untouched = (not has_value) or (current["value"] == DEFAULTS.get(key))
            if seen is None:
                # First start with this database (or an upgrade from 1.0.0).
                # Fill pristine/empty settings; keep anything the dashboard changed.
                if untouched:
                    _put_setting(conn, key, value)
            elif seen != value:
                # The seller edited the install form -> the new form value wins.
                _put_setting(conn, key, value)
            elif not has_value:
                _put_setting(conn, key, value)
            if seen != value:
                _put_setting(conn, ENV_SEEN + key, value)


def _seed(conn: sqlite3.Connection) -> None:
    """A demo catalogue so the shop is useful the moment it starts.

    The three Studio Lim AI entries point at the creator's real public products
    (link products, nothing is copied), plus one local sample file so the
    pay -> token -> download flow can be tried immediately.
    """
    created = iso(now())
    rows = [
        ("sample-download", "Sample download — try the full flow",
         "A free local file. Buy it with zero π, get a one-time download link, "
         "watch it expire after one use. Replace it with your own product.",
         0.0, "file", None, "🎁", "violet", 1, 1),
        ("free-bgm-sample", "Free BGM sample — 2 royalty-free tracks",
         "Studio Lim AI · Lo-Fi + beauty tracks for Reels and Shorts. Free download "
         "on Gumroad; this entry shows how an external product is listed in the shop.",
         0.0, "link", "https://studiolimai.gumroad.com/l/free-bgm-sample", "🎵", "teal", 1, 0),
        ("bgm-pack-01", "BGM Pack Vol.01 — 15 royalty-free tracks",
         "Studio Lim AI · 15 Lo-Fi tracks for Reels, Shorts and TikTok. Delivered "
         "through Gumroad; the link is released after the Pi payment is verified.",
         180.0, "link", "https://studiolimai.gumroad.com/l/bgm-pack-01", "🎧", "amber", 1, 0),
        ("ai-beauty-prompt-pack", "AI Beauty & Product Ad Prompt + Reels Script 50 Pack",
         "Studio Lim AI · 50 prompts and 50 short-form scripts for K-beauty product "
"shots you can shoot with a phone.",
         240.0, "link", "https://studiolimai.gumroad.com/l/ai-beauty-prompt-pack",
         "💄", "rose", 1, 0),
    ]
    for i, row in enumerate(rows):
        pid, title, desc, price, kind, link, emoji, accent, active, demo = row
        conn.execute(
            "INSERT OR IGNORE INTO products(id,title,description,price_pi,kind,file_name,"
            "file_size,link_url,emoji,accent,active,demo,created_at,sort) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, title, desc, price, kind, None, 0, link, emoji, accent, active, demo,
             created, i),
        )
    # the sample file that ships with the demo product
    sample = FILES_DIR / "sample-download.txt"
    if not sample.exists():
        sample.write_text(
            "ZeroFee Local Shop — sample download\n"
            "====================================\n\n"
            "If you are reading this, the whole flow worked: an order was placed,\n"
            "a one-time token was issued, and the file came from this computer.\n\n"
            "This link is now spent. Open it again and the shop will refuse it —\n"
            "that is the point: no sharing the download URL around.\n\n"
            "Replace this file with your own product in the dashboard.\n",
            encoding="utf-8",
        )
    conn.execute(
        "UPDATE products SET file_name='sample-download.txt', file_size=? WHERE id='sample-download'",
        (sample.stat().st_size,),
    )


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------

def get_settings() -> Dict[str, str]:
    with _connect() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {r["key"]: r["value"] for r in rows if not r["key"].startswith(ENV_SEEN)}


def set_settings(values: Dict[str, Any]) -> Dict[str, str]:
    allowed = set(DEFAULTS) | {"tagline"}
    with _connect() as conn:
        for key, value in values.items():
            if key not in allowed:
                continue
            conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (key, str(value)[:400]))
    return get_settings()


def session_secret() -> str:
    with _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key='session_secret'").fetchone()
    return row["value"] if row else ""


def admin_cookie_value() -> str:
    return hmac.new(session_secret().encode(), b"admin-session", hashlib.sha256).hexdigest()


def password_ok(candidate: str) -> bool:
    expected = os.environ.get("ADMIN_PASSWORD") or ""
    if not expected:
        return False
    return hmac.compare_digest(candidate.encode(), expected.encode())


# --------------------------------------------------------------------------
# Products
# --------------------------------------------------------------------------

def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40] or "product"


def list_products(active_only: bool = False) -> List[Dict[str, Any]]:
    q = "SELECT * FROM products"
    if active_only:
        q += " WHERE active=1"
    q += " ORDER BY sort, created_at"
    with _connect() as conn:
        return [dict(r) for r in conn.execute(q).fetchall()]


def get_product(pid: str) -> Optional[Dict[str, Any]]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    return dict(row) if row else None


def save_product(data: Dict[str, Any]) -> Dict[str, Any]:
    pid = (data.get("id") or "").strip() or _slug(data.get("title", "product"))
    title = (data.get("title") or "Untitled product").strip()[:120]
    price = max(0.0, float(data.get("price_pi") or 0))
    mode = "usd" if data.get("price_mode") == "usd" else "pi"
    price_usd = max(0.0, float(data.get("price_usd") or 0))
    if mode == "usd" and price_usd <= 0 and price > 0:
        # Switching to USD without a dollar price yet: keep the same figure.
        price_usd = price
    kind = "link" if data.get("kind") == "link" else "file"
    created = iso(now())
    with _connect() as conn:
        existing = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE products SET title=?, description=?, price_pi=?, kind=?, link_url=?,"
                " emoji=?, accent=?, active=?, price_mode=?, price_usd=? WHERE id=?",
                (title, (data.get("description") or "")[:2000], price, kind,
                 (data.get("link_url") or "").strip()[:500], (data.get("emoji") or "📦")[:8],
                 (data.get("accent") or "violet")[:16], 1 if data.get("active", True) else 0,
                 mode, price_usd, pid),
            )
        else:
            conn.execute(
                "INSERT INTO products(id,title,description,price_pi,kind,file_name,file_size,"
                "link_url,emoji,accent,active,demo,created_at,sort,price_mode,price_usd) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, title, (data.get("description") or "")[:2000], price, kind, None, 0,
                 (data.get("link_url") or "").strip()[:500], (data.get("emoji") or "📦")[:8],
                 (data.get("accent") or "violet")[:16], 1 if data.get("active", True) else 0,
                 0, created, int(data.get("sort") or 0), mode, price_usd),
            )
    return get_product(pid)  # type: ignore[return-value]


def save_file(pid: str, filename: str, payload: bytes) -> Dict[str, Any]:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(filename or "file"))[:120] or "file"
    target = FILES_DIR / f"{pid}__{safe}"
    target.write_bytes(payload)
    with _connect() as conn:
        conn.execute("UPDATE products SET file_name=?, file_size=?, kind='file' WHERE id=?",
                     (target.name, len(payload), pid))
    return get_product(pid)  # type: ignore[return-value]


def delete_product(pid: str) -> None:
    product = get_product(pid)
    if product and product.get("file_name"):
        (FILES_DIR / product["file_name"]).unlink(missing_ok=True)
    with _connect() as conn:
        conn.execute("DELETE FROM products WHERE id=?", (pid,))


def product_file(pid: str) -> Optional[Path]:
    product = get_product(pid)
    if not product or not product.get("file_name"):
        return None
    path = FILES_DIR / product["file_name"]
    return path if path.is_file() else None


# --------------------------------------------------------------------------
# Orders and tokens
# --------------------------------------------------------------------------

def _ref() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "ZF-" + "".join(secrets.choice(alphabet) for _ in range(6))


def usd_value(amount_pi: float, pi_usd: float) -> float:
    return round(float(amount_pi) * float(pi_usd or 0), 2)


def price_in_pi(product: Dict[str, Any], rate_usd: float = 0.0) -> float:
    """What this product costs right now, in π.

    A product priced in USD follows the live rate; one priced in π is fixed.
    """
    if not product:
        return 0.0
    mode = product.get("price_mode") or "pi"
    if mode == "usd":
        usd = float(product.get("price_usd") or 0)
        rate = float(rate_usd or 0)
        if usd <= 0:
            return 0.0
        if rate <= 0:
            # No rate to convert with: fall back to the stored π figure.
            return round(float(product.get("price_pi") or 0), 4)
        return round(usd / rate, 2)
    return round(float(product.get("price_pi") or 0), 4)


def create_order(product_id: str, buyer_contact: str = "", txid: str = "",
                 rate_usd: float = 0.0) -> Dict[str, Any]:
    product = get_product(product_id)
    if not product or not product["active"]:
        raise ValueError("product_unavailable")
    amount = price_in_pi(product, rate_usd)
    ref = _ref()
    while _ref_exists(ref):
        ref = _ref()
    quote_until = iso(now() + timedelta(minutes=15))
    order = {
        "id": secrets.token_hex(8),
        "ref": ref,
        "product_id": product["id"],
        "product_title": product["title"],
        "amount_pi": amount,
        "status": "pending" if amount > 0 else "paid",
        "txid": (txid or "").strip()[:120] or None,
        "memo": ref,
        "buyer_contact": (buyer_contact or "").strip()[:160] or None,
        "order_key": secrets.token_urlsafe(12),
        "created_at": iso(now()),
        "paid_at": iso(now()) if amount <= 0 else None,
        "rate_usd": round(float(rate_usd or 0), 6) or None,
        "quote_expires_at": quote_until,
    }
    with _connect() as conn:
        conn.execute(
            "INSERT INTO orders(id,ref,product_id,product_title,amount_pi,status,txid,memo,"
            "buyer_contact,order_key,created_at,paid_at,rate_usd,quote_expires_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order["id"], order["ref"], order["product_id"], order["product_title"],
             order["amount_pi"], order["status"], order["txid"], order["memo"],
             order["buyer_contact"], order["order_key"], order["created_at"], order["paid_at"],
             order["rate_usd"], order["quote_expires_at"]),
        )
    _event("order_created", f"{ref} {product['title']} {order['amount_pi']}π")
    if order["status"] == "paid":
        issue_token(order["id"])
    return get_order_by_id(order["id"])  # type: ignore[return-value]


def _ref_exists(ref: str) -> bool:
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM orders WHERE ref=?", (ref,)).fetchone() is not None


def get_order_by_id(oid: str) -> Optional[Dict[str, Any]]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    return dict(row) if row else None


def get_order_by_ref(ref: str) -> Optional[Dict[str, Any]]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM orders WHERE ref=?", (ref.upper(),)).fetchone()
    return dict(row) if row else None


def mark_paid(oid: str, txid: str, reason: str = "ok") -> Dict[str, Any]:
    with _connect() as conn:
        conn.execute("UPDATE orders SET status='paid', txid=?, verify_reason=?, paid_at=? "
                     "WHERE id=?", ((txid or "").strip()[:120], reason, iso(now()), oid))
    _event("order_paid", f"{oid} {reason}")
    issue_token(oid)
    return get_order_by_id(oid)  # type: ignore[return-value]


def note_attempt(oid: str, txid: str, reason: str) -> None:
    """Record a transaction hash that did not verify, without changing status."""
    with _connect() as conn:
        conn.execute("UPDATE orders SET txid=?, verify_reason=? WHERE id=?",
                     ((txid or "").strip()[:120], reason[:60], oid))
    _event("verify_failed", f"{oid} {reason}")


def reject(oid: str, note: str = "") -> Dict[str, Any]:
    with _connect() as conn:
        conn.execute("UPDATE orders SET status='rejected', note=? WHERE id=?",
                     (note[:300], oid))
    _event("order_rejected", oid)
    return get_order_by_id(oid)  # type: ignore[return-value]


def issue_token(order_id: str) -> Dict[str, Any]:
    order = get_order_by_id(order_id)
    if not order:
        raise ValueError("no_order")
    settings = get_settings()
    hours = float(settings.get("ttl_hours") or 24)
    token = secrets.token_urlsafe(24)
    created = now()
    expires = created + timedelta(hours=max(0.25, min(720, hours)))
    with _connect() as conn:
        conn.execute(
            "INSERT INTO tokens(token,order_id,product_id,expires_at,max_uses,uses,created_at) "
            "VALUES(?,?,?,?,?,0,?)",
            (token, order_id, order["product_id"], iso(expires), 1, iso(created)),
        )
    _event("token_issued", f"{order['ref']} expires {iso(expires)}")
    return {"token": token, "expires_at": iso(expires), "max_uses": 1}


def token_info(token: str) -> Optional[Dict[str, Any]]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM tokens WHERE token=?", (token,)).fetchone()
    return dict(row) if row else None


def redeem(token: str) -> Dict[str, Any]:
    """Consume one use of a download token."""
    info = token_info(token)
    if not info:
        return {"ok": False, "reason": "unknown"}
    if info["uses"] >= info["max_uses"]:
        return {"ok": False, "reason": "already_used"}
    try:
        expires = datetime.fromisoformat(info["expires_at"])
    except Exception:
        return {"ok": False, "reason": "expired"}
    if expires < now():
        return {"ok": False, "reason": "expired"}
    with _connect() as conn:
        conn.execute("UPDATE tokens SET uses=uses+1, used_at=? WHERE token=?", (iso(now()), token))
    _event("token_redeemed", info["order_id"])
    order = get_order_by_id(info["order_id"]) or {}
    return {"ok": True, "order": order, "product": get_product(info["product_id"]) or {}}


def latest_token(order_id: str) -> Optional[Dict[str, Any]]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM tokens WHERE order_id=? ORDER BY created_at DESC LIMIT 1",
                           (order_id,)).fetchone()
    return dict(row) if row else None


def list_orders(status: str = "", limit: int = 100) -> List[Dict[str, Any]]:
    q = "SELECT * FROM orders"
    params: List[Any] = []
    if status:
        q += " WHERE status=?"
        params.append(status)
    q += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with _connect() as conn:
        return [dict(r) for r in conn.execute(q, params).fetchall()]


def stats() -> Dict[str, Any]:
    with _connect() as conn:
        paid = conn.execute("SELECT COUNT(*) c, COALESCE(SUM(amount_pi),0) s FROM orders "
                            "WHERE status='paid'").fetchone()
        pending = conn.execute("SELECT COUNT(*) c FROM orders WHERE status='pending'").fetchone()
        products = conn.execute("SELECT COUNT(*) c FROM products").fetchone()
        tokens = conn.execute("SELECT COUNT(*) c FROM tokens").fetchone()
        downloads = conn.execute("SELECT COUNT(*) c FROM tokens WHERE uses>0").fetchone()
        recent = [dict(r) for r in conn.execute(
            "SELECT ref, product_title, amount_pi, status, created_at FROM orders "
            "ORDER BY created_at DESC LIMIT 8").fetchall()]
    settings = get_settings()
    return {
        "paid_orders": paid["c"],
        "revenue_pi": round(paid["s"], 4),
        "revenue_usd": usd_value(paid["s"], settings.get("pi_usd", "0")),
        "pending_orders": pending["c"],
        "products": products["c"],
        "tokens": tokens["c"],
        "downloads": downloads["c"],
        "recent": recent,
    }


def _event(kind: str, detail: str = "") -> None:
    with _connect() as conn:
        conn.execute("INSERT INTO events(at, kind, detail) VALUES(?,?,?)",
                     (iso(now()), kind, detail[:300]))


def add_event(kind: str, detail: str = "") -> None:
    """Public alias so other modules (e.g. notifications) can log to Activity."""
    _event(kind, detail)


def _csv_safe(value: Any) -> str:
    """Stop spreadsheet formula injection from buyer-supplied fields."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def export_orders_csv(limit: int = 1000) -> str:
    """Every order as a spreadsheet-friendly CSV (header row first)."""
    import csv
    import io

    settings = get_settings()
    fallback_rate = float(settings.get("pi_usd") or 0)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["ref", "created_at", "status", "product", "amount_pi", "rate_usd",
                     "amount_usd", "txid", "buyer_contact", "paid_at", "verify_reason", "memo"])
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    for r in rows:
        rate = float(r["rate_usd"] or fallback_rate or 0)
        writer.writerow([
            _csv_safe(r["ref"]), r["created_at"] or "", r["status"] or "",
            _csv_safe(r["product_title"]), round(float(r["amount_pi"] or 0), 4),
            round(rate, 6) if rate else "",
            round(usd_value(r["amount_pi"] or 0, rate), 2) if rate else "",
            _csv_safe(r["txid"]), _csv_safe(r["buyer_contact"]), r["paid_at"] or "",
            _csv_safe(r["verify_reason"]), _csv_safe(r["memo"]),
        ])
    return out.getvalue()


def events(limit: int = 40) -> List[Dict[str, Any]]:
    with _connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
