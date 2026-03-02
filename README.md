# TBMT Hardware Crawler

This project builds a daily automation pipeline to crawl TBMT records,
extract hardware technical specifications, and store valid results in a
single database table: `tbmt_hardware`.

## Main Features

- Playwright-based search crawler (keyword default: `camera`)
- TBMT duplicate skip by `ma_tbmt` unique key
- Attachment download and text extraction (PDF, DOC/DOCX, XLS/XLSX, ZIP)
- Mandatory hardware-only filtering with skip reason codes
- Product type inference, technical spec cleanup, two-phase product matching
  (technical spec -> matched product name -> datasheet search)
- Per-device product matching (each TBMT item gets its own matched product + datasheet line)
- Supplier hints by device type (up to 5 suppliers per inferred product type)
- Datasheet search queries enriched by both `product_type` and supplier hints
- Product profile extraction + vector indexing to local `product_vector_index` table
- Safe item-level error handling (single failure does not stop full run)
- Structured logging and run summary metrics
- Anti-detection controls (session profile randomization, pacing, block detection)
- Web UI + REST API for browsing and filtering stored TBMT records

## Logging

- `TBMT_LOG_FORMAT=auto` (default): pretty log on interactive terminal, JSON when redirected to file.
- `TBMT_LOG_FORMAT=pretty`: force human-readable terminal format.
- `TBMT_LOG_FORMAT=json`: force JSON format.
- `TBMT_LOG_LEVEL=INFO|DEBUG|WARNING|ERROR` controls verbosity.

## Download Compatibility

- `TBMT_DOWNLOAD_PROXY_BASE_URL` (optional) lets the downloader call attachments through a local proxy host
  while keeping the same path/query from crawler links.
- When a document URL includes `fileId`, downloader also tries:
  `/api/download/file/browser/public?fileId=...` on both proxy host and source host as fallback.
- `TBMT_KEEP_DOWNLOADED_FILES=true` keeps downloaded attachments in `TBMT_DOWNLOAD_DIR` instead of deleting them
  after text extraction.

## Web Search

- Product matching web search uses DuckDuckGo HTML endpoint.
- `TBMT_WEB_SEARCH_PROVIDERS` is kept for compatibility (default: `duckduckgo`).
- `TBMT_WEB_SEARCH_RESULT_LIMIT` controls max links fetched per query (default: `10`).

## Vector Index

- `TBMT_VECTOR_INDEX_ENABLED=true|false` toggles product vector indexing.
- `TBMT_VECTOR_EMBEDDING_DIMENSIONS` controls hash-embedding size (default: `192`).
- Vectors are stored in DB table `product_vector_index`.

## Quick Start

1. Install dependencies:

```bash
pip install -e ".[dev]"
playwright install chromium
```

2. Configure environment:

```bash
cp .env.example .env
```

3. Run one pipeline execution:

```bash
python -m src.main
```

4. Run API + UI server:

```bash
python -m src.main --serve
```

Then open `http://127.0.0.1:8080`.

5. Backfill existing records (recompute `product_type` summary + `suppliers`):

```bash
python -m src.main --backfill-product-types
```

## Database

The app auto-creates the table through SQLAlchemy metadata on startup.
For production, use the SQL migration in:

- `src/db/migrations/001_create_tbmt_hardware.sql`

## Scheduler (Cron)

See:

- `src/scheduler/cron.md`

## Project Report

Development report is written to:

- `docs/report`
# bidding
