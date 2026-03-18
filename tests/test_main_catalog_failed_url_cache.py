from __future__ import annotations

from src.main import _append_url_cache_file, _load_url_cache_file


def test_url_cache_file_roundtrip(tmp_path) -> None:
    cache_file = tmp_path / "failed-datasheet-urls.txt"

    written = _append_url_cache_file(
        str(cache_file),
        {
            "HTTPS://EXAMPLE.COM/Spec.PDF",
            "https://example.com/spec.pdf/",
            "https://example.com/other.pdf",
        },
    )

    assert written == 2
    assert _load_url_cache_file(str(cache_file)) == {
        "https://example.com/spec.pdf",
        "https://example.com/other.pdf",
    }


def test_url_cache_file_append_skips_existing_entries(tmp_path) -> None:
    cache_file = tmp_path / "failed-datasheet-urls.txt"
    cache_file.write_text("https://example.com/spec.pdf\n", encoding="utf-8")

    written = _append_url_cache_file(
        str(cache_file),
        {
            "https://example.com/spec.pdf",
            "https://example.com/extra.pdf",
        },
    )

    assert written == 1
    assert _load_url_cache_file(str(cache_file)) == {
        "https://example.com/spec.pdf",
        "https://example.com/extra.pdf",
    }
