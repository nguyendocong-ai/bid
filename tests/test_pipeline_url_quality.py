from __future__ import annotations

from dataclasses import dataclass

from src.services.pipeline import TbmtPipeline


@dataclass(frozen=True)
class _Match:
    datasheet_url: str | None
    score: float
    supplier: str | None = None


def test_score_datasheet_url_quality_prefers_datasheet_pdf() -> None:
    high_quality = TbmtPipeline._score_datasheet_url_quality(
        url="https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf",
        supplier="Axis",
        product_type="Camera",
    )
    low_quality = TbmtPipeline._score_datasheet_url_quality(
        url="https://www.axis.com/support/warranty-policy",
        supplier="Axis",
        product_type="Camera",
    )

    assert high_quality >= 0.70
    assert low_quality <= 0.20
    assert high_quality > low_quality


def test_format_ranked_datasheet_urls_preserves_match_order() -> None:
    matches = [
        _Match(datasheet_url="https://www.axis.com/support/warranty-policy", score=0.95, supplier="Axis"),
        _Match(
            datasheet_url="https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf",
            score=0.80,
            supplier="Axis",
        ),
    ]

    formatted = TbmtPipeline._format_ranked_datasheet_urls(
        matches=matches,
        product_type="Camera",
        min_quality_score=0.90,
        quality_weight=0.35,
    )

    assert formatted is not None
    assert "axis-p3265-lve-datasheet.pdf" in formatted
    assert "warranty-policy" in formatted
    assert "quality=" in formatted
    assert formatted.startswith("1) https://www.axis.com/support/warranty-policy")


def test_format_ranked_datasheet_urls_returns_none_without_urls() -> None:
    formatted = TbmtPipeline._format_ranked_datasheet_urls(
        matches=[_Match(datasheet_url=None, score=0.9, supplier="Axis")],
        product_type="Camera",
        min_quality_score=0.35,
        quality_weight=0.35,
    )

    assert formatted is None
