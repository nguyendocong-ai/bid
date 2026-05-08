from __future__ import annotations

from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from src.files.pdftotext_layout_extractor import PdfToTextLayoutExtractor
from src.services.requirement_parser import TechnicalRequirementParser
from src.services.retrieval_service import DatasheetRetrievalResult
from src.use_cases.upload_requirement_search import UploadRequirementSearchUseCase


def _empty_retrieval_result(**kwargs) -> DatasheetRetrievalResult:
    return DatasheetRetrievalResult(
        technical_spec=kwargs["technical_spec"],
        effective_technical_spec=kwargs["technical_spec"],
        product_type=kwargs["product_type"],
        requested_product_type=kwargs["product_type"],
        supplier=kwargs["supplier"],
        min_score=kwargs["min_score"],
        top_k=kwargs["top_k"],
        normalized_specs=list(kwargs["normalized_specs"]),
        matches=[],
        datasheet_content_map={},
        datasheet_raw_text_map={},
        datasheet_structured_spec_map={},
        datasheet_normalized_spec_map={},
    )


def test_pdftotext_layout_extractor_recovers_orphan_label_rows() -> None:
    document = PdfToTextLayoutExtractor().extract_document_from_text(
        """
STT                         Danh Mục                          ĐVT        SL         Ghi chú
 1    Dây cáp mạng                                     Mét     915
      – Cáp mạng chuyên dụng CAT6
      Bảo hành: 12 tháng
      Ống sun mềm                                      Chiếc   300
 2    Đường kính ống: 20mm
      Độ dài ống: 50 mét/ cuộn
      Máng ghen luồn dây điện có nắp                   Mét     50
3     Bảo hành: 12 tháng

      Ghi chú: Bất kỳ thương hiệu
        """.strip()
    )

    rows = [row for row in document.rows if row.row_type == "device_item"]

    assert [row.index for row in rows] == ["1", "2", "3"]
    assert [row.label for row in rows] == [
        "Dây cáp mạng",
        "Ống sun mềm",
        "Máng ghen luồn dây điện có nắp",
    ]
    assert [row.quantity for row in rows] == ["915", "300", "50"]
    assert rows[1].spec_lines[:2] == ("Đường kính ống: 20mm", "Độ dài ống: 50 mét/ cuộn")
    assert rows[2].spec_lines == ("Bảo hành: 12 tháng",)


def test_chuong_v_tv_upload_extracts_26_procurement_rows() -> None:
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext is not installed")

    pdf_path = Path(__file__).resolve().parents[1] / "Chuong V_TV.pdf"
    if not pdf_path.exists():
        pytest.skip("Chuong V_TV.pdf fixture is not present")

    settings = SimpleNamespace(
        max_attachment_size_bytes=50 * 1024 * 1024,
        max_attachment_size_mb=50,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
        download_dir=pdf_path.parent / "tmp" / "downloads",
    )
    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        parser=TechnicalRequirementParser(),
        search_fn=_empty_retrieval_result,
        persist_audit=False,
    )

    result = use_case.execute(
        filename=pdf_path.name,
        content=pdf_path.read_bytes(),
        pdf_backend="pdftotext_layout",
        request_id="chuong-v-tv",
    )

    assert result.total_devices == 26
    assert [row["device_name"] for row in result.device_rows] == [
        "Dây điện",
        "Dây điện",
        "Mắt Camera",
        "Đầu ghi hình",
        "Ổ cứng",
        "Thiết bị chuyển mạch",
        "Thiết bị chuyển mạch POE",
        "Thiết bị chuyển mạch POE",
        "Thiết bị chuyển mạch",
        "Dây cáp mạng",
        "Ống sun mềm",
        "Máng ghen luồn dây điện có nắp",
        "Thiết bị cổng services gateway",
        "Tủ mạng",
        "Thiết bị chuyển mạch",
        "Dây cáp mạng",
        "Ghen vuông",
        "Ổ điện",
        "Máy tính để bàn",
        "Máy tính để bàn",
        "Bảng phấn chống lóa (kiểu mở trượt 2 cánh)",
        "Màn hình tương tác thông minh",
        "Phụ kiện lắp đặt",
        "Loa hộp treo tường",
        "Âm ly",
        "Micro không dây",
    ]
    assert [row["requirement_schema"]["quantity"] for row in result.device_rows[:5]] == [150, 70, 15, 1, 1]
    assert result.device_rows[9]["product_type"] == "Cable"
    assert result.device_rows[10]["product_type"] == "Conduit"
    assert result.device_rows[23]["product_type"] == "Audio equipment"

    metadata = getattr(use_case, "_last_upload_extract_metadata", {})
    assert metadata["used_backend"] == "pdftotext_layout"
    assert metadata["structured_row_count"] == 26


def test_chuong_5_cuoi_upload_extracts_boq_items_with_technical_specs() -> None:
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext is not installed")

    pdf_path = Path(__file__).resolve().parents[1] / "Chuong 5 (Cuoi).pdf"
    if not pdf_path.exists():
        pytest.skip("Chuong 5 (Cuoi).pdf fixture is not present")

    settings = SimpleNamespace(
        max_attachment_size_bytes=50 * 1024 * 1024,
        max_attachment_size_mb=50,
        vector_retrieval_min_score=0.12,
        vector_retrieval_top_k=5,
        download_dir=pdf_path.parent / "tmp" / "downloads",
    )
    use_case = UploadRequirementSearchUseCase(
        settings=settings,
        parser=TechnicalRequirementParser(),
        search_fn=_empty_retrieval_result,
        persist_audit=False,
    )

    result = use_case.execute(
        filename=pdf_path.name,
        content=pdf_path.read_bytes(),
        pdf_backend="pdftotext_layout",
        request_id="chuong-5-cuoi",
    )

    assert result.total_devices == 10
    assert [row["device_name"] for row in result.device_rows] == [
        "Case máy tính đồng bộ",
        "Chuột, bàn phím",
        "Màn hình Tivi",
        "Dây HDMI",
        "Cáp chuyển đổi VGA sang HDMI",
        "Bộ gộp màn hình HDMI 1-3",
        "Giá treo Tivi",
        "Ổ cắm 04 lỗ 3 chấu",
        "Cáp mạng CAT6",
        "Hạt mạng RJ45",
    ]
    assert [row["requirement_schema"]["quantity"] for row in result.device_rows] == [
        20,
        20,
        20,
        32,
        13,
        26,
        20,
        44,
        570,
        126,
    ]
    assert [row["product_type"] for row in result.device_rows] == [
        "Computer",
        "Computer accessory",
        "Monitor",
        "Cable",
        "Video converter",
        "Video converter",
        "Mounting hardware",
        "Electrical equipment",
        "Cable",
        "Cable",
    ]
    assert "Intel Core i5" in result.device_rows[0]["requirement_schema"]["metadata"]["technical_spec_text"]
    assert "Loại bàn phím" in result.device_rows[1]["requirement_schema"]["metadata"]["technical_spec_text"]
    assert "4K UHD" in result.device_rows[3]["requirement_schema"]["metadata"]["technical_spec_text"]
    assert "Input: VGA 1080P" in result.device_rows[4]["requirement_schema"]["metadata"]["technical_spec_text"]

    metadata = getattr(use_case, "_last_upload_extract_metadata", {})
    assert metadata["used_backend"] == "pdftotext_layout"
    assert metadata["structured_row_count"] == 10
