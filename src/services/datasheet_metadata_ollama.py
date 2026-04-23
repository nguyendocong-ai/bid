from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from src.services.ollama_client import OllamaRequirementLLMClient

DEFAULT_DATASHEET_METADATA_ALLOWED_PRODUCT_TYPES: tuple[str, ...] = (
    "Camera",
    "Camera accessory",
    "Video recorder",
    "Monitor",
    "Server",
    "Computer",
    "Computer accessory",
    "Storage device",
    "Network switch",
    "Network appliance",
    "Cable",
    "Electrical equipment",
    "Media converter",
    "Video converter",
    "Conduit",
    "Fiber enclosure",
    "Network cabinet",
    "Service",
    "Biometric terminal",
    "Measurement instrument",
    "Medical device",
)


class DatasheetMetadataLLMClient(Protocol):
    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """Return a JSON-like mapping produced by the LLM."""


@dataclass(frozen=True)
class DatasheetMetadataClassification:
    product_type: str
    confidence: float
    reason: str | None = None


class OllamaDatasheetMetadataClassifier:
    SYSTEM_PROMPT = """
You classify datasheet records for a hardware retrieval system.
Return one JSON object only.
Never add markdown fences.
Choose exactly one product_type from the provided allowed_product_types.
Classify the concrete physical product, not the ecosystem around it.
Do not over-weight incidental words like "monitor" in phrases such as "monitor traffic".
Treat docks, hubs, and port replicators as Computer accessory.
Treat power strips, travel adapters, and extension leads as Electrical equipment unless the product is clearly a cable.
Treat NVR/DVR/XVR and network video recorders as Video recorder.
Treat camera brackets, junction boxes, mounts, and relay modules as Camera accessory.
Treat actual cameras with image sensor/lens/camera-section evidence as Camera.
If uncertain, stay conservative and lower confidence.
""".strip()

    def __init__(
        self,
        *,
        llm_client: DatasheetMetadataLLMClient,
        logger: Any | None = None,
        min_confidence: float = 0.8,
        max_excerpt_chars: int = 3200,
    ) -> None:
        self._llm_client = llm_client
        self._logger = logger
        self._min_confidence = min(max(float(min_confidence or 0.8), 0.0), 1.0)
        self._max_excerpt_chars = max(1200, int(max_excerpt_chars or 3200))

    def classify(
        self,
        *,
        current_product_type: str | None,
        rule_product_type: str | None,
        product_name: str | None,
        supplier: str | None,
        raw_text: str,
        allowed_product_types: tuple[str, ...] | None = None,
    ) -> DatasheetMetadataClassification | None:
        allowed = tuple(
            dict.fromkeys(
                str(value or "").strip()
                for value in (allowed_product_types or DEFAULT_DATASHEET_METADATA_ALLOWED_PRODUCT_TYPES)
                if str(value or "").strip()
            )
        )
        if not allowed:
            return None

        excerpt = self._build_excerpt(raw_text)
        payload = self._llm_client.generate_json(
            system_prompt=self.SYSTEM_PROMPT,
            user_prompt=self._build_user_prompt(
                current_product_type=current_product_type,
                rule_product_type=rule_product_type,
                product_name=product_name,
                supplier=supplier,
                raw_text_excerpt=excerpt,
                allowed_product_types=allowed,
            ),
            schema_hint={
                "type": "object",
                "required": ["product_type", "confidence"],
                "properties": {
                    "product_type": {"type": "string", "enum": list(allowed)},
                    "confidence": {"type": "number"},
                    "reason": {"type": "string"},
                },
            },
        )
        if not isinstance(payload, Mapping):
            return None

        product_type = str(payload.get("product_type") or "").strip()
        if product_type not in allowed:
            return None
        try:
            confidence = float(payload.get("confidence") or 0.0)
        except (TypeError, ValueError):
            return None
        confidence = min(max(confidence, 0.0), 1.0)
        if confidence < self._min_confidence:
            return None
        reason = str(payload.get("reason") or "").strip() or None
        return DatasheetMetadataClassification(
            product_type=product_type,
            confidence=confidence,
            reason=reason,
        )

    def _build_user_prompt(
        self,
        *,
        current_product_type: str | None,
        rule_product_type: str | None,
        product_name: str | None,
        supplier: str | None,
        raw_text_excerpt: str,
        allowed_product_types: tuple[str, ...],
    ) -> str:
        return (
            "{\n"
            f'  "current_product_type": {self._to_json_string(current_product_type)},\n'
            f'  "rule_product_type": {self._to_json_string(rule_product_type)},\n'
            f'  "product_name": {self._to_json_string(product_name)},\n'
            f'  "supplier": {self._to_json_string(supplier)},\n'
            f'  "allowed_product_types": {self._to_json_list(allowed_product_types)},\n'
            f'  "raw_text_excerpt": {self._to_json_string(raw_text_excerpt)},\n'
            '  "response_contract": {"product_type": "one allowed value", "confidence": "0..1", "reason": "short string"}\n'
            "}"
        )

    def _build_excerpt(self, raw_text: str) -> str:
        lines = [line.strip() for line in str(raw_text or "").splitlines() if line.strip()]
        if not lines:
            return ""
        excerpt = "\n".join(lines[:24]).strip()
        if len(excerpt) > self._max_excerpt_chars:
            excerpt = excerpt[: self._max_excerpt_chars].rstrip()
        return excerpt

    @staticmethod
    def _to_json_string(value: str | None) -> str:
        escaped = str(value or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'

    @classmethod
    def _to_json_list(cls, values: tuple[str, ...]) -> str:
        return "[" + ", ".join(cls._to_json_string(value) for value in values) + "]"


def build_ollama_datasheet_metadata_classifier(
    *,
    settings: Any,
    logger: Any | None = None,
) -> OllamaDatasheetMetadataClassifier | None:
    model = str(getattr(settings, "ollama_model", "") or "").strip()
    enabled = bool(
        getattr(
            settings,
            "datasheet_ollama_enabled",
            getattr(settings, "llm_ollama_enabled", bool(model)),
        )
    )
    if not enabled or not model:
        return None

    raw_max_tokens = getattr(settings, "ollama_max_tokens", 256)
    try:
        max_tokens = int(raw_max_tokens or 256)
    except (TypeError, ValueError):
        max_tokens = 256
    max_tokens = min(max(64, max_tokens), 256)

    client = OllamaRequirementLLMClient(
        model=model,
        base_url=str(getattr(settings, "ollama_base_url", "http://127.0.0.1:11434") or "http://127.0.0.1:11434"),
        timeout_seconds=float(getattr(settings, "ollama_timeout_seconds", 45.0) or 45.0),
        max_tokens=max_tokens,
        num_ctx=getattr(settings, "ollama_num_ctx", 4096),
        logger=logger,
    )
    return OllamaDatasheetMetadataClassifier(
        llm_client=client,
        logger=logger,
        min_confidence=float(getattr(settings, "datasheet_ollama_min_confidence", 0.8) or 0.8),
    )
