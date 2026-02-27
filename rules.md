# TBMT HARDWARE CRAWLER SYSTEM

---

## 1. OBJECTIVE

Build an automated system that:

1. Crawls the website:
Hệ thống mạng đấu thầu quốc gia (Vietnam National Procurement Network)
2. Searches daily for keyword: "camera"
3. Processes each TBMT result
4. Extracts technical specifications of tangible hardware only
5. Matches commercial hardware product
6. Stores product name and datasheet URL
7. Saves all information into a single database table
8. Skips TBMT already stored in database
9. Provides a Web UI to view and filter stored data
10. Implements anti-detection techniques to reduce blocking risk

System runs automatically once per day.

---

## 2. EXECUTION MODE

- Run automatically via cron job (1 time per day)
- Use headless browser automation (Playwright preferred)
- No multi-threading required
- No proxy rotation required
- No datasheet downloading (only store URL)
- System must not crash if one TBMT fails

---

## 3. DATABASE DESIGN

Use ONE single table:

Table name: tbmt_hardware

Fields:

- id (primary key)
- ma_tbmt (string, UNIQUE, required)
- title (text)
- product_type (string)
- technical_spec_text (long text)
- matched_product_name (string, nullable)
- datasheet_url (string, nullable)
- source_url (string)
- created_at (timestamp)

Rules:

- ma_tbmt MUST be UNIQUE
- If ma_tbmt already exists → skip TBMT entirely

---

## 4. WEB CRAWLING RULES

### 4.1 Selector Strategy (Stability First)

Do NOT rely on fragile CSS classes.

Priority order:

1. get_by_role()
2. get_by_placeholder()
3. get_by_label()
4. text-based matching
5. structural fallback

Avoid:

- Auto-generated class names
- Absolute XPaths

If selector fails:

- Retry using alternative locator strategy
- Log selector failure

---

### 4.2 Search Flow

1. Open homepage
2. Locate search box
3. Enter keyword: "camera"
4. Submit search
5. Wait for results

For each search result:

- Extract:
    - TBMT code (ma_tbmt)
    - Title
    - Detail page URL

Before processing:
Check database for ma_tbmt.
If exists → skip.

---

### 4.3 POPUP HANDLING (MANDATORY)

When accessing homepage or navigating to detail pages,
system MUST detect and close any popup/modal if present.

Possible popup types:

- Announcement modal
- Notification banner
- Cookie consent
- Overlay blocking interaction
- Login suggestion popup

Detection strategy:

1. Detect visible modal/dialog elements
2. Detect overlay blocking screen interaction
3. Look for buttons containing text such as:
    - Đóng
    - Close
    - Tắt
    - Đồng ý
    - Xác nhận
4. Prefer role-based selection:
    - get_by_role("dialog")
    - get_by_role("button", name="Đóng")
5. If popup exists:
    - Click close button
    - Wait for overlay to disappear
    - Confirm page is interactable before continuing

Rules:

- Popup handling must NOT crash system
- If popup cannot be closed → log event and skip page
- Always check popup BEFORE interacting with search box

---

## 5. DETAIL PAGE PROCESSING

Inside each TBMT detail page:

1. Confirm TBMT code
2. Locate:
    - Hồ sơ mời thầu
    - Tài liệu đính kèm
3. Download technical requirement files (if available)

Supported formats:

- PDF
- DOC/DOCX
- XLS/XLSX
- ZIP (if contains document)
- Other common document formats

If no technical file found:
Skip TBMT

---

## 6. FILE PROCESSING

After downloading file:

1. Extract text content

If PDF:

- Attempt text extraction
- If no extractable text → apply OCR

If DOC/DOCX:

- Convert to text

If XLS/XLSX:

- Extract textual cells

Output:
Cleaned Vietnamese plain text

---

## 7. HARDWARE-ONLY DETECTION (MANDATORY FILTER)

System MUST only process tangible physical hardware equipment.

DO NOT process:

- Software-only procurement
- IT services
- Consulting services
- Maintenance contracts
- Training services
- Subscription services
- Cloud services
- System integration services without clear hardware breakdown

