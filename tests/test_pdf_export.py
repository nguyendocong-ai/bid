from __future__ import annotations

import json
from pathlib import Path

import fitz
import pytest
import src.services.datasheet_pdf_export as pdf_export
from src.services.datasheet_pdf_export import (
    DatasheetPdfExportService,
    PdfPatchError,
    mutate_datasheet_pdf_filename,
)
from src.db.repository import TbmtHardwareRepository, DatasheetSpecOverrideRecord
from src.config import Settings
from src.db.session import build_engine, init_db, build_session_factory
from src.services.mineru_datasheet_template_export import MinerUDatasheetTemplateRenderResult
from datetime import datetime


@pytest.fixture
def session():
    engine = build_engine("sqlite+pysqlite:///:memory:")
    init_db(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as s:
        yield s


def _make_pdf_with_text(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), text, fontsize=10)
    result = doc.tobytes()
    doc.close()
    return result


def _make_override(
    field_name: str,
    value: str,
    old_value: str | None = None,
    rects_json: str | None = None,
    page_number: int = 1,
    is_deleted: bool = False,
) -> DatasheetSpecOverrideRecord:
    return DatasheetSpecOverrideRecord(
        id=1,
        normalized_url="https://example.com/datasheet/test.pdf",
        datasheet_url="https://example.com/datasheet/test.pdf",
        field_name=field_name,
        display_label=field_name.replace("_", " ").title(),
        value=value,
        normalized_value=value,
        unit=None,
        value_kind=None,
        comparator=None,
        source_label=None,
        source_text=None,
        old_value=old_value,
        old_normalized_value=None,
        note=None,
        is_deleted=is_deleted,
        revision=1,
        source_kind="manual",
        confidence=1.0,
        page_number=page_number,
        text_anchor=None,
        rects_json=rects_json,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )


class MockSettings:
    datasheet_pdf_export_enabled = True
    datasheet_pdf_export_store_file = False
    datasheet_pdf_export_dir = None
    datasheet_pdf_export_max_bytes = 26_214_400


def test_export_pdf_prefers_mineru_template_before_dahua(session, monkeypatch):
    source_pdf = _make_pdf_with_text("Resolution: 2MP")
    rendered_pdf = _make_pdf_with_text("MinerU rendered 4MP")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)
    monkeypatch.setattr(service, "_fetch_original_pdf", lambda _url: source_pdf)

    def fake_mineru_render(**_kwargs):
        return MinerUDatasheetTemplateRenderResult(
            pdf_bytes=rendered_pdf,
            variant="dahua_camera_markdown",
            markdown_path=Path("tmp/mineru.md"),
        )

    monkeypatch.setattr(
        "src.services.mineru_datasheet_template_export.render_mineru_datasheet_template_pdf",
        fake_mineru_render,
    )
    monkeypatch.setattr(
        service,
        "_try_render_dahua_template_pdf",
        lambda **_kwargs: pytest.fail("Dahua template should not run when MinerU renders"),
    )

    result = service.export_pdf(
        datasheet_url="https://www.dahuasecurity.com/asset/upload/DH-SD49425XB-HNR-G_Datasheet.pdf",
        overrides=[_make_override("resolution", "4MP", old_value="2MP")],
        revision=1,
    )

    assert result is not None
    exported = repo.get_datasheet_pdf_export(result.export_id)
    assert exported is not None
    assert exported.filename_mutation_strategy == "mineru_template:dahua_camera_markdown"
    assert exported.pdf_bytes == rendered_pdf
    manifest = json.loads(exported.patch_manifest_json)
    assert manifest[0]["patch_status"] == "rendered_mineru_template:dahua_camera_markdown"


def test_preview_pdf_prefers_mineru_template(session, monkeypatch):
    source_pdf = _make_pdf_with_text("Resolution: 2MP")
    rendered_pdf = _make_pdf_with_text("MinerU rendered preview")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)
    monkeypatch.setattr(service, "_fetch_original_pdf", lambda _url: source_pdf)
    monkeypatch.setattr(
        "src.services.mineru_datasheet_template_export.render_mineru_datasheet_template_pdf",
        lambda **_kwargs: MinerUDatasheetTemplateRenderResult(
            pdf_bytes=rendered_pdf,
            variant="dahua_camera_markdown",
            markdown_path=Path("tmp/mineru.md"),
        ),
    )

    preview_bytes = service.preview_pdf(
        datasheet_url="https://www.dahuasecurity.com/asset/upload/DH-SD49425XB-HNR-G_Datasheet.pdf",
        overrides=[_make_override("resolution", "4MP", old_value="2MP")],
    )

    assert preview_bytes == rendered_pdf


