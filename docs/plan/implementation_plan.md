# TBMT Hardware Crawler - Rule-Driven Implementation Plan

This plan is rebuilt directly from `rules.md` and is the source of truth for implementation order, acceptance criteria, and compliance checks.

## 1) Goal

Build a daily automated TBMT crawler that:
- Searches keyword `camera` on Vietnam National Procurement Network.
- Processes each TBMT independently without crashing the whole run.
- Keeps only tangible hardware procurements with technical specs.
- Infers product type, matches real product, stores datasheet URL.
- Saves output in one table `tbmt_hardware` and skips duplicates.
- Exposes Web UI + REST API for filtering and viewing records.
- Applies anti-detection behavior to reduce block risk.

## 2) Fixed Constraints from Rules

- Run schedule: once per day via cron.
- Browser automation: Playwright preferred, headless by default.
- No multithreading, no proxy rotation.
- Do not download datasheet files, only store URL.
- Insert only when all gate conditions pass.
- Mandatory popup handling before page interaction.

## 3) Rule-to-Work Traceability

| Rule Section | Mandatory Requirement | Implementation Work Package |
|---|---|---|
| 1-2 | Daily pipeline with fault isolation | `services/pipeline.py`, cron entry, item-level try/except |
| 3 | One table `tbmt_hardware`, unique `ma_tbmt` | `db/models.py`, migration SQL, repository duplicate gate |
| 4.1 | Selector priority order + fallback logging | `crawler/selectors.py`, selector retry chain |
| 4.2 | Search flow for keyword `camera` | `crawler/search.py` |
| 4.3 | Popup/modal detection and close (mandatory) | new `crawler/popup.py`, integrate in search/detail |
| 5 | Detail page parse + attachment discovery | `crawler/detail.py` |
| 6 | Text extraction for PDF/DOC/DOCX + OCR | `files/extractor.py`, `files/ocr.py` |
| 7 | Hardware-only filter with reason codes | `ai/classifier.py` |
| 8 | Infer and validate `product_type` | `ai/spec_extractor.py` |
| 9 | Extract cleaned `technical_spec_text` | `ai/spec_extractor.py` |
| 10 | Match commercial product using web search | `ai/product_matcher.py` with search provider adapter |
| 11 | Extract direct official datasheet URL | `ai/product_matcher.py` |
| 12 | Anti-detection behavior and conservative stop logic | crawler session policy + detection guards |
| 13 | Web UI + API (`GET /tbmt`, `GET /tbmt/{id}`) | API module + frontend module |
| 14 | Insert only when duplicate/hardware/spec gates pass | `services/pipeline.py`, repository guard |
| 15 | Skip on download/extract/classification failures | stage-level error handling and continue |
| 16 | Required run-level and popup/block logs | `services/logging_service.py`, metrics counters |

## 4) Phased Delivery Plan

### Phase 1 - Crawler Stability Baseline

Scope:
- Keep selector strategy exactly: role -> placeholder -> label -> text -> structural.
- Add robust selector failure logging.
- Add mandatory popup handling before using search box and before detail interactions.

Outputs:
- New popup utility with dialog/overlay/button text strategies (`Dong`, `Close`, `Tat`, `Dong y`, `Xac nhan`).
- Events: `popup_detected`, `popup_closed`, `popup_close_failed`.
- Search flow fixed to keyword `camera`.

Acceptance:
- Crawler can continue when popup exists.
- If popup cannot close, page is skipped and logged.
- No fragile auto-generated CSS class dependency in primary selectors.

### Phase 2 - Detail and Attachment Processing

Scope:
- Parse TBMT detail page and validate TBMT code.
- Collect technical files from `Hồ sơ mời thầu` / `Yêu cầu về kỹ thuật` context.
- Support format routing: PDF, DOC, DOCX and common docs.

Outputs:
- Attachment collector with context-aware filtering.
- Per-file download error handling and skip logic.

Acceptance:
- No technical file -> skip TBMT.
- File download failure does not stop run.

### Phase 3 - Text Extraction and Normalization

Scope:
- Extract clean Vietnamese plain text.
- PDF text extraction first, OCR fallback if no text layer.
- DOC/DOCX.

Outputs:
- Deterministic extractor routing with format-specific handlers.
- Normalized text pipeline suitable for classification.

Acceptance:
- OCR path executed when PDF has no extractable text.
- Unsupported files are logged and skipped safely.

### Phase 4 - Hardware Filtering and Spec Intelligence

Scope:
- Mandatory hardware-only classification.
- Enforce reason codes: `NON_HARDWARE_PROCUREMENT`, `NO_TECHNICAL_SPECIFICATION_FOUND`.
- Infer `product_type` only when hardware is confirmed.
- Extract structured technical requirements and strip legal/admin noise.

