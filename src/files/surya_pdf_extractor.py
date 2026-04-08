from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


class SuryaPdfExtractor:
    def __init__(
        self,
        logger,
        *,
        timeout_seconds: float = 180.0,
    ) -> None:
        self._logger = logger
        self._timeout_seconds = max(1.0, float(timeout_seconds or 180.0))

    def extract_text(self, file_path: Path) -> str:
        executable = self._resolve_executable()
        with TemporaryDirectory(prefix="surya-pdf-") as temp_dir:
            output_dir = Path(temp_dir) / "output"
            output_dir.mkdir(parents=True, exist_ok=True)
            command = [
                str(executable),
                str(file_path),
                "--output_dir",
                str(output_dir),
            ]
            run_kwargs = {
                "check": True,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.PIPE,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "timeout": self._timeout_seconds,
            }
            if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            try:
                subprocess.run(command, **run_kwargs)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    f"surya_ocr timed out after {self._timeout_seconds:.0f} seconds"
                ) from exc
            except subprocess.CalledProcessError as exc:
                stderr = str(exc.stderr or "").strip()
                message = "surya_ocr failed"
                if stderr:
                    message = f"{message}: {stderr.splitlines()[-1]}"
                raise RuntimeError(message) from exc

            results_path = self._find_results_json(output_dir)
            if results_path is None:
                raise RuntimeError("surya_ocr did not produce results.json")
            exported = self._results_json_to_text(results_path)
            if exported and hasattr(self._logger, "info"):
                self._logger.info(
                    "surya_pdf_extraction_finished",
                    extra={
                        "event": "surya_pdf_extraction_finished",
                        "file_path": str(file_path),
                        "text_length": len(exported),
                        "timeout_seconds": self._timeout_seconds,
                    },
                )
            return exported

    @staticmethod
    def _resolve_executable() -> Path:
        executable_name = "surya_ocr.exe" if os.name == "nt" else "surya_ocr"
        bundled = Path(sys.executable).resolve().with_name(executable_name)
        if bundled.exists():
            return bundled
        discovered = shutil.which("surya_ocr")
        if discovered:
            return Path(discovered)
        raise RuntimeError("surya_ocr is not installed")

    @staticmethod
    def _find_results_json(output_dir: Path) -> Path | None:
        return next(output_dir.rglob("results.json"), None)

    @classmethod
    def _results_json_to_text(cls, results_path: Path) -> str:
        payload = json.loads(results_path.read_text(encoding="utf-8"))
        pages: list[str] = []
        for _, document_pages in payload.items():
            for page in document_pages:
                page_lines: list[str] = []
                for line in page.get("text_lines") or []:
                    text = cls._fix_mojibake(str((line or {}).get("text") or "")).strip()
                    if text:
                        page_lines.append(text)
                page_text = "\n".join(page_lines).strip()
                if page_text:
                    pages.append(page_text)
        return "\n\n".join(pages).strip()

    @staticmethod
    def _fix_mojibake(text: str) -> str:
        if not text:
            return ""
        try:
            fixed = text.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text
        bad_markers = ("Ã", "Æ", "Ä", "á»", "Â°", "â‰¥")
        if any(marker in text for marker in bad_markers):
            return fixed
        return text
