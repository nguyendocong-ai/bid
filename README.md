# TBMT Hardware Crawler

Dá»± Ã¡n nÃ y xÃ¢y dá»±ng pipeline tá»± Ä‘á»™ng cháº¡y háº±ng ngÃ y Ä‘á»ƒ crawl cÃ¡c báº£n ghi TBMT,
trÃ­ch xuáº¥t thÃ´ng sá»‘ ká»¹ thuáº­t pháº§n cá»©ng, vÃ  lÆ°u káº¿t quáº£ há»£p lá»‡ vÃ o má»™t báº£ng duy nháº¥t:
`tbmt_hardware`.

## TÃ­nh nÄƒng chÃ­nh

- Crawl trang tÃ¬m kiáº¿m báº±ng Playwright (tá»« khÃ³a máº·c Ä‘á»‹nh: `camera`)
- Bá» qua báº£n ghi TBMT trÃ¹ng theo khÃ³a duy nháº¥t `ma_tbmt`
- Táº£i tá»‡p Ä‘Ã­nh kÃ¨m vÃ  trÃ­ch xuáº¥t vÄƒn báº£n (PDF, DOC/DOCX, XLS/XLSX, ZIP)
- Lá»c báº¯t buá»™c chá»‰ giá»¯ gÃ³i tháº§u pháº§n cá»©ng, cÃ³ mÃ£ lÃ½ do bá» qua
- Suy luáº­n `product_type` vÃ  lÃ m sáº¡ch `technical_spec`
- Retrieval theo vector theo hÆ°á»›ng catalog-first: láº¥y top-k datasheet phÃ¹ há»£p cho tá»«ng thiáº¿t bá»‹ tá»« `technical_spec`
- Gá»£i Ã½ nhÃ  cung cáº¥p theo loáº¡i thiáº¿t bá»‹ (tá»‘i Ä‘a 5 nhÃ  cung cáº¥p má»—i loáº¡i)
- Truy váº¥n datasheet cÃ³ bá»• sung cáº£ `product_type` vÃ  supplier hints
- TrÃ­ch xuáº¥t product profile vÃ  index vector vÃ o báº£ng `product_vector_index`
- Build catalog datasheet theo `product_type + supplier`, sau Ä‘Ã³ retrieval theo `technical_spec`
- Xá»­ lÃ½ lá»—i theo tá»«ng item, lá»—i 1 item khÃ´ng lÃ m dá»«ng toÃ n bá»™ run
- Logging cÃ³ cáº¥u trÃºc vÃ  thá»‘ng kÃª tá»•ng káº¿t má»—i láº§n cháº¡y
- CÃ³ cÆ¡ cháº¿ giáº£m bá»‹ phÃ¡t hiá»‡n bot (ngáº«u nhiÃªn profile, pacing, block detection)
- Web UI + REST API Ä‘á»ƒ xem vÃ  lá»c dá»¯ liá»‡u TBMT Ä‘Ã£ lÆ°u

## Logging

- `TBMT_LOG_FORMAT=auto` (máº·c Ä‘á»‹nh): hiá»ƒn thá»‹ log dá»… Ä‘á»c trÃªn terminal; náº¿u redirect ra file sáº½ dÃ¹ng JSON.
- `TBMT_LOG_FORMAT=pretty`: báº¯t buá»™c Ä‘á»‹nh dáº¡ng dá»… Ä‘á»c cho ngÆ°á»i.
- `TBMT_LOG_FORMAT=json`: báº¯t buá»™c Ä‘á»‹nh dáº¡ng JSON.
- `TBMT_LOG_LEVEL=INFO|DEBUG|WARNING|ERROR`: Ä‘iá»u chá»‰nh má»©c Ä‘á»™ chi tiáº¿t log.

## TÆ°Æ¡ng thÃ­ch táº£i tá»‡p

- `TBMT_DOWNLOAD_PROXY_BASE_URL` (tÃ¹y chá»n): cho phÃ©p downloader táº£i tá»‡p thÃ´ng qua proxy host ná»™i bá»™, giá»¯ nguyÃªn path/query.
- Náº¿u URL táº£i tá»‡p cÃ³ `fileId`, downloader sáº½ thá»­ thÃªm endpoint fallback:
  `/api/download/file/browser/public?fileId=...` trÃªn cáº£ proxy host vÃ  source host.
- `TBMT_KEEP_DOWNLOADED_FILES=true`: giá»¯ láº¡i tá»‡p Ä‘Ã£ táº£i trong `TBMT_DOWNLOAD_DIR` thay vÃ¬ xÃ³a sau khi trÃ­ch xuáº¥t.

## Web Search

