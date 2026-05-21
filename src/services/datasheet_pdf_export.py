from __future__ import annotations

import io
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

import fitz  # PyMuPDF
from src.config import Settings
from src.db.repository import (
    DatasheetPdfExportInsertData,
    DatasheetSpecOverrideRecord,
    TbmtHardwareRepository,
)
from src.services.datasheet_name_mutation import (
    extract_product_model_token,
    iter_product_name_mutations,
    sanitize_pdf_filename_stem,
)


class PdfPatchError(Exception):
    """Raised when PDF patching fails with a specific reason."""
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PdfExportResult:
    export_id: int
    file_name: str
    file_size: int


@dataclass(frozen=True)
class PdfPatchManifestEntry:
    field_name: str
    old_value: str | None
    new_value: str | None
    page_number: int
    rects: list[list[float]]
    patch_status: str


class DatasheetPdfExportService:
    """Service to handle PDF patching and exporting."""

    def __init__(self, settings: Settings, repository: TbmtHardwareRepository, logger=None):
        self.settings = settings
        self.repository = repository
        self.logger = logger or logging.getLogger(__name__)

    def export_pdf(
        self,
        *,
        datasheet_url: str,
        overrides: list[DatasheetSpecOverrideRecord],
        revision: int,
    ) -> PdfExportResult | None:
        """
        Fetch the original PDF, patch it with overrides, and save to DB.
        Raises PdfPatchError on any unrecoverable problem.
        Returns None if no overrides need patching.
        """
        if not self.settings.datasheet_pdf_export_enabled:
            return None

        patchable_overrides = [
            override
            for override in overrides
            if _is_patchable_override(override)
        ]
        if not patchable_overrides:
            return None

        # 1. Fetch original PDF
        pdf_bytes = self._fetch_original_pdf(datasheet_url)

        if not pdf_bytes:
            raise PdfPatchError(
                "PDF_SOURCE_UNAVAILABLE",
                f"Source PDF for '{datasheet_url}' could not be downloaded.",
            )
        if not pdf_bytes.startswith(b"%PDF-"):
            raise PdfPatchError(
                "PDF_SOURCE_NOT_PDF",
                f"Source file for '{datasheet_url}' is not a valid PDF.",
            )
        # 2. Generate filename before patching. If the filename mutation changes
        # the product model, the visible PDF product name must change with it.
        product_name_override = next(
            (o for o in patchable_overrides if _is_product_name_field(o.field_name) and o.value),
            None
        )
        existing_names = {e.exported_file_name for e in self.repository.list_datasheet_pdf_exports(datasheet_url)}
        file_name = mutate_datasheet_pdf_filename(
            original_name=_url_basename(datasheet_url),
            revision=revision,
            existing_names=existing_names,
            preferred_name=product_name_override.value if product_name_override else None,
            preferred_original_name=product_name_override.old_value if product_name_override else None,
        )
        if product_name_override is None:
            synthetic_product_override = _product_name_override_from_filename(
                original_name=_url_basename(datasheet_url),
                exported_name=file_name,
            )
            if synthetic_product_override is not None:
                patchable_overrides = [synthetic_product_override, *patchable_overrides]

        # 3. Prefer the MinerU full-template renderer when a matching parse exists.
        template_result = self._try_render_mineru_template_pdf(
            datasheet_url=datasheet_url,
            pdf_bytes=pdf_bytes,
            overrides=patchable_overrides,
        )
        filename_mutation_strategy = None
        if template_result is not None:
            patched_bytes, manifest, variant = template_result
            filename_mutation_strategy = f"mineru_template:{variant}"
        else:
            template_result = self._try_render_dahua_template_pdf(
                datasheet_url=datasheet_url,
                pdf_bytes=pdf_bytes,
                overrides=patchable_overrides,
            )
            if template_result is not None:
                patched_bytes, manifest, variant = template_result
                filename_mutation_strategy = f"dahua_template:{variant}"
            else:
                # Patch source PDF only. A text-only fallback changes the datasheet
                # layout too much, so fail explicitly when the source cannot be patched.
                try:
                    patched_bytes, manifest = self._patch_pdf(pdf_bytes, patchable_overrides, strict=False)
                except PdfPatchError:
                    raise
                except Exception as exc:
                    raise PdfPatchError(
                        "PDF_PATCH_FAILED",
                        f"PDF patch failed unexpectedly for '{datasheet_url}': {exc}",
                    ) from exc

        # 4. Check size limit
        max_bytes = self.settings.datasheet_pdf_export_max_bytes
        if len(patched_bytes) > max_bytes:
            raise PdfPatchError(
                "PDF_EXPORT_TOO_LARGE",
                f"Patched PDF size {len(patched_bytes)} bytes exceeds limit {max_bytes} bytes",
            )

        # 5. Save to DB (caller must ensure this is inside a transaction)
        export_data = DatasheetPdfExportInsertData(
            datasheet_url=datasheet_url,
            override_revision=revision,
            exported_file_name=file_name,
            pdf_bytes=patched_bytes,
            pdf_size_bytes=len(patched_bytes),
            pdf_mime_type="application/pdf",
            patch_manifest_json=json.dumps(
                [
                    {
                        "field_name": m.field_name,
                        "old_value": m.old_value,
                        "new_value": m.new_value,
                        "page_number": m.page_number,
                        "rects": m.rects,
                        "patch_status": m.patch_status,
                    }
                    for m in manifest
                ]
            ),
            filename_mutation_strategy=filename_mutation_strategy,
        )
        export_id = self.repository.insert_datasheet_pdf_export(export_data, commit=False)

        # 6. Optionally save to disk (after DB commit, so failure here is non-fatal)
        if self.settings.datasheet_pdf_export_store_file:
            try:
                export_dir = self.settings.datasheet_pdf_export_dir
                export_dir.mkdir(parents=True, exist_ok=True)
                (export_dir / file_name).write_bytes(patched_bytes)
            except Exception as exc:
                self.logger.warning(f"PDF filesystem write failed (non-fatal): {exc}")

        return PdfExportResult(
            export_id=export_id,
            file_name=file_name,
            file_size=len(patched_bytes),
        )

    def preview_pdf(
        self,
        *,
        datasheet_url: str,
        overrides: list[DatasheetSpecOverrideRecord],
    ) -> bytes:
        """
        Fetch the original PDF and patch it with overrides in memory.
        Returns the patched PDF bytes without saving anything to the database.
        Raises PdfPatchError on any unrecoverable problem.
        """
        if not self.settings.datasheet_pdf_export_enabled:
            raise PdfPatchError("PDF_EXPORT_DISABLED", "PDF export is disabled.")

        patchable_overrides = [
            override
            for override in overrides
            if _is_patchable_override(override)
        ]
        if not patchable_overrides:
            raise PdfPatchError("NO_PATCHES", "No valid patches provided for preview.")

        # 1. Fetch original PDF
        pdf_bytes = self._fetch_original_pdf(datasheet_url)

        if not pdf_bytes:
            raise PdfPatchError(
                "PDF_SOURCE_UNAVAILABLE",
                f"Source PDF for '{datasheet_url}' could not be downloaded.",
            )
        if not pdf_bytes.startswith(b"%PDF-"):
            raise PdfPatchError(
                "PDF_SOURCE_NOT_PDF",
                f"Source file for '{datasheet_url}' is not a valid PDF.",
            )

        # 2. Add synthetic product name override if needed for visual consistency
        # In preview, we don't care about the file name, but we might want the product model patch
        product_name_override = next(
            (o for o in patchable_overrides if _is_product_name_field(o.field_name) and o.value),
            None
        )
        if product_name_override is None:
            # Fake export filename to get the synthetic product override
            synthetic_product_override = _product_name_override_from_filename(
                original_name=_url_basename(datasheet_url),
                exported_name=_url_basename(datasheet_url), # Use original name as fallback
            )
            if synthetic_product_override is not None:
                patchable_overrides = [synthetic_product_override, *patchable_overrides]

        # 3. Prefer the MinerU full-template renderer when a matching parse exists.
        template_result = self._try_render_mineru_template_pdf(
            datasheet_url=datasheet_url,
            pdf_bytes=pdf_bytes,
            overrides=patchable_overrides,
        )
        if template_result is not None:
            patched_bytes, _, _ = template_result
            return patched_bytes

        template_result = self._try_render_dahua_template_pdf(
            datasheet_url=datasheet_url,
            pdf_bytes=pdf_bytes,
            overrides=patchable_overrides,
        )
        if template_result is not None:
            patched_bytes, _, _ = template_result
            return patched_bytes

        # 4. Patch source PDF
        try:
            patched_bytes, _ = self._patch_pdf(pdf_bytes, patchable_overrides, strict=False)
        except PdfPatchError:
            raise
        except Exception as exc:
            raise PdfPatchError(
                "PDF_PATCH_FAILED",
                f"PDF patch failed unexpectedly for '{datasheet_url}': {exc}",
            ) from exc

        return patched_bytes

    def _try_render_mineru_template_pdf(
        self,
        *,
        datasheet_url: str,
        pdf_bytes: bytes,
        overrides: list[DatasheetSpecOverrideRecord],
    ) -> tuple[bytes, list[PdfPatchManifestEntry], str] | None:
        if not getattr(self.settings, "mineru_datasheet_template_export_enabled", True):
            return None
        try:
            from src.services.mineru_datasheet_template_export import (
                default_mineru_output_roots,
                render_mineru_datasheet_template_pdf,
            )

            normalized_url = self.repository._normalize_datasheet_url(datasheet_url)
            metadata = self.repository.get_datasheet_metadata_map([datasheet_url]).get(normalized_url, {})
            raw_text = self.repository.get_datasheet_raw_text_map([datasheet_url], max_chars=24000).get(normalized_url, "")
            result = render_mineru_datasheet_template_pdf(
                datasheet_url=datasheet_url,
                source_pdf_bytes=pdf_bytes,
                metadata=metadata,
                raw_text=raw_text,
                overrides=overrides,
                search_roots=getattr(self.settings, "mineru_datasheet_output_roots", default_mineru_output_roots()),
                auto_extract_enabled=getattr(self.settings, "mineru_datasheet_auto_extract_enabled", False),
                auto_extract_command=getattr(self.settings, "mineru_command", ("mineru",)),
                auto_extract_output_root=getattr(
                    self.settings,
                    "mineru_datasheet_auto_extract_output_dir",
                    Path("./tmp/mineru_output"),
                ),
                auto_extract_backend=getattr(self.settings, "mineru_backend", "pipeline"),
                auto_extract_timeout_seconds=getattr(self.settings, "mineru_timeout_seconds", 300.0),
            )
            if result is None:
                return None
            manifest = [
                PdfPatchManifestEntry(
                    field_name=override.field_name,
                    old_value=override.old_value,
                    new_value=override.value,
                    page_number=1,
                    rects=[],
                    patch_status=f"rendered_mineru_template:{result.variant}",
                )
                for override in overrides
                if not override.is_deleted and override.value
            ]
            return result.pdf_bytes, manifest, result.variant
        except Exception as exc:
            self.logger.warning(f"MinerU template PDF render skipped for {datasheet_url}: {exc}")
            return None

    def _try_render_dahua_template_pdf(
        self,
        *,
        datasheet_url: str,
        pdf_bytes: bytes,
        overrides: list[DatasheetSpecOverrideRecord],
    ) -> tuple[bytes, list[PdfPatchManifestEntry], str] | None:
        if not getattr(self.settings, "dahua_datasheet_template_export_enabled", True):
            return None
        try:
            from src.services.dahua_pdf_template_export import render_dahua_template_pdf

            normalized_url = self.repository._normalize_datasheet_url(datasheet_url)
            metadata = self.repository.get_datasheet_metadata_map([datasheet_url]).get(normalized_url, {})
            raw_text = self.repository.get_datasheet_raw_text_map([datasheet_url], max_chars=16000).get(normalized_url, "")
            result = render_dahua_template_pdf(
                datasheet_url=datasheet_url,
                source_pdf_bytes=pdf_bytes,
                metadata=metadata,
                raw_text=raw_text,
                overrides=overrides,
            )
            if result is None:
                return None
            manifest = [
                PdfPatchManifestEntry(
                    field_name=override.field_name,
                    old_value=override.old_value,
                    new_value=override.value,
                    page_number=1,
                    rects=[],
                    patch_status=f"rendered_dahua_template:{result.variant}",
                )
                for override in overrides
                if not override.is_deleted and override.value
            ]
            return result.pdf_bytes, manifest, result.variant
        except Exception as exc:
            self.logger.warning(f"Dahua template PDF render skipped for {datasheet_url}: {exc}")
            return None

    def _generate_fallback_pdf(
        self,
        url: str,
        overrides: list[DatasheetSpecOverrideRecord],
    ) -> bytes:
        """Generate a simple text-only PDF from overrides when source PDF is unavailable."""
        import fitz
        doc = fitz.open()
        page = doc.new_page()
        
        y = 50
        page.insert_text((50, y), f"TECHNICAL DATA SHEET (GENERATED)", fontsize=16, color=(0, 0, 0))
        y += 30
        page.insert_text((50, y), f"Source: {url}", fontsize=10, color=(0.5, 0.5, 0.5))
        y += 40
        
        for ovr in overrides:
            if ovr.is_deleted:
                continue
            
            # Simple line: Field Name: Value
            label = ovr.field_name.replace("_", " ").title()
            text = f"{label}: {ovr.value}"
            
            page.insert_text((50, y), text, fontsize=11)
            y += 20
            
            if y > 750: # Simple pagination
                page = doc.new_page()
                y = 50
                
        return doc.write()

    def _fetch_original_pdf(self, url: str) -> bytes | None:
        """Fetch using FileDownloader to utilize proxy/timeout settings. Returns None on failure."""
        try:
            from src.files.downloader import FileDownloader, FileDownloadError
            downloader = FileDownloader(
                target_dir=self.settings.download_dir / "pdf_downloads",
                max_file_size_bytes=self.settings.datasheet_pdf_export_max_bytes,
                timeout_seconds=getattr(self.settings, "pdf_download_timeout_seconds", 30),
                logger=self.logger,
                download_proxy_base_url=self.settings.download_proxy_base_url,
            )
            downloaded_file = downloader.download(url)
            # Read bytes
            return downloaded_file.path.read_bytes()
        except FileDownloadError as exc:
            self.logger.error(f"Failed to fetch PDF from {url}: {exc}")
            return None
        except Exception as exc:
            self.logger.error(f"Unexpected error fetching PDF from {url}: {exc}")
            return None

    def _patch_pdf(
        self,
        pdf_bytes: bytes,
        overrides: list[DatasheetSpecOverrideRecord],
        *,
        strict: bool = True,
    ) -> tuple[bytes, list[PdfPatchManifestEntry]]:
        """
        Patch PDF in memory. Raises PdfPatchError if ambiguous match detected.
        Returns (patched_bytes, manifest).
        """
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        manifest: list[PdfPatchManifestEntry] = []

        try:
            for ovr in overrides:
                if ovr.is_deleted or not ovr.value:
                    continue
                ovr = _product_name_model_patch_override(ovr)

                semantic_noop_pages = _semantic_boolean_noop_page_indices(doc, ovr)
                if semantic_noop_pages:
                    manifest.extend(_already_present_manifest_entries(ovr, semantic_noop_pages))
                    continue

                visual_noop_pages = self._find_visual_noop_pages(doc, ovr)
                if visual_noop_pages:
                    manifest.extend(_already_present_manifest_entries(ovr, visual_noop_pages))
                    continue

                targets: list[tuple[int, list[fitz.Rect]]] = []

                # Priority 1: Use explicit rects_json (most reliable)
                if ovr.rects_json and not _should_ignore_explicit_rects_for_patch_all(ovr):
                    try:
                        rects_data = json.loads(ovr.rects_json)
                        if isinstance(rects_data, list) and rects_data:
                            page_idx = (ovr.page_number or 1) - 1
                            if page_idx < 0 or page_idx >= len(doc):
                                raise PdfPatchError(
                                    "PDF_PATCH_PAGE_OUT_OF_RANGE",
                                    f"Field '{ovr.field_name}': page {page_idx + 1} is out of range.",
                                )
                            targets = [(page_idx, [fitz.Rect(r) for r in rects_data])]
                    except PdfPatchError:
                        raise
                    except Exception:
                        pass

                # Priority 2: Search for old_value (only if UNIQUE match)
                if not targets and ovr.old_value:
                    if ovr.page_number:
                        page_idx = ovr.page_number - 1
                        if page_idx < 0 or page_idx >= len(doc):
                            raise PdfPatchError(
                                "PDF_PATCH_PAGE_OUT_OF_RANGE",
                                f"Field '{ovr.field_name}': page {page_idx + 1} is out of range.",
                            )
                        found = _search_with_fallbacks(doc[page_idx], ovr.old_value)
                        if len(found) > 1:
                            if self._find_visual_noop_pages(doc, ovr):
                                targets = []
                                found = []
                            elif _should_patch_all_matching_anchors(ovr):
                                targets = [(page_idx, found)]
                                found = []
                            else:
                                anchored_targets = _select_targets_near_text_anchor(doc, ovr, [(page_idx, found)])
                                if anchored_targets:
                                    targets = anchored_targets
                                    found = []
                                else:
                                    if not strict:
                                        manifest.append(_skipped_manifest_entry(ovr, "skipped_ambiguous_anchor"))
                                        continue
                                    raise PdfPatchError(
                                        "PDF_PATCH_AMBIGUOUS_ANCHOR",
                                        f"Field '{ovr.field_name}': old_value '{ovr.old_value}' found "
                                        f"{len(found)} times on page {page_idx + 1}. "
                                        "Provide explicit rects_json to avoid ambiguity.",
                                    )
                        if found:
                            targets = [(page_idx, found)]
                    else:
                        found_by_page: list[tuple[int, list[fitz.Rect]]] = []
                        found_count = 0
                        for idx, search_page in enumerate(doc):
                            found = _search_with_fallbacks(search_page, ovr.old_value)
                            if found:
                                found_by_page.append((idx, found))
                                found_count += len(found)
                        if found_count > 1:
                            if self._find_visual_noop_pages(doc, ovr):
                                targets = []
                            elif _should_patch_all_matching_anchors(ovr):
                                targets = found_by_page
                            else:
                                targets = _select_targets_near_text_anchor(doc, ovr, found_by_page)
                                if not targets:
                                    if not strict:
                                        manifest.append(_skipped_manifest_entry(ovr, "skipped_ambiguous_anchor"))
                                        continue
                                    pages = ", ".join(str(idx + 1) for idx, _ in found_by_page)
                                    raise PdfPatchError(
                                        "PDF_PATCH_AMBIGUOUS_ANCHOR",
                                        f"Field '{ovr.field_name}': old_value '{ovr.old_value}' found "
                                        f"{found_count} times on pages {pages}. "
                                        "Provide page_number or explicit rects_json to avoid ambiguity.",
                                    )
                        else:
                            targets = found_by_page

                if not targets:
                    already_present_pages = self._find_visual_noop_pages(doc, ovr)
                    if already_present_pages:
                        manifest.extend(_already_present_manifest_entries(ovr, already_present_pages))
                        continue

                    if not strict:
                        manifest.append(_skipped_manifest_entry(ovr, "skipped_anchor_not_found"))
                        continue
                    raise PdfPatchError(
                        "PDF_PATCH_ANCHOR_NOT_FOUND",
                        f"Field '{ovr.field_name}': no patch anchor found "
                        f"for old_value={ovr.old_value!r}.",
                    )

                already_present_target_pages = self._find_visual_noop_target_pages(doc, ovr, targets)
                if already_present_target_pages:
                    manifest.extend(_already_present_manifest_entries(ovr, already_present_target_pages))
                    continue

                if (
                    ovr.old_value
                    and ovr.value
                    and len(ovr.old_value) == len(ovr.value)
                    and self._patch_same_length_text_streams(doc, ovr, targets)
                ):
                    for page_idx, rects in targets:
                        manifest.append(PdfPatchManifestEntry(
                            field_name=ovr.field_name,
                            old_value=ovr.old_value,
                            new_value=ovr.value,
                            page_number=page_idx + 1,
                            rects=[[r.x0, r.y0, r.x1, r.y1] for r in rects],
                            patch_status="patched",
                        ))
                    continue

                patched_rects: list[tuple[int, fitz.Rect]] = []
                delta_patched_rects = self._patch_common_text_delta_overlays(doc, ovr, targets)
                if delta_patched_rects is not None:
                    patched_rects = delta_patched_rects
                    for page_idx, _ in targets:
                        page_rects = [rect for patched_page_idx, rect in patched_rects if patched_page_idx == page_idx]
                        manifest.append(PdfPatchManifestEntry(
                            field_name=ovr.field_name,
                            old_value=ovr.old_value,
                            new_value=ovr.value,
                            page_number=page_idx + 1,
                            rects=[[r.x0, r.y0, r.x1, r.y1] for r in page_rects],
                            patch_status="patched",
                        ))
                    continue

                for page_idx, rects in targets:
                    page = doc[page_idx]
                    if not rects:
                        continue

                    # Check layout risk: new value significantly longer than rect width
                    layout_risky = False
                    for rect in rects:
                        new_len = len(ovr.value)
                        old_len = len(ovr.old_value or "")
                        if old_len > 0 and new_len > old_len * 2.5 and rect.width < new_len * 5:
                            if not strict:
                                manifest.append(_skipped_manifest_entry(ovr, "skipped_layout_risk"))
                                layout_risky = True
                                break
                            raise PdfPatchError(
                                "PDF_PATCH_LAYOUT_RISK",
                                f"Field '{ovr.field_name}': new value is much longer than old value "
                                f"and may overflow the text rect. Patch aborted.",
                            )
                    if layout_risky:
                        continue

                    detected_styles = [self._detect_text_style(page, rect) for rect in rects]

                    # Resolve insert fonts: map detected font families to
                    # Base-14 equivalents supported by insert_text.
                    resolved_fonts = [
                        self._resolve_insert_font(doc, page, style[3] or "")
                        for style in detected_styles
                    ]
                    detected_backgrounds = [_detect_rect_background_color(page, rect) for rect in rects]

                    # Apply real PDF redactions so the old value disappears from
                    # both the visible page and the extractable text layer.
                    for rect, background in zip(rects, detected_backgrounds):
                        page.add_redact_annot(_expand_rect(rect), fill=background)
                    page.apply_redactions(
                        images=getattr(fitz, "PDF_REDACT_IMAGE_NONE", 0),
                        graphics=getattr(fitz, "PDF_REDACT_LINE_ART_NONE", 0),
                        text=getattr(fitz, "PDF_REDACT_TEXT_REMOVE", 0),
                    )

                    for rect, style, insert_font in zip(rects, detected_styles, resolved_fonts):
                        detected_size, detected_color, detected_origin_y, detected_font = style
                        detected_size, detected_color = _adjust_insert_style_for_fallback(
                            detected_font=detected_font,
                            insert_font=insert_font,
                            fontsize=detected_size,
                            color=detected_color,
                        )
                        target_y = detected_origin_y if detected_origin_y is not None else (
                            rect.y1 - (rect.height * 0.15)
                        )
                        _insert_patch_text(
                            page=page,
                            point=fitz.Point(rect.x0, target_y),
                            text=ovr.value,
                            fontname=insert_font,
                            fontsize=detected_size,
                            color=detected_color,
                        )
                        patched_rects.append((page_idx, rect))

                for page_idx, _ in targets:
                    page_rects = [rect for patched_page_idx, rect in patched_rects if patched_page_idx == page_idx]
                    manifest.append(PdfPatchManifestEntry(
                        field_name=ovr.field_name,
                        old_value=ovr.old_value,
                        new_value=ovr.value,
                        page_number=page_idx + 1,
                        rects=[[r.x0, r.y0, r.x1, r.y1] for r in page_rects],
                        patch_status="patched",
                    ))

            output = io.BytesIO()
            doc.save(output, garbage=4, deflate=True)
            return output.getvalue(), manifest
        finally:
            doc.close()

    def _patch_common_text_delta_overlays(
        self,
        doc: fitz.Document,
        ovr: DatasheetSpecOverrideRecord,
        targets: list[tuple[int, list[fitz.Rect]]],
    ) -> list[tuple[int, fitz.Rect]] | None:
        delta = _common_text_delta(ovr.old_value, ovr.value)
        if delta is None:
            return None

        old_start, old_end, new_segment = delta
        pending: list[tuple[int, fitz.Rect, str, float, tuple[float, float, float], str, float | None]] = []
        for page_idx, rects in targets:
            page = doc[page_idx]
            for rect in rects:
                delta_rect = _find_texttrace_subrect(page, rect, ovr.old_value or "", old_start, old_end)
                if delta_rect is None:
                    return None
                detected_size, detected_color, detected_origin_y, detected_font = self._detect_text_style(page, delta_rect)
                insert_font = self._resolve_insert_font(doc, page, detected_font or "")
                detected_size, detected_color = _adjust_insert_style_for_fallback(
                    detected_font=detected_font,
                    insert_font=insert_font,
                    fontsize=detected_size,
                    color=detected_color,
                )
                pending.append((
                    page_idx,
                    delta_rect,
                    new_segment,
                    detected_size,
                    detected_color,
                    insert_font,
                    detected_origin_y,
                ))

        for page_idx, page_items in _group_patch_items_by_page(pending).items():
            page = doc[page_idx]
            for _, rect, text, size, color, font, origin_y in page_items:
                background = _detect_rect_background_color(page, rect)
                page.draw_rect(
                    _expand_delta_rect(rect),
                    color=background,
                    fill=background,
                    overlay=True,
                    width=0,
                )
                target_y = origin_y if origin_y is not None else rect.y1 - (rect.height * 0.15)
                _insert_patch_text(
                    page=page,
                    point=fitz.Point(rect.x0, target_y),
                    text=text,
                    fontname=font,
                    fontsize=size,
                    color=color,
                )

        return [(page_idx, rect) for page_idx, rect, *_ in pending]

    def _detect_text_style(
        self,
        page: fitz.Page,
        rect: fitz.Rect,
    ) -> tuple[float, tuple[float, float, float], float | None, str | None]:
        detected_size = max(6, min(12, rect.height * 0.85))
        detected_color = (0.0, 0.0, 0.0)
        detected_origin_y = None
        detected_font: str | None = None

        try:
            best_style: tuple[float, tuple[float, float, float], float | None, str] | None = None
            best_score: tuple[float, float, float] | None = None
            rect_center_y = (rect.y0 + rect.y1) / 2

            blocks = page.get_text("dict")["blocks"]
            for block in blocks:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        span_rect = fitz.Rect(span["bbox"])
                        if not span_rect.intersects(rect):
                            continue

                        overlap_width = max(
                            0.0,
                            min(span_rect.x1, rect.x1) - max(span_rect.x0, rect.x0),
                        )
                        overlap_height = max(
                            0.0,
                            min(span_rect.y1, rect.y1) - max(span_rect.y0, rect.y0),
                        )
                        overlap_area = overlap_width * overlap_height
                        span_center_y = (span_rect.y0 + span_rect.y1) / 2
                        score = (
                            overlap_area,
                            overlap_height,
                            -abs(span_center_y - rect_center_y),
                        )
                        if best_score is not None and score <= best_score:
                            continue

                        size = float(span.get("size") or detected_size)
                        origin = span.get("origin")
                        origin_y = float(origin[1]) if origin and len(origin) >= 2 else None
                        color = int(span.get("color") or 0)
                        font = span.get("font") or ""
                        best_style = (
                            size,
                            (
                                ((color >> 16) & 255) / 255,
                                ((color >> 8) & 255) / 255,
                                (color & 255) / 255,
                            ),
                            origin_y,
                            font,
                        )
                        best_score = score

            if best_style is not None:
                detected_size, detected_color, detected_origin_y, detected_font = best_style
        except Exception:
            pass

        return detected_size, detected_color, detected_origin_y, detected_font

    # Base-14 fonts supported by PyMuPDF insert_text without a font buffer.
    _BASE14_FONTS = frozenset({
        "helv", "tiro", "cour", "Helvetica", "Times-Roman", "Courier",
        "Times-Bold", "Helvetica-Bold", "Courier-Bold",
        "Times-Italic", "Helvetica-Oblique", "Courier-Oblique",
        "Times-BoldItalic", "Helvetica-BoldOblique", "Courier-BoldOblique",
    })

    _FONT_FAMILY_FALLBACK = {
        "Calibri": "helv",
        "Calibri-Light": "helv",
        "Calibri-Bold": "helv",
        "Arial": "helv",
        "Times": "tiro",
        "TimesNewRoman": "tiro",
        "CourierNew": "cour",
    }

    def _resolve_insert_font(
        self,
        doc: fitz.Document,
        page: fitz.Page,
        font_name: str,
    ) -> str:
        """Return a Base-14 font name usable by Page.insert_text.

        Maps detected font families to their closest Base-14 equivalent.
        """
        if not font_name:
            return "helv"

        if font_name in self._BASE14_FONTS:
            return font_name

        # Map common families to their closest Base-14 match.
        for prefix, fallback in self._FONT_FAMILY_FALLBACK.items():
            if prefix.lower() in font_name.lower():
                return fallback

        # Default: Helvetica for sans-serif, Times for serif-like names.
        return "helv"

    def _find_visual_noop_pages(
        self,
        doc: fitz.Document,
        ovr: DatasheetSpecOverrideRecord,
    ) -> list[int]:
        """
        Treat pure formatting normalizations as already applied when the source
        PDF already contains the new visible value.

        Example: extracted text may collapse "30 fps" to "30fps". In that case
        there is nothing useful to patch in the PDF, and failing export would be
        misleading.
        """
        if not ovr.old_value or not ovr.value:
            return []
        if not _equivalent_patch_value(ovr.field_name, ovr.old_value, ovr.value):
            return []

        if ovr.page_number:
            page_idx = ovr.page_number - 1
            if page_idx < 0 or page_idx >= len(doc):
                raise PdfPatchError(
                    "PDF_PATCH_PAGE_OUT_OF_RANGE",
                    f"Field '{ovr.field_name}': page {page_idx + 1} is out of range.",
                )
            page_indices = [page_idx]
        else:
            page_indices = list(range(len(doc)))

        protection_terms = _protection_rating_tokens(ovr.value) if _is_protection_rating_field(ovr.field_name) else []
        terms = protection_terms or _patch_value_search_variants(ovr.value)
        pages: list[int] = []
        for page_idx in page_indices:
            page = doc[page_idx]
            if protection_terms:
                if all(_page_contains_search_term(page, term) for term in protection_terms):
                    pages.append(page_idx)
            elif any(_page_contains_search_term(page, term) for term in terms):
                pages.append(page_idx)
        return pages

    def _find_visual_noop_target_pages(
        self,
        doc: fitz.Document,
        ovr: DatasheetSpecOverrideRecord,
        targets: list[tuple[int, list[fitz.Rect]]],
    ) -> list[int]:
        if not _equivalent_patch_value(ovr.field_name, ovr.old_value, ovr.value):
            return []

        terms = _patch_value_search_variants(ovr.value)
        pages: list[int] = []
        for page_idx, rects in targets:
            page = doc[page_idx]
            new_rects = [rect for term in terms for rect in page.search_for(term)]
            if not rects or not new_rects:
                continue
            if all(any(new_rect.intersects(rect) for new_rect in new_rects) for rect in rects):
                pages.append(page_idx)
        return list(dict.fromkeys(pages))

    def _patch_same_length_text_streams(
        self,
        doc: fitz.Document,
        ovr: DatasheetSpecOverrideRecord,
        targets: list[tuple[int, list[fitz.Rect]]],
    ) -> bool:
        """
        Patch encoded text content directly when old/new values have equal length.

        This preserves the original embedded font, glyph metrics and antialiasing.
        It is intentionally conservative: if the encoded sequence is not found
        exactly once per target page, the caller falls back to redaction overlay.
        """
        if not ovr.old_value or not ovr.value:
            return False

        replacements: list[tuple[int, bytes, bytes]] = []
        for page_idx, rects in targets:
            page = doc[page_idx]
            for rect in rects:
                match = _find_texttrace_match(page, rect, ovr.old_value)
                if match is None:
                    return False
                font_name, old_cids = match
                char_cid_map = _build_font_char_cid_map(doc, font_name)
                new_cids: list[int] = []
                for old_char, new_char, old_cid in zip(ovr.old_value, ovr.value, old_cids):
                    if old_char == new_char:
                        new_cids.append(old_cid)
                        continue
                    new_cid = char_cid_map.get(new_char)
                    if new_cid is None:
                        return False
                    new_cids.append(new_cid)

                old_hex = _cids_to_ascii_hex(old_cids)
                new_hex = _cids_to_ascii_hex(new_cids)
                replacement_count = 0
                content_xref = -1
                for xref in page.get_contents():
                    data = doc.xref_stream(xref)
                    count = data.count(old_hex)
                    if count:
                        replacement_count += count
                        content_xref = xref
                if replacement_count != 1 or content_xref < 0:
                    return False
                replacements.append((content_xref, old_hex, new_hex))

        for xref, old_hex, new_hex in replacements:
            data = doc.xref_stream(xref)
            doc.update_stream(xref, data.replace(old_hex, new_hex, 1))
        return True


