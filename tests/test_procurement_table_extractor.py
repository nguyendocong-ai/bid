from __future__ import annotations

from pathlib import Path

from src.files.procurement_table_extractor import ProcurementTablePdfExtractor


class _FakeLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[tuple, dict]] = []

    def info(self, *args, **kwargs) -> None:
        self.info_calls.append((args, kwargs))


def _word(text: str, x0: float, top: float) -> dict[str, float | str]:
    width = max(8.0, float(len(text) * 4.5))
    return {
        "text": text,
        "x0": x0,
        "x1": x0 + width,
        "top": top,
        "bottom": top + 10.0,
    }


class _FakePage:
    def __init__(self, words: list[dict[str, float | str]]) -> None:
        self._words = words

    def extract_words(self, **_kwargs):
        return list(self._words)


class _FakePdf:
    def __init__(self, pages: list[_FakePage]) -> None:
        self.pages = pages

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_procurement_table_extractor_groups_multiline_rows_into_items(monkeypatch, tmp_path: Path) -> None:
    logger = _FakeLogger()
    extractor = ProcurementTablePdfExtractor(logger=logger)

    page1_words = [
        _word("TT", 84.0, 66.0),
        _word("Ten", 116.0, 66.0),
        _word("hang", 145.0, 66.0),
        _word("hoa/dich", 176.0, 66.0),
        _word("vu", 231.0, 66.0),
        _word("Yeu", 342.0, 66.0),
        _word("cau", 371.0, 66.0),
        _word("ky", 395.0, 66.0),
        _word("thuat", 413.0, 66.0),
        _word("1", 90.0, 92.0),
        _word("Dau", 116.0, 92.0),
        _word("ghi", 150.0, 92.0),
        _word("hinh", 175.0, 92.0),
        _word("64", 258.0, 92.0),
        _word("kenh", 280.0, 92.0),
        _word("camera", 312.0, 92.0),
        _word("IP", 360.0, 92.0),
        _word("Ho", 258.0, 108.0),
        _word("tro", 280.0, 108.0),
        _word("16", 300.0, 108.0),
        _word("o", 320.0, 108.0),
        _word("cung", 334.0, 108.0),
        _word("moi", 365.0, 108.0),
        _word("o", 390.0, 108.0),
        _word("20TB", 404.0, 108.0),
    ]
    page2_words = [
        _word("TT", 84.0, 66.0),
        _word("Ten", 116.0, 66.0),
        _word("hang", 145.0, 66.0),
        _word("hoa/dich", 176.0, 66.0),
        _word("vu", 231.0, 66.0),
        _word("Yeu", 342.0, 66.0),
        _word("cau", 371.0, 66.0),
        _word("ky", 395.0, 66.0),
        _word("thuat", 413.0, 66.0),
        _word("Bao", 258.0, 84.0),
        _word("hanh", 285.0, 84.0),
        _word("12", 320.0, 84.0),
        _word("thang", 340.0, 84.0),
        _word("2", 90.0, 116.0),
        _word("Camera", 116.0, 116.0),
        _word("giam", 165.0, 116.0),
        _word("sat", 200.0, 116.0),
        _word("Do", 258.0, 116.0),
        _word("phan", 280.0, 116.0),
        _word("giai", 312.0, 116.0),
        _word("4MP", 340.0, 116.0),
        _word("PoE", 258.0, 132.0),
        _word("IP67", 292.0, 132.0),
        _word("3", 90.0, 164.0),
        _word("Switch", 116.0, 164.0),
        _word("24", 170.0, 164.0),
        _word("port", 190.0, 164.0),
        _word("24", 258.0, 164.0),
        _word("cong", 280.0, 164.0),
        _word("Gigabit", 320.0, 164.0),
    ]

    monkeypatch.setattr(
        "pdfplumber.open",
        lambda _path: _FakePdf([_FakePage(page1_words), _FakePage(page2_words)]),
    )

    text = extractor.extract_text(tmp_path / "sample.pdf")

    assert "1 Dau ghi hinh" in text
    assert "- 64 kenh camera IP" in text
    assert "- Ho tro 16 o cung moi o 20TB" in text
    assert "- Bao hanh 12 thang" in text
    assert "2 Camera giam sat" in text
    assert "- Do phan giai 4MP" in text
    assert "3 Switch 24 port" in text
    assert logger.info_calls


def test_procurement_table_extractor_returns_empty_when_no_table_header(monkeypatch, tmp_path: Path) -> None:
    extractor = ProcurementTablePdfExtractor(logger=_FakeLogger())
    words = [
        _word("Noi", 120.0, 80.0),
        _word("dung", 150.0, 80.0),
        _word("tu", 200.0, 80.0),
        _word("do", 230.0, 80.0),
    ]

    monkeypatch.setattr("pdfplumber.open", lambda _path: _FakePdf([_FakePage(words)]))

    text = extractor.extract_text(tmp_path / "no-table.pdf")

    assert text == ""
