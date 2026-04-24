from __future__ import annotations

from src.ai.spec_extractor import CandidateSection, SectionAnalysisResult, TechnicalSpecExtractor


def test_spec_extractor_prefers_item_table_section_and_drops_deployment_rows() -> None:
    raw_text = """
    Muc 1. Yeu cau ky thuat
    STT | Mo ta hang hoa | DVT | So luong
    1 | Camera IP Dome (lap dat trong nha) | Chiec | 74
    Camera IP Dome 4MP
    -Do phan giai: 4MP (2560x1440)
    -AI thong minh: phan loai nguoi va phuong tien
    -Chung chi: CE
    2 | Dau ghi hinh 32 kenh | Bo | 3
    -Bang thong: In/Out >= 320 Mbps
    Toa nha | Vi tri bo tri lap dat | So luong | Hang hoa
    Nha A | Khu vuc hanh lang | 11 | - 9 Camera IP Dome 4MP
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "1 | Camera IP Dome (lap dat trong nha) | Chiec | 74" in result.technical_spec_text
    assert "-AI thong minh: phan loai nguoi va phuong tien" in result.technical_spec_text
    assert "-Chung chi: CE" in result.technical_spec_text
    assert "Nha A | Khu vuc hanh lang | 11 | - 9 Camera IP Dome 4MP" not in result.technical_spec_text


def test_spec_extractor_expands_context_around_signal_lines() -> None:
    raw_text = """
    Camera IP Dome 4MP
    -Do phan giai: 4MP (2560x1440)
    -AI thong minh: phan loai nguoi va phuong tien
    -Cloud mien phi: xem live va playback
    -Chuan: ONVIF, IP67
    -Nguon: 12V DC hoac PoE
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "-AI thong minh: phan loai nguoi va phuong tien" in result.technical_spec_text
    assert "-Cloud mien phi: xem live va playback" in result.technical_spec_text
    assert "-Chuan: ONVIF, IP67" in result.technical_spec_text


def test_spec_extractor_infers_camera_with_vietnamese_diacritics() -> None:
    raw_text = """
    Camera IP Dome 4MP
    -Độ phân giải: 4MP (2560x1440)
    -Ống kính: 2.8 mm
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert result.product_type == "Camera"


def test_spec_extractor_keeps_only_technical_requirement_section() -> None:
    raw_text = """
    1. Thoi gian thuc hien goi thau: 365 ngay
    2. Muc tieu cong viec:
    Dich vu phai duoc lap dat va dua vao su dung.
    3. Yeu cau ky thuat cua goi thau:
    a. Yeu cau chung
    + So luong : 822 Camera
    + He thong hoat dong 24/7.
    b. Yeu cau ky thuat
    + Camera Bullet
    -Do phan giai toi thieu 2MP (1920x1080)
    -Chuan nen H.265/H.264+
    -Ho tro PoE hoac 12VDC
    c. Yeu cau khac
    + Cung cap tu rack va tivi giam sat
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "b. Yeu cau ky thuat" in result.technical_spec_text
    assert "-Do phan giai toi thieu 2MP (1920x1080)" in result.technical_spec_text
    assert "-Ho tro PoE hoac 12VDC" in result.technical_spec_text
    assert "Muc tieu cong viec" not in result.technical_spec_text
    assert "a. Yeu cau chung" not in result.technical_spec_text
    assert "c. Yeu cau khac" not in result.technical_spec_text


def test_spec_extractor_drops_introductory_procurement_sections_before_numbered_items() -> None:
    raw_text = """
    1. Gioi thieu chung ve du toan mua sam goi thau
    Goi thau nay phuc vu nhu cau mua sam tai don vi.
    2. Pham vi va thong tin goi thau
    Dia diem thuc hien tai Ha Noi.
    1 May in den trang
    - Toc do in 40 trang/phut
    - Kho giay A4
    2 May photocopy
    - Toc do copy 30 trang/phut
    - Kho giay A3
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "Gioi thieu chung ve du toan mua sam goi thau" not in result.technical_spec_text
    assert "Pham vi va thong tin goi thau" not in result.technical_spec_text
    assert "1 May in den trang" in result.technical_spec_text
    assert "2 May photocopy" in result.technical_spec_text


def test_spec_extractor_analyzes_procurement_intro_as_non_technical_before_numbered_items() -> None:
    raw_text = """
    1. Gioi thieu chung ve du toan mua sam goi thau
    Goi thau nay phuc vu nhu cau mua sam tai don vi.
    2. Pham vi va thong tin goi thau
    Dia diem thuc hien tai Ha Noi.
    1 May in den trang
    - Toc do in 40 trang/phut
    - Kho giay A4
    2 May photocopy
    - Toc do copy 30 trang/phut
    - Kho giay A3
    """.strip()

    analysis = TechnicalSpecExtractor().analyze_sections(raw_text)

    assert analysis.preferred_archetype == "numbered_items"
    assert [section.kind for section in analysis.sections[:2]] == ["non_technical", "non_technical"]
    assert any(section.kind == "numbered_items" for section in analysis.sections)


def test_spec_extractor_drops_standalone_intro_heading_before_explicit_technical_section() -> None:
    raw_text = """
    Gioi thieu chung ve du toan mua sam goi thau
    Noi dung nay chi mo ta thong tin hanh chinh.
    Yeu cau ky thuat
    1 May scan tai lieu
    - Toc do quet 40 ppm
    - Kho giay A4
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "Gioi thieu chung ve du toan mua sam goi thau" not in result.technical_spec_text
    assert "Noi dung nay chi mo ta thong tin hanh chinh." not in result.technical_spec_text
    assert "1 May scan tai lieu" in result.technical_spec_text
    assert "- Toc do quet 40 ppm" in result.technical_spec_text