# ------------------------------------------------------------------
# Test: unique old_value match patches correctly
# ------------------------------------------------------------------
def test_pdf_patching_unique_anchor(session):
    pdf_bytes = _make_pdf_with_text("Resolution: 2MP")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("resolution", "4MP", old_value="2MP")]
    patched_bytes, manifest = service._patch_pdf(pdf_bytes, overrides)

    assert patched_bytes is not None
    assert patched_bytes != pdf_bytes
    assert manifest[0].patch_status == "patched"

    doc = fitz.open(stream=patched_bytes, filetype="pdf")
    text = doc[0].get_text()
    doc.close()
    assert "4MP" in text
    assert "2MP" not in text


def test_insert_patch_text_falls_back_when_font_insert_fails():
    doc = fitz.open()
    page = doc.new_page()

    used_font = pdf_export._insert_text_with_font_fallback(
        page=page,
        point=fitz.Point(100, 100),
        text="12MP",
        fontname="BadEmbeddedFont",
        fontsize=10,
        color=(0, 0, 0),
    )

    text = doc[0].get_text()
    doc.close()
    assert used_font == "helv"
    assert "12MP" in text


# ------------------------------------------------------------------
# Test: ambiguous anchor raises PdfPatchError
# ------------------------------------------------------------------
def test_pdf_patching_ambiguous_anchor_raises(session):
    # Insert the same value twice so search returns 2 results
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), "2MP", fontsize=10)
    page.insert_text((100, 140), "2MP", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("resolution", "4MP", old_value="2MP")]

    with pytest.raises(PdfPatchError) as exc_info:
        service._patch_pdf(pdf_bytes, overrides)

    assert exc_info.value.code == "PDF_PATCH_AMBIGUOUS_ANCHOR"


def test_pdf_patching_disambiguates_ambiguous_value_by_text_anchor(session):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), "Built-in IR LED, max IR distance: 30 m", fontsize=10)
    page = doc.new_page()
    page.insert_text((100, 100), "Min. Illumination", fontsize=10)
    page.insert_text((240, 100), "0.005 Lux@F1.6", fontsize=10)
    page.insert_text((100, 120), "IR Distance", fontsize=10)
    page.insert_text((240, 120), "30 m (98.43 ft)", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    patched_bytes, manifest = service._patch_pdf(
        pdf_bytes,
        [_make_override("ir_range_m", "50 m", old_value="30 m", page_number=None)],
    )

    assert manifest[0].patch_status == "patched"
    assert manifest[0].page_number == 2

    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    page_one_text = patched_doc[0].get_text()
    page_two_text = patched_doc[1].get_text()
    patched_doc.close()
    assert "max IR distance: 30 m" in page_one_text
    assert "50 m" in page_two_text
    assert "30 m (98.43 ft)" not in page_two_text


def test_pdf_patching_built_in_ir_distance_updates_feature_and_table(session):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), "Built-in IR LED, max IR distance: 30 m", fontsize=10)
    page.insert_text((100, 120), "IR Distance", fontsize=10)
    page.insert_text((240, 120), "30 m (98.43 ft)", fontsize=10)
    rect = page.search_for("30 m")[0]
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    patched_bytes, manifest = service._patch_pdf(
        pdf_bytes,
        [
            _make_override(
                "built_in_ir_led_max_ir_distance",
                "40 m",
                old_value="30 m",
                rects_json=json.dumps([[rect.x0, rect.y0, rect.x1, rect.y1]]),
            )
        ],
    )

    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    text = patched_doc[0].get_text()
    patched_doc.close()
    assert len(manifest) == 1
    assert text.count("40 m") == 2
    assert "30 m" not in text


