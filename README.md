# Lead-Intelligence Scraper & SQL Data Bank

An async web-scraping suite that harvests company profiles, reviews, and decision-maker
contact details from B2B directories (Clutch, Wellfound) and consolidates them into a
normalized **SQL Server** "data bank" used for sales lead generation.

## Features

- **Async Playwright scrapers** for Clutch company listings, Clutch reviews, and Wellfound
  job/company pages with pagination, lazy-scroll handling, and resumable progress tracking.
- **Anti-bot stealth layer** — injected init scripts that spoof `navigator.webdriver`,
  plugins, languages, WebGL vendor/renderer, and Chrome runtime to evade automation
  detection (see `stealthcheck.py` for the verification harness).
- **Contact enrichment** — regex extraction of emails, phone numbers, and LinkedIn URLs
  from profile pages.
- **Normalized SQL Server schema** with deduplication, foreign-key reconciliation, and
  incremental sync:

  ```
  Source ─┬─> BaseOrganizationInfo ─┬─> OrganizationInfo ─┬─> ContactPersonInfo
          │                          │                     └─> Reviews
          └──────────────────────────┴─────────────────────────┘
  ```

## Files

| File | Purpose |
|------|---------|
| `clutch.py` | Async scraper for Clutch profile reviews (paginated). |
| `companies.py` | Async scraper for Clutch company directory listings. |
| `wellfound.py` | Wellfound company/job scraper with website + contact discovery. |
| `stealthcheck.py` | Stealth/anti-detection verification harness. |
| `sql_integration.py` | SQL Server layer: schema creation, normalized inserts, dedup, FK fixes. |
| `sql.py` | Orchestrates scraping + SQL Server persistence end-to-end. |

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
```

Configure your SQL Server connection (server/database) via environment variables or by
editing the constants at the top of `sql.py`. Copy `.env.example` to `.env` for any
credentials — **never commit real credentials, cookies, or auth state**.

## Run

```bash
python sql.py          # scrape + persist to SQL Server
python clutch.py       # standalone Clutch review scrape -> CSV
python companies.py    # standalone Clutch company directory scrape -> XLSX
```

## Tech

Python, Playwright (async), SQL Server (pyodbc), pandas, regex.

> Built as part of a lead-generation data-bank initiative. Scraped data files, login
> state, and cookies are intentionally git-ignored.