def test_spec_extractor_reports_item_table_as_preferred_archetype() -> None:
    raw_text = """
    Muc 1. Yeu cau ky thuat
    STT | Mo ta hang hoa | DVT | So luong
    1 | Camera IP Dome (lap dat trong nha) | Chiec | 74
    Camera IP Dome 4MP
    -Do phan giai: 4MP (2560x1440)
    -AI thong minh: phan loai nguoi va phuong tien
    -Chung chi: CE
    2 | Dau ghi hinh 32 kenh | Bo | 3
    -Bang thong: In/Out >= 320 Mbps
    """.strip()

    analysis = TechnicalSpecExtractor().analyze_sections(raw_text)

    assert analysis.preferred_archetype == "item_table"
    assert any(section.kind == "item_table" for section in analysis.sections)


def test_spec_extractor_routes_item_table_archetype_to_item_table_parser(monkeypatch) -> None:
    extractor = TechnicalSpecExtractor()
    analysis = SectionAnalysisResult(
        sections=(
            CandidateSection(
                kind="item_table",
                lines=("STT | Mo ta hang hoa | DVT | So luong", "1 | Camera IP Dome | Chiec | 74"),
                heading_score=1,
                specificity_score=30,
                retain=True,
            ),
        ),
        retained_lines=("STT | Mo ta hang hoa | DVT | So luong", "1 | Camera IP Dome | Chiec | 74"),
        preferred_archetype="item_table",
    )

    monkeypatch.setattr(
        extractor,
        "_extract_item_table_candidate",
        lambda lines: ["1 | Camera IP Dome | Chiec | 74"],
    )
    monkeypatch.setattr(
        extractor,
        "_extract_default_candidate_lines",
        lambda filtered, *, preferred_archetype: (_ for _ in ()).throw(AssertionError("unexpected fallback")),
    )

    candidate_lines = extractor._extract_candidate_lines(section_analysis=analysis)

    assert candidate_lines == ["1 | Camera IP Dome | Chiec | 74"]


def test_spec_extractor_routes_numbered_archetype_to_numbered_parser(monkeypatch) -> None:
    extractor = TechnicalSpecExtractor()
    analysis = SectionAnalysisResult(
        sections=(
            CandidateSection(
                kind="numbered_items",
                lines=("1 May in den trang", "- Toc do in 40 trang/phut", "2 May photocopy"),
                heading_score=0,
                specificity_score=24,
                retain=True,
            ),
        ),
        retained_lines=("1 May in den trang", "- Toc do in 40 trang/phut", "2 May photocopy"),
        preferred_archetype="numbered_items",
    )

    monkeypatch.setattr(
        extractor,
        "_extract_numbered_items_candidate",
        lambda lines: ["1 May in den trang", "- Toc do in 40 trang/phut"],
    )
    monkeypatch.setattr(
        extractor,
        "_extract_default_candidate_lines",
        lambda filtered, *, preferred_archetype: (_ for _ in ()).throw(AssertionError("unexpected fallback")),
    )

    candidate_lines = extractor._extract_candidate_lines(section_analysis=analysis)

    assert candidate_lines == ["1 May in den trang", "- Toc do in 40 trang/phut"]