Outputs:
- Classifier and spec extractor aligned with rule indicators.
- Gate to reject service/software outcomes.

Acceptance:
- Non-hardware/service TBMT never inserted.
- Empty or non-technical extracted text never inserted.

### Phase 5 - Product Matching and Datasheet

Scope:
- Match real commercial hardware product from extracted specs.
- Prefer official manufacturer domains.
- Store direct datasheet URL only, never download datasheet.

Outputs:
- Product matching provider abstraction.
- Datasheet URL validator (official domain preference, direct link detection).

Acceptance:
- `matched_product_name` and `datasheet_url` can be NULL when not found.
- Matching step failure does not crash run.

### Phase 6 - Anti-Detection Controls

Scope:
- Browser stealth: user-agent randomization, realistic viewport, timezone/locale, automation flag hardening.
- Human-like interaction: randomized waits, gradual scroll, avoid rapid navigation.
- Request control: max TBMT per run and jitter between detail pages.
- Detection guard: if captcha/blocked page is detected, stop session conservatively and log.

Outputs:
- Session policy config in `config.py`.
- Block-detection event model and stop behavior.

Acceptance:
- Detection signal triggers stop + log; no aggressive retry loop.
- Request pacing is applied consistently.

### Phase 7 - Web API and UI

Scope:
- REST API: `GET /tbmt` with filters (`ma_tbmt`, `product_type`, `matched_product_name`, `from_date`, `to_date`, `page`, `page_size`), and `GET /tbmt/{id}`.
- Server-side pagination and sorting.
- UI table for filtering and record browsing.

Outputs:
- API service with repository-backed query builder.
- Frontend page with filter form, pagination, sort by `created_at`, truncated spec with expand, datasheet opens in new tab.

Acceptance:
- UI supports all rule-defined filters.
- API returns pagination metadata and stable ordering.

### Phase 8 - Operations, Logging, and Hardening

Scope:
- Daily cron execution.
- Full metrics and structured logging.
- End-to-end resilience validation.

Required run logs:
- Crawl start time.
- TBMT total found.
- Skipped duplicate.
- Skipped non-hardware.
- Skipped no technical spec.
- Success count.
- Errors.
- Detection/block events.
- Popup detected events.
- Popup close failures.

Acceptance:
- One TBMT failure never crashes daily job.
- Run summary always emitted at end of run.

## 5) Insert Gate Definition (Non-Negotiable)

Insert into `tbmt_hardware` only when all are true:
- `ma_tbmt` does not already exist.
- Classification confirms hardware procurement.
- `technical_spec_text` is non-empty and technical.

If any condition fails, skip TBMT and log reason.

## 6) Test Plan (Aligned with Rules)

Unit tests:
- Selector resolver fallback order and failure logging.
- Popup handler success/failure paths.
- Attachment filtering and extension routing.
- OCR fallback trigger logic.
- Classifier reason code mapping.
- Insert gate behavior and duplicate skip.

Integration tests:
- Search -> detail -> extraction -> classification -> insert flow.
- Session behavior on blocked/captcha simulation.

API/UI tests:
- `/tbmt` filtering, pagination, date range, sorting.
- `/tbmt/{id}` data integrity.
- UI table behavior for truncated/expanded spec and datasheet link.

Resilience tests:
- Broken links, unsupported format, extraction errors, classifier failure.
- Popup cannot close case and skip behavior.

## 7) Execution Order and Milestones

1. Phase 1 + Phase 2 (crawler reliability first).
2. Phase 3 + Phase 4 (document intelligence gates).
3. Phase 5 (matching and datasheet completion).
4. Phase 6 (anti-detection hardening).
5. Phase 7 (API/UI delivery).
6. Phase 8 (operations and release readiness).

Milestone completion rule:
- A milestone is complete only when its acceptance checks and tests pass.

## 8) Final Compliance Checklist

- [ ] Daily cron run configured.
- [ ] One-table schema exactly as rules.
- [ ] Unique duplicate skip by `ma_tbmt`.
- [ ] Selector priority order enforced.
- [ ] Popup handling mandatory and logged.
- [ ] Detail page technical files discovered correctly.
- [ ] PDF OCR fallback works.
- [ ] DOC/DOCX works.
- [ ] Non-hardware procurements skipped with reason code.
- [ ] No technical spec skipped with reason code.
- [ ] `product_type` inferred only for hardware.
- [ ] `technical_spec_text` cleaned and stored.
- [ ] Product match + official datasheet URL attempted.
- [ ] Datasheet file is never downloaded.
- [ ] Anti-detection controls active.
- [ ] Block/captcha causes conservative session stop.
- [ ] API endpoints delivered with pagination/filtering.
- [ ] Web UI delivered with server-side filtering and pagination.
- [ ] Full required run logs emitted.
- [ ] Per-item failures never crash whole job.
