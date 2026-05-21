from __future__ import annotations

import sys
import types
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.files.ocr import OcrExtractor, OcrUnavailableError


class _FakeLogger:
    def __init__(self) -> None:
        self.info_calls: list[tuple[tuple, dict]] = []

    def info(self, *args, **kwargs):
        self.info_calls.append((args, kwargs))


def _install_fake_pdf2image(monkeypatch, convert_from_path):
    pdf2image_module = types.ModuleType("pdf2image")
    pdf2image_exceptions = types.ModuleType("pdf2image.exceptions")

    class PDFInfoNotInstalledError(Exception):
        pass

    pdf2image_module.convert_from_path = convert_from_path
    pdf2image_exceptions.PDFInfoNotInstalledError = PDFInfoNotInstalledError

    monkeypatch.setitem(sys.modules, "pdf2image", pdf2image_module)
    monkeypatch.setitem(sys.modules, "pdf2image.exceptions", pdf2image_exceptions)
    return PDFInfoNotInstalledError


def _install_fake_pytesseract(monkeypatch, image_to_string):
    pytesseract_module = types.ModuleType("pytesseract")

    class TesseractNotFoundError(Exception):
        pass

    class TesseractError(Exception):
        pass

    pytesseract_module.pytesseract = SimpleNamespace(tesseract_cmd="")
    pytesseract_module.TesseractNotFoundError = TesseractNotFoundError
    pytesseract_module.TesseractError = TesseractError
    pytesseract_module.image_to_string = image_to_string

    monkeypatch.setitem(sys.modules, "pytesseract", pytesseract_module)
    return pytesseract_module


def test_ocr_uses_virtualenv_tesseract_and_tessdata(monkeypatch, tmp_path) -> None:
    fake_venv = tmp_path / "venv"
    executable_name = "tesseract.exe" if os.name == "nt" else "tesseract"
    executable_dir = "Scripts" if os.name == "nt" else "bin"
    fake_tesseract = fake_venv / executable_dir / executable_name
    fake_tesseract.parent.mkdir(parents=True)
    fake_tesseract.touch()
    fake_tessdata = fake_venv / "share" / "tessdata"
    fake_tessdata.mkdir(parents=True)
    (fake_tessdata / "vie.traineddata").touch()
    monkeypatch.setattr(sys, "prefix", str(fake_venv))
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    monkeypatch.delenv("TBMT_TESSDATA_PREFIX", raising=False)
    monkeypatch.delenv("TBMT_TESSERACT_CMD", raising=False)

    _install_fake_pdf2image(monkeypatch, lambda *_args, **_kwargs: ["image"])
    pytesseract_module = _install_fake_pytesseract(monkeypatch, lambda _image, lang: f"text from {lang}")

    text = OcrExtractor(logger=_FakeLogger()).extract_pdf(Path("scan.pdf"))

    assert text == "text from vie+eng"
    assert pytesseract_module.pytesseract.tesseract_cmd == str(fake_tesseract)
    assert os.environ["TESSDATA_PREFIX"] == str(fake_tessdata)


def test_ocr_converts_missing_tesseract_binary_to_unavailable(monkeypatch) -> None:
    def raise_missing_tesseract(_image, lang):
        raise pytesseract_module.TesseractNotFoundError("missing tesseract")

    _install_fake_pdf2image(monkeypatch, lambda *_args, **_kwargs: ["image"])
    pytesseract_module = _install_fake_pytesseract(monkeypatch, raise_missing_tesseract)

    with pytest.raises(OcrUnavailableError, match="Tesseract binary"):
        OcrExtractor(logger=_FakeLogger()).extract_pdf(Path("scan.pdf"))


def test_ocr_converts_missing_poppler_to_unavailable(monkeypatch) -> None:
    PDFInfoNotInstalledError = _install_fake_pdf2image(
        monkeypatch,
        lambda *_args, **_kwargs: (_ for _ in ()).throw(PDFInfoNotInstalledError("missing poppler")),
    )
    _install_fake_pytesseract(monkeypatch, lambda _image, _lang: "text")

    with pytest.raises(OcrUnavailableError, match="Poppler"):
        OcrExtractor(logger=_FakeLogger()).extract_pdf(Path("scan.pdf"))


def test_ocr_converts_missing_language_data_to_unavailable(monkeypatch) -> None:
    def raise_missing_language(_image, lang):
        raise pytesseract_module.TesseractError("Failed loading language 'vie'")

    _install_fake_pdf2image(monkeypatch, lambda *_args, **_kwargs: ["image"])
    pytesseract_module = _install_fake_pytesseract(monkeypatch, raise_missing_language)

    with pytest.raises(OcrUnavailableError, match="language data"):
        OcrExtractor(logger=_FakeLogger()).extract_pdf(Path("scan.pdf"))
