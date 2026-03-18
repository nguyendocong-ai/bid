from __future__ import annotations

from src.ai.spec_extractor import TechnicalSpecExtractor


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
    assert "11 Cham cong khuon\nmat" in result.technical_spec_text
    assert "12 Tu Ky thuat trung\ntam Tu rack 19 inches 42UD800" in result.technical_spec_text
    assert "14 ODF trung tam Lap dat, han noi ODF cap soi quang, loai ODF\n48FO" in result.technical_spec_text
    assert "15 ODF nhanh Lap dat, han noi ODF cap soi quang, loai ODF\n8FO" in result.technical_spec_text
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