def test_spec_extractor_keeps_only_embedded_technical_subsection_inside_single_item_block() -> None:
    raw_text = """
    Hang muc so | Ten hang hoa/dich vu lien quan | Thong so ky thuat va cac tieu chuan
    1 | Thue camera giam sat tai Dai hoc Y Duoc thanh Pho Ho Chi Minh | a. Yeu cau chung
    + So luong : 822 Camera
    + Ho tro da nen tang: Web, Desktop, Android, iOS.
    b. Yeu cau ky thuat
    + Camera Bullet (camere ong)
    •Do phan giai toi thieu 2MP (1920x1080).
    •Ho tro PoE hoac 12VDC.
    + Camera Dome (Camera ban cau)
    •Chuan bao ve: IP67 + IK08 (chong pha hoai).
    c. Yeu cau khac:
    + Cung cap Switch Core, Switch PoE cong suat phu hop.
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert result.technical_spec_text.startswith("1 | Thue camera giam sat tai Dai hoc Y Duoc thanh Pho Ho Chi Minh")
    assert "b. Yeu cau ky thuat" in result.technical_spec_text
    assert "+ Camera Bullet (camere ong)" in result.technical_spec_text
    assert "•Do phan giai toi thieu 2MP (1920x1080)." in result.technical_spec_text
    assert "•Chuan bao ve: IP67 + IK08 (chong pha hoai)." in result.technical_spec_text
    assert "a. Yeu cau chung" not in result.technical_spec_text
    assert "+ So luong : 822 Camera" not in result.technical_spec_text
    assert "+ Ho tro da nen tang: Web, Desktop, Android, iOS." not in result.technical_spec_text
    assert "c. Yeu cau khac" not in result.technical_spec_text
    assert "+ Cung cap Switch Core, Switch PoE cong suat phu hop." not in result.technical_spec_text


def test_spec_extractor_falls_back_to_material_section_when_technical_heading_is_empty() -> None:
    raw_text = """
    2. Chi phi vat tu phu tung
    1 Camera co dinh DAHUA DHI-ITC413-PW4D-IZ1
    So luong: 01
    2 Cap quang Single mode 4Fo
    Chieu dai: 120 m
    3. Yeu cau ky thuat cua goi thau:
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "1 Camera co dinh DAHUA DHI-ITC413-PW4D-IZ1" in result.technical_spec_text
    assert "2 Cap quang Single mode 4Fo" in result.technical_spec_text
    assert "3. Yeu cau ky thuat cua goi thau:" not in result.technical_spec_text


def test_spec_extractor_does_not_treat_heading_only_technical_section_as_meaningful() -> None:
    raw_text = """
    3. Yeu cau ky thuat cua goi thau:
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert result.technical_spec_text == "3. Yeu cau ky thuat cua goi thau:"


def test_spec_extractor_prefers_material_table_over_cost_summary_table() -> None:
    raw_text = """
    3. Yeu cau ky thuat cua goi thau:
    TT | Cac yeu to | Phuong phap tinh | Gia tri (VND)
    1 | Chi phi vat tu phu tung | Gia tri bang du toan | 1000000
    2 | Tong chi phi tien luong | Gia tri bang du toan | 2000000
    TT | Ten vat tu | Quy cach/ danh diem | Don vi tinh | So luong
    1 | Dau ghi hinh | Ma hieu: DHI-NVR5208-EI | Cai | 1
    2 | Camera co dinh | DAHUA DHI-ITC413-PW4D-IZ1 | Cai | 2
    3 | Cap quang | Single mode 4Fo | Met | 800
    TT | Ten cong viec | Don vi tinh | So luong
    1 | Thuc hien lap dat camera co dinh | Cai | 2
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "2 | Camera co dinh | DAHUA DHI-ITC413-PW4D-IZ1 | Cai | 2" in result.technical_spec_text
    assert "3 | Cap quang | Single mode 4Fo | Met | 800" in result.technical_spec_text
    assert "1 | Chi phi vat tu phu tung | Gia tri bang du toan | 1000000" not in result.technical_spec_text
    assert "1 | Thuc hien lap dat camera co dinh | Cai | 2" not in result.technical_spec_text


