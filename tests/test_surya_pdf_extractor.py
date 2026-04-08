from __future__ import annotations

import json
from pathlib import Path

from src.files.surya_pdf_extractor import SuryaPdfExtractor


class _FakeLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[tuple, dict]] = []

    def info(self, *args, **kwargs):
        self.info_calls.append((args, kwargs))


def test_surya_pdf_extractor_results_json_to_text_handles_mojibake(tmp_path: Path) -> None:
    output_dir = tmp_path / "surya"
    output_dir.mkdir()
    results_path = output_dir / "results.json"
    mojibake_title = "Chương V. YÊU CẦU".encode("utf-8").decode("latin-1")
    mojibake_hdd = "1.6 Ổ cứng HDD".encode("utf-8").decode("latin-1")
    mojibake_capacity = "Dung lượng: 8TB".encode("utf-8").decode("latin-1")
    payload = {
        "sample": [
            {
                "text_lines": [
                    {"text": mojibake_title},
                    {"text": mojibake_hdd},
                    {"text": mojibake_capacity},
                ]
            }
        ]
    }
    results_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    text = SuryaPdfExtractor._results_json_to_text(results_path)

    assert "Chương V. YÊU CẦU" in text
    assert "1.6 Ổ cứng HDD" in text
    assert "Dung lượng: 8TB" in text


def test_surya_pdf_extractor_finds_results_json_recursively(tmp_path: Path) -> None:
    nested = tmp_path / "out" / "Doc" / "results.json"
    nested.parent.mkdir(parents=True)
    nested.write_text("{}", encoding="utf-8")

    found = SuryaPdfExtractor._find_results_json(tmp_path / "out")

    assert found == nested
