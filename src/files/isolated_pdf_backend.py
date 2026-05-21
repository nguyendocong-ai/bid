"""Run crash-prone PDF backends in a child Python process."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

from src.files.structured_document import StructuredDocument, StructuredRow


class IsolatedPdfBackendExtractor:
    """Subprocess wrapper for PDF backends that may abort in native code."""

    def __init__(
        self,
        logger,
        *,
        backend: str,
        timeout_seconds: float,
        docling_do_ocr: bool = False,
        docling_do_table_structure: bool = True,
        docling_document_timeout_seconds: float = 90.0,
    ) -> None:
        self._logger = logger
        self._backend = str(backend or "").strip().lower()
        self._timeout_seconds = max(1.0, float(timeout_seconds or 1.0))
        self._docling_do_ocr = bool(docling_do_ocr)
        self._docling_do_table_structure = bool(docling_do_table_structure)
        self._docling_document_timeout_seconds = max(1.0, float(docling_document_timeout_seconds or 90.0))
        self.last_structured_document: StructuredDocument | None = None

    def extract_text(self, file_path: Path) -> str:
        with tempfile.NamedTemporaryFile(
            mode="w",
            delete=False,
            encoding="utf-8",
            prefix=f"{self._backend}-pdf-",
            suffix=".json",
        ) as handle:
            output_path = Path(handle.name)
        try:
            command = [
                sys.executable,
                "-m",
                "src.files.isolated_pdf_backend",
                "--backend",
                self._backend,
                "--input",
                str(file_path),
                "--output",
                str(output_path),
                "--docling-document-timeout-seconds",
                str(self._docling_document_timeout_seconds),
            ]
            if self._docling_do_ocr:
                command.append("--docling-do-ocr")
            if self._docling_do_table_structure:
                command.append("--docling-do-table-structure")

            run_kwargs: dict[str, Any] = {
                "capture_output": True,
                "check": False,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "timeout": self._timeout_seconds,
            }
            if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
                run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            result = subprocess.run(command, **run_kwargs)
            if result.returncode != 0:
                detail = _compact_error(result.stderr or result.stdout or "")
                raise RuntimeError(
                    f"{self._backend} isolated process failed with exit code {result.returncode}: {detail}"
                )
            try:
                payload = json.loads(output_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise RuntimeError(f"{self._backend} isolated process did not return valid JSON") from exc

            if not payload.get("ok"):
                raise RuntimeError(str(payload.get("error") or f"{self._backend} isolated process failed"))
            document_payload = payload.get("structured_document")
            self.last_structured_document = _structured_document_from_dict(document_payload)
            text = str(payload.get("text") or "")
            if text and hasattr(self._logger, "info"):
                self._logger.info(
                    f"{self._backend}_pdf_extraction_finished",
                    extra={
                        "event": f"{self._backend}_pdf_extraction_finished",
                        "file_path": str(file_path),
                        "text_length": len(text),
                        "isolated_process": True,
                        "structured_archetype": getattr(self.last_structured_document, "archetype", None),
                        "structured_row_count": len(getattr(self.last_structured_document, "rows", ()) or ()),
                    },
                )
            return text
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"{self._backend} isolated process timed out after {self._timeout_seconds:.0f} seconds"
            ) from exc
        finally:
            output_path.unlink(missing_ok=True)


def _compact_error(value: str, *, max_chars: int = 1200) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        return "no error output"
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[-max_chars:]


def _structured_document_from_dict(payload: Any) -> StructuredDocument | None:
    if not isinstance(payload, dict):
        return None
    rows: list[StructuredRow] = []
    for raw_row in payload.get("rows") or ():
        if not isinstance(raw_row, dict):
            continue
        rows.append(
            StructuredRow(
                row_type=str(raw_row.get("row_type") or ""),
                text=str(raw_row.get("text") or ""),
                index=raw_row.get("index"),
                label=raw_row.get("label"),
                spec_lines=tuple(str(item or "") for item in raw_row.get("spec_lines") or ()),
                section=raw_row.get("section"),
                unit=raw_row.get("unit"),
                quantity=raw_row.get("quantity"),
                metadata=dict(raw_row.get("metadata") or {}),
            )
        )
    return StructuredDocument(
        source_format=str(payload.get("source_format") or "pdf"),
        archetype=str(payload.get("archetype") or "plain_text"),
        rows=tuple(rows),
        metadata=dict(payload.get("metadata") or {}),
    )


def _run_backend(args: argparse.Namespace) -> dict[str, Any]:
    input_path = Path(args.input)
    if args.backend == "docling":
        from src.files.docling_pdf_extractor import DoclingPdfExtractor

        text = DoclingPdfExtractor(
            logger=None,
            do_ocr=bool(args.docling_do_ocr),
            do_table_structure=bool(args.docling_do_table_structure),
            document_timeout_seconds=float(args.docling_document_timeout_seconds),
        ).extract_text(input_path)
        return {"ok": True, "text": text, "structured_document": None}
    if args.backend == "opendataloader":
        from src.files.opendataloader_pdf_extractor import OpenDataLoaderPdfExtractor

        extractor = OpenDataLoaderPdfExtractor(logger=None)
        text = extractor.extract_text(input_path)
        document = getattr(extractor, "last_structured_document", None)
        return {
            "ok": True,
            "text": text,
            "structured_document": document.to_dict() if document is not None else None,
        }
    raise ValueError(f"Unsupported isolated PDF backend: {args.backend}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", required=True, choices=("docling", "opendataloader"))
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--docling-do-ocr", action="store_true")
    parser.add_argument("--docling-do-table-structure", action="store_true")
    parser.add_argument("--docling-document-timeout-seconds", type=float, default=90.0)
    args = parser.parse_args()

    output_path = Path(args.output)
    try:
        payload = _run_backend(args)
    except BaseException as exc:
        payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    output_path.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")


if __name__ == "__main__":
    main()