- TÃ¬m kiáº¿m web cho product matching dÃ¹ng DuckDuckGo HTML endpoint.
- `TBMT_WEB_SEARCH_ENABLED`: cÃ´ng táº¯c tá»•ng cho web search.
- `TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED`: báº­t/táº¯t web search khi tÃ¬m supplier theo `product_type` (máº·c Ä‘á»‹nh káº¿ thá»«a `TBMT_WEB_SEARCH_ENABLED`).
- `TBMT_WEB_SEARCH_DATASHEET_ENABLED`: báº­t/táº¯t web search cho tÃ¬m datasheet URL (máº·c Ä‘á»‹nh káº¿ thá»«a `TBMT_WEB_SEARCH_ENABLED`).
- `TBMT_WEB_SEARCH_PROVIDERS` giá»¯ láº¡i Ä‘á»ƒ tÆ°Æ¡ng thÃ­ch ngÆ°á»£c (máº·c Ä‘á»‹nh: `duckduckgo`).
- `TBMT_WEB_SEARCH_RESULT_LIMIT` giá»›i háº¡n sá»‘ link tá»‘i Ä‘a má»—i query (máº·c Ä‘á»‹nh: `10`).
- Khuyáº¿n nghá»‹ khi build catalog tá»« nguá»“n chÃ­nh chá»§: Ä‘áº·t `TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED=false` Ä‘á»ƒ dÃ¹ng curated supplier list theo `product_type`, giáº£m cháº­m vÃ  giáº£m nhiá»…u.

## URL Seeding (Crawl4AI)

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

## Vector Index

- `TBMT_VECTOR_INDEX_ENABLED=true|false`: báº­t/táº¯t vector index.
- `TBMT_VECTOR_EMBEDDING_DIMENSIONS`: kÃ­ch thÆ°á»›c hash-embedding (máº·c Ä‘á»‹nh: `192`).
- `TBMT_VECTOR_CATALOG_ONLY_MATCHING=true|false`: bá» qua crawl datasheet theo tá»«ng TBMT, chá»‰ retrieval tá»« catalog vectors.
- `TBMT_VECTOR_STRICT_PRODUCT_TYPE_MATCHING=true|false`: khi `true`, retrieval chá»‰ láº¥y candidate cÃ¹ng `product_type`; khÃ´ng fallback sang loáº¡i khÃ¡c náº¿u scoped result rá»—ng.
- `TBMT_VECTOR_RETRIEVAL_TOP_K`: sá»‘ káº¿t quáº£ datasheet tráº£ vá» má»—i thiáº¿t bá»‹ (máº·c Ä‘á»‹nh: `5`).
- `TBMT_VECTOR_RETRIEVAL_MIN_SCORE`: ngÆ°á»¡ng Ä‘iá»ƒm retrieval (máº·c Ä‘á»‹nh: `0.12`).
- `TBMT_XNK_VECTOR_INDEX_ENABLED=true|false`: báº­t/táº¯t index XNK spec vÃ o `product_vector_index`.
- `TBMT_XNK_SPEC_HINTS_FILE`: Ä‘Æ°á»ng dáº«n file XNK spec JSON (máº·c Ä‘á»‹nh: `./tmp/xnk_spec_hints.json`).
- `TBMT_XNK_SPEC_ENRICHMENT_ENABLED=true|false`: báº­t/táº¯t append/fallback XNK vÃ o `technical_spec_text` TBMT (máº·c Ä‘á»‹nh: `false`).
- Vector Ä‘Æ°á»£c lÆ°u trong báº£ng `product_vector_index`.

## Báº¯t Ä‘áº§u nhanh

1. CÃ i dependencies:

```bash
pip install -e ".[dev]"
playwright install chromium
```

2. Cáº¥u hÃ¬nh mÃ´i trÆ°á»ng:

```bash
cp .env.example .env
```

3. Cháº¡y pipeline má»™t láº§n:

```bash
python -m src.main
```

4. Cháº¡y API + UI server:

```bash
python -m src.main --serve
```

Má»Ÿ trÃ¬nh duyá»‡t táº¡i: `http://127.0.0.1:8080`.

5. Backfill dá»¯ liá»‡u Ä‘Ã£ cÃ³ (tÃ­nh láº¡i `product_type` vÃ  `suppliers`):

```bash
python -m src.main --backfill-product-types
```

6. Build catalog vector datasheet theo `product_type + supplier`:

```bash
python -m src.main --build-datasheet-catalog
```

6b. Build catalog vector tu Open Icecat:

```bash
python -m src.main --build-icecat-catalog \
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
python -m src.main --build-icecat-catalog
```
+- Co the tach rieng 3 buoc:

```bash
python -m src.main --crawl-icecat-raw
python -m src.main --classify-icecat
python -m src.main --index-icecat
```

- Luong nay huu ich khi ban muon doi classifier/rule va chi chay lai `classify + index` ma khong can crawl lai.