# ---------------------------------------------------------------------------
# Filename mutation (no _edited, no _rev suffix)
# ---------------------------------------------------------------------------

def mutate_datasheet_pdf_filename(
    original_name: str,
    revision: int,
    existing_names: set[str],
    preferred_name: str | None = None,
    preferred_original_name: str | None = None,
) -> str:
    """
    Produce a mutated filename by replacing the final char of the product
    model and appending 1 deterministic letter. Never uses '_edited' or '_rev'.

    Example: DS-2CD1023G2-LIU.pdf -> DS-2CD1023G2-LIAQ.pdf
    """
    p = Path(original_name)
    ext = p.suffix.lower() or ".pdf"

    # When the user has specified a preferred product name, use it directly
    # in the product-model portion of the source filename when possible.
    if preferred_name:
        safe_stem = _preferred_product_filename_stem(
            original_stem=p.stem,
            preferred_name=preferred_name,
            preferred_original_name=preferred_original_name,
        )
        if not safe_stem:
            safe_stem = p.stem
        return _unique_pdf_filename(safe_stem, ext, revision, existing_names)

    stem = p.stem

    # Need at least 2 chars in stem to mutate
    if len(stem) < 2:
        stem = (stem + "XX")[:4]

    model_token = extract_product_model_token(stem)
    mutation_target = model_token or stem

    # Try candidates: replace last 1 char, add 2 letters based on revision
    for mutated_target in iter_product_name_mutations(mutation_target, revision=revision):
        if model_token:
            new_stem = stem.replace(model_token, mutated_target, 1)
        else:
            new_stem = mutated_target
        candidate = new_stem + ext
        if candidate not in existing_names and candidate != original_name:
            return candidate

    # Fallback: use full alphabet suffix if all candidates taken
    return stem + "_" + str(revision) + ext


