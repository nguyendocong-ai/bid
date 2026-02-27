from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class RunMetrics:
    crawl_start_time: str
    total_found: int = 0
    skipped_duplicate: int = 0
    skipped_non_hardware: int = 0
    skipped_no_technical_spec: int = 0
    success_count: int = 0
    error_count: int = 0
    detection_block_events: int = 0
    popup_detected_events: int = 0
    popup_close_failures: int = 0

    @classmethod
    def start(cls) -> "RunMetrics":
        return cls(crawl_start_time=datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, int | str]:
        return {
            "crawl_start_time": self.crawl_start_time,
            "total_found": self.total_found,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_non_hardware": self.skipped_non_hardware,
            "skipped_no_technical_spec": self.skipped_no_technical_spec,
            "success_count": self.success_count,
            "error_count": self.error_count,
            "detection_block_events": self.detection_block_events,
            "popup_detected_events": self.popup_detected_events,
            "popup_close_failures": self.popup_close_failures,
        }
