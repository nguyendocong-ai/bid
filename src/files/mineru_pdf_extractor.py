"""MinerU backend for PDF extraction through its CLI."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from src.files.pdf_structured_extractor import MarkdownPdfStructuredExtractor
from src.files.structured_document import StructuredDocument


class MinerUPdfExtractor:
    """Run MinerU and adapt its Markdown output for the requirement parser."""

    def __init__(
        self,
        logger,
        *,
        backend: str = "pipeline",
        timeout_seconds: float = 300.0,
    ) -> None:
        self._logger = logger
        self._backend = str(backend or "pipeline").strip() or "pipeline"
        self._timeout_seconds = max(1.0, float(timeout_seconds or 300.0))
        self.last_structured_document: StructuredDocument | None = None

    def extract_text(self, file_path: Path) -> str:
        document = self.extract_document(file_path)
        return document.to_text()

    def extract_document(self, file_path: Path) -> StructuredDocument:
        cli_path = self._find_cli_path()
        if cli_path is None:
            raise RuntimeError('MinerU CLI is not installed. Install it with `uv pip install -U "mineru[all]"`.')

        with TemporaryDirectory(prefix="mineru-pdf-") as temp_dir:
            output_dir = Path(temp_dir)
            command = [str(cli_path), "-p", str(file_path), "-o", str(output_dir), "-b", self._backend]
            result = subprocess.run(
                command,
                capture_output=True,
                check=False,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=self._timeout_seconds,
            )
            if result.returncode != 0:
                error = (result.stderr or result.stdout or "").strip()
                if len(error) > 1200:
                    error = error[-1200:]
                raise RuntimeError(f"MinerU failed with exit code {result.returncode}: {error}")

            markdown_path = self._find_markdown_output(output_dir=output_dir, input_path=file_path)
            if markdown_path is None:
                raise RuntimeError("MinerU did not produce markdown output")
            markdown_text = markdown_path.read_text(encoding="utf-8", errors="ignore")

        document = MarkdownPdfStructuredExtractor().extract_document(markdown_text)
        self.last_structured_document = document
        exported = document.to_text()
        if exported and hasattr(self._logger, "info"):
            self._logger.info(
                "mineru_pdf_extraction_finished",
                extra={
                    "event": "mineru_pdf_extraction_finished",
                    "file_path": str(file_path),
                    "text_length": len(exported),
                    "mineru_backend": self._backend,
                    "structured_archetype": document.archetype,
                    "structured_row_count": len(document.rows),
                },
            )
        return document

    @staticmethod
    def _find_cli_path() -> Path | None:
        cli_path = shutil.which("mineru")
        if cli_path:
            return Path(cli_path)
        executable_name = "mineru.exe" if sys.platform == "win32" else "mineru"
        candidate = Path(sys.executable).parent / executable_name
        if candidate.exists():
            return candidate
        return None

    @staticmethod
    def _find_markdown_output(*, output_dir: Path, input_path: Path) -> Path | None:
        matches = sorted(output_dir.rglob("*.md"))
        if not matches:
            return None
        for candidate in matches:
            if candidate.stem == input_path.stem:
                return candidate
        return matches[0]