def _preferred_product_filename_stem(
    *,
    original_stem: str,
    preferred_name: str,
    preferred_original_name: str | None,
) -> str:
    safe_preferred = sanitize_pdf_filename_stem(preferred_name)
    if not safe_preferred:
        return ""

    safe_original = sanitize_pdf_filename_stem(preferred_original_name)
    if safe_original and safe_original in original_stem:
        return original_stem.replace(safe_original, safe_preferred, 1)

    original_model = extract_product_model_token(original_stem)
    old_model = extract_product_model_token(preferred_original_name)
    new_model = extract_product_model_token(preferred_name)
    if original_model and new_model and (not old_model or original_model == old_model):
        return original_stem.replace(original_model, sanitize_pdf_filename_stem(new_model), 1)

    return safe_preferred


def _unique_pdf_filename(
    stem: str,
    ext: str,
    revision: int,
    existing_names: set[str],
) -> str:
    candidate = stem + ext
    if candidate not in existing_names:
        return candidate
    for suffix in range(2, 100):
        candidate = f"{stem}_{suffix}{ext}"
        if candidate not in existing_names:
            return candidate
    return f"{stem}_{revision}{ext}"


def _product_name_override_from_filename(
    *,
    original_name: str,
    exported_name: str,
) -> Any | None:
    old_model = extract_product_model_token(Path(original_name).stem)
    new_model = extract_product_model_token(Path(exported_name).stem)
    if not old_model or not new_model or old_model == new_model:
        return None

    return SimpleNamespace(
        field_name="product_name",
        display_label="Product Name",
        value=new_model,
        normalized_value=new_model,
        old_value=old_model,
        old_normalized_value=old_model,
        unit=None,
        value_kind="text",
        comparator=None,
        source_label="Model",
        source_text=None,
        note=None,
        is_deleted=False,
        revision=None,
        source_kind="filename_mutation",
        confidence=1.0,
        page_number=None,
        text_anchor=None,
        rects_json=None,
    )