# ------------------------------------------------------------------
# Test: is_deleted override is skipped
# ------------------------------------------------------------------
def test_pdf_patching_skips_deleted(session):
    pdf_bytes = _make_pdf_with_text("Resolution: 2MP")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("resolution", "4MP", old_value="2MP", is_deleted=True)]
    patched_bytes, manifest = service._patch_pdf(pdf_bytes, overrides)
    # No patch applied, manifest should be empty
    assert manifest == []


def test_pdf_export_returns_none_when_only_deleted_overrides(session):
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    result = service.export_pdf(
        datasheet_url="https://example.com/datasheet/test.pdf",
        overrides=[_make_override("resolution", "4MP", old_value="2MP", is_deleted=True)],
        revision=2,
    )

    assert result is None


def test_pdf_export_returns_none_for_unanchored_data_only_overrides(session):
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    result = service.export_pdf(
        datasheet_url="https://example.com/datasheet/test.pdf",
        overrides=[_make_override("custom_field", "custom value", old_value=None)],
        revision=2,
    )

    assert result is None


# ------------------------------------------------------------------
# Test: missing anchor fails instead of exporting an incomplete PDF
# ------------------------------------------------------------------
def test_pdf_patching_missing_anchor_raises(session):
    pdf_bytes = _make_pdf_with_text("Resolution: 2MP")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("resolution", "4MP", old_value="8MP")]

    with pytest.raises(PdfPatchError) as exc_info:
        service._patch_pdf(pdf_bytes, overrides)

    assert exc_info.value.code == "PDF_PATCH_ANCHOR_NOT_FOUND"


def test_pdf_preview_skips_missing_anchor_instead_of_failing(session, monkeypatch):
    pdf_bytes = _make_pdf_with_text("Resolution: 2MP")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)
    monkeypatch.setattr(service, "_fetch_original_pdf", lambda _url: pdf_bytes)

    preview_bytes = service.preview_pdf(
        datasheet_url="https://example.com/datasheet/test.pdf",
        overrides=[
            _make_override("resolution", "4MP", old_value="2MP"),
            _make_override("ir_range_m", "50 m", old_value="30 m", page_number=None),
        ],
    )

    doc = fitz.open(stream=preview_bytes, filetype="pdf")
    text = doc[0].get_text()
    doc.close()
    assert "4MP" in text


def test_pdf_patching_visual_noop_when_normalized_value_already_exists(session):
    pdf_bytes = _make_pdf_with_text("Video Frame Rate: 30 fps")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("frame_rate_fps", "30 fps", old_value="30fps")]

    patched_bytes, manifest = service._patch_pdf(pdf_bytes, overrides)

    assert patched_bytes is not None
    assert manifest[0].patch_status == "already_present"
    assert manifest[0].rects == []

    doc = fitz.open(stream=patched_bytes, filetype="pdf")
    text = doc[0].get_text()
    doc.close()
    assert "30 fps" in text


def test_pdf_patching_visual_noop_uses_field_unit(session):
    pdf_bytes = _make_pdf_with_text("Video Frame Rate: 30 fps")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("frame_rate_fps", "30 fps", old_value="30")]

    _, manifest = service._patch_pdf(pdf_bytes, overrides)

    assert manifest[0].patch_status == "already_present"


def test_pdf_patching_semantic_boolean_normalization_is_noop_without_anchor(session):
    pdf_bytes = _make_pdf_with_text("Wide Dynamic Range: 120 dB")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("wdr_support", "Support", old_value="Yes")]

    patched_bytes, manifest = service._patch_pdf(pdf_bytes, overrides)

    assert patched_bytes is not None
    assert manifest[0].patch_status == "already_present"
    assert manifest[0].field_name == "wdr_support"


def test_pdf_patching_semantic_boolean_actual_change_still_requires_anchor(session):
    pdf_bytes = _make_pdf_with_text("Wide Dynamic Range: 120 dB")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("wdr_support", "No", old_value="Yes")]

    with pytest.raises(PdfPatchError) as exc_info:
        service._patch_pdf(pdf_bytes, overrides)

    assert exc_info.value.code == "PDF_PATCH_ANCHOR_NOT_FOUND"


def test_pdf_patching_protection_rating_source_excerpt_normalization_is_noop(session):
    old_value = "Protection IP67 Camera"
    pdf_bytes = _make_pdf_with_text(f"{old_value}\n{old_value}")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("protection_rating", "IP67", old_value=old_value)]

    _, manifest = service._patch_pdf(pdf_bytes, overrides)

    assert manifest[0].patch_status == "already_present"
    assert manifest[0].field_name == "protection_rating"