def test_spec_extractor_drops_labor_rows_from_numbered_technical_section() -> None:
    raw_text = """
    2. Yeu cau ky thuat
    2.2 Yeu cau cu the
    19 Tu rack 10u
    - Kich thuoc: 60 x 54 x 50 cm
    20 Nhan cong lap mat camera
    - Bao dam chat luong
    21 Nhan cong keo day quang
    - Bao dam chat luong
    22 Nhan cong han quang - Bao dam chat luong
    - Bao hanh: 12 thang
    23 Bo may tinh de ban
    - CPU Intel Core i7
    - RAM 16GB
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "19 Tu rack 10u" in result.technical_spec_text
    assert "23 Bo may tinh de ban" in result.technical_spec_text
    assert "20 Nhan cong lap mat camera" not in result.technical_spec_text
    assert "21 Nhan cong keo day quang" not in result.technical_spec_text
    assert "22 Nhan cong han quang - Bao dam chat luong" not in result.technical_spec_text


def test_spec_extractor_drops_software_management_blocks_from_numbered_section() -> None:
    raw_text = """
    2. Yeu cau ky thuat
    2.2 Yeu cau cu the
    23 Khac phuc he thong
    Camera cu
    24 Cau hinh, tich hop, huong dan, dao tao
    Cau hinh, tich hop, dao tao su dung
    25 Phan mem VMS - Chuc nang:
    + Quan ly truy cap: Quan ly quyen kiem soat truy cap
    + Dong bo hoa du lieu voi he thong ben thu ba
    26 Phan mem HRM
    + Cap nhat vao danh sach phong ban
    + Cap nhat vao danh sach nhan vien
    27 Camera Dome
    - Do phan giai: 2 megapixel
    - Cam bien hinh anh: 1/2.7 Progressive Scan CMOS
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "27 Camera Dome" in result.technical_spec_text
    assert "Do phan giai: 2 megapixel" in result.technical_spec_text
    assert "23 Khac phuc he thong" not in result.technical_spec_text
    assert "24 Cau hinh, tich hop, huong dan, dao tao" not in result.technical_spec_text
    assert "25 Phan mem VMS - Chuc nang:" not in result.technical_spec_text
    assert "Quan ly truy cap: Quan ly quyen kiem soat truy cap" not in result.technical_spec_text
    assert "26 Phan mem HRM" not in result.technical_spec_text
    assert "Cap nhat vao danh sach phong ban" not in result.technical_spec_text
    assert "Cap nhat vao danh sach nhan vien" not in result.technical_spec_text


def test_spec_extractor_ignores_address_lines_that_look_like_numbered_headers() -> None:
    raw_text = """
    2. Yeu cau ky thuat
    2.1 Yeu cau chung
    + Phong Cong nghe thong tin. Dia chi: So
    54 Truong Lam, phuong Viet Hung, Ha Noi.
    2.2 Yeu cau cu the
    23 Khac phuc he thong
    Camera cu
    24 Cau hinh, tich hop, huong dan, dao tao
    Cau hinh, tich hop, dao tao su dung
    25 Phan mem VMS - Chuc nang:
    + Quan ly truy cap: Quan ly quyen kiem soat truy cap
    26 Phan mem HRM
    + Cap nhat vao danh sach phong ban
    27 Camera Dome
    - Do phan giai: 2 megapixel
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "27 Camera Dome" in result.technical_spec_text
    assert "23 Khac phuc he thong" not in result.technical_spec_text
    assert "25 Phan mem VMS - Chuc nang:" not in result.technical_spec_text
    assert "Quan ly truy cap: Quan ly quyen kiem soat truy cap" not in result.technical_spec_text
    assert "26 Phan mem HRM" not in result.technical_spec_text


def test_spec_extractor_prefers_plain_numbered_item_section_and_keeps_wrapped_lines() -> None:
    raw_text = """
    10 Thiet bi Radar
    - Tan so lam viec: 60 den 64 GHz.
    - Pham vi phat hien: 0,2 den 6 m.
    - Goc phat hien ngang, doc: -45 den 45, -30
    den 30.
    - Lap dat: Tran/treo.
    11 Cham cong khuon
    mat
    - Man hinh cam ung: LCD 7 inch.
    - Do phan giai: Ong kinh goc rong, 2 Mega pixel.
    12 Tu Ky thuat trung
    tam Tu rack 19 inches 42UD800
    14 ODF trung tam Lap dat, han noi ODF cap soi quang, loai ODF
    48FO
    15 ODF nhanh Lap dat, han noi ODF cap soi quang, loai ODF
    8FO
    146
    16 Cap mang Cap mang UTP CAT6E
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "10 Thiet bi Radar" in result.technical_spec_text
    assert "11 Cham cong khuon mat" in result.technical_spec_text
    assert "12 Tu Ky thuat trung tam Tu rack 19 inches 42UD800" in result.technical_spec_text
    assert "14 ODF trung tam Lap dat, han noi ODF cap soi quang, loai ODF 48FO" in result.technical_spec_text
    assert "15 ODF nhanh Lap dat, han noi ODF cap soi quang, loai ODF 8FO" in result.technical_spec_text
    assert "16 Cap mang Cap mang UTP CAT6E" in result.technical_spec_text
    assert "\n146\n" not in f"\n{result.technical_spec_text}\n"