def _product_name_model_patch_override(ovr: Any) -> Any:
    if not _is_product_name_field(getattr(ovr, "field_name", None)):
        return ovr

    old_model = extract_product_model_token(getattr(ovr, "old_value", None))
    new_model = extract_product_model_token(getattr(ovr, "value", None))
    if not old_model or not new_model or old_model == new_model:
        return ovr

    data = {
        name: getattr(ovr, name, None)
        for name in (
            "field_name",
            "display_label",
            "value",
            "normalized_value",
            "unit",
            "value_kind",
            "comparator",
            "source_label",
            "source_text",
            "old_value",
            "old_normalized_value",
            "note",
            "is_deleted",
            "revision",
            "source_kind",
            "confidence",
            "page_number",
            "text_anchor",
            "rects_json",
        )
    }
    data["value"] = new_model
    data["normalized_value"] = new_model
    data["old_value"] = old_model
    data["old_normalized_value"] = old_model
    return SimpleNamespace(**data)


def _url_basename(url: str) -> str:
    """Extract the filename from a URL, fallback to 'datasheet.pdf'."""
    path = Path(urlparse(url).path)
    name = path.name
    return name if name else "datasheet.pdf"


def _is_patchable_override(override: DatasheetSpecOverrideRecord) -> bool:
    if override.is_deleted or not override.value:
        return False
    return bool(override.old_value or override.rects_json)


