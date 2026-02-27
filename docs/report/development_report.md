# Development Report - TBMT Hardware Crawler

Date: 2026-02-26

## 1) Objective for This Development Round

Develop the program according to the rebuilt plan in `docs/plan/implementation_plan.md`,
with focus on:
- crawler hardening (popup + anti-detection + block handling),
- API/UI delivery for data browsing,
- repository filtering/pagination support,
- updated tests and verification run.

## 2) Implemented Work

### 2.1 Crawler Hardening and Anti-Detection

Implemented new modules:
- `src/crawler/anti_detection.py`
- `src/crawler/popup.py`
- `src/crawler/guard.py`

Integrated into crawler flow:
- `src/crawler/search.py`
- `src/crawler/detail.py`
- `src/services/pipeline.py`

Delivered behaviors:
- Session profile randomization:
  - randomized User-Agent
  - realistic viewport
  - locale/timezone context
  - webdriver masking script
- Human-like pacing:
  - randomized action delays
  - gradual scroll before parsing
  - randomized wait between TBMT detail pages
- Popup handling (mandatory):
  - detect dialog/overlay/modal
  - close with role/text/button fallback
  - log `popup_detected`, `popup_closed`, `popup_close_failed`
  - skip item/page if popup cannot be closed
- Block/captcha detection:
  - detect block signals in page content
  - raise stop condition and end crawl conservatively
  - log detection-block events

### 2.2 Pipeline and Metrics Extension

Updated:
- `src/services/pipeline.py`
- `src/services/metrics.py`

New runtime controls:
- max TBMT processed per run (`max_tbmt_per_run`)
- jitter between TBMT pages
- detection-block stop behavior

New run metrics fields:
- `detection_block_events`
- `popup_detected_events`
- `popup_close_failures`

### 2.3 Product Matching Upgrade

Updated:
- `src/ai/product_matcher.py`

Enhancements:
- optional web search path (`duckduckgo html endpoint`) with safe fallback
- official-domain preference by product category
- datasheet-likelihood URL detection
- resilient behavior when web search is unavailable (does not crash pipeline)

### 2.4 Database Query Layer for API/UI

Updated:
- `src/db/repository.py`

Added:
- `TbmtQueryFilters`
- `TbmtRecord` DTO with `to_dict()`
- list endpoint support:
  - filters (`ma_tbmt`, `product_type`, `matched_product_name`, date range)
  - pagination (`page`, `page_size`)
  - sort by `created_at` asc/desc
- record detail fetch by `id`

### 2.5 Web API + Web UI

Implemented:
- `src/web/server.py`
- `src/web/static/index.html`
- `src/web/__init__.py`

Delivered API routes:
- `GET /tbmt`
- `GET /tbmt/{id}`
- `GET /health`

UI features delivered:
- filter by `ma_tbmt`, `product_type`, `matched_product_name`
- date-range filter
- server-side pagination
- sort by `created_at`
- truncated technical spec with expandable view
- datasheet open in new tab

### 2.6 Runtime and Config Updates

Updated:
- `src/config.py`
- `src/main.py`
- `.env.example`
- `README.md`

Key additions:
- anti-detection and pacing env settings
- web search toggle
- API host/port/page-size settings
- server mode: `python -m src.main --serve`

## 3) Verification and Test Results

Executed on 2026-02-26:
- `python3 -m compileall src tests` -> PASS
- `pytest -q` -> `16 passed, 2 skipped`

New tests added:
- `tests/test_popup_handler.py`
- `tests/test_guard.py`
- `tests/test_product_matcher.py`
- `tests/test_repository_query.py`
- `tests/test_web_server_utils.py`

Existing tests retained and passing:
- `tests/test_selectors.py`
- `tests/test_classifier.py`
- `tests/test_repository.py`
- `tests/test_extractor_routing.py`

## 4) Compliance Status vs Plan

Now implemented in code:
- popup handling requirement
- anti-detection strategy basics (stealth + pacing + conservative stop)
- request control per run
- block/captcha detection and log
- API/UI filtering + pagination + detail endpoint
- extended logging metrics for popup/block events

Still requiring production hardening:
1. Real portal calibration for popup/selectors on live DOM variations.
2. Better search provider quality and confidence ranking for product matching.
3. End-to-end integration tests against real TBMT sample pages/documents.
4. Deployment checklist for external binaries (`antiword`, `xls2csv`, OCR stack).

## 5) Final Outcome

The codebase is now aligned with the rebuilt implementation plan at a practical,
runnable level, including crawler hardening, API/UI delivery, and updated test coverage.
