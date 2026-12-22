# Costco Adjust — User Guide & Instruction Manual

**Version:** `0.3.1` · **Last updated:** `2026-12-21`

> This is a **living document**. Anytime a feature, screen, setting, or limit is added, changed, or removed, this guide and its Change Log are updated in the same change. You can also read it anytime inside the app at **`/guide`**.

---

## 1. What Costco Adjust Does

Costco lets you request a price adjustment when an item drops in price within **30 days** of purchase. **Costco Adjust** tracks your receipts, matches item numbers against active and upcoming sales, and gives you a checkable list so you don't miss refunds.

- **Works standalone** in any phone or desktop browser (installable to your phone's home screen).
- **No Costco password required** and **no paid APIs required**.
- **Built for warehouse and online receipts** (warehouse is the main flow; Costco.com online orders are tracked separately so rules don't mix).

---

## 2. Quick Start & Opening the App

### On Your Home Network
- **Phone / PC browser:** `http://YOUR_SERVER_IP:8088` (or `http://localhost:8088` on the same machine)
- **Install on your phone:** Open the URL in Safari (iOS) or Chrome (Android) and tap **Add to Home Screen**. It opens like a native app.

### Running with Docker (For Self-Hosting / GitHub Users)
```bash
cp .env.example .env
docker compose up -d --build
```
Docker includes local screenshot OCR (`tesseract-ocr`) and PDF tools (`poppler-utils`) automatically.

### Running Permanently on Linux (`systemd` User Service)
On the Xubuntu host, Costco Adjust runs as a user service (`~/.config/systemd/user/costco-adjust.service`) so it stays online across chat sessions and VM reboots:
```bash
systemctl --user status costco-adjust      # check health
systemctl --user restart costco-adjust     # restart after updates
journalctl --user -u costco-adjust -n 50   # view recent logs
systemctl --user disable --now costco-adjust  # stop & disable
```

---

## 3. Navigation Overview

| Tab | What it's for |
| --- | --- |
| **Adjustments** (`/` · mobile: *Adjust*) | Your live checklist of eligible refunds, upcoming sales, and total savings ready to claim. |
| **Receipts** (`/receipts`) | Upload screenshots/PDFs/JSON, paste receipt text, enter items manually, review parsed rows, and browse saved receipts. |
| **Deals** (`/deals`) | View source health badges, add a single deal, bulk-import Coupon Book / Hot Buys text or CSV, and trigger a feed sync. |
| **History** (`/history`) | See completed refunds, lifetime savings claimed, dismissed/expired items, and export everything as CSV. |
| **Settings** (`/settings`) | Manage warehouses, adjustment window, minimum savings alert, raw file retention, notifications, and OCR status. |
| **Guide** (`/guide`) | This live user manual, right inside the app. |

---

## 4. Everyday Workflow (Step by Step)

### Step 1: Add a Receipt (`/receipts`)
Pick whichever input method is fastest for you:
1. **Upload File:** Choose a screenshot, photo, PDF, `.txt`, or `.json` file (max 15 MB). Tap **Parse Uploaded File**.
   - *Tip for Costco app screenshots:* Make sure the **right-hand price column is visible** and not cropped off (use the app's **Share / Print to PDF** option, zoom out, or rotate to landscape if needed).
   - *OCR note:* On non-Docker Linux hosts, install `tesseract-ocr` once (`sudo apt update && sudo apt install -y tesseract-ocr tesseract-ocr-eng`). Costco Adjust detects it automatically with no restart needed. Alternatively, use **Paste Text** (iOS Live Text / Google Lens).
2. **Paste Text:** Copy text from the Costco app/email receipt and tap **Parse Text**. Use **Load Sample Receipt** anytime to try it out safely.
3. **Manual Entry:** Start a blank receipt and type line items directly.

Every method opens the **Review & Confirm Receipt** screen:
- Verify the **Purchase Date**, **Channel** (`Warehouse` or `Costco.com`), and **Warehouse**.
- Check each row's **Item #**, **Description**, **Qty**, **Unit Price** (before instant savings), and **Instant Off** (per-unit discount already applied on the receipt).
- **Automatic OCR hardening:** Repairs common character confusions in item numbers (e.g., `O`→`0`, `I`/`l`→`1`, `B`→`8`, `S`→`5`), attaches `TPD/` checkout-discount lines, and rejects bogus quantity multipliers that don't divide evenly into the line total.
- **Duplicate receipt protection:** Warns you if an uploaded file, barcode/receipt #, or date + warehouse + subtotal matches an already-saved receipt (blocks accidental double-saves unless you check **Save anyway**).
- **Subtotal check:** Compares parsed items against the printed **Subtotal** — if they don't match, an amber warning flags the exact dollar difference so missed lines aren't silently dropped.
- **Browser-extension JSON compatibility:** `POST /api/receipts/import` accepts flat JSON exports as well as Costco.com GraphQL `data.receiptsWithCounts.receipts` / legacy `data.receipts` payloads (including `/ITEM_NUMBER` discount lines stored in `frenchItemDescription1`).
- Tap **Save Receipt & Check Deals**. Matches appear immediately on the **Adjustments** tab.

### Step 2: Automatic Deals & Sales (`/deals`)
**You don't have to add monthly deals manually.** When `tesseract-ocr` is available (installed locally or via Docker), clicking **↻ Sync** — or waiting for the scheduled background sync — automatically:
1. Checks the Costco Insider RSS feed for the **active Monthly Coupon Book** and latest weekly coupons.
2. Downloads each **full-resolution coupon-book scan once** and runs local upscaled green-channel Tesseract OCR (cached permanently in SQLite `coupon_pages` so each book is only scanned once).
3. Uses spatial bounding-box parsing to extract both:
   - **Exact item-number deals** (`Item 1692255` → `SAVE $4`).
   - **Name matches** can occur when the scanner misses an item number or Costco prints *"Item numbers vary."* (e.g., **Huggies® Plus Diapers — `SAVE $10*`**). If the coupon title contains a 6- or 7-digit number, your receipt must match one of those numbers and share a keyword. Otherwise, the app skips common promotional and category words and looks for the first remaining word on the receipt. Short names like Lee also require a shared keyword like “jogger.” Generic words like “Greek yogurt” alone cannot trigger a match. Abbreviations and scan errors can still cause missed or incorrect matches. Check the brand, size, and quantity before claiming savings. These suggestions are marked **`Auto-matched by name — verify scan`** with a direct **View Coupon Scan ↗** link.

Manual entry and **Bulk Import (Text or CSV)** remain available as optional backups for local `.97` in-store sightings or custom promos:
- **Search & Filter Deals:** Use the search bar and source chips (`All`, `Coupon Book`, `Hot Buys`, `Manual`, `Online`) on `/deals` to filter quickly across 100+ tracked offers.
- **Promo Limits (`LIMIT N`):** Automatically extracted from Coupon Book scans (e.g., `Limit 3`) so buying 5 boxes doesn't over-estimate refundable savings.
- **Quick Add Deal:** Enter an item #, pick a source tag, and choose **$ Off (Instant Savings)** or **Fixed Sale Price**.
- **Bulk Import (Text or CSV):** Paste lines like `1648210 Huggies Plus Diapers - $10 off` or `1884210 KS Paper Towels - $18.99` (header date ranges are auto-detected).
- **Warehouse Scope:** Leave as **All (Nationwide)** for Coupon Book deals, or pick a specific warehouse (like `#1001`) for local markdowns.

### Step 3: Claim & Check Off (`/`)
- The top banner shows **total dollars ready to claim**, how many items qualify, **Adjustments claimed**, and **Saved at checkout (TPD)** (instant savings already received on your receipts).
- Matches are prioritized: **Exact item #** → **Variant match (5-digit prefix)** → **Auto-matched by name** (`Item numbers vary.`). Variant and name matches display a clear verification pill and a **View Coupon Scan ↗** link.
- Each card shows:
  - **Copyable Item #** (tap the `#...` chip to copy for quick lookup in the Costco app or at the desk)
  - Date bought, warehouse, and any **`Limit N`** cap badge
  - Price paid → current sale / promo price (**Save $X.XX**, calculated with exact Decimal/cents arithmetic)
  - Days left badge (turns **red** when inside your *Expiring Soon* threshold)
- At the returns desk, tap **✓ Mark Adjusted**, confirm the actual refund received, and it moves to **History** and adds to your **Lifetime saved** total.
- Tap **Dismiss** to skip an item (you can always **Reopen** it later from **History**).
- **Upcoming Sales** lists promos starting soon while you are still inside the 30-day window.

---

## 5. Storage, Privacy & Security

- **Database:** Stored in a single local SQLite file (`data/costco_adjust.db`). Typical usage is only a few KB per receipt.
- **Raw receipt file retention (`RAW_FILE_RETENTION_DAYS` in Settings / `.env`):**
  - `0` — Delete raw uploaded image/PDF immediately after saving the receipt (~0 MB).
  - `45` *(default)* — Keep through the 30-day adjustment window plus a 15-day buffer, then auto-delete (~15–30 MB steady state).
  - `-1` — Keep forever.
  - Unreferenced preview uploads left behind after cancelling are automatically cleaned up after 24 hours.
- **Authentication:** Optional. On a trusted home LAN it runs with zero login friction. Before exposing the app outside your home network (or beyond a VPN/Tailscale), set `APP_PASSWORD` and/or `API_KEY` in `.env`.
- **No Costco credentials stored:** Your Costco username and password are never entered or saved in the app.
- **CSV Export:** Open **History → Export CSV** for a spreadsheet backup (protected against spreadsheet formula injection).

---

## 6. Settings & Notifications

### Warehouses (`/settings`)
- Starts with one placeholder warehouse (**#1001 My Home Warehouse**) that you can rename, replace, or supplement with any number of warehouses you shop at.
- Add other warehouses, switch which one is **Primary**, or remove ones you don't use.

### Policy Defaults
- **Price Adjustment Window:** `30` days (editable).
- **Minimum Savings Alert:** `$0.01` (every penny counts by default; raise this if you only want alerts above e.g. `$3.00`).
- **Expiring Soon Threshold:** `5` days (highlights urgent cards in red and triggers expiring alerts).

### Alerts (ntfy & Home Assistant)
- **ntfy:** Enter your ntfy server URL (e.g., `https://ntfy.sh`) and a private topic name.
- **Webhook (Home Assistant / custom):** Enter your webhook endpoint URL and tap **Send Test Alert**.
- Alerts bundle eligible and expiring items together instead of spamming one ping per item, send a one-time `sync_degraded` alert if an automated deal feed stops responding, **and** push silent `summary_update` snapshots after syncs, receipt saves, and check-offs so a Home Assistant **Digital Coupons** dashboard stays live without extra phone alerts. See `docs/home-assistant.md` for setup details.

### Key Environment Variables (`.env`)
- `HOST`, `PORT` (`8088`), `DATA_DIR` (`./data`), `TIMEZONE` (`America/Denver`)
- `ADJUSTMENT_WINDOW_DAYS`, `MIN_SAVINGS_AMOUNT`, `EXPIRING_SOON_DAYS`, `RAW_FILE_RETENTION_DAYS`
- `VISION_PROVIDER` (`none` / `gemini` / `openai`), `VISION_API_KEY`, `VISION_MODEL`
- `APP_PASSWORD`, `API_KEY`
- `NTFY_URL`, `NTFY_TOPIC`, `NTFY_TOKEN`, `WEBHOOK_URL`, `WEBHOOK_TOKEN`
- `SYNC_INTERVAL_MINUTES` (`360`; `0` disables background loop), `ENABLE_COUPON_FEED_SYNC`, `COUPON_FEED_URLS`

---

## 7. Current Limitations & Troubleshooting

| Issue / Limit | What to do |
| --- | --- |
| Screenshot image upload says Tesseract OCR isn't installed | Run `sudo apt update && sudo apt install -y tesseract-ocr tesseract-ocr-eng` on the Linux host (no restart needed). Or use Docker / **Paste Text** / Vision AI in `.env`. |
| Uploaded Costco app screenshot misses items or prices | Some phone screenshots crop off the **right-hand price column** in the Costco app. Zoom out, screenshot in landscape, or save/share as a **PDF** before uploading. |
| RSS feed shows `0 item(s)` even though status is `ok` | Check that `tesseract-ocr` is installed so Costco Adjust can auto-scan coupon-book page images. Already-scanned pages are cached in SQLite (`coupon_pages`). |
| Adjustment says `Auto-matched by name — verify scan` | Multi-size items like Huggies/Pampers say *"Item numbers vary."* in the coupon book. Tap **View Coupon Scan ↗** to double-check before heading to the returns desk. |
| Want live local warehouse `.97` clearance pricing | Listed under **Tier 2 (Experimental)**. Costco has no official public API; tap any `#item` chip to copy and verify live price inside the Costco app. |
| Accidentally marked an item Adjusted or Dismissed | Open **History**, find the item, and tap **Reopen**. |
| Exported CSV / backup | Use **History → Export CSV** or back up the `data/` directory (`costco_adjust.db`). |

---

## 8. Change Log

### `0.3.1` — 2026-12-21
- **Live Home Assistant dashboard webhook snapshots:** Every outbound webhook now includes `summary` + `summary_text`, and sync cycles, receipt saves, and adjustment check-offs push a silent `event: "summary_update"` snapshot so the Home Assistant **Digital Coupons** dashboard stays live without spamming phone notifications.

### `0.3.0` — 2026-12-21
- **Duplicate receipt protection:** Added SHA-256 upload hashing (`file_sha256`), barcode/receipt # and `(date, warehouse, subtotal)` dedup checks, Review & Confirm warning box with **Save anyway** override, and HTTP `409` protection on `POST /api/receipts`.
- **Receipt OCR & JSON hardening:** Added OCR digit-confusion repair (`OoBbIlSsGg → 0088115599`), `TPD/` label discount merging, quantity multiplier sanity guard, and Costco.com GraphQL `data.receiptsWithCounts.receipts` + `frenchItemDescription1` support.
- **Matcher accuracy & limits:** Switched savings math to exact `Decimal` cents arithmetic, extracted and enforced Coupon Book `LIMIT N` quantity caps (`quantity_limit`), and added 5-digit prefix variant matching (`partial_item`) ranked cleanly between exact and keyword matches.
- **Sync reliability & UX:** Added one-time `sync_degraded` transition alerts, live search + source filter chips on `/deals`, **Saved at checkout (TPD)** summary stat on `/` and `/history`, and `schema_meta` version tracking (`v3`).

### `0.2.0` — 2026-12-21
- **Automated Coupon Book OCR Sync:** Added `app/services/coupon_ocr.py` with upscaled green-channel Tesseract TSV spatial card extraction (`SAVE $XX*` → item numbers & product titles), SQLite page caching (`coupon_pages`) so each book is scanned once, and automatic brand-keyword fallback matching for variable-SKU items (*"Item numbers vary."*, e.g. Huggies® Plus Diapers) with **View Coupon Scan ↗** links.
- Added single-flight sync locking (`threading.Lock`) and automatic 24-hour cleanup of unreferenced preview uploads.
- Added `match_mode` / `match_type` incremental SQLite migrations so existing databases upgrade seamlessly.
- Documented persistent Linux `systemd` user-service management (`costco-adjust.service`).

### `0.1.0` — 2026-12-21
- Initial Phase 1 MVP: Adjustments checklist, Receipts upload/paste/manual flow with Review & Confirm editor, Deals & Sources (Quick Add, Bulk Import text/CSV, Costco Insider RSS health check, Tier-2 experimental warehouse placeholder), History & CSV export, Settings (multi-warehouse management, policy rules, raw file retention, `ntfy`/webhook alerts), Docker Compose setup, Home Assistant guide, and this living in-app User Guide (`/guide`).
- Parser & guide refinement: Added support for Costco app receipt `***` item-description prefixes (e.g., `E 782796 ***KSWTR40PK`), numeric trailing tax-tier codes (e.g., `49.99 2`), barcode receipt-number detection, and automatic **Subtotal mismatch warnings** on the Review & Confirm screen; documented the right-column screenshot crop tip + exact Ubuntu Tesseract install command.