_FIELD_TEXT_ANCHOR_ALIASES = {
    "built_in_ir_led_max_ir_distance": (
        "Built-in IR LED",
        "max IR distance",
        "IR Distance",
        "IR Range",
    ),
    "ir_range_m": (
        "IR Distance",
        "IR Range",
        "Illumination Distance",
        "Illuminator Distance",
        "Night Vision Distance",
    ),
}


def _select_targets_near_text_anchor(
    doc: fitz.Document,
    ovr: DatasheetSpecOverrideRecord,
    found_by_page: list[tuple[int, list[fitz.Rect]]],
) -> list[tuple[int, list[fitz.Rect]]]:
    terms = _text_anchor_terms_for_override(ovr)
    if not terms:
        return []

    best: tuple[float, int, fitz.Rect] | None = None
    for page_idx, value_rects in found_by_page:
        page = doc[page_idx]
        label_rects: list[fitz.Rect] = []
        for term in terms:
            label_rects = _search_with_fallbacks(page, term)
            if label_rects:
                break
        if not label_rects:
            continue

        for label_rect in label_rects:
            for value_rect in value_rects:
                score = _text_anchor_value_score(label_rect, value_rect)
                if score is None:
                    continue
                if best is None or score < best[0]:
                    best = (score, page_idx, value_rect)

    if best is None:
        return []
    return [(best[1], [best[2]])]