def test_spec_extractor_stops_numbered_item_section_before_report_evaluation_heading() -> None:
    raw_text = """
    1 Thiet bi Camera 339
    1.1 Camera ban cau Dome Analog
    Hikvision DS-2CD2121G0-I 3
    2 Thiet bi Dau ghi 26
    2.1 DVR Dahua DHI-XVR4116HS 2 Tu ky thuat tai phong A.716
    3 Thiet bi Switch 11
    3.1 Switch poe Hikvision DS-3E1508-EI 1 Tu KT tang 1 nha A
    3.2 Switch poe Linksys Linksys LGS124 1 P.CNTT Tang 7
    3.11 Switch poe Dahua DH-PFS3009-9ET-96 1 Phong may chu nha A.226
    3. Danh gia tung thanh phan cua he thong Camera
    a. Camera giam sat an ninh
    Camera giam sat an ninh duoc hieu la cac thiet bi ghi hinh
    4. Tong ket danh gia he thong
    STT Hang muc Ket luan
    1 Camera
    - He thong Camera Analog loi thoi
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "3 Thiet bi Switch 11" in result.technical_spec_text
    assert "3.11 Switch poe Dahua DH-PFS3009-9ET-96 1 Phong may chu nha A.226" in result.technical_spec_text
    assert "3. Danh gia tung thanh phan cua he thong Camera" not in result.technical_spec_text
    assert "a. Camera giam sat an ninh" not in result.technical_spec_text
    assert "4. Tong ket danh gia he thong" not in result.technical_spec_text
    assert "STT Hang muc Ket luan" not in result.technical_spec_text


def test_spec_extractor_prefers_hardware_inventory_over_report_tables_with_numbered_rows() -> None:
    raw_text = """
    1 Thiet bi Camera 339
    1.1 Camera ban cau Dome Analog
    Hikvision DS-2CD2121G0-I 3
    2 Thiet bi Dau ghi 26
    2.1 DVR Dahua DHI-XVR4116HS 2 Tu ky thuat tai phong A.716
    3 Thiet bi Switch 11
    3.1 Switch poe Hikvision DS-3E1508-EI 1 Tu KT tang 1 nha A
    3.2 Switch poe Linksys Linksys LGS124 1 P.CNTT Tang 7
    3.11 Switch poe Dahua DH-PFS3009-9ET-96 1 Phong may chu nha A.226
    3. Danh gia tung thanh phan cua he thong Camera
    a. Camera giam sat an ninh
    4 mat camera cung quan sat mot diem, gay lang phi khong can thiet.
    b. Dau ghi hinh Camera (DVR/NVR)
    TT Danh muc thiet bi Loai dau ghi Hang thiet bi Model So Luong Danh gia hien trang
    1 Nha A 17
    1.1 Phong 716
    - DVR loai 1 Analog DAHUA DHI-XVR4116HS 2
    2 Nha BC 6
    e. Quy hoach mang va quan tri he thong
    STT TEN Chung loai TEN DANG NHAP/MAT KHAU IP
    1 DVR1 DAHUA admin1/admin2 192.168.6.108
    2 NVR DAHUA admin/admin1234 192.168.6.35
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert result.technical_spec_text.startswith("1 Thiet bi Camera 339")
    assert "3 Thiet bi Switch 11" in result.technical_spec_text
    assert "3.11 Switch poe Dahua DH-PFS3009-9ET-96 1 Phong may chu nha A.226" in result.technical_spec_text
    assert "4 mat camera cung quan sat mot diem" not in result.technical_spec_text
    assert "Danh gia hien trang" not in result.technical_spec_text
    assert "TEN DANG NHAP/MAT KHAU" not in result.technical_spec_text
    assert "1 DVR1 DAHUA admin1/admin2 192.168.6.108" not in result.technical_spec_text


