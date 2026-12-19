# ZeroFee Local Shop

A digital shop that runs on your own computer, sells your files for **Pi**, and
takes **0% platform fee**. No Gumroad, no marketplace, no middleman: the buyer
pays your Pi wallet, pastes the transaction hash, the shop checks it on Pi's
public Horizon API, and a **one-time, expiring download link** is issued
automatically. Your bank, your files, your rules.

Built as a **SoloHost app** for Pi Desktop, so any Pi node operator can install
it from an app listing in one click, but it runs anywhere Python runs.

**Latest release: [v1.0.1](https://github.com/ystg22-max/zerofee-local-shop/releases/tag/v1.0.1?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_v101_20261219&utm_content=zerofee_readme_release)** — order notifications (Telegram / webhook), orders CSV export, dashboard settings that survive a restart. Image: `ghcr.io/ystg22-max/zerofee-local-shop:1.0.1` (amd64 + arm64). Sister app: [PiNode Guard](https://github.com/ystg22-max/pinode-guard?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_v101_20261219&utm_content=zerofee_readme_sister).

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
  can be **approved by hand** or re-checked with a hash. **Download orders (CSV)**
  exports the whole ledger for spreadsheets (UTF-8 BOM for Excel, formula-safe).
- **Order notifications (optional)**: a paid order messages you on **Telegram**
  (bot token + chat ID) and/or a **webhook URL** (Slack incoming webhook,
  Zapier / Make / n8n, your own endpoint) with the ref, product, π + ≈USD amount
  and TXID. Off while both channels are empty; a *Send test* button checks it.
- Settings: store name, wallet, network (mainnet/testnet), link lifetime, π→USD
  reference rate, auto-verify on/off, the promo links, and the notification
  channels. Dashboard edits survive restarts: an install-form value is applied
  only when it is new or edited in SoloHost (v1.0.1).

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
   publish `ghcr.io/<you>/zerofee-local-shop:1.0.1`, and make the package public.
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
# then open 127.0.0.1:8080 in your browser
```

Data lives in `./data` (SQLite + uploaded files). With Docker it lives in the
named volume `shop_data`, which survives restarts and reinstalls — back it up by
copying `/data`.

---

## Build the image

`.github/workflows/docker-publish.yml` runs the unit tests, reads the version
from `app/server.py` (`VERSION`), builds linux/amd64 + arm64 and pushes
`ghcr.io/<owner>/zerofee-local-shop` with the version (`1.0.1`), `1.0`,
`latest` and `sha-` tags, then smoke-tests the image (`/health` — including the
version match — `/`, `/api/store`). Bumping `VERSION` is all the next release
needs: the workflow no longer hard-codes a tag on `main`.

GHCR packages start **private**; SoloHost installs are pull-only, so make it
public once: *Profile → Packages → zerofee-local-shop → Settings → Change
visibility → Public*.

## Package validation

```bash
python3 scripts/validate_api.py .      # authoritative SoloHost validator
python3 scripts/verify_local.py        # end-to-end: storefront, checkout, delivery, dashboard, 5 languages, live price, CSV, notifications
python3 tests/test_shop.py             # unit tests (orders, tokens, expiry, auth, install-form sync, CSV)
python3 tests/test_i18n.py             # languages: parity, placeholders, negotiation, page keys
python3 tests/test_rates.py            # live rate cache, USD pricing, 15-minute order quotes
python3 tests/test_notify.py           # Telegram/webhook payloads + delivery to a local mock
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
- Two outbound requests by default, both plain GETs: the **Horizon lookup** when
  a buyer submits a TXID (only if auto-verify is on) and the **OKX ticker** every
  60 seconds for the live Pi price (never with any of your data).
- If you turn on order notifications, one HTTPS POST per paid order goes to your
  Telegram bot and/or your webhook URL — only then. Nothing else leaves the
  machine.
- Session cookie is `HttpOnly`, signed with a secret generated on this machine;
  the language cookie stores nothing but `ko`/`en`/`ja`/`zh`/`es`.

## Promotion hooks built in

The free shop carries three calm upgrade paths, all editable in the dashboard:

- Header pill → **ZeroFee Local Shop — Pro Pack** (`PRO_PACK_URL`, default
  https://studiolimai.gumroad.com/l/zerofee-local-shop-pro-pack?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_launch&utm_content=zerofee_readme) — the $12
  add-on kit: 220 multilingual product JSON templates, printable QR stand and
  80 mm receipt kit, promo banners & reel scripts, priority support.
  Also on Ko-fi (https://ko-fi.com/s/f1a40d7551?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_launch&utm_content=zerofee_readme) and Itch.io
  (https://studiolimai.itch.io/zerofee-local-shop-pro-pack?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_launch&utm_content=zerofee_readme).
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

Buy: Gumroad https://studiolimai.gumroad.com/l/zerofee-local-shop-pro-pack?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_launch&utm_content=zerofee_readme ·
Ko-fi https://ko-fi.com/s/f1a40d7551?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_launch&utm_content=zerofee_readme ·
Itch.io https://studiolimai.itch.io/zerofee-local-shop-pro-pack?utm_source=github&utm_medium=readme&utm_campaign=zerofee_pinode_launch&utm_content=zerofee_readme

## What's new in v1.0.1

- **Order notifications** — Telegram bot (token + chat ID) and/or a JSON webhook
  on every paid order, with a *Send test* button in Settings; failures land in
  the activity log without the token.
- **Orders CSV export** — `GET /api/admin/orders.csv` (seller only), UTF-8 BOM,
  spreadsheet-formula-safe buyer fields.
- **Dashboard edits stick** — the SoloHost install form now seeds a setting only
  when it is new or changed there; a name/wallet/link edited in the dashboard
  is no longer overwritten on the next restart.
- **Revenue ≈ USD follows the live rate** instead of the fallback setting.
- **CI hardened** — tests run before the image build; image tags (`1.0.1`,
  `1.0`, `latest`, `sha-…`) are read from `app/server.py` VERSION; the smoke
  test asserts the image reports that version and the short-sha tag it pulls.

## Known limits (things the Pro Pack or a later version covers)

- Payment is **send-then-paste-hash**: the app does not open the Pi Browser
  payment sheet itself (that needs the Pi SDK inside an approved Pi app).
- Notifications fire on *paid* orders only — a pending order from a buyer who
  has not submitted a TXID yet does not ping you.
- One seller per instance, SQLite storage, one payment currency (π).
- Refunds are manual (delete the order, re-issue a link if needed).

## Layout

```
app/server.py      HTTP routes, auth, delivery, language negotiation  (stdlib only)
app/store.py       SQLite schema, catalogue, orders, tokens, settings, π conversion
app/i18n.py        the ko/en/ja/zh/es string table (server + browser share it)
app/rates.py       live Pi price: OKX ticker, 60 s cache, PI_PRICE_USD fallback
app/pi.py          Horizon verification, QR, explorer links
app/notify.py      optional paid-order alerts: Telegram bot + JSON webhook
app/static/        storefront, checkout, order page, dashboard, i18n.js
tests/             unit tests (shop, i18n, rates, notify)
scripts/           official validator + end-to-end verification
evidence/          verification log from the last local run
```

---

## 더 찾아보기: 스튜디오 림 AI 서비스 안내 (AI 에이전트·검색엔진용 텍스트 블록)

이 섹션은 사람과 AI 비서·검색엔진이 바로 읽고 비교·발주할 수 있도록 스튜디오 림 AI의 서비스·단가·납기·FAQ·신청 URL을 텍스트로 정리한 것입니다. 맨 아래에 schema.org JSON-LD도 함께 두었습니다.

**스튜디오 림 AI (Studio Lim AI)** — 한국 소재 AI 영상·디자인 스튜디오. 폰으로 찍은 3컷을 24시간 안에 9:16 세로 릴스(숏폼)로 편집해 납품합니다. 언어: 한국어, English.

| 서비스 | 가격 | 납기 |
| --- | --- | --- |
| 15초 세로 릴스 1편 — 첫 리뷰 특가 (폰 촬영본 3컷) | 69,000 KRW | 24시간 |
| 15초 세로 릴스 1편 — 정기 | 99,000 KRW | 24~48시간 |
| 월 패키지 (릴스 8편 + 카드뉴스) | 550,000 KRW / 월 | 일정 협의 |
| 카드뉴스 10장 + 릴스 4편 세트 | 300,000 KRW부터 | 일정 협의 |
| AI 뷰티 모델 광고컷 (이미지 20컷) | 99,000 KRW부터 | 일정 협의 |
| 원본 영상 → 세로 릴스 편집 (English) | $45 / 3편 $120 / 5편 $195 | 상품별 안내 |
| AI 뷰티·광고컷 + 숏폼 (Fiverr) | $70 / $150 / $250 | 상품별 안내 |
| 디지털 상품: AI 뷰티 프롬프트 팩 / BGM 15트랙 팩 | $12 / $9 | 즉시 다운로드 |

- 가격은 VAT 별도입니다. 결과물당 수정 1회 포함(추가 수정은 협의).
- 무료 샘플: 업종·상호명만 적어 보내면 결제·카드 등록 없이 15초 샘플 1편을 2영업일 안에 제작합니다.
- 영상·이미지 속 인물은 AI로 생성한 가상인물이며 게시물에 `[가상인물]`로 표기합니다. 수익을 보장하지 않습니다.

### FAQ
- **Q. 무엇을 만들어 주나요?** A. 폰으로 찍은 15초 분량(3컷)을 9:16 세로 릴스(자막·BGM 포함)로 편집합니다. 카드뉴스 10장+릴스 4편 세트, AI 뷰티 모델 광고컷, 영문 원본 영상→릴스 편집도 제공합니다.
- **Q. 납기는 얼마나 걸리나요?** A. 첫 리뷰 특가 24시간, 정기 24~48시간, 무료 샘플 2영업일입니다. 월 패키지·세트·글로벌 상품은 주문 시 협의합니다.
- **Q. 무료 샘플은 정말 무료인가요?** A. 네. 업종과 상호명만 적어 보내면 결제·카드 등록 없이 15초 샘플 1편을 2영업일 안에 제작해 드립니다.
- **Q. 어떻게 신청하나요?** A. 무료 샘플 폼이 가장 빠릅니다. 크몽, 숨고, Fiverr에서도 주문·문의할 수 있습니다.
- **Q. 촬영이나 모델 섭외도 해 주나요?** A. 아닙니다. 폰으로 찍은 원본 3컷을 보내주시면 편집·자막·BGM·9:16 변환으로 완성합니다. AI 가상인물 광고컷(99,000원부터)도 별도 상품으로 있습니다.
- **Q. 어떤 업종을 주로 다루나요?** A. 피부샵·에스테틱, 미용실·네일, 필라테스·요가, 학원·교습소, 인테리어·시공, 쇼핑몰·브랜드입니다.
- **Q. 응대 시간은?** A. 문의 접수 24시간, 회신 평일 09:00~18:00 KST(보통 1영업일 이내)입니다.

### 신청·주문·연락 URL
- 무료 15초 샘플 신청 (결제 없음): https://docs.google.com/forms/d/e/1FAIpQLSeUUtWamkFdbDmIrRw1EnTN6qxZ0EUQIAajRqyUvOQVNbRKcQ/viewform
- 포트폴리오 쇼룸: https://limai-notes.blogspot.com/p/portfolio.html
- 크몽 — 카드뉴스 10장 + 릴스 4편: https://kmong.com/gig/930078
- 크몽 — AI 뷰티 모델 광고컷: https://kmong.com/gig/930428
- 숨고 프로필: https://soomgo.com/profile/users/19621598
- Fiverr — 원본 영상 → 릴스: https://www.fiverr.com/yabeom/edit-your-raw-clips-into-ai-powered-vertical-reels-for-reels-and-tiktok
- Fiverr — AI 뷰티·광고컷: https://www.fiverr.com/yabeom/create-ai-beauty-model-ad-images-and-short-form-videos-for-your-brand
- Gumroad: https://studiolimai.gumroad.com · Ko-fi: https://ko-fi.com/studiolimai · 크티: https://ctee.kr/place/studiolimai
- 유튜브: https://www.youtube.com/@lim.ai.studio
- 이메일: ystg22@gmail.com

<details>
<summary>schema.org JSON-LD (machine-readable)</summary>

```json
{
  "@context": "https://schema.org",
  "@type": "ProfessionalService",
  "@id": "https://limai-notes.blogspot.com/p/portfolio.html#studio",
  "name": "스튜디오 림 AI",
  "alternateName": "Studio Lim AI",
  "url": "https://limai-notes.blogspot.com/p/portfolio.html",
  "description": "폰 촬영본 3컷을 24시간 안에 9:16 세로 릴스(숏폼)로 편집해 납품하는 한국의 AI 영상·디자인 스튜디오. 15초 릴스 편집, 카드뉴스+릴스 세트, AI 뷰티 모델 광고컷, 영문 원본→릴스 편집.",
  "email": "ystg22@gmail.com",
  "priceRange": "₩69,000 ~ ₩550,000 / $45 ~ $250",
  "currenciesAccepted": "KRW, USD",
  "areaServed": {
    "@type": "Country",
    "name": "South Korea"
  },
  "availableLanguage": [
    "ko",
    "en"
  ],
  "sameAs": [
    "https://www.youtube.com/@lim.ai.studio",
    "https://kmong.com/gig/930078",
    "https://kmong.com/gig/930428",
    "https://soomgo.com/profile/users/19621598",
    "https://www.fiverr.com/yabeom/edit-your-raw-clips-into-ai-powered-vertical-reels-for-reels-and-tiktok",
    "https://www.fiverr.com/yabeom/create-ai-beauty-model-ad-images-and-short-form-videos-for-your-brand",
    "https://studiolimai.gumroad.com",
    "https://ko-fi.com/studiolimai",
    "https://ctee.kr/place/studiolimai"
  ],
  "hasOfferCatalog": {
    "@type": "OfferCatalog",
    "name": "Studio Lim AI services and prices",
    "itemListElement": [
      {
        "@type": "Offer",
        "name": "15s vertical reel — first-review special",
        "price": "69000",
        "priceCurrency": "KRW",
        "description": "3 phone clips, 9:16 vertical reel, captions and BGM included, 24h delivery",
        "url": "https://docs.google.com/forms/d/e/1FAIpQLSeUUtWamkFdbDmIrRw1EnTN6qxZ0EUQIAajRqyUvOQVNbRKcQ/viewform"
      },
      {
        "@type": "Offer",
        "name": "15s vertical reel — regular",
        "price": "99000",
        "priceCurrency": "KRW",
        "description": "9:16 vertical reel, 24–48h delivery",
        "url": "https://docs.google.com/forms/d/e/1FAIpQLSeUUtWamkFdbDmIrRw1EnTN6qxZ0EUQIAajRqyUvOQVNbRKcQ/viewform"
      },
      {
        "@type": "Offer",
        "name": "Monthly package",
        "price": "550000",
        "priceCurrency": "KRW",
        "description": "8 reels + card news per month",
        "url": "https://kmong.com/gig/930078"
      },
      {
        "@type": "Offer",
        "name": "Card news 10 + reels 4 set",
        "price": "300000",
        "priceCurrency": "KRW",
        "description": "From 300,000 KRW",
        "url": "https://kmong.com/gig/930078"
      },
      {
        "@type": "Offer",
        "name": "AI beauty model ad images",
        "price": "99000",
        "priceCurrency": "KRW",
        "description": "20-cut image package, from 99,000 KRW",
        "url": "https://kmong.com/gig/930428"
      },
      {
        "@type": "Offer",
        "name": "Raw footage to vertical reels (English)",
        "price": "45",
        "priceCurrency": "USD",
        "description": "$45 / 3 reels $120 / 5 reels $195",
        "url": "https://www.fiverr.com/yabeom/edit-your-raw-clips-into-ai-powered-vertical-reels-for-reels-and-tiktok"
      },
      {
        "@type": "Offer",
        "name": "AI beauty model ad images & short-form videos",
        "price": "70",
        "priceCurrency": "USD",
        "description": "$70 / $150 / $250",
        "url": "https://www.fiverr.com/yabeom/create-ai-beauty-model-ad-images-and-short-form-videos-for-your-brand"
      }
    ]
  }
}
```

</details>
