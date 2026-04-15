from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, NamedTuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import Settings
from src.services.llm_requirement_parser import LlmRequirementParser
from src.services.ollama_client import OllamaRequirementLLMClient
from src.services.openrouter_client import OpenRouterRequirementLLMClient
from src.services.requirement_parser import RequirementParseResult, TechnicalRequirementParser
from src.use_cases.upload_requirement_search import SUPPORTED_UPLOAD_SUFFIXES, UploadRequirementSearchUseCase

SUPPORTED_TEXT_SUFFIXES = {".txt", ".md"}
DEFAULT_MAX_EXISTING_BLOCKS_PER_CALL = 6
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_LOCAL_SAFE_ALLOWED_FIELDS = (
    "resolution",
    "screen_size_inch",
    "brightness_nits",
    "focal_length_mm",
    "port_count",
    "poe_ports",
    "port_speed",
    "fiber_count",
    "dimensions",
    "form_factor",
    "processor",
    "storage_capacity",
    "channels",
)


class _ModelSpec(NamedTuple):
    raw_value: str
    provider: str
    model: str


class _CollectingLogger:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warning(self, message: str, *, extra: dict[str, Any] | None = None) -> None:
        payload = {"level": "warning", "message": message}
        if isinstance(extra, dict):
            payload.update(extra)
        self.events.append(payload)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark requirement parsing quality across multiple LLM models on the same input file.",
    )
    parser.add_argument("input_path", help="Path to the input file (.pdf/.docx/.xlsx/.zip/.txt/.md).")
    parser.add_argument(
        "--models",
        required=True,
        help=(
            "Comma-separated model specs. "
            "Use raw names for OpenRouter (e.g. 'openai/gpt-oss-120b:free') "
            "or prefix local Ollama models as 'ollama/qwen3:4b'."
        ),
    )
    parser.add_argument("--requested-product-type", default=None, help="Optional requested product type hint.")
    parser.add_argument(
        "--pdf-backend",
        default="opendataloader",
        help="PDF backend for upload extraction: pypdf, pdfplumber, camelot, docling, opendataloader, surya, hybrid, procurement.",
    )
    parser.add_argument(
        "--force-llm",
        action="store_true",
        help="Force the parser to try LLM enrichment by setting llm_fallback_min_confidence=1.0.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=None,
        help="Optional per-request LLM timeout override. Defaults to TBMT_OPENROUTER_TIMEOUT_SECONDS.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Optional LLM max_tokens/num_predict override. Defaults to TBMT_OPENROUTER_MAX_TOKENS.",
    )
    parser.add_argument(
        "--ollama-base-url",
        default=DEFAULT_OLLAMA_BASE_URL,
        help="Base URL for the local Ollama server.",
    )
    parser.add_argument(
        "--ollama-num-ctx",
        type=int,
        default=None,
        help="Optional Ollama num_ctx override for local models.",
    )
    parser.add_argument(
        "--max-existing-blocks-per-call",
        type=int,
        default=None,
        help="Optional LLM enrichment batch size override. Lower values reduce per-request latency for slow models.",
    )
    parser.add_argument(
        "--local-safe-mode",
        action="store_true",
        help=(
            "Use a smaller local-friendly enrichment mode: only enrich blocks with missing_info, "
            "send one block per call, and restrict LLM outputs to a small technical field whitelist."
        ),
    )
    parser.add_argument(
        "--llm-allowed-fields",
        default=None,
        help=(
            "Optional comma-separated whitelist of constraint fields for local-safe mode. "
            f"Defaults to: {', '.join(DEFAULT_LOCAL_SAFE_ALLOWED_FIELDS)}"
        ),
    )
    parser.add_argument("--output", default=None, help="Optional path to save full JSON report.")
    return parser.parse_args()