def test_spec_extractor_trims_compliance_and_tender_boilerplate_from_numbered_item_block() -> None:
    raw_text = """
    24 Bo luu dien UPS
    - Cong suat: 1000VA
    25 Bo may tinh de ban
    - CPU: Intel Pentium Gold G7400
    - He thong quan ly: ISO 9001:2015; ISO 14001:
    2015; ISO/IEC 17025:2017;
    - ISO/IEC 27001:2013; ISO 45001:2018.
    - Duoc cong bo hop quy theo Thong tu
    02/2024/TT-BTTTT ngay 29/3/2024 cua Bo
    Thong tin va Truyen thong.
    Dap ung Thong tu so 40/2020/TT-BTTTT cua
    Bo Thong tin va Truyen thong.
    Bao hanh: 12 thang tai don vi su dung
    - Bat ky thuong hieu, ky ma hieu, xuat xu (neu co) trong bang yeu cau ky thuat
    la de minh hoa cac tieu chuan chat luong.
    2.3. Cac yeu cau khac
    + Nha thau tien hanh chay thu on dinh.
    26 Man hinh 24 inch
    - Do phan giai: Full HD
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "25 Bo may tinh de ban" in result.technical_spec_text
    assert "- CPU: Intel Pentium Gold G7400" in result.technical_spec_text
    assert "Bao hanh: 12 thang tai don vi su dung" in result.technical_spec_text
    assert "ISO 9001:2015" not in result.technical_spec_text
    assert "ISO/IEC 27001:2013" not in result.technical_spec_text
    assert "Duoc cong bo hop quy" not in result.technical_spec_text
    assert "Dap ung Thong tu so 40/2020/TT-BTTTT" not in result.technical_spec_text
    assert "Bat ky thuong hieu" not in result.technical_spec_text
    assert "2.3. Cac yeu cau khac" not in result.technical_spec_text
    assert "Nha thau tien hanh chay thu on dinh" not in result.technical_spec_text
    assert "26 Man hinh 24 inch" in result.technical_spec_text


def test_spec_extractor_prefers_hardware_spec_table_over_service_and_deployment_noise() -> None:
    raw_text = """
    1 | Công kiểm tra, thay thế và cài đặt lại hệ thống camera (13 camera) | Gói | 1
    2 | Cáp mạng | Mét | 100
    3 | Dây điện | Mét | 100
    4 | Camera nhận dạng biển số phương tiện | Cái | 1
    2- Nút giao thông Võ Nguyên Giáp - Lê Thanh Nghị, Phường Quy Nhơn
    1 | Camera nhận dạng biển số phương tiện | Cái | 5
    2 | Dây thuê bao quang ống lỏng 2FO | Mét | 900
    Hạng mục số | Tên hàng hóa/dịch vụ liên quan | Thông số kỹ thuật và các tiêu chuẩn
    1 | Công Kiểm tra, thay thế và cài đặt lại hệ thống camera
    - Kiểm tra các thiết bị tại trung tâm điều hành: Máy chủ, Switch mạng, UPS, ...
    - Chạy thử toàn bộ hệ thống để đảm bảo hoạt động ổn định.
    2 | Công kiểm tra và cài đặt lại hệ thống camera
    - Kéo lại dây cáp mạng
    3 | Công kiểm tra, thay thế và cài đặt lại hệ thống camera
    - Thay thế thiết bị bắn tốc độ, cấu hình tham số radar.
    4 | Công kiểm tra và cài đặt lại camera chụp biển số
    * Cài đặt lại vùng cấu hình nhận dạng biển
    5 | Cáp mạng | - Chuẩn cáp: Category 6A
    - Cấu trúc: F/UTP (có lớp bọc chống nhiễu tổng)
    6 | Dây điện 2x1.5 - 300/500V | - Cấu trúc: 2 lõi, mỗi lõi 7 sợi đồng bện
    - Tiêu chuẩn: TCVN 6610-4/IEC 60227-4 và TCVN 6612/IEC 60228
    7 | Dây thuê bao quang ống lỏng 2FO | - Số sợi quang: 2
    - Bán kính uốn cong nhỏ nhất (mm):
    Khi lắp đặt: 10D; Sau khi lắp đặt: 20D
    8 | Camera nhận dạng biển số phương tiện | - Công nghệ xử lý hình ảnh: Tích hợp trên thiết bị
    - Hình ảnh: Độ phân giải 5MP; Tốc độ khung hình: 30 fps
    13 | Switch 8 cổng | - 8 cổng 10/100/1000 PoE+ ports with 67W power budget
    - Khả năng chuyển mạch: 20 Gbps
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert result.technical_spec_text.startswith("5 | Cáp mạng | - Chuẩn cáp: Category 6A")
    assert "6 | Dây điện 2x1.5 - 300/500V | - Cấu trúc: 2 lõi, mỗi lõi 7 sợi đồng bện" in result.technical_spec_text
    assert "7 | Dây thuê bao quang ống lỏng 2FO | - Số sợi quang: 2" in result.technical_spec_text
    assert "8 | Camera nhận dạng biển số phương tiện | - Công nghệ xử lý hình ảnh: Tích hợp trên thiết bị" in result.technical_spec_text
    assert "13 | Switch 8 cổng | - 8 cổng 10/100/1000 PoE+ ports with 67W power budget" in result.technical_spec_text
    assert "1 | Công Kiểm tra, thay thế và cài đặt lại hệ thống camera" not in result.technical_spec_text
    assert "2 | Công kiểm tra và cài đặt lại hệ thống camera" not in result.technical_spec_text
    assert "3 | Công kiểm tra, thay thế và cài đặt lại hệ thống camera" not in result.technical_spec_text
    assert "4 | Công kiểm tra và cài đặt lại camera chụp biển số" not in result.technical_spec_text
    assert "2- Nút giao thông Võ Nguyên Giáp - Lê Thanh Nghị" not in result.technical_spec_text


