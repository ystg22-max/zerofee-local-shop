# ZeroFee Local Shop

A digital shop that runs on your own computer, sells your files for **Pi**, and
takes **0% platform fee**. No Gumroad, no marketplace, no middleman: the buyer
pays your Pi wallet, pastes the transaction hash, the shop checks it on Pi's
public Horizon API, and a **one-time, expiring download link** is issued
automatically. Your bank, your files, your rules.

Built as a **SoloHost app** for Pi Desktop, so any Pi node operator can install
it from an app listing in one click, but it runs anywhere Python runs.

---

## What it does

**Languages**
- The storefront, checkout, order page, dashboard and the server-rendered
  download/error pages all speak **한국어, English, 日本語, 中文, Español**.
- The first visit picks the language from the browser (`Accept-Language`) and
  remembers it in a `zf_lang` cookie; the header switcher
  **🌐 KO / EN / JA / ZH / ES** changes it instantly (and `?lang=ko` works as a
  shareable link).

**Live Pi price**
- The shop pulls the **PI/USDT ticker from OKX** every 60 seconds and shows
  `1 π ≈ $0.0508 · LIVE` on the storefront.
- A product can be priced **in π (fixed)** or **in USD**: the dollar price stays
  put and the π amount follows the market. Without a live price — or without
  network access — the `PI_PRICE_USD` setting is used and the badge stops
  claiming "LIVE", so buying never breaks.
- Every order **snapshots the rate and the π amount for 15 minutes**, and the
  payment check compares against that snapshot — a moving market never changes
  what a buyer was told to send.

**Storefront (buyer side)**
- Product cards with π prices (and an optional ≈ USD tag) from your catalogue.
- Checkout shows the exact amount, your wallet public key, a **QR code generated
  on the machine**, and a unique order memo.
- Buyer sends Pi, pastes the TXID → verified against Horizon → a one-time
  download link appears.
- The link is single-use and expires (default 24 h). Re-opening it says so.
- Free products skip payment entirely and still get a one-time link.

**Dashboard (seller side, `/admin`)**
- Revenue in π (plus ≈ USD), paid/pending counts, downloads used, activity log.
- Add products: title, description, pricing (fixed π, or USD converted at the
  live rate), emoji, and either **upload a file** or point at an **external URL**
  (Gumroad, Drive, Dropbox…).
- Orders: every order with its ref, TXID and verification reason. Pending orders
  can be **approved by hand** or re-checked with a hash.
- Settings: store name, wallet, network (mainnet/testnet), link lifetime, π→USD
  reference rate, auto-verify on/off, and the promo links.

**Payments**
- Prices are in **Pi**; the amount is fixed at order time (and, for USD-priced
  products, quoted from the live rate and held for 15 minutes).
- Verification: `GET /transactions/{txid}` (success + memo) and
  `/transactions/{txid}/payments` (destination + amount) on
  `api.mainnet.minepi.com` or `api.testnet.minepi.com`. No key required.
- If Horizon is unreachable the order simply waits as *pending* — a third party
  being down never loses you a sale.

**Comes with a demo catalogue** so it is useful the moment it starts: one local
sample file (try the full pay → token → download flow for 0 π) plus three real
**Studio Lim AI** products listed as external links, ready to be replaced with
your own.

---

## Install on Pi Desktop (SoloHost)

1. Push this folder to a GitHub repo (see *Build the image*), let the workflow
   publish `ghcr.io/<you>/zerofee-local-shop:1.0.0`, and make the package public.
2. Run `./set-owner.sh <your-github-name>` — it rewrites the image path in
   `docker-compose.yml` and re-runs the validator.
3. In SoloHost: **new app** → paste `docker-compose.yml` into one field and
   `config_options.yml` into the other → Submit.
4. Install it from the App tab. It appears at `127.0.0.1:18772`.

The install form asks for the four things that matter: store name, dashboard
password, **Pi wallet public key**, and network (mainnet / testnet).

## First five minutes

1. Open `/admin`, sign in with the install password.
2. Paste your wallet public key in **Settings** if you did not at install (Pi
   Browser → Wallet → Public key, starts with `G`).
3. Keep **testnet** while you rehearse; switch to mainnet when you go live.
4. Buy your own sample product for 0 π to see the token flow, then replace it
   with a real file.
5. Share the storefront URL — or tell buyers to open the app in Pi Desktop.

## Run it without Docker

```bash
cd work/pi-solohost-app
pip install -r requirements.txt
ADMIN_PASSWORD=changeme PI_WALLET_ADDRESS=G... python3 -m app.server
# http://127.0.0.1:8080
```

Data lives in `./data` (SQLite + uploaded files). With Docker it lives in the
named volume `shop_data`, which survives restarts and reinstalls — back it up by
copying `/data`.

---

## Build the image

`.github/workflows/docker-publish.yml` builds linux/amd64 + arm64 and pushes
`ghcr.io/<owner>/zerofee-local-shop` with `1.0.0`, `latest` and `sha-` tags,
then smoke-tests the image (`/health`, `/`, `/api/store`).