Ghi chu:
- `TBMT_ICECAT_INCREMENTAL_MODE=true` hoac `--icecat-incremental` se giu lai `ICECAT-CATALOG` cu va chi append/update them row.
- `--icecat-full-rebuild` se xoa `ICECAT-CATALOG` cu roi build lai tu dau.

7. Build catalog trÆ°á»›c, sau Ä‘Ã³ cháº¡y crawl TBMT trong 1 lá»‡nh:

```bash
python -m src.main --build-catalog-first
```

8. Tá»± crawl dá»¯ liá»‡u XNK tá»« UN Comtrade (cáº§n API key):

```bash
python -m src.main --crawl-xnk --xnk-year 2023 --xnk-cmd-code AG6 --xnk-api-key your_key_here
```

9. Crawl XNK vÃ  build `technical_spec` gá»£i Ã½ trong 1 lá»‡nh:

```bash
python -m src.main --crawl-xnk --build-xnk-spec --xnk-year 2022 --xnk-cmd-code AG6 
  --xnk-output tmp/xnk_spec_hints.json --xnk-hs6-top-k 5000
```

9b. CÃ³ thá»ƒ Ä‘Æ°a pháº§n lá»›n tham sá»‘ XNK vÃ o `.env`, sau Ä‘Ã³ cháº¡y lá»‡nh ngáº¯n:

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

10. TrÃ­ch xuáº¥t `technical_spec` tá»« file XNK cÃ³ sáºµn:

```bash
python -m src.main --build-xnk-spec \
  --xnk-input raw/un_comtrade/vietnam_trade_2024.json \
  --xnk-output tmp/xnk_spec_hints.json
```


Ghi chÃº:
- Catalog builder crawl cÃ¡c URL ná»™i bá»™ trÃªn website nhÃ  cung cáº¥p, sau Ä‘Ã³ lá»c URL datasheet.
- Catalog builder cá»‘ gáº¯ng thu tháº­p nhiá»u datasheet cho má»—i cáº·p `product_type + supplier`.
- Trong quÃ¡ trÃ¬nh lá»c URL, cÃ¡c datasheet URL Ä‘Ã£ cÃ³ trong DB sáº½ Ä‘Æ°á»£c bá» qua tá»± Ä‘á»™ng.
- Open Icecat feed thuong yeu cau Basic Auth; neu thieu `--icecat-username/--icecat-password` (hoac env tuong ung) se de bi HTTP 401.
- Co the dung `--icecat-index-input`/`TBMT_ICECAT_INDEX_INPUT` neu ban da co san file `files.index.xml.gz` tren may local.
- Nen bat cache local (`TBMT_ICECAT_CACHE_ENABLED=true`) de tai su dung index va product XML; neu run bi dung giua chung, lan chay sau se nhanh hon ro ret nhá» cache.
- Build Icecat chay theo che do full-refresh cho `ICECAT-CATALOG` (xoa vectors Icecat cu roi index lai), de dam bao ket qua retrieval dung voi bo rule moi nhat.
- API key Comtrade cÃ³ thá»ƒ truyá»n báº±ng `--xnk-api-key` hoáº·c biáº¿n mÃ´i trÆ°á»ng `TBMT_XNK_COMTRADE_API_KEY`.
- Máº·c Ä‘á»‹nh crawler gá»i Comtrade vá»›i `includeDesc=true` Ä‘á»ƒ láº¥y thÃªm mÃ´ táº£ HS (`cmdDesc`, `customsDesc`); cÃ³ thá»ƒ táº¯t báº±ng `--xnk-no-include-desc` hoáº·c `TBMT_XNK_INCLUDE_DESC=false`.
- CÃ¡c cá» XNK chÃ­nh Ä‘á»u cÃ³ env tÆ°Æ¡ng á»©ng: `TBMT_XNK_YEAR`, `TBMT_XNK_REPORTER_CODE`, `TBMT_XNK_FLOW_CODE`, `TBMT_XNK_PARTNER_CODE`, `TBMT_XNK_CMD_CODE`, `TBMT_XNK_MAX_RECORDS`, `TBMT_XNK_MAX_PAGES`, `TBMT_XNK_INPUT`, `TBMT_XNK_OUTPUT`, `TBMT_XNK_TOP_K`, `TBMT_XNK_HS6_TOP_K`, `TBMT_XNK_CRAWL_OUTPUT`, `TBMT_XNK_INCLUDE_DESC`.
- Output `build-xnk-spec` gá»“m 2 lá»›p:
  - `hints`: tá»•ng há»£p theo `product_type` (dÃ¹ng trá»±c tiáº¿p cho pipeline hiá»‡n táº¡i).
  - `hs6_hints`: chi tiáº¿t theo mÃ£ HS6 Ä‘á»ƒ tÄƒng Ä‘á»™ phá»§ vÃ  truy váº¿t; tá»± Ä‘á»™ng bá»• sung fallback cho HS6 chÆ°a classify.