def test_spec_extractor_merges_summary_item_rows_with_roman_outline_detail_blocks() -> None:
    raw_text = """
    STT Ten vat tu thiet bi, quy cach Don vi Khoi luong
    I Vat tu thiet bi
    1 Case may tinh dong bo May 20
    2 Chuot, ban phim Bo 20
    3 Man hinh Tivi Cai 20
    4 Day HDMI Chiec 32
    5 Cap chuyen doi VGA sang HDMI Chiec 13
    6 Bo gop man hinh HDMI 1-3 Chiec 26
    7 Gia treo Tivi Chiec 20
    8 O cam 04 lo 3 chau Chiec 44
    9 Cap mang CAT6 m 570
    10 Hat mang RJ45 cai 126
    II Nhan cong, cai dat, hieu chinh
    11 Lap dat cai dat bo may tinh Bo 20
    12 Lap dat tivi, kem gia treo Cai 20
    16 Cai dat, khai bao phan mem chia se camera TBA 20
    Bang thong so ky thuat:
    TT Hang muc yeu cau Yeu cau ky thuat toi thieu hoac tuong duong
    I. Case may tinh dong bo
    A CPU + Chip xu ly: Intel Core i5 (Alder Lake)
    + Toc do CPU: 3.0 Ghz
    H Phu kien
    a Chuot, ban phim khong day
    I He dieu hanh Windows 11 Pro
    II Man hinh Tivi 50 inch
    4 Tong quan Do phan giai: 4K (3840 x 2160)
    11 Ket noi HDMI: 3
    III. Day HDMI 2.0 dai 30m
    Do phan giai ho tro: 4K UHD (3840x2160)@60Hz.
    IX. Hat mang RJ45 Hat mang RJ45 lam tu nhua trong deo.
    Chan tiep xuc tu dong nguyen chat, dau noi ma vang 24K.
    1.3. Cac yeu cau khac
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "1 Case may tinh dong bo May 20" in result.technical_spec_text
    assert "Toc do CPU: 3.0 Ghz" in result.technical_spec_text
    assert "2 Chuot, ban phim Bo 20" in result.technical_spec_text
    assert "3 Man hinh Tivi Cai 20" in result.technical_spec_text
    assert "Tong quan Do phan giai: 4K (3840 x 2160)" in result.technical_spec_text
    assert "10 Hat mang RJ45 cai 126" in result.technical_spec_text
    assert "Hat mang RJ45 lam tu nhua trong deo." in result.technical_spec_text
    assert "11 Lap dat cai dat bo may tinh Bo 20" not in result.technical_spec_text
    assert "16 Cai dat, khai bao phan mem chia se camera TBA 20" not in result.technical_spec_text
    assert "1.3. Cac yeu cau khac" not in result.technical_spec_text


def test_spec_extractor_prefers_specific_technical_section_over_false_24_awg_header() -> None:
    raw_text = """
    Muc 2. Yeu cau ve ky thuat:
    1. Yeu cau chung:
    - Hang hoa moi 100%.
    2. Yeu cau ky thuat cu the:
    STT Ten hang hoa Yeu cau ve ky thuat toi thieu DVT So luong
    7 Cap mang CAT5 Thung 9
    - Cap dong, loai 5e, 4 cap, U/UTP, dinh muc CM,
    24 AWG, 305 m, mau trang
    8 Cap mang CAT6 Thung 2
    - Cap dong, loai 6, 4 doi, UTP, dinh muc CM, 23
    AWG, 305 m RIB, mau xanh
    9 Dau mang RJ45 Cat5 Tui 1
    - Bo phich cam mo-dun, 8P/8C
    Ghi chu:
    - Nha thau co the chao hang hoa tuong duong.
    Muc 3. Cac yeu cau khac
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert not result.technical_spec_text.startswith("24 AWG")
    assert "Yeu cau chung" not in result.technical_spec_text
    assert "Ghi chu:" not in result.technical_spec_text
    assert "Nha thau co the chao hang hoa tuong duong" not in result.technical_spec_text
    assert "24 AWG, 305 m, mau trang" in result.technical_spec_text
    assert "8 Cap mang CAT6 Thung 2" in result.technical_spec_text
    assert "9 Dau mang RJ45 Cat5 Tui 1" in result.technical_spec_text