def _text_anchor_terms_for_override(ovr: DatasheetSpecOverrideRecord) -> list[str]:
    terms: list[str] = []
    old_value = str(getattr(ovr, "old_value", "") or "").strip().lower()
    new_value = str(getattr(ovr, "value", "") or "").strip().lower()
    for value in (
        getattr(ovr, "text_anchor", None),
        getattr(ovr, "source_label", None),
        getattr(ovr, "display_label", None),
    ):
        term = str(value or "").strip()
        if len(term) < 2:
            continue
        if term.lower() in {old_value, new_value}:
            continue
        if term not in terms:
            terms.append(term)

    for alias in _FIELD_TEXT_ANCHOR_ALIASES.get(str(getattr(ovr, "field_name", "") or "").strip().lower(), ()):
        if alias not in terms:
            terms.append(alias)
    return terms


def _text_anchor_value_score(label_rect: fitz.Rect, value_rect: fitz.Rect) -> float | None:
    label_center_y = (label_rect.y0 + label_rect.y1) / 2
    value_center_y = (value_rect.y0 + value_rect.y1) / 2
    vertical_distance = abs(label_center_y - value_center_y)
    max_row_height = max(label_rect.height, value_rect.height, 1.0)
    vertical_gap = max(0.0, max(label_rect.y0, value_rect.y0) - min(label_rect.y1, value_rect.y1))
    same_row = vertical_distance <= max_row_height * 1.8 or vertical_gap <= max_row_height * 0.35
    if not same_row and vertical_distance > 36:
        return None

    horizontal_distance = max(0.0, value_rect.x0 - label_rect.x1)
    right_side_penalty = 0.0 if value_rect.x0 >= label_rect.x0 else 25.0
    prose_inline_penalty = 60.0 if horizontal_distance < 12.0 else 0.0
    return vertical_distance * 4.0 + horizontal_distance * 0.03 + right_side_penalty + prose_inline_penalty


def _expand_rect(rect: fitz.Rect) -> fitz.Rect:
    """Slightly expand a text bbox to cover antialiasing without eating neighbors."""
    expanded = fitz.Rect(rect)
    expanded.x0 -= 0.25
    expanded.y0 -= 0.35
    expanded.x1 += 0.25
    expanded.y1 += 0.35
    return expanded


def _expand_delta_rect(rect: fitz.Rect) -> fitz.Rect:
    """Expand a single-character delta patch without covering the next glyph."""
    expanded = fitz.Rect(rect)
    expanded.x0 -= 0.12
    expanded.y0 -= 0.35
    expanded.y1 += 0.35
    return expanded


def _try_register_matching_embedded_font(
    doc: fitz.Document,
    page: fitz.Page,
    font_name: str,
) -> str | None:
    target = _sanitize_font_name(font_name).lower()
    if not target:
        return None

    for font in page.get_fonts(full=True):
        xref, _ext, ftype, base_name, *_ = font
        if _sanitize_font_name(str(base_name or "")).lower() != target:
            continue

        font_data = _extract_font_program(doc, int(xref), str(ftype or ""))
        if not font_data:
            continue

        registered_name = _registered_patch_font_name(base_name)
        try:
            page.insert_font(fontname=registered_name, fontbuffer=font_data)
            return registered_name
        except Exception:
            continue

    return None


def _registered_patch_font_name(font_name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9]+", "", _sanitize_font_name(str(font_name or "")))
    return f"Patch{clean or 'Font'}"


def _adjust_insert_style_for_fallback(
    *,
    detected_font: str | None,
    insert_font: str,
    fontsize: float,
    color: tuple[float, float, float],
) -> tuple[float, tuple[float, float, float]]:
    detected = _sanitize_font_name(str(detected_font or "")).lower()
    if insert_font == "helv" and detected in {"calibri-light", "calibrilight"}:
        return max(1.0, fontsize * 0.88), color
    return fontsize, color


