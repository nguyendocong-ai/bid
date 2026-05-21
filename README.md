# TBMT Hardware Crawler

Dự án này xây dựng pipeline tự động chạy hằng ngày để crawl các bản ghi TBMT,
trích xuất thông số kỹ thuật phần cứng, và lưu kết quả hợp lệ vào một bảng duy nhất:
`tbmt_hardware`.

## Tính năng chính

- Crawl trang tìm kiếm bằng Playwright (từ khóa mặc định: `camera`)
- Bỏ qua bản ghi TBMT trùng theo khóa duy nhất `ma_tbmt`
- Tải tệp đính kèm và trích xuất văn bản (PDF, DOC/DOCX, XLS/XLSX, ZIP)
- Lọc bắt buộc chỉ giữ gói thầu phần cứng, có mã lý do bỏ qua
- Suy luận `product_type` và làm sạch `technical_spec`
- Retrieval theo vector theo hướng catalog-first: lấy top-k datasheet phù hợp cho từng thiết bị từ `technical_spec`
- Gợi ý nhà cung cấp theo loại thiết bị (tối đa 5 nhà cung cấp mỗi loại)
- Truy vấn datasheet có bổ sung cả `product_type` và supplier hints
- Trích xuất product profile và index vector vào bảng `product_vector_index`
- Build catalog datasheet theo `product_type + supplier`, sau đó retrieval theo `technical_spec`
- Xử lý lỗi theo từng item, lỗi 1 item không làm dừng toàn bộ run
- Ghi log có cấu trúc và thống kê tổng kết mỗi lần chạy
- Có cơ chế giảm bị phát hiện bot (ngẫu nhiên profile, pacing, block detection)
- Web UI + REST API để xem và lọc dữ liệu TBMT đã lưu
- Hybrid LLM requirement parser tùy chọn: giữ rule-based parser làm mặc định, chỉ fallback sang LLM khi parse fail hoặc confidence thấp

## Ghi log

- `TBMT_LOG_FORMAT=auto` (mặc định): hiển thị log dễ đọc trên terminal; nếu redirect ra file sẽ dùng JSON.
- `TBMT_LOG_FORMAT=pretty`: bắt buộc định dạng dễ đọc cho người.
- `TBMT_LOG_FORMAT=json`: bắt buộc định dạng JSON.
- `TBMT_LOG_LEVEL=INFO|DEBUG|WARNING|ERROR`: điều chỉnh mức độ chi tiết log.

## Tương thích tải tệp

- `TBMT_AUTO_DOCUMENT_EXTRACTION_ENABLED=false`: tắt luồng tự động vào chi tiết TBMT để tải và trích xuất file kỹ thuật trong pipeline crawl. Luồng upload file thủ công trên UI/API không bị ảnh hưởng.
- `TBMT_DOWNLOAD_PROXY_BASE_URL` (tùy chọn): cho phép downloader tải tệp thông qua proxy host nội bộ, giữ nguyên path/query.
- Nếu URL tải tệp có `fileId`, downloader sẽ thử thêm endpoint fallback:
  `/api/download/file/browser/public?fileId=...` trên cả proxy host và source host.
- `TBMT_KEEP_DOWNLOADED_FILES=true`: giữ lại tệp đã tải trong `TBMT_DOWNLOAD_DIR` thay vì xóa sau khi trích xuất.

## Tìm kiếm web

- Tìm kiếm web cho product matching dùng DuckDuckGo HTML endpoint.
- `TBMT_WEB_SEARCH_ENABLED`: công tắc tổng cho web search.
- `TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED`: bật/tắt web search khi tìm supplier theo `product_type` (mặc định kế thừa `TBMT_WEB_SEARCH_ENABLED`).
- `TBMT_WEB_SEARCH_DATASHEET_ENABLED`: bật/tắt web search cho tìm datasheet URL (mặc định kế thừa `TBMT_WEB_SEARCH_ENABLED`).
- `TBMT_WEB_SEARCH_PROVIDERS` giữ lại để tương thích ngược (mặc định: `duckduckgo`).
- `TBMT_WEB_SEARCH_RESULT_LIMIT` giới hạn số link tối đa mỗi query (mặc định: `10`).
- Khuyến nghị khi build catalog từ nguồn chính chủ: đặt `TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED=false` để dùng curated supplier list theo `product_type`, giảm chậm và giảm nhiễu.

