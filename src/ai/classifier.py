from __future__ import annotations

import re
from dataclasses import dataclass


NON_HARDWARE_PROCUREMENT = "NON_HARDWARE_PROCUREMENT"
NO_TECHNICAL_SPECIFICATION_FOUND = "NO_TECHNICAL_SPECIFICATION_FOUND"
HARDWARE_CONFIRMED = "HARDWARE_CONFIRMED"


HARDWARE_KEYWORDS = {
    "camera",
    "switch",
    "server",
    "monitor",
    "router",
    "o cung",
    "storage",
    "sensor",
    "thiet bi",
    "cong suat",
    "voltage",
    "do phan giai",
    "kich thuoc",
    "trong luong",
    "port",
    "connector",
}

SERVICE_KEYWORDS = {
    "dao tao",
    "bao tri",
    "tu van",
    "phan mem",
    "license",
    "subscription",
    "cloud",
    "dich vu",
    "trien khai",
    "hop dong dich vu",
    "bao hanh mo rong",
}

METRIC_PATTERN = re.compile(
    r"\b(\d+(\.\d+)?)\s?(mm|cm|m|inch|kg|w|kw|v|mah|gb|tb|mp|fps|hz|mhz|ghz|port|ports|channel)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ClassificationResult:
    is_hardware: bool
    reason_code: str
    hardware_score: int
    service_score: int
    metric_hits: int


class HardwareClassifier:
    def classify(self, text: str) -> ClassificationResult:
        normalized = (text or "").lower()
        if not normalized.strip():
            return ClassificationResult(
                is_hardware=False,
                reason_code=NO_TECHNICAL_SPECIFICATION_FOUND,
                hardware_score=0,
                service_score=0,
                metric_hits=0,
            )

        hardware_score = sum(1 for token in HARDWARE_KEYWORDS if token in normalized)
        service_score = sum(1 for token in SERVICE_KEYWORDS if token in normalized)
        metric_hits = len(METRIC_PATTERN.findall(normalized))

        if service_score >= max(2, hardware_score + 1):
            return ClassificationResult(
                is_hardware=False,
                reason_code=NON_HARDWARE_PROCUREMENT,
                hardware_score=hardware_score,
                service_score=service_score,
                metric_hits=metric_hits,
            )

        if hardware_score == 0 or metric_hits == 0:
            return ClassificationResult(
                is_hardware=False,
                reason_code=NO_TECHNICAL_SPECIFICATION_FOUND,
                hardware_score=hardware_score,
                service_score=service_score,
                metric_hits=metric_hits,
            )

        return ClassificationResult(
            is_hardware=True,
            reason_code=HARDWARE_CONFIRMED,
            hardware_score=hardware_score,
            service_score=service_score,
            metric_hits=metric_hits,
        )