GHCR packages start **private**; SoloHost installs are pull-only, so make it
public once: *Profile → Packages → zerofee-local-shop → Settings → Change
visibility → Public*.

## Package validation

```bash
python3 scripts/validate_api.py .      # authoritative SoloHost validator
python3 scripts/verify_local.py        # end-to-end: storefront, checkout, delivery, dashboard, 5 languages, live price
python3 tests/test_shop.py             # unit tests (orders, tokens, expiry, auth)
python3 tests/test_i18n.py             # languages: parity, placeholders, negotiation, page keys
python3 tests/test_rates.py            # live rate cache, USD pricing, 15-minute order quotes
```

`scripts/validate_api.py` is the official script from
[`pi-node/solohost`](https://github.com/pi-node/solohost); `Result: OK` is the
same answer SoloHost gives at submit.

---

## How the money side works

| Item | Where |
| --- | --- |
| Product price | π per product, or USD converted at the live Pi rate (dashboard) |
| Payment destination | Your Pi wallet public key (install form or dashboard) |
| Platform fee | **None.** The app never touches the funds |
| Price feed | OKX `PI-USDT` ticker, cached 60 s; `PI_PRICE_USD` is the fallback |
| Quote | Each order freezes its rate + π amount for 15 minutes |
| Proof of payment | TXID checked on Pi Horizon (memo + destination + amount) |
| Delivery | `/download/<one-time token>`, single use, TTL configurable |
| Fallback | Manual approval in the dashboard when a transfer cannot be matched |

Order memos (`ZF-XXXXXX`) are written into the payment instruction so a transfer
can be matched even when several buyers pay the same amount.

## What leaves the machine

- No analytics, no telemetry, no CDN, no web fonts; the QR code is generated
  locally and every string ships with the app.
- Two outbound requests, both plain GETs: the **Horizon lookup** when a buyer
  submits a TXID (only if auto-verify is on) and the **OKX ticker** every 60
  seconds for the live Pi price (never with any of your data).
- Session cookie is `HttpOnly`, signed with a secret generated on this machine;
  the language cookie stores nothing but `ko`/`en`/`ja`/`zh`/`es`.

## Promotion hooks built in

The free shop carries three calm upgrade paths, all editable in the dashboard:

- Header pill → **ZeroFee Local Shop — Pro Pack** (`PRO_PACK_URL`, default
  https://studiolimai.gumroad.com/l/zerofee-local-shop-pro-pack) — the $12
  add-on kit: 220 multilingual product JSON templates, printable QR stand and
  80 mm receipt kit, promo banners & reel scripts, priority support.
  Also on Ko-fi (https://ko-fi.com/s/f1a40d7551) and Itch.io
  (https://studiolimai.itch.io/zerofee-local-shop-pro-pack).
- Footer banner → **Studio Lim AI** AI shorts / promo reels (`STUDIO_URL`).
- Footer → **tip the creator** (`SUPPORT_URL`, Ko-fi).

## Pro Pack ($12, optional add-on)

Everything the free app deliberately leaves out, bundled as a digital download:

- **220 product JSON templates** — 44 shop-ready product ideas × 5 languages
  (한국어, English, 日本語, 中文, Español), matching the dashboard fields, plus
  `import_catalog.py` to push a whole category into a running shop.
- **Printable QR stand kit (A4)** — HTML + PDF in 5 languages and
  `generate_qr_stand.py` (one command, real QR for your shop link).
- **Receipt auto-print kit (80 mm)** — HTML + PDF in 5 languages;
  `generate_receipt.py` reads `data/shop.db` and fills any paid order.
- **Store promo set** — 6 banners (1280×720, 1080×1080, 1080×1920 · KO/EN),
  15 short-video reel scripts in 5 languages, 10 AI video prompts, slogan &
  hashtag copy pack.
- **Priority support guide** and a commercial single-shop license.

Buy: Gumroad https://studiolimai.gumroad.com/l/zerofee-local-shop-pro-pack ·
Ko-fi https://ko-fi.com/s/f1a40d7551 ·
Itch.io https://studiolimai.itch.io/zerofee-local-shop-pro-pack

## Known limits (things the Pro Pack or a later version covers)

- Payment is **send-then-paste-hash**: the app does not open the Pi Browser
  payment sheet itself (that needs the Pi SDK inside an approved Pi app).
- No automated webhooks/Telegram notifications yet — the dashboard polls.
- One seller per instance, SQLite storage, one payment currency (π).
- Refunds are manual (delete the order, re-issue a link if needed).

## Layout

```
app/server.py      HTTP routes, auth, delivery, language negotiation  (stdlib only)
app/store.py       SQLite schema, catalogue, orders, tokens, settings, π conversion
app/i18n.py        the ko/en/ja/zh/es string table (server + browser share it)
app/rates.py       live Pi price: OKX ticker, 60 s cache, PI_PRICE_USD fallback
app/pi.py          Horizon verification, QR, explorer links
app/static/        storefront, checkout, order page, dashboard, i18n.js
tests/             unit tests (shop, i18n, rates)
scripts/           official validator + end-to-end verification
evidence/          verification log from the last local run
```