- `--xnk-cmd-code` máº·c Ä‘á»‹nh `AG6` Ä‘á»ƒ láº¥y dá»¯ liá»‡u HS-level phá»¥c vá»¥ build spec (khÃ´ng nÃªn dÃ¹ng `TOTAL` náº¿u má»¥c tiÃªu lÃ  táº¡o spec theo product type).
- Náº¿u káº¿t quáº£ crawl tráº£ `count=0`, thá»­ nÄƒm sá»›m hÆ¡n (vÃ­ dá»¥ `2023`) vÃ¬ má»™t sá»‘ reporter chÆ°a publish dá»¯ liá»‡u Ä‘áº§y Ä‘á»§ cho nÄƒm má»›i.
- Pipeline chÃ­nh (`python -m src.main`) tá»± Ä‘á»c file XNK spec tá»« `TBMT_XNK_SPEC_HINTS_FILE` (máº·c Ä‘á»‹nh `./tmp/xnk_spec_hints.json`).
- Máº·c Ä‘á»‹nh há»‡ thá»‘ng index cáº£ `hints` (theo `product_type`) vÃ  `hs6_hints` (theo HS6) vÃ o `product_vector_index` (`TBMT_XNK_VECTOR_INDEX_ENABLED=true`) vá»›i URL ná»™i bá»™ dáº¡ng `https://xnk.local/spec/<product-type>` vÃ  `https://xnk.local/spec/hs6/<hs6>/<product-type>`.
- `TBMT_XNK_SPEC_ENRICHMENT_ENABLED` máº·c Ä‘á»‹nh `false`; chá»‰ báº­t náº¿u báº¡n muá»‘n append/fallback XNK vÃ o `technical_spec_text` cá»§a TBMT.
- Nguá»“n XNK dáº¡ng tá»•ng há»£p vÄ© mÃ´ (vÃ­ dá»¥ World Bank indicator XML) khÃ´ng Ä‘á»§ chi tiáº¿t Ä‘á»ƒ suy ra spec theo model; nÃªn dÃ¹ng dá»¯ liá»‡u cÃ³ HS code/mÃ´ táº£ hÃ ng (vÃ­ dá»¥ Comtrade dataset).
- Äá»ƒ tÄƒng Ä‘á»™ phá»§, tÄƒng cÃ¡c biáº¿n:
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR`
  - `TBMT_CATALOG_WEB_SEARCH_RESULT_LIMIT`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS`

Preset cáº¥u hÃ¬nh gá»£i Ã½:
- Debug nhanh (Æ°u tiÃªn tá»‘c Ä‘á»™):
  - `TBMT_TIMEOUT_MS=3000`
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES=10`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR=5`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS=10`
- Crawl nhiá»u datasheet (Æ°u tiÃªn Ä‘á»™ phá»§):
  - `TBMT_TIMEOUT_MS=15000`
  - `TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES=300`
  - `TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR=20`
  - `TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS=40`

## CÆ¡ sá»Ÿ dá»¯ liá»‡u

á»¨ng dá»¥ng tá»± Ä‘á»™ng táº¡o báº£ng báº±ng SQLAlchemy metadata khi khá»Ÿi Ä‘á»™ng.
MÃ´i trÆ°á»ng production nÃªn dÃ¹ng file migration:

- `src/db/migrations/001_create_tbmt_hardware.sql`

## API tÃ¬m datasheet

- Endpoint: `GET /datasheet/search`
- Query params:
  - `technical_spec` (báº¯t buá»™c)
  - `product_type` (tÃ¹y chá»n)
  - `supplier` (tÃ¹y chá»n)
  - `top_k` (tÃ¹y chá»n, máº·c Ä‘á»‹nh `5`, tá»‘i Ä‘a `20`)
  - `min_score` (tÃ¹y chá»n, máº·c Ä‘á»‹nh láº¥y tá»« `TBMT_VECTOR_RETRIEVAL_MIN_SCORE`)
- Má»—i item tráº£ vá» cÃ³ thÃªm:
  - `source` (`datasheet` hoáº·c `xnk`)
  - `retrieval_spec_text` (Ä‘oáº¡n spec Ä‘Æ°á»£c retrieval tá»« vector content)

VÃ­ dá»¥:

```bash
curl "http://127.0.0.1:8080/datasheet/search?technical_spec=4mp%20poe%20camera&product_type=Camera&top_k=5"
```

## Scheduler (Cron)

Xem táº¡i:

- `src/scheduler/cron.md`

## BÃ¡o cÃ¡o dá»± Ã¡n

TÃ i liá»‡u bÃ¡o cÃ¡o Ä‘Æ°á»£c lÆ°u trong:

- `docs/report`

