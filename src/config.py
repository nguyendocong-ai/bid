from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path


_DOTENV_LOADED = False


def _load_dotenv_file(path: Path | None = None) -> None:
    # T? n?p `.env` theo c�ch t?i gi?n d? project kh�ng ph? thu?c th�m v�o python-dotenv.
    # Ch? g�n bi?n chua t?n t?i trong `os.environ`, n�n env truy?n t? shell v?n du?c uu ti�n.
    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return
    env_path = path or Path(".env")
    try:
        content = env_path.read_text(encoding="utf-8")
    except OSError:
        _DOTENV_LOADED = True
        return

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        parsed = value.strip()
        if len(parsed) >= 2 and parsed[0] == parsed[-1] and parsed[0] in {"'", '"'}:
            parsed = parsed[1:-1]
        os.environ[key] = parsed
    _DOTENV_LOADED = True


def _as_bool(value: str, default: bool) -> bool:
    # Chu?n h�a c�c gi� tr? env ki?u b?t/t?t v? bool Python.
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _as_int(value: str, default: int) -> int:
    # N?u parse l?i th� quay v? default d? tr�nh l�m h?ng qu� tr�nh boot app.
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: str, default: float) -> float:
    # C�ng � tu?ng v?i `_as_int`, nhung d�ng cho c�c ngu?ng di?m/weight d?ng s? th?c.
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_csv_tuple(value: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    # D�ng cho c�c env nh?n danh s�ch d?ng `a,b,c`.
    if value is None:
        return default
    items = tuple(part.strip() for part in value.split(",") if part.strip())
    return items or default


def _as_optional_positive_int(value: str | None, default: int | None) -> int | None:
    # Parse env int dương; giá trị <= 0 được hiểu là không giới hạn.
    if value is None or not str(value).strip():
        return default
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else None


def _as_optional_path(value: str | None, default: str | None) -> Path | None:
    raw = default if value is None else value
    cleaned = str(raw or "").strip()
    if not cleaned or cleaned.lower() in {"0", "false", "no", "none", "off"}:
        return None
    return Path(cleaned)


@dataclass(frozen=True)
class Settings:
    # ��y l� object c?u h�nh trung t�m c?a project.
    # C�c module kh�c thu?ng ch? c?n g?i `Settings.from_env()` r?i d?c field tuong ?ng.
    base_url: str
    search_keyword: str
    database_url: str
    download_dir: Path
    download_proxy_base_url: str | None
    keep_downloaded_files: bool
    tbmt_auto_document_extraction_enabled: bool
    headless: bool
    timeout_ms: int
    max_attachment_size_mb: int
    max_results: int
    max_tbmt_per_run: int
    locale: str
    timezone_id: str
    min_action_delay_ms: int
    max_action_delay_ms: int
    min_tbmt_page_delay_ms: int
    max_tbmt_page_delay_ms: int
    log_level: str
    log_format: str
    log_file: Path | None
    log_file_max_bytes: int
    log_file_backup_count: int
    web_search_enabled: bool
    web_search_supplier_discovery_enabled: bool
    web_search_datasheet_enabled: bool
    web_search_providers: tuple[str, ...]
    web_search_result_limit: int
    supplier_site_search_enabled: bool
    supplier_site_max_result_links: int
    supplier_site_max_crawl_pages: int
    supplier_site_url_seeding_enabled: bool
    supplier_site_url_seeding_source: str
    supplier_site_url_seeding_max_urls: int
    supplier_site_url_seeding_live_check: bool
    supplier_site_url_seeding_pattern: str
    supplier_site_seed_only_mode: bool
    supplier_site_seed_cache_enabled: bool
    supplier_site_seed_cache_file: str
    catalog_max_datasheets_per_pair: int
    catalog_web_search_result_limit: int
    catalog_supplier_site_max_result_links: int
    catalog_failed_datasheet_url_cache_enabled: bool
    catalog_failed_datasheet_url_cache_file: str
    vector_catalog_only_matching: bool
    vector_strict_product_type_matching: bool
    vector_retrieval_top_k: int
    vector_retrieval_min_score: float
    vector_search_backend: str
    qdrant_url: str
    qdrant_collection: str
    qdrant_timeout_seconds: float
    vector_url_quality_min_score: float
    vector_url_quality_weight: float
    vector_index_enabled: bool
    vector_embedding_dimensions: int
    vector_embedding_provider: str
    vector_embedding_model: str | None
    vector_embedding_base_url: str
    vector_embedding_timeout_seconds: float
    vector_rerank_enabled: bool
    vector_rerank_provider: str
    vector_rerank_model: str | None
    vector_rerank_base_url: str
    vector_rerank_timeout_seconds: float
    vector_rerank_max_tokens: int | None
    vector_rerank_num_ctx: int | None
    vector_rerank_top_n: int
    vector_pre_rerank_limit: int
    vector_rerank_weight: float
    vector_schema_score_weight: float
    vector_relevance_score_weight: float
    vector_quality_score_weight: float
    vector_similarity_score_weight: float
    vector_rerank_max_content_chars: int
    upload_requirement_block_max_workers: int
    upload_requirement_final_spec_max_workers: int
    xnk_vector_index_enabled: bool
    xnk_retrieval_enabled: bool
    xnk_spec_enrichment_enabled: bool
    xnk_spec_hints_file: str
    xnk_spec_enrichment_min_chars: int
    gemini_api_key: str | None
    gemini_model: str
    llm_openrouter_enabled: bool
    llm_codex_enabled: bool
    llm_deepseek_cli_enabled: bool
    llm_gemini_cli_enabled: bool
    deepseek_cli_command: str
    deepseek_cli_model: str | None
    deepseek_cli_cwd: str | None
    deepseek_cli_timeout_seconds: float
    deepseek_cli_prompt_mode: str
    deepseek_cli_model_arg: str | None
    deepseek_cli_extra_args: tuple[str, ...]
    deepseek_cli_max_existing_blocks_per_call: int
    deepseek_cli_max_failed_existing_block_chunks: int | None
    gemini_cli_command: str
    gemini_cli_model: str | None
    llm_ollama_enabled: bool
    datasheet_ollama_enabled: bool
    datasheet_ollama_min_confidence: float
    datasheet_structured_specs_ollama_enabled: bool
    datasheet_structured_specs_ollama_min_rule_entries: int
    datasheet_structured_specs_deepseek_cli_enabled: bool
    datasheet_structured_specs_deepseek_cli_min_rule_entries: int
    llm_fallback_min_confidence: float
    codex_cli_enabled: bool
    codex_prompt_script_path: str
    codex_model_override: str | None
    codex_min_rule_entries: int
    ollama_model: str | None
    ollama_base_url: str
    ollama_timeout_seconds: float
    ollama_max_tokens: int | None
    ollama_num_ctx: int | None
    llm_ollama_allowed_fields: tuple[str, ...]
    openrouter_api_key: str | None
    openrouter_model: str | None
    openrouter_base_url: str
    openrouter_site_url: str | None
    openrouter_app_name: str | None
    openrouter_timeout_seconds: float
    openrouter_max_tokens: int | None
    openrouter_max_existing_blocks_per_call: int
    openrouter_max_failed_existing_block_chunks: int | None
    openrouter_enable_response_healing: bool
    codex_command: str
    codex_model: str | None
    codex_cwd: str | None
    codex_sandbox: str
    codex_timeout_seconds: float
    codex_max_existing_blocks_per_call: int
    codex_max_failed_existing_block_chunks: int | None
    api_host: str
    api_port: int
    api_default_page_size: int
    api_max_page_size: int
    datasheet_spec_editing_enabled: bool
    datasheet_pdf_export_enabled: bool
    datasheet_edit_token: str | None
    datasheet_pdf_export_dir: Path
    datasheet_pdf_export_store_file: bool
    datasheet_pdf_export_max_bytes: int
    mineru_datasheet_template_export_enabled: bool
    mineru_datasheet_output_roots: tuple[str, ...]
    mineru_datasheet_auto_extract_enabled: bool
    mineru_datasheet_auto_extract_output_dir: Path
    mineru_command: tuple[str, ...]
    mineru_backend: str
    mineru_timeout_seconds: float
    dahua_datasheet_template_export_enabled: bool
    datasheet_auto_draft_min_confidence: float

    @classmethod
    def from_env(cls) -> "Settings":
        # Quy ước chung:
        # - uu ti�n gi� tr? t? bi?n m�i tru?ng
        # - nếu không có thì dùng default an toàn cho local/dev
        # - m?t s? field k? th?a t? field kh�c, v� d? web search con k? th?a web search t?ng
        _load_dotenv_file()
        max_results = _as_int(os.getenv("TBMT_MAX_RESULTS"), 200)
        web_search_enabled = _as_bool(os.getenv("TBMT_WEB_SEARCH_ENABLED"), True)
        # Debug active providers
        print(f"--- [DEBUG] ACTIVE PROVIDERS ---")
        print(f"Gemini API: {'ACTIVE' if os.getenv('TBMT_LLM_GEMINI_API_KEY') else 'DISABLED'}")
        print(f"OpenRouter: {'ACTIVE' if os.getenv('TBMT_OPENROUTER_API_KEY') else 'DISABLED'}")
        print(f"DeepSeek CLI: {'ACTIVE' if os.getenv('TBMT_LLM_DEEPSEEK_CLI_ENABLED') == 'true' else 'DISABLED'}")
        print(f"Gemini CLI: {'ACTIVE' if os.getenv('TBMT_LLM_GEMINI_CLI_ENABLED') == 'true' else 'DISABLED'}")
        print(f"Ollama LLM: {'ACTIVE' if _as_bool(os.getenv('TBMT_LLM_OLLAMA_ENABLED'), False) else 'DISABLED'}")
        print(f"Ollama Vector: {'ACTIVE' if (os.getenv('TBMT_VECTOR_EMBEDDING_PROVIDER') or 'hash') == 'ollama' else 'DISABLED'}")
        print(f"--- [DEBUG] END ---\n")

        return cls(
            # Crawl / runtime chung
            base_url=os.getenv("TBMT_BASE_URL", "https://muasamcong.mpi.gov.vn"),
            search_keyword=os.getenv("TBMT_SEARCH_KEYWORD", "camera"),
            database_url=os.getenv("TBMT_DATABASE_URL", "sqlite:///./tbmt_hardware.db"),
            download_dir=Path(os.getenv("TBMT_DOWNLOAD_DIR", "./tmp/downloads")),
            download_proxy_base_url=(os.getenv("TBMT_DOWNLOAD_PROXY_BASE_URL") or "").strip() or None,
            keep_downloaded_files=_as_bool(os.getenv("TBMT_KEEP_DOWNLOADED_FILES"), False),
            tbmt_auto_document_extraction_enabled=_as_bool(
                os.getenv("TBMT_AUTO_DOCUMENT_EXTRACTION_ENABLED"),
                True,
            ),
            headless=_as_bool(os.getenv("TBMT_HEADLESS"), True),
            timeout_ms=_as_int(os.getenv("TBMT_TIMEOUT_MS"), 30000),
            max_attachment_size_mb=_as_int(os.getenv("TBMT_MAX_ATTACHMENT_SIZE_MB"), 30),
            max_results=max_results,
            max_tbmt_per_run=_as_int(os.getenv("TBMT_MAX_TBMT_PER_RUN"), max_results),
            locale=os.getenv("TBMT_LOCALE", "vi-VN"),
            timezone_id=os.getenv("TBMT_TIMEZONE_ID", "Asia/Ho_Chi_Minh"),
            min_action_delay_ms=_as_int(os.getenv("TBMT_MIN_ACTION_DELAY_MS"), 200),
            max_action_delay_ms=_as_int(os.getenv("TBMT_MAX_ACTION_DELAY_MS"), 900),
            min_tbmt_page_delay_ms=_as_int(os.getenv("TBMT_MIN_PAGE_DELAY_MS"), 1000),
            max_tbmt_page_delay_ms=_as_int(os.getenv("TBMT_MAX_PAGE_DELAY_MS"), 2500),
            log_level=os.getenv("TBMT_LOG_LEVEL", "INFO").upper(),
            log_format=os.getenv("TBMT_LOG_FORMAT", "auto").lower(),
            log_file=_as_optional_path(os.getenv("TBMT_LOG_FILE"), "./tmp/logs/tbmt-server.log"),
            log_file_max_bytes=_as_int(os.getenv("TBMT_LOG_FILE_MAX_BYTES"), 10 * 1024 * 1024),
            log_file_backup_count=_as_int(os.getenv("TBMT_LOG_FILE_BACKUP_COUNT"), 5),

            # Web search / supplier search
            web_search_enabled=web_search_enabled,
            web_search_supplier_discovery_enabled=_as_bool(
                os.getenv("TBMT_WEB_SEARCH_SUPPLIER_DISCOVERY_ENABLED"),
                web_search_enabled,
            ),
            web_search_datasheet_enabled=_as_bool(
                os.getenv("TBMT_WEB_SEARCH_DATASHEET_ENABLED"),
                web_search_enabled,
            ),
            web_search_providers=_as_csv_tuple(os.getenv("TBMT_WEB_SEARCH_PROVIDERS"), ("duckduckgo",)),
            web_search_result_limit=_as_int(os.getenv("TBMT_WEB_SEARCH_RESULT_LIMIT"), 10),
            supplier_site_search_enabled=_as_bool(os.getenv("TBMT_SUPPLIER_SITE_SEARCH_ENABLED"), True),
            supplier_site_max_result_links=_as_int(os.getenv("TBMT_SUPPLIER_SITE_MAX_RESULT_LINKS"), 8),
            supplier_site_max_crawl_pages=_as_int(os.getenv("TBMT_SUPPLIER_SITE_MAX_CRAWL_PAGES"), 2000),
            supplier_site_url_seeding_enabled=_as_bool(
                os.getenv("TBMT_SUPPLIER_SITE_URL_SEEDING_ENABLED"),
                True,
            ),
            supplier_site_url_seeding_source=(os.getenv("TBMT_SUPPLIER_SITE_URL_SEEDING_SOURCE") or "sitemap+cc").strip()
            or "sitemap+cc",
            supplier_site_url_seeding_max_urls=_as_int(
                os.getenv("TBMT_SUPPLIER_SITE_URL_SEEDING_MAX_URLS"),
                4000,
            ),
            supplier_site_url_seeding_live_check=_as_bool(
                os.getenv("TBMT_SUPPLIER_SITE_URL_SEEDING_LIVE_CHECK"),
                False,
            ),
            supplier_site_url_seeding_pattern=(os.getenv("TBMT_SUPPLIER_SITE_URL_SEEDING_PATTERN") or "*.pdf").strip()
            or "*.pdf",
            supplier_site_seed_only_mode=_as_bool(
                os.getenv("TBMT_SUPPLIER_SITE_SEED_ONLY_MODE"),
                True,
            ),
            supplier_site_seed_cache_enabled=_as_bool(
                os.getenv("TBMT_SUPPLIER_SITE_SEED_CACHE_ENABLED"),
                True,
            ),
            supplier_site_seed_cache_file=(os.getenv("TBMT_SUPPLIER_SITE_SEED_CACHE_FILE") or "./tmp/supplier_seed_url_cache.txt").strip()
            or "./tmp/supplier_seed_url_cache.txt",

            # Catalog build / failed URL cache
            catalog_max_datasheets_per_pair=_as_int(os.getenv("TBMT_CATALOG_MAX_DATASHEETS_PER_PAIR"), 40),
            catalog_web_search_result_limit=_as_int(os.getenv("TBMT_CATALOG_WEB_SEARCH_RESULT_LIMIT"), 30),
            catalog_supplier_site_max_result_links=_as_int(
                os.getenv("TBMT_CATALOG_SUPPLIER_SITE_MAX_RESULT_LINKS"),
                40,
            ),
            catalog_failed_datasheet_url_cache_enabled=_as_bool(
                os.getenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_ENABLED"),
                True,
            ),
            catalog_failed_datasheet_url_cache_file=(
                os.getenv("TBMT_CATALOG_FAILED_DATASHEET_URL_CACHE_FILE")
                or "./tmp/catalog_failed_datasheet_urls.txt"
            ).strip()
            or "./tmp/catalog_failed_datasheet_urls.txt",

            # Vector retrieval / ranking
            vector_catalog_only_matching=_as_bool(os.getenv("TBMT_VECTOR_CATALOG_ONLY_MATCHING"), True),
            vector_strict_product_type_matching=_as_bool(
                os.getenv("TBMT_VECTOR_STRICT_PRODUCT_TYPE_MATCHING"),
                True,
            ),
            vector_retrieval_top_k=_as_int(os.getenv("TBMT_VECTOR_RETRIEVAL_TOP_K"), 5),
            vector_retrieval_min_score=_as_float(os.getenv("TBMT_VECTOR_RETRIEVAL_MIN_SCORE"), 0.12),
            vector_search_backend=(os.getenv("TBMT_VECTOR_SEARCH_BACKEND") or "sqlite").strip().lower() or "sqlite",
            qdrant_url=(os.getenv("TBMT_QDRANT_URL") or "http://127.0.0.1:6333").strip()
            or "http://127.0.0.1:6333",
            qdrant_collection=(os.getenv("TBMT_QDRANT_COLLECTION") or "product_vectors").strip()
            or "product_vectors",
            qdrant_timeout_seconds=_as_float(os.getenv("TBMT_QDRANT_TIMEOUT_SECONDS"), 10.0),
            vector_url_quality_min_score=_as_float(os.getenv("TBMT_VECTOR_URL_QUALITY_MIN_SCORE"), 0.35),
            vector_url_quality_weight=_as_float(os.getenv("TBMT_VECTOR_URL_QUALITY_WEIGHT"), 0.35),
            vector_index_enabled=_as_bool(os.getenv("TBMT_VECTOR_INDEX_ENABLED"), True),
            vector_embedding_dimensions=_as_int(os.getenv("TBMT_VECTOR_EMBEDDING_DIMENSIONS"), 192),
            vector_embedding_provider=(os.getenv("TBMT_VECTOR_EMBEDDING_PROVIDER") or "hash").strip().lower() or "hash",
            vector_embedding_model=(os.getenv("TBMT_VECTOR_EMBEDDING_MODEL") or "embeddinggemma").strip()
            or "embeddinggemma",
            vector_embedding_base_url=(
                os.getenv("TBMT_VECTOR_EMBEDDING_BASE_URL")
                or os.getenv("TBMT_OLLAMA_BASE_URL")
                or "http://127.0.0.1:11434"
            ).strip()
            or "http://127.0.0.1:11434",
            vector_embedding_timeout_seconds=_as_float(
                os.getenv("TBMT_VECTOR_EMBEDDING_TIMEOUT_SECONDS"),
                _as_float(os.getenv("TBMT_OLLAMA_TIMEOUT_SECONDS"), 45.0),
            ),
            vector_rerank_enabled=_as_bool(os.getenv("TBMT_VECTOR_RERANK_ENABLED"), False),
            vector_rerank_provider=(os.getenv("TBMT_VECTOR_RERANK_PROVIDER") or "ollama").strip().lower() or "ollama",
            vector_rerank_model=(
                os.getenv("TBMT_VECTOR_RERANK_MODEL")
                or os.getenv("TBMT_OLLAMA_MODEL")
                or ""
            ).strip()
            or None,
            vector_rerank_base_url=(
                os.getenv("TBMT_VECTOR_RERANK_BASE_URL")
                or os.getenv("TBMT_OLLAMA_BASE_URL")
                or "http://127.0.0.1:11434"
            ).strip()
            or "http://127.0.0.1:11434",
            vector_rerank_timeout_seconds=_as_float(
                os.getenv("TBMT_VECTOR_RERANK_TIMEOUT_SECONDS"),
                _as_float(os.getenv("TBMT_OLLAMA_TIMEOUT_SECONDS"), 45.0),
            ),
            vector_rerank_max_tokens=_as_optional_positive_int(
                os.getenv("TBMT_VECTOR_RERANK_MAX_TOKENS"),
                _as_optional_positive_int(os.getenv("TBMT_OLLAMA_MAX_TOKENS"), 256),
            ),
            vector_rerank_num_ctx=_as_optional_positive_int(
                os.getenv("TBMT_VECTOR_RERANK_NUM_CTX"),
                _as_optional_positive_int(os.getenv("TBMT_OLLAMA_NUM_CTX"), 4096),
            ),
            vector_rerank_top_n=max(1, _as_int(os.getenv("TBMT_VECTOR_RERANK_TOP_N"), 6)),
            vector_pre_rerank_limit=max(0, _as_int(os.getenv("TBMT_VECTOR_PRE_RERANK_LIMIT"), 10)),
            vector_rerank_weight=_as_float(os.getenv("TBMT_VECTOR_RERANK_WEIGHT"), 20.0),
            vector_schema_score_weight=_as_float(os.getenv("TBMT_VECTOR_SCHEMA_SCORE_WEIGHT"), 1.0),
            vector_relevance_score_weight=_as_float(os.getenv("TBMT_VECTOR_RELEVANCE_SCORE_WEIGHT"), 1.0),
            vector_quality_score_weight=_as_float(os.getenv("TBMT_VECTOR_QUALITY_SCORE_WEIGHT"), 2.0),
            vector_similarity_score_weight=_as_float(os.getenv("TBMT_VECTOR_SIMILARITY_SCORE_WEIGHT"), 3.0),
            vector_rerank_max_content_chars=max(
                500,
                _as_int(os.getenv("TBMT_VECTOR_RERANK_MAX_CONTENT_CHARS"), 4000),
            ),
            upload_requirement_block_max_workers=max(
                1,
                _as_int(os.getenv("TBMT_UPLOAD_REQUIREMENT_BLOCK_MAX_WORKERS"), 4),
            ),
            upload_requirement_final_spec_max_workers=max(
                1,
                _as_int(os.getenv("TBMT_UPLOAD_REQUIREMENT_FINAL_SPEC_MAX_WORKERS"), 4),
            ),

            # XNK enrichment / XNK vector hint
            xnk_vector_index_enabled=_as_bool(os.getenv("TBMT_XNK_VECTOR_INDEX_ENABLED"), True),
            xnk_retrieval_enabled=_as_bool(os.getenv("TBMT_XNK_RETRIEVAL_ENABLED"), True),
            xnk_spec_enrichment_enabled=_as_bool(os.getenv("TBMT_XNK_SPEC_ENRICHMENT_ENABLED"), False),
            xnk_spec_hints_file=(os.getenv("TBMT_XNK_SPEC_HINTS_FILE") or "./tmp/xnk_spec_hints.json").strip()
            or "./tmp/xnk_spec_hints.json",
            xnk_spec_enrichment_min_chars=_as_int(os.getenv("TBMT_XNK_SPEC_ENRICHMENT_MIN_CHARS"), 220),

            # Google Gemini API
            gemini_api_key=os.getenv("TBMT_LLM_GEMINI_API_KEY"),
            gemini_model=os.getenv("TBMT_LLM_GEMINI_MODEL", "gemini-1.5-flash"),

            # Optional LLM parser via OpenRouter
            llm_openrouter_enabled=_as_bool(
                os.getenv("TBMT_LLM_OPENROUTER_ENABLED"),
                bool((os.getenv("TBMT_OPENROUTER_API_KEY") or "").strip()),
            ),
            llm_codex_enabled=_as_bool(os.getenv("TBMT_LLM_CODEX_ENABLED"), False),
            llm_deepseek_cli_enabled=_as_bool(os.getenv("TBMT_LLM_DEEPSEEK_CLI_ENABLED"), False),
            llm_ollama_enabled=_as_bool(
                os.getenv("TBMT_LLM_OLLAMA_ENABLED"),
                bool((os.getenv("TBMT_OLLAMA_MODEL") or "").strip()),
            ),
            datasheet_ollama_enabled=_as_bool(
                os.getenv("TBMT_DATASHEET_OLLAMA_ENABLED"),
                False,
            ),
            llm_gemini_cli_enabled=_as_bool(os.getenv("TBMT_LLM_GEMINI_CLI_ENABLED"), False),
            deepseek_cli_command=(os.getenv("TBMT_DEEPSEEK_CLI_COMMAND") or "deepseek").strip() or "deepseek",
            deepseek_cli_model=(os.getenv("TBMT_DEEPSEEK_CLI_MODEL") or "").strip() or None,
            deepseek_cli_cwd=(os.getenv("TBMT_DEEPSEEK_CLI_CWD") or "").strip() or None,
            deepseek_cli_timeout_seconds=_as_float(os.getenv("TBMT_DEEPSEEK_CLI_TIMEOUT_SECONDS"), 90.0),
            deepseek_cli_prompt_mode=(os.getenv("TBMT_DEEPSEEK_CLI_PROMPT_MODE") or "stdin").strip().lower()
            or "stdin",
            deepseek_cli_model_arg=(os.getenv("TBMT_DEEPSEEK_CLI_MODEL_ARG") or "--model").strip() or None,
            deepseek_cli_extra_args=tuple(shlex.split(os.getenv("TBMT_DEEPSEEK_CLI_EXTRA_ARGS") or "")),
            deepseek_cli_max_existing_blocks_per_call=max(
                1,
                _as_int(os.getenv("TBMT_DEEPSEEK_CLI_MAX_EXISTING_BLOCKS_PER_CALL"), 2),
            ),
            deepseek_cli_max_failed_existing_block_chunks=_as_optional_positive_int(
                os.getenv("TBMT_DEEPSEEK_CLI_MAX_FAILED_EXISTING_BLOCK_CHUNKS"),
                1,
            ),
            gemini_cli_command=(os.getenv("TBMT_GEMINI_CLI_COMMAND") or "gemini").strip(),
            gemini_cli_model=(os.getenv("TBMT_GEMINI_CLI_MODEL") or "").strip() or None,
            datasheet_ollama_min_confidence=_as_float(os.getenv("TBMT_DATASHEET_OLLAMA_MIN_CONFIDENCE"), 0.8),
            datasheet_structured_specs_ollama_enabled=_as_bool(
                os.getenv("TBMT_DATASHEET_STRUCTURED_SPECS_OLLAMA_ENABLED"),
                False,
            ),
            datasheet_structured_specs_ollama_min_rule_entries=max(
                1,
                _as_int(os.getenv("TBMT_DATASHEET_STRUCTURED_SPECS_OLLAMA_MIN_RULE_ENTRIES"), 3),
            ),
            datasheet_structured_specs_deepseek_cli_enabled=_as_bool(
                os.getenv("TBMT_DATASHEET_STRUCTURED_SPECS_DEEPSEEK_CLI_ENABLED"),
                False,
            ),
            datasheet_structured_specs_deepseek_cli_min_rule_entries=max(
                1,
                _as_int(os.getenv("TBMT_DATASHEET_STRUCTURED_SPECS_DEEPSEEK_CLI_MIN_RULE_ENTRIES"), 3),
            ),
            llm_fallback_min_confidence=_as_float(os.getenv("TBMT_LLM_FALLBACK_MIN_CONFIDENCE"), 0.6),
            codex_cli_enabled=_as_bool(os.getenv("TBMT_CODEX_CLI_ENABLED"), False),
            codex_prompt_script_path=(os.getenv("TBMT_CODEX_PROMPT_SCRIPT_PATH") or "./codex-docker/codex_prompt.py").strip(),
            codex_model_override=(os.getenv("TBMT_CODEX_MODEL_OVERRIDE") or "").strip() or None,
            codex_min_rule_entries=_as_int(os.getenv("TBMT_CODEX_MIN_RULE_ENTRIES"), 3),
            ollama_model=(os.getenv("TBMT_OLLAMA_MODEL") or "").strip() or None,
            ollama_base_url=(os.getenv("TBMT_OLLAMA_BASE_URL") or "http://127.0.0.1:11434").strip()
            or "http://127.0.0.1:11434",
            ollama_timeout_seconds=_as_float(os.getenv("TBMT_OLLAMA_TIMEOUT_SECONDS"), 45.0),
            ollama_max_tokens=max(1, _as_int(os.getenv("TBMT_OLLAMA_MAX_TOKENS"), 4096)),
            ollama_num_ctx=max(1, _as_int(os.getenv("TBMT_OLLAMA_NUM_CTX"), 16384)),
            llm_ollama_allowed_fields=_as_csv_tuple(
                os.getenv("TBMT_LLM_OLLAMA_ALLOWED_FIELDS"),
                (
                    "sensor_format",
                    "resolution",
                    "frame_rate_fps",
                    "focal_length_mm",
                    "ir_range_m",
                    "video_compression",
                    "wdr_support",
                    "audio_function",
                    "protocols",
                    "poe_support",
                    "protection_rating",
                    "screen_size_inch",
                    "port_count",
                    "dimensions",
                ),
            ),
            openrouter_api_key=(os.getenv("TBMT_OPENROUTER_API_KEY") or "").strip() or None,
            openrouter_model=(os.getenv("TBMT_OPENROUTER_MODEL") or "").strip() or None,
            openrouter_base_url=(os.getenv("TBMT_OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1").strip()
            or "https://openrouter.ai/api/v1",
            openrouter_site_url=(os.getenv("TBMT_OPENROUTER_SITE_URL") or "").strip() or None,
            openrouter_app_name=(os.getenv("TBMT_OPENROUTER_APP_NAME") or "TBMT Hardware Crawler").strip() or None,
            openrouter_timeout_seconds=_as_float(os.getenv("TBMT_OPENROUTER_TIMEOUT_SECONDS"), 90.0),
            openrouter_max_tokens=max(1, _as_int(os.getenv("TBMT_OPENROUTER_MAX_TOKENS"), 2048)),
            openrouter_max_existing_blocks_per_call=max(
                1,
                _as_int(os.getenv("TBMT_OPENROUTER_MAX_EXISTING_BLOCKS_PER_CALL"), 6),
            ),
            openrouter_max_failed_existing_block_chunks=_as_optional_positive_int(
                os.getenv("TBMT_OPENROUTER_MAX_FAILED_EXISTING_BLOCK_CHUNKS"),
                1,
            ),
            openrouter_enable_response_healing=_as_bool(
                os.getenv("TBMT_OPENROUTER_ENABLE_RESPONSE_HEALING"),
                True,
            ),
            codex_command=(os.getenv("TBMT_CODEX_COMMAND") or "codex").strip() or "codex",
            codex_model=(os.getenv("TBMT_CODEX_MODEL") or "").strip() or None,
            codex_cwd=(os.getenv("TBMT_CODEX_CWD") or "").strip() or None,
            codex_sandbox=(os.getenv("TBMT_CODEX_SANDBOX") or "read-only").strip() or "read-only",
            codex_timeout_seconds=_as_float(os.getenv("TBMT_CODEX_TIMEOUT_SECONDS"), 180.0),
            codex_max_existing_blocks_per_call=max(
                1,
                _as_int(os.getenv("TBMT_CODEX_MAX_EXISTING_BLOCKS_PER_CALL"), 6),
            ),
            codex_max_failed_existing_block_chunks=_as_optional_positive_int(
                os.getenv("TBMT_CODEX_MAX_FAILED_EXISTING_BLOCK_CHUNKS"),
                1,
            ),

            # Web API / UI
            api_host=os.getenv("TBMT_API_HOST", "0.0.0.0"),
            api_port=_as_int(os.getenv("TBMT_API_PORT"), 8080),
            api_default_page_size=_as_int(os.getenv("TBMT_API_DEFAULT_PAGE_SIZE"), 20),
            api_max_page_size=_as_int(os.getenv("TBMT_API_MAX_PAGE_SIZE"), 100),
            datasheet_spec_editing_enabled=_as_bool(os.getenv("TBMT_DATASHEET_SPEC_EDITING_ENABLED"), True),
            datasheet_pdf_export_enabled=_as_bool(os.getenv("TBMT_DATASHEET_PDF_EXPORT_ENABLED"), True),
            datasheet_edit_token=(os.getenv("TBMT_DATASHEET_EDIT_TOKEN") or "").strip() or None,
            datasheet_pdf_export_dir=Path(os.getenv("TBMT_DATASHEET_PDF_EXPORT_DIR", "./tmp/datasheet_pdf_exports")),
            datasheet_pdf_export_store_file=_as_bool(os.getenv("TBMT_DATASHEET_PDF_EXPORT_STORE_FILE"), True),
            datasheet_pdf_export_max_bytes=_as_int(os.getenv("TBMT_DATASHEET_PDF_EXPORT_MAX_BYTES"), 26214400),
            mineru_datasheet_template_export_enabled=_as_bool(
                os.getenv("TBMT_MINERU_DATASHEET_TEMPLATE_EXPORT_ENABLED"),
                True,
            ),
            mineru_datasheet_output_roots=_as_csv_tuple(
                os.getenv("TBMT_MINERU_DATASHEET_OUTPUT_ROOTS"),
                ("./tmp/mineru_output_direct", "./tmp/mineru_output_g", "./tmp/mineru_output"),
            ),
            mineru_datasheet_auto_extract_enabled=_as_bool(
                os.getenv("TBMT_MINERU_DATASHEET_AUTO_EXTRACT_ENABLED"),
                False,
            ),
            mineru_datasheet_auto_extract_output_dir=Path(
                os.getenv("TBMT_MINERU_DATASHEET_AUTO_EXTRACT_OUTPUT_DIR", "./tmp/mineru_output")
            ),
            mineru_command=tuple(shlex.split(os.getenv("TBMT_MINERU_COMMAND") or "mineru")) or ("mineru",),
            mineru_backend=(os.getenv("TBMT_MINERU_BACKEND") or "pipeline").strip() or "pipeline",
            mineru_timeout_seconds=_as_float(os.getenv("TBMT_MINERU_TIMEOUT_SECONDS"), 300.0),
            dahua_datasheet_template_export_enabled=_as_bool(
                os.getenv("TBMT_DAHUA_DATASHEET_TEMPLATE_EXPORT_ENABLED"),
                True,
            ),
            datasheet_auto_draft_min_confidence=_as_float(os.getenv("TBMT_DATASHEET_AUTO_DRAFT_MIN_CONFIDENCE"), 0.90),
        )

    @property
    def max_attachment_size_bytes(self) -> int:
        # Convenience field d? downloader kh�ng ph?i t? d?i MB -> bytes ? noi kh�c.
        return self.max_attachment_size_mb * 1024 * 1024