## Nạp URL (Crawl4AI)

- Catalog crawler ho tro URL seeding de lay danh sach URL tu sitemap/Common Crawl truoc khi crawl UI.
- Seeding la optional; neu chua cai `crawl4ai` thi he thong se tu dong fallback ve crawl UI hien tai.
- Cai dat them de bat seeding: `pip install crawl4ai`.
- Bien cau hinh:
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_ENABLED` (mac dinh: `true`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_SOURCE` (mac dinh: `sitemap+cc`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_MAX_URLS` (mac dinh: `4000`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_LIVE_CHECK` (mac dinh: `false`)
  - `TBMT_SUPPLIER_SITE_URL_SEEDING_PATTERN` (mac dinh: `*.pdf`)
  - `TBMT_SUPPLIER_SITE_SEED_ONLY_MODE` (mac dinh: `true`; `false` de bat crawl Playwright + mo product page fallback)
  - `TBMT_SUPPLIER_SITE_SEED_CACHE_ENABLED` (mac dinh: `true`)
  - `TBMT_SUPPLIER_SITE_SEED_CACHE_FILE` (mac dinh: `./tmp/supplier_seed_url_cache.txt`)

## Chỉ mục vector

- `TBMT_VECTOR_INDEX_ENABLED=true|false`: bật/tắt vector index.
- `TBMT_VECTOR_EMBEDDING_DIMENSIONS`: kích thước hash-embedding (mặc định: `192`).
- `TBMT_VECTOR_CATALOG_ONLY_MATCHING=true|false`: bỏ qua crawl datasheet theo từng TBMT, chỉ retrieval từ catalog vectors.
- `TBMT_VECTOR_STRICT_PRODUCT_TYPE_MATCHING=true|false`: khi `true`, retrieval chỉ lấy candidate cùng `product_type`; không fallback sang loại khác nếu scoped result rỗng.
- `TBMT_VECTOR_RETRIEVAL_TOP_K`: số kết quả datasheet trả về mỗi thiết bị (mặc định: `5`).
- `TBMT_VECTOR_RETRIEVAL_MIN_SCORE`: ngưỡng điểm retrieval (mặc định: `0.12`).
- `TBMT_VECTOR_SEARCH_BACKEND=sqlite|qdrant`: backend search vector. Default is `sqlite`. When set to `qdrant`, repository search falls back to SQLite if Qdrant raises an error.
- `TBMT_QDRANT_URL`, `TBMT_QDRANT_COLLECTION`, `TBMT_QDRANT_TIMEOUT_SECONDS`: Qdrant connection settings. Defaults are `http://127.0.0.1:6333`, `product_vectors`, and `10`.
- `TBMT_VECTOR_PRE_RERANK_LIMIT`: giới hạn cứng số candidate đưa vào rerank evidence/schema (mặc định: `10`; `0` để tắt).
- Sau khi đổi `TBMT_VECTOR_EMBEDDING_PROVIDER` / `TBMT_VECTOR_EMBEDDING_MODEL`, có thể re-embed trực tiếp các row hiện có trong `product_vector_index` bằng `python -m src.main --reindex-product-vectors` thay vì crawl lại catalog.
- Sync existing SQLite vectors into Qdrant with `python -m src.main --sync-qdrant-vectors`.
- `TBMT_XNK_VECTOR_INDEX_ENABLED=true|false`: bật/tắt index XNK spec vào `product_vector_index`.
- `TBMT_XNK_SPEC_HINTS_FILE`: đường dẫn file XNK spec JSON (mặc định: `./tmp/xnk_spec_hints.json`).
- `TBMT_XNK_SPEC_ENRICHMENT_ENABLED=true|false`: bật/tắt append/fallback XNK vào `technical_spec_text` TBMT (mặc định: `false`).
- Vector được lưu trong bảng `product_vector_index`.

## Bắt đầu nhanh

1. Cài dependencies:

```bash
pip install -e ".[dev]"
playwright install chromium
```

Nếu cần OCR cho PDF scan/image-only:

```bash
pip install -e ".[dev,ocr]"
sudo apt-get install -y tesseract-ocr tesseract-ocr-vie poppler-utils
```

Với PDF text có bảng kỹ thuật dạng Word/procurement, hệ thống ưu tiên `pdftotext -layout`
để giữ hàng/cột trước khi rơi về các backend khác. Trên Ubuntu/Debian, công cụ này nằm
trong gói `poppler-utils`.

Luồng upload UI/API mặc định dùng backend `hybrid` để ưu tiên đọc các file PDF khó
(pdftotext layout/Docling -> pypdf -> OCR fallback). Surya là backend tùy chọn và chỉ chạy khi chọn trực tiếp `pdf_backend=surya`.
MinerU cũng là backend tùy chọn, chạy trực tiếp với `pdf_backend=mineru` sau khi cài `mineru[all]`;
backend này không nằm trong `hybrid` mặc định vì có thể tải model và chạy rất nặng trên CPU.

Nếu thiếu OCR, các PDF scan sẽ không trích xuất được text và API/UI upload sẽ trả lỗi chỉ rõ là `OCR is unavailable`.

2. Cấu hình môi trường:

```bash
cp .env.example .env
```

3. Chạy pipeline một lần:

```bash
python -m src.main
```

4. Chạy API + UI server:

```bash
python -m src.main --serve
```

Server bind mặc định tại `0.0.0.0:8080`.
Truy cập local từ trình duyệt tại: `http://0.0.0.0:8080`.

## Hybrid LLM Parser

Project đã có sẵn lớp `src/services/llm_requirement_parser.py` để gắn thêm một semantic parser dùng LLM theo kiểu hybrid.

- `TechnicalRequirementParser` vẫn ưu tiên flow rule-based hiện tại.
- Nếu truyền thêm `llm_parser=...`, parser sẽ fallback sang LLM khi parse fail hoặc `confidence` thấp.
- Repo chưa khóa cứng vào một provider; chỉ cần cung cấp object có method `generate_json(...)`.
- Repo đã có sẵn client OpenRouter tại `src/services/openrouter_client.py` và client Codex CLI tại `src/services/codex_cli_client.py`.
- Auto-wiring OpenRouter hiện chỉ áp dụng cho luồng upload file người dùng qua `UploadRequirementSearchUseCase`.

Ví dụ tích hợp:

```python
from src.services.llm_requirement_parser import LlmRequirementParser
from src.services.requirement_parser import TechnicalRequirementParser


class MyRequirementLLMClient:
    def generate_json(self, *, system_prompt: str, user_prompt: str, schema_hint=None):
        # Goi provider thuc te o day va tra ve JSON dict
        ...


llm_parser = LlmRequirementParser(llm_client=MyRequirementLLMClient())
parser = TechnicalRequirementParser(
    llm_parser=llm_parser,
    llm_fallback_min_confidence=0.75,
)
```

Nếu muốn bật OpenRouter trực tiếp trong upload flow của UI/API, chỉ cần cấu hình env:

```env
TBMT_LLM_OPENROUTER_ENABLED=true
TBMT_OPENROUTER_API_KEY=sk-or-v1-...
TBMT_OPENROUTER_MODEL=tencent/hy3-preview:free
TBMT_OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
TBMT_OPENROUTER_SITE_URL=http://127.0.0.1:8080
TBMT_OPENROUTER_APP_NAME=TBMT Hardware Crawler
TBMT_OPENROUTER_TIMEOUT_SECONDS=90
TBMT_OPENROUTER_MAX_TOKENS=2048
TBMT_OPENROUTER_ENABLE_RESPONSE_HEALING=true
TBMT_LLM_FALLBACK_MIN_CONFIDENCE=0.75
```

Khi có `TBMT_OPENROUTER_API_KEY`, `UploadRequirementSearchUseCase` sẽ tự dựng parser hybrid và gọi OpenRouter khi cần fallback.

Nếu muốn dùng Codex CLI thay cho OpenRouter trong upload flow, đăng nhập Codex CLI trước:

```bash
codex login
```

Sau đó cấu hình env:

```env
TBMT_LLM_CODEX_ENABLED=true
TBMT_LLM_OPENROUTER_ENABLED=false
TBMT_CODEX_COMMAND=codex
TBMT_CODEX_MODEL=gpt-5.2
TBMT_CODEX_CWD=/home/mq/data_disk2T/cong/projects/bidding
TBMT_CODEX_SANDBOX=read-only
TBMT_CODEX_TIMEOUT_SECONDS=180
TBMT_CODEX_MAX_EXISTING_BLOCKS_PER_CALL=6
TBMT_LLM_FALLBACK_MIN_CONFIDENCE=0.75
```

Khi `TBMT_LLM_CODEX_ENABLED=true`, `UploadRequirementSearchUseCase` sẽ dùng `codex exec` làm remote LLM parser. Nếu bật cả Ollama local, Ollama vẫn chạy trước và Codex chỉ xử lý các block còn thiếu thông tin; nếu không bật Ollama, Codex là parser chính. OpenRouter chỉ được dùng khi Codex không bật.

Nếu muốn so sánh nhiều model trên cùng một input trước khi đổi `TBMT_OPENROUTER_MODEL`, dùng benchmark:

```bash
python3 scripts/benchmark_openrouter_models.py ./tmp/sample_spec.txt \
  --requested-product-type Monitor \
  --force-llm \
  --timeout-seconds 45 \
  --max-tokens 2048 \
  --max-existing-blocks-per-call 3 \
  --models tencent/hy3-preview:free,openai/gpt-4o-mini,anthropic/claude-3.5-haiku \
  --output ./tmp/openrouter-benchmark.json
```

Script này giữ nguyên input/extractor/parser rule-based, chỉ thay backend/model LLM để so:
- block count
- must-have / should-have / exclusions
- missing_info
- parser backend
- thời gian parse của từng model

Model local Ollama có thể truyền bằng prefix `ollama/`, ví dụ:

```bash
python3 scripts/benchmark_openrouter_models.py ./tmp/sample_spec.txt \
  --force-llm \
  --timeout-seconds 20 \
  --max-tokens 128 \
  --ollama-num-ctx 8192 \
  --max-existing-blocks-per-call 1 \
  --models ollama/qwen3:4b,tencent/hy3-preview:free \
  --output ./tmp/llm-benchmark.json
```

Lệnh chạy Ollama server local bằng bản `snap` đang dùng:

```bash
OLLAMA_HOST=127.0.0.1:11435 \
OLLAMA_MODELS=/var/snap/ollama/common/models \
OLLAMA_DEBUG=1 \
OLLAMA_LLM_LIBRARY=cuda_v12 \
LD_LIBRARY_PATH=/snap/ollama/112/lib/ollama:/snap/ollama/112/lib/ollama/cuda_v12:/usr/local/cuda/targets/x86_64-linux/lib:/lib/x86_64-linux-gnu \
/snap/ollama/112/bin/ollama serve
```

Nếu bỏ `--force-llm`, parser sẽ giữ hành vi thật của hệ thống: chỉ gọi LLM khi rule parser chưa đủ tự tin hoặc còn thiếu thông tin.

`--timeout-seconds` hữu ích khi benchmark các model free/chậm để fail sớm thay vì treo quá lâu trong một request. `--max-tokens` giúp tránh các lỗi credit/max_tokens trên một số model OpenRouter, hoặc giới hạn `num_predict` cho Ollama. `--ollama-num-ctx` hữu ích cho các model local cần context lớn hơn default của Ollama. `--max-existing-blocks-per-call` giúp giảm kích thước mỗi lần enrich block nếu muốn ưu tiên latency hơn throughput. Nếu benchmark bị `Ctrl+C`, script sẽ ghi partial report ra `--output` trước khi thoát.

5. Backfill dữ liệu đã có (tính lại `product_type` và `suppliers`):

```bash
python -m src.main --backfill-product-types
```

6. Build catalog vector datasheet theo `product_type + supplier`:

```bash
python -m src.main --build-datasheet-catalog
```

6a. Neu chi muon doi embedding cho row da co san trong `product_vector_index` ma khong crawl lai catalog:

```bash
python -m src.main --reindex-product-vectors
```

Co the scope hep hon bang filter hien co:

```bash
python -m src.main --reindex-product-vectors --catalog-product-type Monitor --catalog-supplier Dell
```

6a. Backfill raw datasheet text cache cho UI spec extraction, tach biet voi retrieval content:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-text-cache
```

Neu muon chay mot lenh nhung van spawn nhieu batch con song song:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-text-cache-parallel --datasheet-text-cache-batch-count 4 --datasheet-text-cache-parallel-workers 4
```

- lenh nay se spawn 4 child processes
- moi child process tu dong nhan `batch_index` rieng
- moi batch duoc tach `TBMT_DOWNLOAD_DIR` rieng
- man hinh chi stream cac dong progress/warning/error cua tung batch voi prefix `dtc X/Y`
- parent process se in them dong tong hop tien do voi prefix `dtc summary`
  - gom `processed_urls`, `progress_pct`, `urls_per_second`, `eta_minutes`, va `silent_batches`
- neu khong co progress moi, parent process van in heartbeat tong hop dinh ky de biet job van dang chay
- log tung batch duoc luu trong `tmp/datasheet_text_cache_parallel_logs`

Neu muon chia nho thanh nhieu dot de tranh run qua dai, co the chay theo batch xac dinh:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-text-cache --datasheet-text-cache-batch-count 10 --datasheet-text-cache-batch-index 1
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-text-cache --datasheet-text-cache-batch-count 10 --datasheet-text-cache-batch-index 2
```

- `batch-count`: tong so phan muon chia
- `batch-index`: phan dang chay, tinh tu `1`
- log/output se them `selected_urls`, `batch_index`, `batch_count`

6aa. Backfill datasheet metadata tu DB hien co, uu tien enrich tu raw text cache neu da co:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-metadata
```

Neu muon dung Ollama de tie-break cac datasheet dang de phan loai sai khi backfill metadata:

```env
TBMT_DATASHEET_OLLAMA_ENABLED=true
TBMT_DATASHEET_OLLAMA_MIN_CONFIDENCE=0.8
TBMT_OLLAMA_MODEL=qwen3:4b
TBMT_OLLAMA_BASE_URL=http://127.0.0.1:11435
```

Luong nay van giu rule-based classification lam lop chinh; Ollama chi chen vao cac row co xung dot tin hieu hoac rule chua du chac chan.

Neu muon xuat audit de review tung quyet dinh `current -> rule -> ollama -> final` sau moi lan backfill metadata:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-metadata --backfill-datasheet-metadata-audit
```

Mac dinh file audit duoc ghi vao `./tmp/audit/` duoi dang `.jsonl` va `.csv`. Co the doi thu muc dich bang env `TBMT_DATASHEET_METADATA_AUDIT_DIR`.

6ab. Backfill datasheet structured specs tu raw text cache de UI co the dung spec da parse san:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-structured-specs
```

Neu muon bat Ollama de bo sung them `label/value` khi rule extractor ra qua it field, bat them:

```env
TBMT_DATASHEET_STRUCTURED_SPECS_OLLAMA_ENABLED=true
TBMT_DATASHEET_STRUCTURED_SPECS_OLLAMA_MIN_RULE_ENTRIES=3
TBMT_OLLAMA_MODEL=qwen3:4b
TBMT_OLLAMA_BASE_URL=http://127.0.0.1:11435
```

Luong nay van giu rule extractor lam nguon chinh. Ollama chi duoc goi khi datasheet dang `low coverage`, va chi bo sung them cac cap `label/value` hop le sau khi qua validator. Log/result se co them:

- `ollama_candidate_urls`
- `ollama_requests`
- `ollama_applied`
- `ollama_failures`

6ac. Backfill datasheet normalized specs tu structured specs da luu san:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-datasheet-normalized-specs
```

6ad. Backfill TBMT normalized specs tu `technical_spec_text` de vector query va rerank dung field monitor da chuan hoa:

```bash
.\bidding-env\Scripts\python -m src.main --backfill-tbmt-normalized-specs
```

6b. Build catalog vector tu Open Icecat:

```bash
.\bidding-env\Scripts\python -m src.main --build-icecat-catalog \
  --icecat-username your_icecat_user \
  --icecat-password your_icecat_password \
  --icecat-max-workers 8 \
  --icecat-cache-enabled true \
  --icecat-cache-dir ./tmp/icecat_cache \
  --icecat-category-keyword monitor,server,switch
```

6c. Co the dua cau hinh Open Icecat vao `.env`:

```env
TBMT_ICECAT_USERNAME=your_icecat_user
TBMT_ICECAT_PASSWORD=your_icecat_password
TBMT_ICECAT_LANGUAGE=EN
TBMT_ICECAT_MAX_PRODUCTS=300
TBMT_ICECAT_MAX_INDEX_ENTRIES=200000
TBMT_ICECAT_TIMEOUT_SECONDS=30
TBMT_ICECAT_MAX_WORKERS=8
TBMT_ICECAT_CACHE_ENABLED=true
TBMT_ICECAT_CACHE_DIR=./tmp/icecat_cache
TBMT_ICECAT_INDEX_CACHE_TTL_SECONDS=86400
TBMT_ICECAT_CATEGORY_KEYWORD=monitor,server,switch
TBMT_ICECAT_RAW_INPUT=./tmp/icecat_raw_items.json
TBMT_ICECAT_RAW_OUTPUT=./tmp/icecat_raw_items.json
TBMT_ICECAT_CLASSIFIED_INPUT=./tmp/icecat_catalog_items.json
TBMT_ICECAT_CLASSIFIED_OUTPUT=./tmp/icecat_catalog_items.json
TBMT_ICECAT_INCREMENTAL_MODE=false
```

Preset nhanh goi y cho lan build dau:

```env
TBMT_ICECAT_MAX_PRODUCTS=60
TBMT_ICECAT_MAX_INDEX_ENTRIES=15000
TBMT_ICECAT_MAX_WORKERS=12
TBMT_ICECAT_CATEGORY_KEYWORD=monitor,display,server,switch,camera,nas
```

Preset coverage goi y de lay nhieu row hon:

```env
TBMT_ICECAT_MAX_PRODUCTS=150
TBMT_ICECAT_MAX_INDEX_ENTRIES=60000
TBMT_ICECAT_TIMEOUT_SECONDS=60
TBMT_ICECAT_MAX_WORKERS=12
TBMT_ICECAT_CATEGORY_KEYWORD=monitor,display,server,switch,ethernet,cable,storage,nas,camera,webcam,cctv,surveillance,dome,bullet,ptz
```

```bash
.\bidding-env\Scripts\python -m src.main --build-icecat-catalog
```
- Khuyen nghi cho Icecat: dung luong tach rieng 3 buoc de de dung giua chung va de doc tien do:

```bash
.\bidding-env\Scripts\python -m src.main --crawl-icecat-raw
.\bidding-env\Scripts\python -m src.main --classify-icecat
.\bidding-env\Scripts\python -m src.main --index-icecat --icecat-incremental
```

- Luong nay huu ich khi ban muon doi classifier/rule va chi chay lai `classify + index` ma khong can crawl lai.
- Hoac dung script PowerShell:

```powershell
.\scripts\run_icecat_stepwise.ps1
```

- Moi buoc deu co `elapsed_seconds` trong output:
  - `--crawl-icecat-raw`: thoi gian crawl raw
  - `--classify-icecat`: thoi gian classify
  - `--index-icecat`: thoi gian index
- Khi doc log/index:
  - `new_items_appended > 0` -> preset dang mo rong that
  - `new_items_appended = 0` -> dang chu yeu quet lai vung cu
  - Neu da cham `max_products`, uu tien tang `TBMT_ICECAT_MAX_PRODUCTS` truoc
- Nen dung `.\bidding-env\Scripts\python` thay vi `python` he thong, vi cac dependency cua project nam trong venv.

Ghi chu:
- `TBMT_ICECAT_INCREMENTAL_MODE=true` hoac `--icecat-incremental` se giu lai `ICECAT-CATALOG` cu va chi append/update them row.
- `--icecat-full-rebuild` se xoa `ICECAT-CATALOG` cu roi build lai tu dau.

7. Build catalog trước, sau đó chạy crawl TBMT trong 1 lệnh:

```bash
python -m src.main --build-catalog-first
```

8. Tự crawl dữ liệu XNK từ UN Comtrade (cần API key):

```bash
python -m src.main --crawl-xnk --xnk-year 2023 --xnk-cmd-code AG6 --xnk-api-key your_key_here
```

9. Crawl XNK và build `technical_spec` gợi ý trong 1 lệnh:

```bash
python -m src.main --crawl-xnk --build-xnk-spec --xnk-year 2022 --xnk-cmd-code AG6 
  --xnk-output tmp/xnk_spec_hints.json --xnk-hs6-top-k 5000
```

9b. Có thể đưa phần lớn tham số XNK vào `.env`, sau đó chạy lệnh ngắn:

```env
TBMT_XNK_YEAR=2023
TBMT_XNK_CMD_CODE=AG6
TBMT_XNK_MAX_RECORDS=500
TBMT_XNK_MAX_PAGES=1
TBMT_XNK_OUTPUT=tmp/xnk_spec_hints_from_comtrade.json
TBMT_XNK_TOP_K=20
TBMT_XNK_HS6_TOP_K=5000
TBMT_XNK_INCLUDE_DESC=true
```

```bash
python -m src.main --crawl-xnk --build-xnk-spec
```

10. Trích xuất `technical_spec` từ file XNK có sẵn:

```bash
python -m src.main --build-xnk-spec \
  --xnk-input raw/un_comtrade/vietnam_trade_2024.json \
  --xnk-output tmp/xnk_spec_hints.json
```


Ghi chú:
- Catalog builder crawl các URL nội bộ trên website nhà cung cấp, sau đó lọc URL datasheet.
- Catalog builder cố gắng thu thập nhiều datasheet cho mỗi cặp `product_type + supplier`.
- Trong quá trình lọc URL, các datasheet URL đã có trong DB sẽ được bỏ qua tự động.
- Open Icecat feed thuong yeu cau Basic Auth; neu thieu `--icecat-username/--icecat-password` (hoac env tuong ung) se de bi HTTP 401.
- Co the dung `--icecat-index-input`/`TBMT_ICECAT_INDEX_INPUT` neu ban da co san file `files.index.xml.gz` tren may local.
- Nen bat cache local (`TBMT_ICECAT_CACHE_ENABLED=true`) de tai su dung index va product XML; neu run bi dung giua chung, lan chay sau se nhanh hon ro ret nhờ cache.
- Build Icecat chay theo che do full-refresh cho `ICECAT-CATALOG` (xoa vectors Icecat cu roi index lai), de dam bao ket qua retrieval dung voi bo rule moi nhat.
- API key Comtrade có thể truyền bằng `--xnk-api-key` hoặc biến môi trường `TBMT_XNK_COMTRADE_API_KEY`.
- Mặc định crawler gọi Comtrade với `includeDesc=true` để lấy thêm mô tả HS (`cmdDesc`, `customsDesc`); có thể tắt bằng `--xnk-no-include-desc` hoặc `TBMT_XNK_INCLUDE_DESC=false`.
- Các cờ XNK chính đều có env tương ứng: `TBMT_XNK_YEAR`, `TBMT_XNK_REPORTER_CODE`, `TBMT_XNK_FLOW_CODE`, `TBMT_XNK_PARTNER_CODE`, `TBMT_XNK_CMD_CODE`, `TBMT_XNK_MAX_RECORDS`, `TBMT_XNK_MAX_PAGES`, `TBMT_XNK_INPUT`, `TBMT_XNK_OUTPUT`, `TBMT_XNK_TOP_K`, `TBMT_XNK_HS6_TOP_K`, `TBMT_XNK_CRAWL_OUTPUT`, `TBMT_XNK_INCLUDE_DESC`.
- Output `build-xnk-spec` gồm 2 lớp:
  - `hints`: tổng hợp theo `product_type` (dùng trực tiếp cho pipeline hiện tại).
  - `hs6_hints`: chi tiết theo mã HS6 để tăng độ phủ và truy vết; tự động bổ sung fallback cho HS6 chưa classify.
- `--xnk-cmd-code` mặc định `AG6` để lấy dữ liệu HS-level phục vụ build spec (không nên dùng `TOTAL` nếu mục tiêu là tạo spec theo product type).
- Nếu kết quả crawl trả `count=0`, thử năm sớm hơn (ví dụ `2023`) vì một số reporter chưa publish dữ liệu đầy đủ cho năm mới.
- Pipeline chính (`python -m src.main`) tự đọc file XNK spec từ `TBMT_XNK_SPEC_HINTS_FILE` (mặc định `./tmp/xnk_spec_hints.json`).
- Mặc định hệ thống index cả `hints` (theo `product_type`) và `hs6_hints` (theo HS6) vào `product_vector_index` (`TBMT_XNK_VECTOR_INDEX_ENABLED=true`) với URL nội bộ dạng `https://xnk.local/spec/<product-type>` và `https://xnk.local/spec/hs6/<hs6>/<product-type>`.
- `TBMT_XNK_SPEC_ENRICHMENT_ENABLED` mặc định `false`; chỉ bật nếu bạn muốn append/fallback XNK vào `technical_spec_text` của TBMT.
- Nguồn XNK dạng tổng hợp vĩ mô (ví dụ World Bank indicator XML) không đủ chi tiết để suy ra spec theo model; nên dùng dữ liệu có HS code/mô tả hàng (ví dụ Comtrade dataset).
- Để tăng độ phủ, tăng các biến:
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR`
  - `TBMT_CATALOG_WEB_SEARCH_RESULT_LIMIT`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS`

Preset cấu hình gợi ý:
- Debug nhanh (ưu tiên tốc độ):
  - `TBMT_TIMEOUT_MS=3000`
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES=10`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR=5`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS=10`
- Crawl nhiều datasheet (ưu tiên độ phủ):
  - `TBMT_TIMEOUT_MS=15000`
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES=300`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR=20`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS=40`

## Cơ sở dữ liệu

Ứng dụng tự động tạo bảng bằng SQLAlchemy metadata khi khởi động.
Môi trường production nên dùng file migration:

- `src/db/migrations/001_create_tbmt_hardware.sql`

## API tìm datasheet

- Endpoint: `GET /datasheet/search`
- Query params:
  - `technical_spec` (bắt buộc)
  - `product_type` (tùy chọn)
  - `supplier` (tùy chọn)
  - `top_k` (tùy chọn, mặc định `5`, tối đa `20`)
  - `min_score` (tùy chọn, mặc định lấy từ `TBMT_VECTOR_RETRIEVAL_MIN_SCORE`)
- Mỗi item trả về có thêm:
  - `source` (`datasheet` hoặc `xnk`)
  - `retrieval_spec_text` (đoạn spec được retrieval từ vector content)

Ví dụ:

```bash
curl "http://0.0.0.0:8080/datasheet/search?technical_spec=4mp%20poe%20camera&product_type=Camera&top_k=5"
```

## Lập lịch (Cron)

Xem tại:

- `src/scheduler/cron.md`

## Báo cáo dự án

Tài liệu báo cáo được lưu trong:

- `docs/report`
