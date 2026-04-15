from src.services import datasheet_evidence
from src.services.datasheet_evidence import (
    build_datasheet_relevance_corpus,
    build_preferred_datasheet_spec_text,
)


def test_build_preferred_datasheet_spec_text_falls_back_from_normalized_to_structured_and_raw() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="Monitor 27 inch\nBrightness: 500 nits\nResolution: 3840 x 2160",
        datasheet_content="summary: Professional display",
        datasheet_raw_text="Brightness: 500 nits\nResolution: 3840 x 2160\nContrast ratio: 1000:1",
        structured_specs=[{"label": "Screen size", "value": "27 inch", "normalized_label": "screen_size"}],
        normalized_specs={"refresh_rate_hz": "60"},
    )

    assert "Brightness: 500 nits" in datasheet_spec_text
    assert "Resolution: 3840 x 2160" in datasheet_spec_text
    assert "Refresh rate" not in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_prefers_primary_structured_evidence_before_raw_text() -> None:
    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="Monitor 27 inch\nBrightness: 500 nits\nResolution: 3840 x 2160",
        datasheet_content="summary: Professional display",
        datasheet_raw_text="Brightness: 450 nits\nResolution: 1920 x 1080\nContrast ratio: 1000:1",
        structured_specs=[
            {"label": "Screen size", "value": "27 inch", "normalized_label": "screen_size"},
            {"label": "Brightness", "value": "500 nits", "normalized_label": "brightness"},
            {"label": "Resolution", "value": "3840 x 2160", "normalized_label": "resolution"},
        ],
    )

    assert "Brightness: 500 nits" in datasheet_spec_text
    assert "Resolution: 3840 x 2160" in datasheet_spec_text
    assert "Brightness: 450 nits" not in datasheet_spec_text
    assert "Resolution: 1920 x 1080" not in datasheet_spec_text


def test_build_preferred_datasheet_spec_text_orders_lines_by_technical_spec(monkeypatch) -> None:
    monkeypatch.setattr(
        datasheet_evidence,
        "_extract_datasheet_spec_lines",
        lambda **kwargs: [
            "- Resolution: 3840 x 2160",
            "- Brightness: 500 nits",
            "- Refresh rate: 60 Hz",
        ],
    )
    monkeypatch.setattr(
        datasheet_evidence,
        "_has_sufficient_extracted_evidence",
        lambda **kwargs: True,
    )

    datasheet_spec_text = build_preferred_datasheet_spec_text(
        technical_spec_text="Monitor 27 inch\nBrightness: 500 nits\nResolution: 3840 x 2160\nRefresh rate: 60 Hz",
        structured_specs=[{"label": "Resolution", "value": "3840 x 2160"}],
    )

    assert datasheet_spec_text.splitlines() == [
        "- Brightness: 500 nits",
        "- Resolution: 3840 x 2160",
        "- Refresh rate: 60 Hz",
    ]


def test_build_datasheet_relevance_corpus_combines_sparse_layers_in_priority_order() -> None:
    corpus = build_datasheet_relevance_corpus(
        datasheet_content="summary: Preview only",
        datasheet_raw_text="Brightness: 500 nits\nHDMI: 2",
        structured_specs=[{"label": "Resolution", "value": "3840 x 2160", "normalized_label": "resolution"}],
        normalized_specs={"screen_size_inch": "27"},
        max_total_chars=400,
    )

    first_section, second_section, third_section = corpus.split("\n\n", 2)
    assert "screen size inch: 27" in first_section.lower()
    assert "Resolution: 3840 x 2160" in second_section
    assert "Brightness: 500 nits" in third_section
    assert "summary: Preview only" in corpus