def test_spec_extractor_merges_multiline_numbered_item_headers_from_ocr_table() -> None:
    raw_text = """
    Muc 2. Yeu cau ky thuat cu the:
    1
    Tu be phoi quang
    ngoai troi ODF
    96FO day du phu
    kien
    Cai 1
    - Kich thuoc: 1035 x 560 x 310 mm
    2 Dau mang RJ45
    Cat5 Tui 1
    - Bo phich cam mo-dun, 8P/8C
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "1 Tu be phoi quang ngoai troi ODF 96FO day du phu kien Cai 1" in result.technical_spec_text
    assert "2 Dau mang RJ45 Cat5 Tui 1" in result.technical_spec_text
    assert "- Kich thuoc: 1035 x 560 x 310 mm" in result.technical_spec_text


def test_spec_extractor_preserves_wrapped_specs_and_repeated_values_per_item_block() -> None:
    raw_text = """
    Muc 2. Yeu cau ky thuat cu the:
    2 Dau ghi hinh IP 32
    kenh Chiec 2
    - Dau vao video IP: 32 kenh
    - Bang thong vao: 256 Mbps
    - Dau ra VGA: 1 kenh, 1920 x 1080/60Hz
    - Dau ra am thanh: 1 kenh, RCA (Tuyen tinh, 1
    KΩ)
    - Am thanh hai chieu: 1 kenh, RCA
    3 O cung camera 6TB Chiec 4
    - Dungluong: 6 Tb
    - Kich thuoc: 3,5 inch
    4 Thiet bi chuyen
    mach cho camera Chiec 5
    - Cong: 24 cong PoE+ 10/100/1000 Mbps voi
    cong suat 195W; 4 x Gigabit SFP
    - Nhom cong/tong hop lien ket: Ho tro Giao thuc
    kiem soat tong hop lien ket IEEE 802.3ad
    (LACP); Toi da 8 nhom; Toi da 8 cong cho moi
    nhom voi 16 cong ung vien
    8 Cap mang CAT6 Thung 2
    - Cap dong, loai 6, 4 doi, UTP, dinh muc CM, 23
    AWG, 305 m RIB, mau xanh
    1 Tu be phoi quang ngoai troi ODF
    96FO day du phu
    kien Cai 1
    - Dung luong 96FO
    - Buoc song: 1310nm, 1550nm
    3 ODF 8 tai phong tu rack tang 2 nha C5 Bo 1
    - 4 x Fiber optic connector, SC duplex SM
    - 4 x Fiber Pigtail SC-SC 0.9mm OS2, 2M
    - 1 x Khay han quang 24 FO Splice Tray kit
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert "2 Dau ghi hinh IP 32 kenh Chiec 2" in result.technical_spec_text
    assert "- Dau vao video IP: 32 kenh" in result.technical_spec_text
    assert "- Dau ra VGA: 1 kenh, 1920 x 1080/60Hz" in result.technical_spec_text
    assert "- Dau ra am thanh: 1 kenh, RCA (Tuyen tinh, 1 KΩ)" in result.technical_spec_text
    assert "- Am thanh hai chieu: 1 kenh, RCA" in result.technical_spec_text
    assert "- Dungluong: 6 Tb" in result.technical_spec_text
    assert "4 Thiet bi chuyen mach cho camera Chiec 5" in result.technical_spec_text
    assert "- Cong: 24 cong PoE+ 10/100/1000 Mbps voi cong suat 195W; 4 x Gigabit SFP" in result.technical_spec_text
    assert "IEEE 802.3ad (LACP); Toi da 8 nhom; Toi da 8 cong cho moi nhom voi 16 cong ung vien" in result.technical_spec_text
    assert "- Cap dong, loai 6, 4 doi, UTP, dinh muc CM, 23 AWG, 305 m RIB, mau xanh" in result.technical_spec_text
    assert "1 Tu be phoi quang ngoai troi ODF 96FO day du phu kien Cai 1" in result.technical_spec_text
    assert "- Dung luong 96FO" in result.technical_spec_text
    assert "- Buoc song: 1310nm, 1550nm" in result.technical_spec_text
    assert "- 4 x Fiber optic connector, SC duplex SM" in result.technical_spec_text
    assert "- 4 x Fiber Pigtail SC-SC 0.9mm OS2, 2M" in result.technical_spec_text
    assert "- 1 x Khay han quang 24 FO Splice Tray kit" in result.technical_spec_text


def test_spec_extractor_treats_laptop_text_as_computer_even_with_display_and_ssd_specs() -> None:
    raw_text = """
    1 May tinh xach tay loai 1
    - Bo xu ly: 10 cores
    - Man hinh 15.6 inch FHD
    - Bo nho trong 16GB DDR5
    - O cung 512GB SSD
    """.strip()

    result = TechnicalSpecExtractor().extract(raw_text)

    assert result.product_type == "Computer"


def test_spec_extractor_infers_printer_scanner_and_photocopier_from_vietnamese_labels() -> None:
    printer = TechnicalSpecExtractor().extract(
        """
        May in den trang
        - Toc do in 40 trang/phut
        - Kho giay A4
        """.strip()
    )
    scanner = TechnicalSpecExtractor().extract(
        """
        May Scan tai lieu
        - Toc do quet 40 ppm
        - Kho giay A4
        """.strip()
    )
    photocopier = TechnicalSpecExtractor().extract(
        """
        May photocopy
        - Toc do copy 30 trang/phut
        - Kho giay A3
        """.strip()
    )

    assert printer.product_type == "Printer"
    assert scanner.product_type == "Scanner"
    assert photocopier.product_type == "Photocopier"