def test_pdf_patching_protection_rating_actual_change_still_requires_anchor(session):
    old_value = "International Protection (IP) code IP67 Camera"
    pdf_bytes = _make_pdf_with_text(f"{old_value}\n{old_value}")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("protection_rating", "IP66", old_value=old_value)]

    with pytest.raises(PdfPatchError) as exc_info:
        service._patch_pdf(pdf_bytes, overrides)

    assert exc_info.value.code == "PDF_PATCH_AMBIGUOUS_ANCHOR"


def test_pdf_patching_protection_rating_single_token_updates_all_matches(session):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), "Ingress protection: IP67", fontsize=10)
    page.insert_text((100, 140), "Housing protection: IP67", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("protection_rating", "IP66", old_value="IP67")]

    patched_bytes, manifest = service._patch_pdf(pdf_bytes, overrides)

    assert manifest[0].patch_status == "patched"
    assert len(manifest[0].rects) == 2

    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    text = patched_doc[0].get_text()
    patched_doc.close()
    assert text.count("IP66") == 2
    assert "IP67" not in text


def test_pdf_patching_protection_rating_single_token_to_multi_token_updates_all_matches(session):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), "Ingress protection: IP67", fontsize=10)
    page.insert_text((100, 140), "Housing protection: IP67", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    overrides = [_make_override("protection_rating", "IP67, IK10", old_value="IP67")]

    patched_bytes, manifest = service._patch_pdf(pdf_bytes, overrides)

    assert manifest[0].patch_status == "patched"
    assert len(manifest[0].rects) == 2

    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    text = patched_doc[0].get_text()
    patched_doc.close()
    assert text.count("IP67, IK10") == 2


def test_pdf_patching_product_name_updates_all_occurrences(session):
    old_name = "DH-SD49425XB-HNR-G"
    new_name = "DH-SD49425XB-HNR-AA"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), f"Lite AI Series | {old_name}", fontsize=10)
    page.insert_text((100, 140), old_name, fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    patched_bytes, manifest = service._patch_pdf(
        pdf_bytes,
        [_make_override("product_name", new_name, old_value=old_name)],
    )

    assert manifest[0].patch_status == "patched"
    assert len(manifest[0].rects) == 2

    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    text = patched_doc[0].get_text()
    patched_doc.close()
    assert text.count(new_name) == 2
    assert old_name not in text


def test_pdf_patching_product_name_uses_model_token_when_old_value_has_series(session):
    old_name = "DH-SD49425XB-HNR-G"
    new_name = "DH-SD49425XB-HNR-AH"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), f"Lite AI Series | {old_name}", fontsize=10)
    page.insert_text((100, 140), old_name, fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    patched_bytes, manifest = service._patch_pdf(
        pdf_bytes,
        [
            _make_override(
                "product_name",
                f"Lite AI Series {new_name}",
                old_value=f"Lite AI Series {old_name}",
            )
        ],
    )

    assert manifest[0].patch_status == "patched"
    assert len(manifest[0].rects) == 2

    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    text = patched_doc[0].get_text()
    patched_doc.close()
    assert old_name not in text
    assert text.count(new_name) == 2
    assert f"Lite AI Series | {new_name}" in text


def test_export_pdf_patches_product_name_from_mutated_filename_without_product_override(session, monkeypatch):
    old_name = "DH-SD49425XB-HNR-G"
    new_name = "DH-SD49425XB-HNR-AH"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), f"Lite AI Series | {old_name}", fontsize=10)
    page.insert_text((100, 140), old_name, fontsize=10)
    page.insert_text((100, 180), "Resolution: 2MP", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)
    monkeypatch.setattr(service, "_fetch_original_pdf", lambda _url: pdf_bytes)

    result = service.export_pdf(
        datasheet_url=f"https://example.com/{old_name}_Datasheet.pdf",
        overrides=[_make_override("resolution", "4MP", old_value="2MP")],
        revision=8,
    )

    assert result is not None
    assert result.file_name == f"{new_name}_Datasheet.pdf"
    exported = repo.get_datasheet_pdf_export(result.export_id)
    assert exported is not None and exported.pdf_bytes

    patched_doc = fitz.open(stream=exported.pdf_bytes, filetype="pdf")
    text = patched_doc[0].get_text()
    patched_doc.close()
    assert old_name not in text
    assert text.count(new_name) == 2
    assert "4MP" in text


