"""Backend pdfplumber cho các PDF đơn giản hoặc cần layout nhẹ."""

from __future__ import annotations

from pathlib import Path


class PdfPlumberPdfExtractor:
    """Bọc pdfplumber để trích text PDF theo chiến lược layout/plain."""

    def __init__(
        self,
        logger,
        *,
        prefer_layout: bool = True,
    ) -> None:
        self._logger = logger
        self._prefer_layout = bool(prefer_layout)

    def extract_text(self, file_path: Path) -> str:
        # Đọc từng trang rồi ghép lại, ưu tiên strategy tốt hơn trên từng trang.
        try:
            import pdfplumber
        except ImportError as exc:  # pragma: no cover - optional dependency at runtime
            raise RuntimeError("pdfplumber is not installed") from exc

        page_texts: list[str] = []
        with pdfplumber.open(str(file_path)) as document:
            for page in getattr(document, "pages", []):
                text = self._extract_page_text(page)
                if text.strip():
                    page_texts.append(text.strip())

        exported = "\n".join(page_texts).strip()
        if exported and hasattr(self._logger, "info"):
            self._logger.info(
                "pdfplumber_pdf_extraction_finished",
                extra={
                    "event": "pdfplumber_pdf_extraction_finished",
                    "file_path": str(file_path),
                    "page_count": len(page_texts),
                    "text_length": len(exported),
                    "prefer_layout": self._prefer_layout,
                },
            )
        return exported

    def _extract_page_text(self, page) -> str:
        # Thử layout trước hoặc plain trước tùy cấu hình.
        strategies = ("layout", "plain") if self._prefer_layout else ("plain", "layout")
        for strategy in strategies:
            candidate = self._extract_page_text_with_strategy(page, strategy=strategy)
            if candidate.strip():
                return candidate
        return ""

    @staticmethod
    def _extract_page_text_with_strategy(page, *, strategy: str) -> str:
        # pdfplumber có thể trả layout text hoặc plain text tùy strategy.
        if strategy == "layout":
            try:
                return str(page.extract_text(layout=True) or "")
            except TypeError:
                return ""
        return str(page.extract_text() or "")