def _progress(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _write_report(output_path: str | None, report: dict[str, Any]) -> None:
    if not output_path:
        return
    target = Path(output_path)
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_input_text(
    *,
    input_path: Path,
    settings: Settings,
    pdf_backend: str | None,
) -> tuple[str, Any | None]:
    suffix = input_path.suffix.lower()
    if suffix in SUPPORTED_TEXT_SUFFIXES:
        return input_path.read_text(encoding="utf-8"), None

    if suffix not in SUPPORTED_UPLOAD_SUFFIXES:
        raise ValueError(
            "Unsupported input file type. Allowed: .pdf, .doc, .docx, .xls, .xlsx, .zip, .txt, .md"
        )

    use_case = UploadRequirementSearchUseCase(settings=settings, persist_audit=False)
    text = use_case._extract_uploaded_file_text(
        filename=input_path.name,
        content=input_path.read_bytes(),
        pdf_backend=pdf_backend,
    )
    return text, use_case._last_extracted_structured_document


def _serialize_constraints(items: tuple[Any, ...]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for item in items:
        serialized.append(
            {
                "field": item.field,
                "op": item.op,
                "value": item.value,
                "unit": item.unit,
                "weight": getattr(item, "weight", None),
            }
        )
    return serialized


def _serialize_result(result: RequirementParseResult) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    for block in result.blocks:
        blocks.append(
            {
                "index": block.index,
                "label": block.label,
                "product_type": block.product_type,
                "confidence": block.schema.confidence,
                "parser_backend": block.schema.metadata.get("parser_backend", "rule"),
                "must_have": _serialize_constraints(block.schema.must_have),
                "should_have": _serialize_constraints(block.schema.should_have),
                "exclusions": _serialize_constraints(block.schema.exclusions),
                "missing_info": list(block.schema.missing_info),
            }
        )
    return {
        "product_type": result.product_type,
        "confidence": result.confidence,
        "technical_spec_text_length": len(result.technical_spec_text),
        "block_count": len(result.blocks),
        "blocks": blocks,
    }


def _parse_model_specs(raw_models: str) -> list[_ModelSpec]:
    parsed_specs: list[_ModelSpec] = []
    for item in str(raw_models or "").split(","):
        normalized = item.strip()
        if not normalized:
            continue
        if normalized.lower().startswith("ollama/"):
            local_model = normalized.split("/", 1)[1].strip()
            if not local_model:
                raise ValueError(f"Invalid Ollama model spec: {normalized}")
            parsed_specs.append(_ModelSpec(raw_value=normalized, provider="ollama", model=local_model))
            continue
        parsed_specs.append(_ModelSpec(raw_value=normalized, provider="openrouter", model=normalized))
    return parsed_specs


def _parse_allowed_fields(raw_fields: str | None) -> tuple[str, ...]:
    if raw_fields is None:
        return ()
    return tuple(
        dict.fromkeys(
            part.strip().lower()
            for part in str(raw_fields or "").split(",")
            if part.strip()
        )
    )


def _build_model_parser(
    *,
    settings: Settings,
    model_spec: _ModelSpec,
    force_llm: bool,
    timeout_seconds: float,
    max_tokens: int,
    max_existing_blocks_per_call: int,
    ollama_base_url: str,
    ollama_num_ctx: int | None,
    local_safe_mode: bool,
    allowed_fields: tuple[str, ...],
) -> tuple[TechnicalRequirementParser, _CollectingLogger]:
    logger = _CollectingLogger()
    if model_spec.provider == "openrouter":
        client = OpenRouterRequirementLLMClient(
            api_key=str(settings.openrouter_api_key or "").strip(),
            model=model_spec.model,
            base_url=settings.openrouter_base_url,
            timeout_seconds=timeout_seconds,
            max_tokens=max_tokens,
            http_referer=settings.openrouter_site_url,
            app_name=settings.openrouter_app_name,
            enable_response_healing=settings.openrouter_enable_response_healing,
            logger=logger,
        )
    elif model_spec.provider == "ollama":
        client = OllamaRequirementLLMClient(
            model=model_spec.model,
            base_url=ollama_base_url,
            timeout_seconds=timeout_seconds,
            max_tokens=max_tokens,
            num_ctx=ollama_num_ctx,
            logger=logger,
        )
    else:
        raise ValueError(f"Unsupported model provider: {model_spec.provider}")
    return TechnicalRequirementParser(
        llm_parser=LlmRequirementParser(
            llm_client=client,
            logger=logger,
            max_existing_blocks_per_call=max_existing_blocks_per_call,
            existing_block_local_safe_mode=local_safe_mode,
            allowed_existing_block_fields=allowed_fields,
        ),
        llm_fallback_min_confidence=1.0 if force_llm else settings.llm_fallback_min_confidence,
        llm_enrichment_missing_info_only=local_safe_mode,
        logger=logger,
    ), logger


def _benchmark_model(
    *,
    parser: TechnicalRequirementParser,
    request_id: str,
    raw_text: str,
    requested_product_type: str | None,
    structured_document: Any | None,
) -> tuple[RequirementParseResult, float]:
    started = time.perf_counter()
    result = parser.parse_text(
        request_id=request_id,
        raw_text=raw_text,
        requested_product_type=requested_product_type,
        structured_document=structured_document,
    )
    elapsed = round(time.perf_counter() - started, 4)
    return result, elapsed


def main() -> int:
    args = _parse_args()
    settings = Settings.from_env()
    input_path = Path(args.input_path).expanduser().resolve()
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    model_specs = _parse_model_specs(args.models)
    if not model_specs:
        raise ValueError("--models must contain at least one model")
    if any(spec.provider == "openrouter" for spec in model_specs) and not settings.openrouter_api_key:
        raise ValueError("TBMT_OPENROUTER_API_KEY is required")
    effective_local_safe_mode = bool(args.local_safe_mode)
    effective_allowed_fields = _parse_allowed_fields(args.llm_allowed_fields)
    if effective_local_safe_mode and not effective_allowed_fields:
        effective_allowed_fields = DEFAULT_LOCAL_SAFE_ALLOWED_FIELDS
    effective_timeout_seconds = max(
        5.0,
        float(
            args.timeout_seconds
            if args.timeout_seconds is not None
            else settings.openrouter_timeout_seconds
        ),
    )
    effective_max_existing_blocks_per_call = max(
        1,
        int(
            args.max_existing_blocks_per_call
            if args.max_existing_blocks_per_call is not None
            else 1 if effective_local_safe_mode
            else DEFAULT_MAX_EXISTING_BLOCKS_PER_CALL
        ),
    )
    effective_max_tokens = max(
        1,
        int(
            args.max_tokens
            if args.max_tokens is not None
            else settings.openrouter_max_tokens
        ),
    )

    _progress(f"Reading input from {input_path}")
    raw_text, structured_document = _read_input_text(
        input_path=input_path,
        settings=settings,
        pdf_backend=args.pdf_backend,
    )
    _progress(
        "Extracted input text "
        f"({len(raw_text)} chars, structured_document={'yes' if structured_document is not None else 'no'})"
    )
    request_suffix = next(tempfile._get_candidate_names())
    request_id = f"benchmark-{request_suffix}"

    _progress("Running baseline rule parser")
    rule_parser = TechnicalRequirementParser()
    rule_result, rule_elapsed = _benchmark_model(
        parser=rule_parser,
        request_id=f"{request_id}-rule",
        raw_text=raw_text,
        requested_product_type=args.requested_product_type,
        structured_document=structured_document,
    )

    report: dict[str, Any] = {
        "input_path": str(input_path),
        "requested_product_type": args.requested_product_type,
        "pdf_backend": args.pdf_backend,
        "force_llm": bool(args.force_llm),
        "llm_timeout_seconds": effective_timeout_seconds,
        "llm_max_tokens": effective_max_tokens,
        "openrouter_timeout_seconds": effective_timeout_seconds,
        "openrouter_max_tokens": effective_max_tokens,
        "ollama_base_url": str(args.ollama_base_url or "").strip() or DEFAULT_OLLAMA_BASE_URL,
        "ollama_num_ctx": int(args.ollama_num_ctx) if args.ollama_num_ctx is not None else None,
        "llm_max_existing_blocks_per_call": effective_max_existing_blocks_per_call,
        "local_safe_mode": effective_local_safe_mode,
        "llm_allowed_fields": list(effective_allowed_fields),
        "raw_text_length": len(raw_text),
        "structured_document_available": structured_document is not None,
        "status": "running",
        "baseline_rule": {
            "elapsed_seconds": rule_elapsed,
            "result": _serialize_result(rule_result),
        },
        "models": [],
    }
    _write_report(args.output, report)

    for position, model_spec in enumerate(model_specs, start=1):
        display_name = model_spec.raw_value
        _progress(f"[{position}/{len(model_specs)}] Benchmarking {display_name}")
        parser, logger = _build_model_parser(
            settings=settings,
            model_spec=model_spec,
            force_llm=bool(args.force_llm),
            timeout_seconds=effective_timeout_seconds,
            max_tokens=effective_max_tokens,
            max_existing_blocks_per_call=effective_max_existing_blocks_per_call,
            ollama_base_url=str(args.ollama_base_url or "").strip() or DEFAULT_OLLAMA_BASE_URL,
            ollama_num_ctx=int(args.ollama_num_ctx) if args.ollama_num_ctx is not None else None,
            local_safe_mode=effective_local_safe_mode,
            allowed_fields=effective_allowed_fields,
        )
        try:
            result, elapsed = _benchmark_model(
                parser=parser,
                request_id=f"{request_id}-{display_name.replace('/', '_').replace(':', '_')}",
                raw_text=raw_text,
                requested_product_type=args.requested_product_type,
                structured_document=structured_document,
            )
        except KeyboardInterrupt:
            report["models"].append(
                {
                    "provider": model_spec.provider,
                    "model": model_spec.model,
                    "model_spec": model_spec.raw_value,
                    "events": logger.events,
                    "error": "Interrupted by user",
                }
            )
            report["status"] = "interrupted"
            report["interrupted_model"] = display_name
            _write_report(args.output, report)
            _progress(f"Interrupted while benchmarking {display_name}")
            return 130
        except Exception as exc:
            report["models"].append(
                {
                    "provider": model_spec.provider,
                    "model": model_spec.model,
                    "model_spec": model_spec.raw_value,
                    "events": logger.events,
                    "error": str(exc),
                }
            )
            _progress(f"[{position}/{len(model_specs)}] {display_name} failed: {exc}")
            _write_report(args.output, report)
            continue

        report["models"].append(
            {
                "provider": model_spec.provider,
                "model": model_spec.model,
                "model_spec": model_spec.raw_value,
                "elapsed_seconds": elapsed,
                "events": logger.events,
                "result": _serialize_result(result),
            }
        )
        _progress(f"[{position}/{len(model_specs)}] {display_name} completed in {elapsed}s")
        _write_report(args.output, report)

    report["status"] = "completed"
    output = json.dumps(report, ensure_ascii=False, indent=2)
    print(output)
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
