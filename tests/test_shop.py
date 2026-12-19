"""Tests for ZeroFee Local Shop: catalogue, orders, tokens, Pi verification.

Run:  python3 tests/test_shop.py
Uses a throwaway DATA_DIR, so your real shop data is never touched.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="zfshop-test-")
os.environ["DATA_DIR"] = TMP
os.environ.setdefault("ADMIN_PASSWORD", "test-password")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import pi, store  # noqa: E402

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


def test_catalogue():
    print("catalogue")
    products = store.list_products()
    check("demo catalogue seeded", len(products), 4)
    ids = {p["id"] for p in products}
    truthy("sample product exists", "sample-download" in ids)
    truthy("studio products present", {"free-bgm-sample", "bgm-pack-01"} <= ids)
    sample = store.get_product("sample-download")
    truthy("sample file attached", bool(sample and sample["file_name"]))
    truthy("sample file readable", store.product_file("sample-download") is not None)

    created = store.save_product({"title": "My ebook", "price_pi": 25, "description": "x"})
    check("slug id", created["id"], "my-ebook")
    check("price stored", float(created["price_pi"]), 25.0)
    updated = store.save_product({"id": "my-ebook", "title": "My ebook v2", "price_pi": 30})
    check("update keeps id", updated["id"], "my-ebook")
    check("update changes price", float(updated["price_pi"]), 30.0)
    store.delete_product("my-ebook")
    check("delete removes", store.get_product("my-ebook"), None)


def test_free_order():
    print("free order -> instant token -> one-time download")
    order = store.create_order("sample-download", "buyer@example.com")
    check("free order is paid", order["status"], "paid")
    token = store.latest_token(order["id"])
    truthy("token issued", bool(token))
    first = store.redeem(token["token"])
    truthy("first redeem works", first.get("ok") is True, first)
    second = store.redeem(token["token"])
    check("second redeem refused", second.get("reason"), "already_used")


def test_paid_order_and_manual_approval():
    print("paid order -> manual approval -> token")
    order = store.create_order("bgm-pack-01")
    check("paid order is pending", order["status"], "pending")
    check("memo equals ref", order["memo"], order["ref"])
    truthy("amount matches product", abs(order["amount_pi"] - 180.0) < 1e-9)
    check("no token before payment", store.latest_token(order["id"]), None)

    store.mark_paid(order["id"], "manual", "manual-approval")
    paid = store.get_order_by_id(order["id"])
    check("approved order is paid", paid["status"], "paid")
    truthy("token after approval", store.latest_token(order["id"]) is not None)
    check("stats count it", store.stats()["paid_orders"] >= 1, True)


def test_expiry():
    print("token expiry")
    order = store.create_order("sample-download")
    token = store.latest_token(order["id"])
    with store._connect() as conn:  # noqa: SLF001 - test-only SQL
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(microsecond=0).isoformat()
        conn.execute("UPDATE tokens SET expires_at=? WHERE token=?", (past, token["token"]))
    check("expired token refused", store.redeem(token["token"]).get("reason"), "expired")


def test_settings():
    print("settings (install form -> shop)")
    store.set_settings({"wallet": "GABCDEF1234567890", "ttl_hours": "6", "pi_usd": "0.05"})
    s = store.get_settings()
    check("wallet saved", s["wallet"], "GABCDEF1234567890")
    check("ttl saved", s["ttl_hours"], "6")
    check("usd conversion", store.usd_value(100, s["pi_usd"]), 5.0)
    ignored = store.set_settings({"session_secret": "nope"})
    truthy("secret cannot be overwritten from the dashboard",
           ignored["session_secret"] != "nope")


def test_pi_verification_offline_safety():
    print("Pi verification guards")
    bad = pi.verify_payment("mainnet", "not-a-hash", "GABC", 10)
    check("rejects a bad hash without a request", bad["reason"], "bad_hash")
    truthy("qr renders", len(pi.qr_svg("GABCDEF1234567890")) > 200)
    url = pi.explorer_url("mainnet", "abc123")
    truthy("explorer url", url.startswith("https://blockexplorer.minepi.com/"))


def test_install_form_and_dashboard_coexist():
    print("install form (env) and dashboard edits coexist (v1.0.1)")
    os.environ["STORE_NAME"] = "Form Shop v1"
    os.environ["PRO_PACK_URL"] = "https://example.com/pro-v1"
    try:
        store.apply_env_defaults()
        s = store.get_settings()
        check("first start applies the form name", s["store_name"], "Form Shop v1")
        check("first start applies the form link", s["pro_url"], "https://example.com/pro-v1")

        store.set_settings({"store_name": "Dashboard Shop", "pro_url": "https://example.com/dash"})
        store.apply_env_defaults()  # simulated container restart with the same .env
        s = store.get_settings()
        check("restart keeps the dashboard name", s["store_name"], "Dashboard Shop")
        check("restart keeps the dashboard link", s["pro_url"], "https://example.com/dash")

        os.environ["STORE_NAME"] = "Form Shop v2"  # seller edits the install form
        store.apply_env_defaults()
        s = store.get_settings()
        check("a changed install-form value is applied", s["store_name"], "Form Shop v2")
        check("an unchanged form field leaves the link alone", s["pro_url"], "https://example.com/dash")
        check("bookkeeping keys stay hidden", [k for k in s if k.startswith("env_seen:")], [])
    finally:
        os.environ.pop("STORE_NAME", None)
        os.environ.pop("PRO_PACK_URL", None)


def test_orders_csv_export():
    print("orders CSV export (v1.0.1)")
    order = store.create_order("bgm-pack-01", '=HYPERLINK("http://evil")')
    store.mark_paid(order["id"], "c" * 64, "ok")
    lines = store.export_orders_csv().strip().splitlines()
    check("header columns", lines[0].split(",")[:6],
          ["ref", "created_at", "status", "product", "amount_pi", "rate_usd"])
    mine = [ln for ln in lines if order["ref"] in ln]
    check("the order is exported once", len(mine), 1)
    row = mine[0]
    truthy("amount is exported", ",180.0," in row, row)
    truthy("paid status is exported", ",paid," in row, row)
    truthy("spreadsheet formula is neutralised", "'=HYPERLINK" in row, row)
    expected_usd = round(180 * float(store.get_settings()["pi_usd"]), 2)
    truthy("market value is included", f",{expected_usd}," in row, row)


def test_admin_password():
    print("admin password")
    truthy("correct password accepted", store.password_ok("test-password"))
    truthy("wrong password rejected", not store.password_ok("test-passwerd"))
    truthy("empty password rejected", not store.password_ok(""))
    truthy("cookie value stable", store.admin_cookie_value() == store.admin_cookie_value())
    truthy("cookie is long", len(store.admin_cookie_value()) >= 64)


def main():
    for fn in (test_catalogue, test_free_order, test_paid_order_and_manual_approval,
               test_expiry, test_settings, test_pi_verification_offline_safety,
               test_admin_password, test_install_form_and_dashboard_coexist,
               test_orders_csv_export):
        fn()
    print()
    if failures:
        print(f"FAILED {len(failures)}")
        for f in failures:
            print(" -", f)
        return 1
    print(f"ALL TESTS PASSED (data dir {TMP})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