def test_pdf_patching_redaction_uses_detected_background_color(session):
    doc = fitz.open()
    page = doc.new_page()
    page.draw_rect(fitz.Rect(80, 80, 260, 130), color=(0.86, 0.86, 0.86), fill=(0.86, 0.86, 0.86))
    page.insert_text((100, 105), "0.005Lux@F1.6", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    patched_bytes, manifest = service._patch_pdf(
        pdf_bytes,
        [_make_override("min_illumination_lux", "0.005Lux@F3.6", old_value="0.005Lux@F1.6")],
    )

    rect = fitz.Rect(manifest[0].rects[0])
    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    page = patched_doc[0]
    pix = page.get_pixmap(
        matrix=fitz.Matrix(4, 4),
        clip=fitz.Rect(rect.x0 + 0.3, rect.y0 + 0.3, rect.x0 + 1.3, rect.y0 + 1.3),
        alpha=False,
    )
    patched_doc.close()

    r, g, b = pix.samples[0], pix.samples[1], pix.samples[2]
    assert max(r, g, b) < 245
    assert abs(r - g) <= 3
    assert abs(g - b) <= 3


def test_pdf_patching_white_text_on_blue_header_keeps_blue_background(session):
    doc = fitz.open()
    page = doc.new_page()
    blue = (0.0, 0.39, 0.72)
    page.draw_rect(fitz.Rect(0, 0, 612, 110), color=blue, fill=blue)
    page.insert_text((36, 40), "Lite AI Series | DH-SD49425XB-HNR-G", fontsize=16, color=(1, 1, 1))
    pdf_bytes = doc.tobytes()
    doc.close()

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    patched_bytes, manifest = service._patch_pdf(
        pdf_bytes,
        [_make_override("product_name", "DH-SD49425XB-HNR-AF", old_value="DH-SD49425XB-HNR-G")],
    )

    rect = fitz.Rect(manifest[0].rects[0])
    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    page = patched_doc[0]
    pix = page.get_pixmap(
        matrix=fitz.Matrix(4, 4),
        clip=fitz.Rect(rect.x0 + 1, rect.y0 + 1, rect.x0 + 2, rect.y0 + 2),
        alpha=False,
    )
    patched_doc.close()

    r, g, b = pix.samples[0], pix.samples[1], pix.samples[2]
    assert b > r + 50
    assert b > g + 40


def test_pdf_patching_common_delta_uses_narrow_overlay(session):
    old_value = "4MP/3MP/1080P/1.3MP/720P (1-25fps)"
    new_value = "4MP/3MP/1080P/1.3MP/720P (25/30fps)"
    pdf_bytes = _make_pdf_with_text(f"Main stream: {old_value}")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    _, manifest = service._patch_pdf(
        pdf_bytes,
        [_make_override("resolution", new_value, old_value=old_value)],
    )

    patched_rect = fitz.Rect(manifest[0].rects[0])
    original_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    old_full_rect = original_doc[0].search_for(old_value)[0]
    original_doc.close()
    assert patched_rect.width < old_full_rect.width * 0.35


def test_pdf_patching_common_delta_does_not_cover_following_digit(session, monkeypatch):
    old_value = "110.0°"
    new_value = "120.0°"
    pdf_bytes = _make_pdf_with_text(f"Pan: {old_value}")
    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)
    monkeypatch.setattr(service, "_patch_same_length_text_streams", lambda *_args, **_kwargs: False)

    original_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    old_full_rect = original_doc[0].search_for(old_value)[0]
    following_zero_rect = pdf_export._find_texttrace_subrect(
        original_doc[0],
        old_full_rect,
        old_value,
        2,
        3,
    )
    assert following_zero_rect is not None
    original_dark_pixels = _dark_pixel_count(original_doc[0], following_zero_rect)
    original_doc.close()

    patched_bytes, manifest = service._patch_pdf(
        pdf_bytes,
        [_make_override("pan_range", new_value, old_value=old_value)],
    )

    patched_doc = fitz.open(stream=patched_bytes, filetype="pdf")
    patched_dark_pixels = _dark_pixel_count(patched_doc[0], following_zero_rect)
    patched_doc.close()

    assert manifest[0].patch_status == "patched"
    assert patched_dark_pixels >= original_dark_pixels * 0.8


