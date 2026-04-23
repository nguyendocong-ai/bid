from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

from src.services.ollama_client import OllamaApiError, OllamaRequirementLLMClient


@dataclass(frozen=True)
class DatasheetRerankCandidate:
    datasheet_url: str
    product_type: str | None
    supplier: str | None
    product_name: str | None
    datasheet_content: str


class DatasheetReranker(Protocol):
    def score_candidates(
        self,
        *,
        technical_spec_text: str,
        product_type: str | None,
        normalized_specs: Sequence[Any] | None,
        candidates: Sequence[DatasheetRerankCandidate],
    ) -> Mapping[str, float]:
        ...


class OllamaDatasheetReranker:
    def __init__(
        self,
        *,
        client: OllamaRequirementLLMClient,
        max_content_chars: int = 4000,
    ) -> None:
        self._client = client
        self._max_content_chars = max(1, int(max_content_chars or 4000))

    def score_candidates(
        self,
        *,
        technical_spec_text: str,
        product_type: str | None,
        normalized_specs: Sequence[Any] | None,
        candidates: Sequence[DatasheetRerankCandidate],
    ) -> Mapping[str, float]:
        if not candidates:
            return {}

        scores: dict[str, float] = {}
        normalized_specs_block = _format_normalized_specs(normalized_specs)
        normalized_product_type = str(product_type or "").strip() or "unknown"
        requirement_text = str(technical_spec_text or "").strip()
        for candidate in candidates:
            url = str(candidate.datasheet_url or "").strip()
            if not url:
                continue
            try:
                payload = self._client.generate_json(
                    system_prompt=_build_system_prompt(),
                    user_prompt=_build_user_prompt(
                        requirement_text=requirement_text,
                        product_type=normalized_product_type,
                        normalized_specs_block=normalized_specs_block,
                        candidate=candidate,
                        max_content_chars=self._max_content_chars,
                    ),
                    schema_hint=_score_schema_hint(),
                )
            except (OllamaApiError, ValueError, TypeError):
                continue
            scores[url] = _coerce_score(payload.get("score"))
        return scores


def build_datasheet_reranker(*, settings: Any, logger: Any | None = None) -> DatasheetReranker | None:
    enabled = bool(getattr(settings, "vector_rerank_enabled", False))
    if not enabled:
        return None

    provider_name = str(getattr(settings, "vector_rerank_provider", "ollama") or "ollama").strip().lower()
    if provider_name in {"", "none", "disabled"}:
        return None
    if provider_name != "ollama":
        raise ValueError(f"Unsupported datasheet rerank provider: {provider_name}")

    model = str(
        getattr(settings, "vector_rerank_model", None)
        or getattr(settings, "ollama_model", None)
        or ""
    ).strip()
    if not model:
        return None

    client = OllamaRequirementLLMClient(
        model=model,
        base_url=str(
            getattr(settings, "vector_rerank_base_url", None)
            or getattr(settings, "ollama_base_url", "http://127.0.0.1:11434")
            or "http://127.0.0.1:11434"
        ),
        timeout_seconds=float(
            getattr(settings, "vector_rerank_timeout_seconds", None)
            or getattr(settings, "ollama_timeout_seconds", 45.0)
            or 45.0
        ),
        max_tokens=getattr(settings, "vector_rerank_max_tokens", getattr(settings, "ollama_max_tokens", 256)),
        num_ctx=getattr(settings, "vector_rerank_num_ctx", getattr(settings, "ollama_num_ctx", 4096)),
        logger=logger,
    )
    return OllamaDatasheetReranker(
        client=client,
        max_content_chars=int(getattr(settings, "vector_rerank_max_content_chars", 4000) or 4000),
    )


def _build_system_prompt() -> str:
    return (
        "You score how well a datasheet candidate matches a procurement requirement. "
        "Return JSON only. Score must be between 0 and 1. "
        "Give high scores only when the product type and important specs align. "
        "Penalize contradictory specs, generic marketing text, or missing evidence."
    )


def _build_user_prompt(
    *,
    requirement_text: str,
    product_type: str,
    normalized_specs_block: str,
    candidate: DatasheetRerankCandidate,
    max_content_chars: int,
) -> str:
    evidence = (candidate.datasheet_content or "").strip()
    if len(evidence) > max_content_chars:
        evidence = evidence[:max_content_chars].rstrip()
    return (
        "Requirement:\n"
        f"{requirement_text or '(empty)'}\n\n"
        "Requested product type:\n"
        f"{product_type}\n\n"
        "Normalized specs:\n"
        f"{normalized_specs_block}\n\n"
        "Candidate metadata:\n"
        f"- URL: {candidate.datasheet_url}\n"
        f"- Product type: {candidate.product_type or ''}\n"
        f"- Supplier: {candidate.supplier or ''}\n"
        f"- Product name: {candidate.product_name or ''}\n\n"
        "Candidate datasheet evidence:\n"
        f"{evidence or '(empty)'}\n\n"
        "Return JSON with keys: score, reason."
    )


def _score_schema_hint() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "score": {"type": "number"},
            "reason": {"type": "string"},
        },
        "required": ["score"],
        "additionalProperties": True,
    }


def _format_normalized_specs(normalized_specs: Sequence[Any] | None) -> str:
    if not normalized_specs:
        return "(none)"
    lines: list[str] = []
    for item in normalized_specs[:12]:
        field_name = _value_from_item(item, "field_name")
        normalized_value = _value_from_item(item, "normalized_value") or _value_from_item(item, "value")
        comparator = _value_from_item(item, "comparator") or "exact"
        required = _bool_from_item(item, "required")
        if not field_name or not normalized_value:
            continue
        line = f"- {field_name}: {normalized_value} ({comparator})"
        if required:
            line += " [important]"
        lines.append(line)
    return "\n".join(lines) if lines else "(none)"


def _value_from_item(item: Any, key: str) -> str:
    if isinstance(item, Mapping):
        value = item.get(key)
    else:
        value = getattr(item, key, None)
    return str(value or "").strip()


def _bool_from_item(item: Any, key: str) -> bool:
    if isinstance(item, Mapping):
        value = item.get(key)
    else:
        value = getattr(item, key, None)
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "required", "must"}


def _coerce_score(value: Any) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 0.0
    if numeric < 0.0:
        return 0.0
    if numeric > 1.0:
        return 1.0
    return numeric
