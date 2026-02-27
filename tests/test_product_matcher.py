from __future__ import annotations

from src.ai.product_matcher import ProductMatcher


def test_product_matcher_uses_model_hint_when_search_disabled() -> None:
    matcher = ProductMatcher(enable_web_search=False)
    result = matcher.match(product_type="Camera", technical_spec_text="Model AXISP3265 4MP 30fps")
    assert result.matched_product_name == "AXISP3265"
    assert result.datasheet_url is None


def test_product_matcher_prefers_official_datasheet_link(monkeypatch) -> None:
    matcher = ProductMatcher(enable_web_search=True)
    monkeypatch.setattr(
        matcher,
        "_search_urls",
        lambda _query: [
            "https://example.org/random-doc",
            "https://www.axis.com/dam/public/1a/2b/axis-p3265-lve-datasheet.pdf",
        ],
    )
    result = matcher.match(product_type="Camera", technical_spec_text="Camera 4MP 30fps")
    assert result.datasheet_url is not None
    assert "axis.com" in result.datasheet_url
