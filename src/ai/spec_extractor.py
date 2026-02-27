from __future__ import annotations

import re
from dataclasses import dataclass


LEGAL_NOISE_PATTERNS = [
    re.compile(r"^\s*can cu\b", re.IGNORECASE),
    re.compile(r"^\s*quyet dinh\b", re.IGNORECASE),
    re.compile(r"^\s*thong tu\b", re.IGNORECASE),
    re.compile(r"^\s*dieu\s+\d+", re.IGNORECASE),
]

SPEC_SIGNAL_PATTERN = re.compile(
    r"(\d+(\.\d+)?\s?(mm|cm|m|kg|w|v|mp|fps|hz|ghz|gb|tb))|"
    r"(kich thuoc|trong luong|do phan giai|cong suat|dien ap|so luong|port)",
    re.IGNORECASE,
)

PRODUCT_TYPE_RULES = [
    ("Camera", {"camera", "do phan giai", "fps", "ong kinh"}),
    ("Server", {"server", "cpu", "ram", "rack"}),
    ("Network switch", {"switch", "port", "uplink"}),
    ("Monitor", {"monitor", "inch", "display"}),
    ("Storage device", {"ssd", "hdd", "storage", "tb", "nvme"}),
    ("Cable", {"cable", "cat5", "cat6", "cat6a", "coaxial"}),
    ("Medical device", {"medical", "benh vien", "imaging", "x-ray"}),
    ("Electrical equipment", {"voltage", "cong suat", "dien", "aptomat"}),
]


@dataclass(frozen=True)
class SpecExtractionResult:
    product_type: str
    technical_spec_text: str


class TechnicalSpecExtractor:
    def extract(self, raw_text: str) -> SpecExtractionResult:
        lines = [line.strip() for line in (raw_text or "").splitlines() if line.strip()]
        filtered = [line for line in lines if not self._is_legal_noise(line)]
        spec_lines = [line for line in filtered if SPEC_SIGNAL_PATTERN.search(line)]

        if not spec_lines:
            spec_lines = filtered[:15]

        deduped = self._dedupe_preserve_order(spec_lines)
        technical_spec_text = "\n".join(deduped).strip()
        product_type = self._infer_product_type(technical_spec_text or raw_text)

        return SpecExtractionResult(
            product_type=product_type,
            technical_spec_text=technical_spec_text,
        )

    @staticmethod
    def _is_legal_noise(line: str) -> bool:
        lowered = line.lower()
        return any(pattern.search(lowered) for pattern in LEGAL_NOISE_PATTERNS)

    @staticmethod
    def _dedupe_preserve_order(items: list[str]) -> list[str]:
        seen: set[str] = set()
        output: list[str] = []
        for item in items:
            normalized = re.sub(r"\s+", " ", item.lower()).strip()
            if normalized in seen:
                continue
            seen.add(normalized)
            output.append(item)
        return output

    @staticmethod
    def _infer_product_type(text: str) -> str:
        lowered = (text or "").lower()
        best_type = "Hardware equipment"
        best_score = 0
        for candidate, tokens in PRODUCT_TYPE_RULES:
            score = sum(1 for token in tokens if token in lowered)
            if score > best_score:
                best_type = candidate
                best_score = score
        return best_type