def _detect_rect_background_color(page: fitz.Page, rect: fitz.Rect) -> tuple[float, float, float]:
    try:
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=_expand_rect(rect), alpha=False)
        samples = pix.samples
        if not samples:
            return (1, 1, 1)

        buckets: dict[tuple[int, int, int], list[int]] = {}
        stride = max(1, len(samples) // 3000 // 3)
        pixel_count = pix.width * pix.height
        for idx in range(0, pixel_count, stride):
            offset = idx * 3
            r, g, b = samples[offset], samples[offset + 1], samples[offset + 2]
            bucket = (round(r / 8) * 8, round(g / 8) * 8, round(b / 8) * 8)
            if bucket not in buckets:
                buckets[bucket] = [0, 0, 0, 0]
            bucket_data = buckets[bucket]
            bucket_data[0] += 1
            bucket_data[1] += r
            bucket_data[2] += g
            bucket_data[3] += b

        if not buckets:
            return (1, 1, 1)
        count, total_r, total_g, total_b = max(buckets.values(), key=lambda item: item[0])
        return (total_r / count / 255, total_g / count / 255, total_b / count / 255)
    except Exception:
        return (1, 1, 1)


def _insert_patch_text(
    *,
    page: fitz.Page,
    point: fitz.Point,
    text: str,
    fontname: str,
    fontsize: float,
    color: tuple[float, float, float],
) -> None:
    parts = _split_linklike_text(text)
    x = point.x
    active_fontname = fontname
    for idx, part in enumerate(parts):
        used_fontname = _insert_text_with_font_fallback(
            page=page,
            point=fitz.Point(x, point.y),
            text=part,
            fontname=active_fontname,
            fontsize=fontsize,
            color=color,
        )
        active_fontname = used_fontname
        if idx < len(parts) - 1:
            x += _safe_text_length(part, fontname=used_fontname, fontsize=fontsize)


def _insert_text_with_font_fallback(
    *,
    page: fitz.Page,
    point: fitz.Point,
    text: str,
    fontname: str,
    fontsize: float,
    color: tuple[float, float, float],
) -> str:
    try:
        page.insert_text(
            point,
            text,
            fontname=fontname,
            fontsize=fontsize,
            color=color,
        )
        return fontname
    except Exception as exc:
        if fontname == "helv" or not _is_insert_font_unavailable_error(exc):
            raise
        page.insert_text(
            point,
            text,
            fontname="helv",
            fontsize=fontsize,
            color=color,
        )
        return "helv"


def _is_insert_font_unavailable_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return (
        "need font file or buffer" in message
        or "cannot create font" in message
        or "unknown font" in message
    )


def _split_linklike_text(text: str) -> list[str]:
    raw = str(text or "")
    if "@" not in raw:
        return [raw]
    parts = [part for part in re.split(r"(@)", raw) if part]
    return parts or [raw]


def _safe_text_length(text: str, *, fontname: str, fontsize: float) -> float:
    try:
        return fitz.get_text_length(text, fontname=fontname, fontsize=fontsize)
    except Exception:
        return fitz.get_text_length(text, fontname="helv", fontsize=fontsize)


def _common_text_delta(old_value: str | None, new_value: str | None) -> tuple[int, int, str] | None:
    old = str(old_value or "")
    new = str(new_value or "")
    if not old or not new or old == new:
        return None

    prefix_len = 0
    limit = min(len(old), len(new))
    while prefix_len < limit and old[prefix_len] == new[prefix_len]:
        prefix_len += 1

    suffix_len = 0
    while (
        suffix_len < len(old) - prefix_len
        and suffix_len < len(new) - prefix_len
        and old[len(old) - 1 - suffix_len] == new[len(new) - 1 - suffix_len]
    ):
        suffix_len += 1
    if prefix_len == 0 or suffix_len == 0:
        return None

    old_end = len(old) - suffix_len
    new_end = len(new) - suffix_len
    if prefix_len >= old_end or prefix_len >= new_end:
        return None

    new_segment = new[prefix_len:new_end]
    suffix = old[old_end:]
    if suffix.lower().startswith("fps"):
        old_end = len(old)
        new_end = len(new)
        new_segment = new[prefix_len:new_end]
    elif new_segment.endswith(" ") and suffix:
        old_end = len(old)
        new_end = len(new)
        new_segment = new[prefix_len:new_end]

    old_segment = old[prefix_len:old_end]
    if not old_segment or not new_segment:
        return None
    if len(old_segment) > max(20, len(old) * 0.45):
        return None

    return prefix_len, old_end, new_segment


def _find_texttrace_subrect(
    page: fitz.Page,
    target_rect: fitz.Rect,
    full_text: str,
    old_start: int,
    old_end: int,
) -> fitz.Rect | None:
    best_match: tuple[float, fitz.Rect] | None = None
    target_center = target_rect.tl + (target_rect.br - target_rect.tl) * 0.5

    for span in page.get_texttrace():
        chars = span.get("chars", ())
        if not chars:
            continue
        span_text = "".join(chr(ch[0]) for ch in chars)
        start = span_text.find(full_text)
        while start >= 0:
            full_selected = chars[start:start + len(full_text)]
            full_rect = _union_char_bboxes(full_selected)
            if full_rect is not None and full_rect.intersects(target_rect):
                delta_selected = chars[start + old_start:start + old_end]
                delta_rect = _union_char_bboxes(delta_selected)
                if delta_rect is not None:
                    center = delta_rect.tl + (delta_rect.br - delta_rect.tl) * 0.5
                    distance = abs(center.x - target_center.x) + abs(center.y - target_center.y)
                    if best_match is None or distance < best_match[0]:
                        best_match = (distance, delta_rect)
            start = span_text.find(full_text, start + 1)

    if best_match is None:
        return None
    return best_match[1]


def _group_patch_items_by_page(
    items: list[tuple[int, fitz.Rect, str, float, tuple[float, float, float], str, float | None]],
) -> dict[int, list[tuple[int, fitz.Rect, str, float, tuple[float, float, float], str, float | None]]]:
    grouped: dict[int, list[tuple[int, fitz.Rect, str, float, tuple[float, float, float], str, float | None]]] = {}
    for item in items:
        grouped.setdefault(item[0], []).append(item)
    return grouped


def _already_present_manifest_entries(
    ovr: DatasheetSpecOverrideRecord,
    page_indices: list[int],
) -> list[PdfPatchManifestEntry]:
    return [
        PdfPatchManifestEntry(
            field_name=ovr.field_name,
            old_value=ovr.old_value,
            new_value=ovr.value,
            page_number=page_idx + 1,
            rects=[],
            patch_status="already_present",
        )
        for page_idx in page_indices
    ]


def _skipped_manifest_entry(
    ovr: DatasheetSpecOverrideRecord,
    patch_status: str,
) -> PdfPatchManifestEntry:
    return PdfPatchManifestEntry(
        field_name=ovr.field_name,
        old_value=ovr.old_value,
        new_value=ovr.value,
        page_number=int(ovr.page_number or 0),
        rects=[],
        patch_status=patch_status,
    )


def _compact_patch_value(value: str | None) -> str:
    normalized = str(value or "").strip().lower()
    normalized = normalized.replace("\u00d7", "x").replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", "", normalized)


def _equivalent_patch_value(field_name: str | None, old_value: str | None, new_value: str | None) -> bool:
    old_keys = _patch_value_equivalence_keys(field_name, old_value)
    new_keys = _patch_value_equivalence_keys(field_name, new_value)
    return bool(old_keys and new_keys and old_keys.intersection(new_keys))


def _patch_value_equivalence_keys(field_name: str | None, value: str | None) -> set[str]:
    compact = _compact_patch_value(value)
    if not compact:
        return set()

    keys = {compact}
    if _is_protection_rating_field(field_name):
        protection_key = _protection_rating_key(value)
        if protection_key:
            keys.add(protection_key)

    unit = _field_implied_unit(field_name)
    if unit and re.fullmatch(r"\d+(?:[.,/]\d+)*", compact):
        keys.add(f"{compact}{unit}")
    return keys


def _field_implied_unit(field_name: str | None) -> str | None:
    normalized = str(field_name or "").lower()
    suffix_units = {
        "_fps": "fps",
        "_mm": "mm",
        "_m": "m",
        "_lux": "lux",
        "_db": "db",
    }
    for suffix, unit in suffix_units.items():
        if normalized.endswith(suffix):
            return unit
    return None


_PROTECTION_TOKEN_PATTERN = re.compile(r"\b(?:IP|IK)\s*[-:]?\s*\d{2}\b", re.IGNORECASE)


def _is_protection_rating_field(field_name: str | None) -> bool:
    return str(field_name or "").strip().lower() == "protection_rating"


def _is_product_name_field(field_name: str | None) -> bool:
    return str(field_name or "").strip().lower() == "product_name"


def _protection_rating_key(value: str | None) -> str | None:
    tokens = _protection_rating_tokens(value)
    if not tokens:
        return None
    return "protection:" + "|".join(sorted(tokens))


def _protection_rating_tokens(value: str | None) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _PROTECTION_TOKEN_PATTERN.finditer(str(value or "")):
        token = re.sub(r"[^A-Z0-9]+", "", match.group(0).upper())
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return tokens


def _should_patch_all_matching_anchors(ovr: DatasheetSpecOverrideRecord) -> bool:
    # Product name: always patch every occurrence since the model name appears
    # throughout a datasheet (title, header, spec table rows, etc.)
    if _is_product_name_field(ovr.field_name):
        return bool(ovr.old_value and ovr.value and ovr.old_value != ovr.value)

    if _is_built_in_ir_distance_field(ovr.field_name):
        return (
            bool(ovr.old_value and ovr.value and ovr.old_value != ovr.value)
            and _looks_like_distance_value(ovr.old_value)
            and _looks_like_distance_value(ovr.value)
        )

    if _is_protection_rating_field(ovr.field_name):
        old_tokens = _protection_rating_tokens(ovr.old_value)
        new_tokens = _protection_rating_tokens(ovr.value)
        if len(old_tokens) == 1 and new_tokens:
            return (
                _compact_protection_rating_value(ovr.old_value) == old_tokens[0].lower()
                and _compact_protection_rating_value(ovr.value) == "".join(token.lower() for token in new_tokens)
            )

    return False


def _should_ignore_explicit_rects_for_patch_all(ovr: DatasheetSpecOverrideRecord) -> bool:
    return _is_built_in_ir_distance_field(getattr(ovr, "field_name", None)) and _should_patch_all_matching_anchors(ovr)


def _is_built_in_ir_distance_field(field_name: str | None) -> bool:
    return str(field_name or "").strip().lower() == "built_in_ir_led_max_ir_distance"


def _looks_like_distance_value(value: str | None) -> bool:
    return bool(re.search(r"\d+(?:\.\d+)?\s*(?:m|ft)\b", str(value or ""), flags=re.IGNORECASE))


def _compact_protection_rating_value(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


_SEMANTIC_BOOLEAN_FIELDS = frozenset({"wdr_support", "poe_support", "audio_function"})
_SEMANTIC_BOOLEAN_TRUE_VALUES = frozenset({
    "available",
    "builtin",
    "enabled",
    "included",
    "support",
    "supported",
    "true",
    "yes",
})
_SEMANTIC_BOOLEAN_FALSE_VALUES = frozenset({
    "disabled",
    "false",
    "no",
    "none",
    "notavailable",
    "notsupport",
    "notsupported",
    "unsupported",
})


def _semantic_boolean_noop_page_indices(
    doc: fitz.Document,
    ovr: DatasheetSpecOverrideRecord,
) -> list[int]:
    """
    Skip visual PDF patching for equivalent semantic boolean normalizations.

    Fields such as wdr_support are often derived from visible values like
    "120 dB" rather than a literal "Yes". Normalizing "Yes" to "Support"
    should update the catalog override without requiring a nonexistent PDF
    text anchor.
    """
    old_key = _semantic_boolean_key(ovr.field_name, ovr.old_value)
    new_key = _semantic_boolean_key(ovr.field_name, ovr.value)
    if not old_key or old_key != new_key:
        return []

    if ovr.page_number:
        page_idx = ovr.page_number - 1
        if page_idx < 0 or page_idx >= len(doc):
            raise PdfPatchError(
                "PDF_PATCH_PAGE_OUT_OF_RANGE",
                f"Field '{ovr.field_name}': page {page_idx + 1} is out of range.",
            )
        return [page_idx]

    return [0] if len(doc) else []


def _semantic_boolean_key(field_name: str | None, value: str | None) -> str | None:
    if str(field_name or "").strip().lower() not in _SEMANTIC_BOOLEAN_FIELDS:
        return None

    compact = re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())
    if compact in _SEMANTIC_BOOLEAN_TRUE_VALUES:
        return "true"
    if compact in _SEMANTIC_BOOLEAN_FALSE_VALUES:
        return "false"
    return None


def _patch_value_search_variants(value: str | None) -> list[str]:
    raw = str(value or "").strip()
    if not raw:
        return []
    variants = [raw]
    compact_unit = re.sub(
        r"(\d)\s+(mp|fps|mm|m|lux|db)\b",
        r"\1\2",
        raw,
        flags=re.IGNORECASE,
    )
    spaced_unit = re.sub(
        r"(\d)\s*(mp|fps|mm|m|lux|db)\b",
        r"\1 \2",
        raw,
        flags=re.IGNORECASE,
    )
    variants.extend([compact_unit, spaced_unit, raw.replace("x", "\u00d7"), raw.replace("\u00d7", "x")])
    return list(dict.fromkeys(v for v in variants if v))


def _page_contains_search_term(page: fitz.Page, term: str) -> bool:
    if page.search_for(term):
        return True
    try:
        return _compact_patch_value(term) in _compact_patch_value(page.get_text("text"))
    except Exception:
        return False


def _find_texttrace_match(
    page: fitz.Page,
    target_rect: fitz.Rect,
    text: str,
) -> tuple[str, list[int]] | None:
    best_match: tuple[float, str, list[int]] | None = None
    target_center = target_rect.tl + (target_rect.br - target_rect.tl) * 0.5

    for span in page.get_texttrace():
        chars = span.get("chars", ())
        if not chars:
            continue
        span_text = "".join(chr(ch[0]) for ch in chars)
        start = span_text.find(text)
        while start >= 0:
            end = start + len(text)
            selected = chars[start:end]
            rect = _union_char_bboxes(selected)
            if rect is not None and rect.intersects(target_rect):
                center = rect.tl + (rect.br - rect.tl) * 0.5
                distance = abs(center.x - target_center.x) + abs(center.y - target_center.y)
                cids = [int(ch[1]) for ch in selected]
                font_name = str(span.get("font") or "")
                if best_match is None or distance < best_match[0]:
                    best_match = (distance, font_name, cids)
            start = span_text.find(text, start + 1)

    if best_match is None:
        return None
    _, font_name, cids = best_match
    return font_name, cids


def _union_char_bboxes(chars: tuple) -> fitz.Rect | None:
    rect: fitz.Rect | None = None
    for ch in chars:
        char_rect = fitz.Rect(ch[3])
        rect = char_rect if rect is None else rect | char_rect
    return rect


def _build_font_char_cid_map(doc: fitz.Document, font_name: str) -> dict[str, int]:
    values: dict[str, set[int]] = {}
    for page in doc:
        for span in page.get_texttrace():
            if span.get("font") != font_name:
                continue
            for unicode_value, cid, *_ in span.get("chars", ()):
                values.setdefault(chr(unicode_value), set()).add(int(cid))

    result: dict[str, int] = {}
    for char, cids in values.items():
        if len(cids) == 1:
            result[char] = next(iter(cids))

    digit_cids = {digit: result.get(digit) for digit in "0123456789"}
    known_digits = {int(digit): cid for digit, cid in digit_cids.items() if cid is not None}
    if known_digits:
        for digit, cid in known_digits.items():
            cid_zero = cid - digit
            if all((known_cid - known_digit) == cid_zero for known_digit, known_cid in known_digits.items()):
                for missing_digit in range(10):
                    result.setdefault(str(missing_digit), cid_zero + missing_digit)
                break

    return result


def _cids_to_ascii_hex(cids: list[int]) -> bytes:
    return "".join(f"{cid:04X}" for cid in cids).encode("ascii")


def _search_with_fallbacks(page: fitz.Page, text: str) -> list[fitz.Rect]:
    """Search for *text* on *page*, trying variant normalisations.

    Common extraction-to-PDF mismatches (unit spacing, Unicode dashes) are
    tried before giving up, making anchor lookup more robust.
    """
    found = page.search_for(text)
    if found:
        return found

    variants = _search_variants(text)
    for variant in variants:
        found = page.search_for(variant)
        if found:
            return found

    return []


def _search_variants(text: str) -> list[str]:
    """Yield normalised variants of *text* for looser PDF search."""
    import re
    result: list[str] = []

    # Collapse multiple spaces
    collapsed = re.sub(r"\s+", " ", text).strip()
    if collapsed != text:
        result.append(collapsed)

    # Remove space before/after unit-like tokens: 120 dB -> 120dB
    unit_spaceless = re.sub(r"(\d)\s+(dB|fps|mm|m|lux|MP|kg|W|V|A|Hz|ms|ft|in)\b", r"\1\2", text, flags=re.IGNORECASE)
    if unit_spaceless != text:
        result.append(unit_spaceless)

    # Add space before unit-like tokens: 120dB -> 120 dB
    unit_spaced = re.sub(r"(\d)(dB|fps|mm|m|lux|MP|kg|W|V|A|Hz|ms|ft|in)\b", r"\1 \2", text, flags=re.IGNORECASE)
    if unit_spaced != text:
        result.append(unit_spaced)

    # Normalise en-dash / em-dash to hyphen
    dash_normalised = text.replace("\u2013", "-").replace("\u2014", "-")
    if dash_normalised != text:
        result.append(dash_normalised)

    # Normalise hyphen to en-dash (reverse direction)
    dash_en = text.replace("-", "\u2013")
    if dash_en != text:
        result.append(dash_en)

    return result


def _extract_font_program(
    doc: fitz.Document,
    xref: int,
    ftype: str,
) -> bytes | None:
    """Extract the raw font program buffer for a font referenced by *xref*.

    Handles both simple fonts (TrueType / Type1) and CID fonts (Type0) by
    following the /DescendantFonts -> CIDFont -> /FontDescriptor chain.
    """
    import re

    try:
        obj = doc.xref_object(xref)

        # 1. Try direct /FontDescriptor reference on this object.
        match = re.search(r"/FontDescriptor\s+(\d+)\s+0\s+R", obj)
        if match:
            desc_obj = doc.xref_object(int(match.group(1)))
            font_data = _extract_font_file(doc, desc_obj)
            if font_data:
                return font_data

        # 2. Type0 font: follow /DescendantFonts array -> CIDFont -> FontDescriptor.
        if "Type0" in ftype:
            desc_match = re.search(r"/DescendantFonts\s+(\d+)\s+0\s+R", obj)
            if desc_match:
                arr_obj = doc.xref_object(int(desc_match.group(1)))
                # arr_obj is either "[ N 0 R ]" or a single "N 0 R"
                for ref in re.findall(r"(\d+)\s+0\s+R", arr_obj):
                    cid_obj = doc.xref_object(int(ref))
                    fd_match = re.search(r"/FontDescriptor\s+(\d+)\s+0\s+R", cid_obj)
                    if fd_match:
                        desc_obj = doc.xref_object(int(fd_match.group(1)))
                        font_data = _extract_font_file(doc, desc_obj)
                        if font_data:
                            return font_data
    except Exception:
        pass
    return None


def _extract_font_file(doc: fitz.Document, font_desc_obj: str) -> bytes | None:
    """Extract font program bytes from a FontDescriptor object dictionary."""
    import re
    for key in ("/FontFile2", "/FontFile3"):
        match = re.search(rf"{key}\s+(\d+)\s+0\s+R", font_desc_obj)
        if match:
            return doc.xref_stream(int(match.group(1)))
    return None


def _sanitize_font_name(name: str) -> str:
    """Strip the 6-char prefix that PDF producers add to embedded font names."""
    import re
    return re.sub(r"^[A-Z]{6}\+", "", name)
