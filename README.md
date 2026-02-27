# TBMT Hardware Crawler

This project builds a daily automation pipeline to crawl TBMT records,
extract hardware technical specifications, and store valid results in a
single database table: `tbmt_hardware`.

## Main Features

- Playwright-based search crawler (keyword default: `camera`)
- TBMT duplicate skip by `ma_tbmt` unique key
- Attachment download and text extraction (PDF, DOC/DOCX, XLS/XLSX, ZIP)
- Mandatory hardware-only filtering with skip reason codes
- Product type inference, technical spec cleanup, product matching
- Safe item-level error handling (single failure does not stop full run)
- Structured logging and run summary metrics
- Anti-detection controls (session profile randomization, pacing, block detection)
- Web UI + REST API for browsing and filtering stored TBMT records

## Logging

- `TBMT_LOG_FORMAT=auto` (default): pretty log on interactive terminal, JSON when redirected to file.
- `TBMT_LOG_FORMAT=pretty`: force human-readable terminal format.
- `TBMT_LOG_FORMAT=json`: force JSON format.
- `TBMT_LOG_LEVEL=INFO|DEBUG|WARNING|ERROR` controls verbosity.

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