---

### 7.1 Detection Logic

After text extraction:

AI must determine whether document contains
technical specifications of tangible hardware.

Indicators of valid hardware:

- Physical measurable parameters (size, weight, voltage, resolution, capacity, dimensions, ports, connectors)
- Configuration tables
- Hardware model references
- Device quantity
- Technical performance metrics

If document mainly contains:

- Legal terms
- Administrative instructions
- Implementation plans
- Service descriptions
- Software licensing

Then:
SKIP TBMT

Log reason:
"NON_HARDWARE_PROCUREMENT"

If no technical specification detected:
SKIP TBMT

Log reason:
"NO_TECHNICAL_SPECIFICATION_FOUND"

---

## 8. PRODUCT TYPE IDENTIFICATION

If hardware technical specifications exist:

1. AI must infer product_type
2. Must represent tangible hardware category
3. Store in:

product_type (string)

If AI determines product is software/service:
SKIP TBMT

---

## 9. TECHNICAL SPEC EXTRACTION

AI must:

1. Extract structured hardware technical requirements
2. Remove legal/administrative text
3. Preserve measurable parameters
4. Preserve performance metrics
5. Preserve quantity if available

Store in:
technical_spec_text

---

## 10. PRODUCT MATCHING

Using extracted technical specifications:

1. Perform web search
2. Identify real commercial hardware product matching most specifications
3. Prefer official manufacturer websites
4. Select best match

Store:
matched_product_name

If no suitable product found:
Leave field NULL

---

## 11. DATASHEET URL EXTRACTION

After product identified:

1. Locate official datasheet page
2. Extract direct datasheet URL
3. Do NOT download file
4. Prefer official manufacturer domain

Store:
datasheet_url

If not found:
Leave NULL

---

## 12. ANTI-DETECTION STRATEGY

System must reduce risk of being blocked by target website.

### 12.1 Browser Stealth

- Use non-headless mode if needed
- Randomize User-Agent
- Enable realistic viewport
- Enable timezone & locale
- Mask automation indicators
- Disable obvious automation flags

### 12.2 Human-like Interaction

- Random delay between actions
- Random delay before clicking
- Scroll gradually
- Avoid rapid navigation
- Wait for popup animations to complete before clicking

### 12.3 Request Control

- Limit number of TBMT processed per run
- Do not send excessive requests
- Add randomized wait between TBMT pages

### 12.4 Error Handling

If detection suspected (captcha / blocked page):

- Stop crawl session
- Log event
- Do not retry aggressively

System must behave conservatively.

---

## 13. WEB UI (FRONTEND REQUIREMENT)

System must provide a web interface to view and filter stored data.

### 13.1 Features

User can:

- Search by ma_tbmt
- Filter by product_type
- Search by product name
- Filter by date range
- View technical specification text
- Open datasheet URL
- Sort by created_at
- Pagination required

---

### 13.2 Backend API

Provide REST API:

- GET /tbmt
    - query parameters:
        - ma_tbmt
        - product_type
        - matched_product_name
        - from_date
        - to_date
        - page
        - page_size
- GET /tbmt/{id}

Response must support pagination.

---

### 13.3 UI Requirements

- Clean table layout
- Server-side filtering
- Pagination
- Basic sorting
- Display truncated spec with expandable view
- Open datasheet link in new tab

---

## 14. INSERT LOGIC

Insert into database only if:

- ma_tbmt not exists
- Hardware detected
- Technical specifications extracted

System must not insert incomplete or irrelevant entries.

---

## 15. ERROR HANDLING

- If file download fails → skip TBMT
- If text extraction fails → log and skip
- If classification fails → skip
- Continue processing remaining TBMT
- Never crash entire daily job

---

## 16. LOGGING

Log:

- Crawl start time
- TBMT total found
- TBMT skipped (duplicate)
- TBMT skipped (non-hardware)
- TBMT skipped (no technical spec)
- Successfully processed count
- Errors
- Detection/block events
- Popup detected events
- Popup close failures

---

END OF RULES