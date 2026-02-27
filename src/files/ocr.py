from __future__ import annotations

from pathlib import Path


class OcrUnavailableError(RuntimeError):
    """Raised when OCR dependencies are not available."""


class OcrExtractor:
    def __init__(self, logger) -> None:
        self._logger = logger

    def extract_pdf(self, file_path: Path) -> str:
        try:
            import pytesseract
            from pdf2image import convert_from_path
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise OcrUnavailableError("OCR dependencies missing: install pytesseract and pdf2image") from exc

        images = convert_from_path(str(file_path), dpi=250)
        texts: list[str] = []
        for image in images:
            text = pytesseract.image_to_string(image, lang="vie+eng")
            if text:
                texts.append(text)

        joined = "\n".join(texts).strip()
        self._logger.info(
            "ocr_finished",
            extra={"event": "ocr_finished", "file_path": str(file_path), "text_length": len(joined)},
        )
        return joined
