from __future__ import annotations

from src.files.scanned_table_ocr import OcrTableRow, ScannedTableOcrExtractor


def test_scanned_table_ocr_cleans_common_index_ocr_errors() -> None:
    assert ScannedTableOcrExtractor._clean_index("|\n1") == "1"
    assert ScannedTableOcrExtractor._clean_index("I1") == "11"
    assert ScannedTableOcrExtractor._clean_index("14 |") == "14"
    assert ScannedTableOcrExtractor._clean_index("Hồ |") == ""


def test_scanned_table_ocr_merges_continuation_rows() -> None:
    extractor = ScannedTableOcrExtractor()

    rows = extractor._merge_rows(
        [
            OcrTableRow(index="14", label="Day tiep dia", spec="Dong mem", page_number=1, y1=10, y2=20),
            OcrTableRow(index="", label="", spec="Lop vo cach dien PVC", page_number=2, y1=30, y2=40),
            OcrTableRow(index="15", label="Ong HDPE", spec="D32/25", page_number=2, y1=50, y2=60),
        ]
    )

    assert len(rows) == 2
    assert rows[0].index == "14"
    assert "Dong mem" in rows[0].spec
    assert "Lop vo cach dien PVC" in rows[0].spec
    assert rows[1].index == "15"


def test_scanned_table_ocr_filters_auxiliary_material_rows() -> None:
    extractor = ScannedTableOcrExtractor()

    device_rows, ignored_rows = extractor._filter_main_equipment_rows(
        [
            OcrTableRow(index="1", label="Camera", spec="1/2.8 Progressive Scan CMOS", page_number=1, y1=1, y2=2),
            OcrTableRow(index="2", label="Dau ghi hinh Camera IP 16 kenh", spec="H.265", page_number=1, y1=3, y2=4),
            OcrTableRow(index="3", label="Cane Cu Hdd", spec="WD HDD Purple 12TB SATA", page_number=1, y1=5, y2=6),
            OcrTableRow(index="4", label="He thong tiep dia camera", spec="Coc dong D20", page_number=1, y1=7, y2=8),
            OcrTableRow(index="5", label="Cap HDMI 5M", spec="Ho tro 4K", page_number=1, y1=9, y2=10),
            OcrTableRow(index="6", label="Switch POE", spec="IEEE 802.3af", page_number=1, y1=11, y2=12),
            OcrTableRow(index="7", label="Man hinh Tivi 43 Inch + gia treo tivi", spec="Do phan giai 4K", page_number=1, y1=13, y2=14),
            OcrTableRow(index="8", label="Ong cung PVC D20", spec="IEC 614", page_number=1, y1=15, y2=16),
            OcrTableRow(index="9", label="Gia treo tivi", spec="Tai trong 90kg", page_number=1, y1=17, y2=18),
        ]
    )

    assert [row.index for row in device_rows] == ["1", "2", "3", "6", "7"]
    assert [row.index for row in ignored_rows] == ["4", "5", "8", "9"]


def test_scanned_table_ocr_normalizes_common_equipment_label_noise() -> None:
    assert (
        ScannedTableOcrExtractor._normalize_equipment_label(
            "Đầu ghi hình\n¡Camera Ip 16 |\nkênh",
            spec="Số kênh 16 kênh",
        )
        == "Đầu ghi hình Camera IP 16 kênh"
    )
    assert ScannedTableOcrExtractor._normalize_equipment_label("Cane Cự Hdd", spec="WD HDD Purple 12TB SATA") == "Ổ cứng HDD"
    assert ScannedTableOcrExtractor._normalize_equipment_label("Switch § cổng", spec="10 Gbps") == "Switch 8 cổng"


def test_scanned_table_ocr_reconciles_switch_main_port_count_with_label() -> None:
    assert (
        ScannedTableOcrExtractor._normalize_ocr_spec_line(
            "Trang bị 05 công 10 Gbps hiệu suât cao",
            device_label="Switch 8 cổng",
        )
        == "Trang bị 08 cổng 10 Gbps hiệu suât cao"
    )
    assert (
        ScannedTableOcrExtractor._normalize_ocr_spec_line(
            "Trang bị 04 công PoE hiệu suât cao",
            device_label="Switch 8 cổng",
        )
        == "Trang bị 04 cổng PoE hiệu suât cao"
    )
    assert (
        ScannedTableOcrExtractor._normalize_ocr_spec_line(
            "PoE Switch, mo rong 2 céng 1-port 10/100/1000Mbps",
            device_label="Switch POE",
        )
        == "PoE Switch, mo rong 2 cổng 1-port 10/100/1000Mbps"
    )
    assert (
        ScannedTableOcrExtractor._normalize_ocr_spec_line(
            "UPLINK RJ-45 hoặc tùy chọn công SFP 1000Base-X",
            device_label="Switch POE",
        )
        == "UPLINK RJ-45 hoặc tùy chọn cổng SFP 1000Base-X"
    )