def _dark_pixel_count(page: fitz.Page, rect: fitz.Rect) -> int:
    pix = page.get_pixmap(matrix=fitz.Matrix(8, 8), clip=rect, alpha=False)
    samples = pix.samples
    return sum(
        1
        for idx in range(0, len(samples), 3)
        if samples[idx] < 110 and samples[idx + 1] < 110 and samples[idx + 2] < 110
    )


def test_detect_text_style_prefers_target_line_overlap(session):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), "Previous line", fontsize=7)
    page.insert_text((100, 108), "Target line", fontsize=7)

    spans = [
        span
        for block in page.get_text("dict")["blocks"]
        for line in block.get("lines", [])
        for span in line.get("spans", [])
    ]
    previous_span = next(span for span in spans if span["text"] == "Previous line")
    target_span = next(span for span in spans if span["text"] == "Target line")
    previous_rect = fitz.Rect(previous_span["bbox"])
    target_rect = fitz.Rect(target_span["bbox"])
    rect = fitz.Rect(
        target_rect.x0,
        previous_rect.y1 - 0.1,
        target_rect.x1,
        target_rect.y1,
    )

    repo = TbmtHardwareRepository(session)
    service = DatasheetPdfExportService(settings=MockSettings(), repository=repo)

    _, _, origin_y, _ = service._detect_text_style(page, rect)

    assert origin_y == pytest.approx(target_span["origin"][1])
    doc.close()


# ------------------------------------------------------------------
# Test: filename mutation follows plan rules (no _edited, no _rev)
# ------------------------------------------------------------------
def test_filename_mutation_basic():
    name = mutate_datasheet_pdf_filename("IPC-HFW1230S.pdf", revision=1, existing_names=set())
    # Should end with .pdf and not contain _edited or _rev
    assert name.endswith(".pdf")
    assert "_edited" not in name
    assert name != "IPC-HFW1230S.pdf"


def test_filename_mutation_changes_chars():
    original = "DS-2CD1023G2-LIU.pdf"
    result = mutate_datasheet_pdf_filename(original, revision=1, existing_names=set())
    stem_orig = "DS-2CD1023G2-LIU"
    stem_new = result.replace(".pdf", "")
    # The mutated stem must differ from original
    assert stem_new != stem_orig
    # Must be longer by at least 1 char (we replaced 1 and added 1)
    assert len(stem_new) >= len(stem_orig)


def test_filename_mutation_changes_product_model_not_datasheet_suffix():
    result = mutate_datasheet_pdf_filename(
        "DH-SD49425XB-HNR-G_Datasheet.pdf",
        revision=6,
        existing_names=set(),
    )

    assert result == "DH-SD49425XB-HNR-AF_Datasheet.pdf"
    assert "DatasheeAF" not in result


def test_filename_mutation_uses_preferred_product_name_inside_original_stem():
    result = mutate_datasheet_pdf_filename(
        "DH-SD49425XB-HNR-G_Datasheet.pdf",
        revision=6,
        existing_names=set(),
        preferred_name="DH-SD49425XB-HNR-AF",
        preferred_original_name="DH-SD49425XB-HNR-G",
    )

    assert result == "DH-SD49425XB-HNR-AF_Datasheet.pdf"


def test_filename_mutation_avoids_existing():
    existing = set()
    # Generate 3 distinct names for the same original
    for rev in range(1, 4):
        name = mutate_datasheet_pdf_filename("IPC-HFW1230S.pdf", revision=rev, existing_names=existing)
        assert name not in existing
        assert name != "IPC-HFW1230S.pdf"
        existing.add(name)
    assert len(existing) == 3


def test_filename_mutation_no_underscore_suffix():
    # Filename must NOT use _01, _edited style
    for rev in range(1, 6):
        name = mutate_datasheet_pdf_filename("camera.pdf", revision=rev, existing_names=set())
        assert "_edited" not in name
        assert "camera_" not in name or name.startswith("camera_") is False
