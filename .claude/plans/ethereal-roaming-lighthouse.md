# Kế Hoạch Viết Proposal VMSx — Chào Bán Khách Hàng Doanh Nghiệp

## Context

**Đối tượng**: Khách hàng doanh nghiệp (C-level, IT Director, Security Manager)
**Mục tiêu**: Pitch/chào bán — nổi bật USP, demo value, so sánh cạnh tranh
**Ngôn ngữ**: Tiếng Việt
**Hệ thống**: VMSx — VMS Core Pipeline, GPU-accelerated video analytics dựa trên NVIDIA DeepStream 7.1

---

## Cấu Trúc Proposal (12 mục)

### 1. Trang bìa
- Tên sản phẩm: **VMSx — Hệ thống Phân tích Video Thông minh**
- Tagline: *"Biến mỗi camera thành một trợ lý an ninh thông minh"*
- Tên công ty, ngày, phiên bản tài liệu

### 2. Tóm tắt điều hành (Executive Summary — 1 trang)
- **Vấn đề**: Hệ thống camera truyền thống chỉ ghi hình — không phát hiện, không cảnh báo, không nhận diện
- **Giải pháp**: VMSx xử lý AI real-time trên toàn bộ luồng camera, không cần thay thế hạ tầng cũ
- **Lợi ích**: Tự động hóa giám sát, cảnh báo tức thời, giảm chi phí nhân sự bảo vệ
- **CTA**: Đề xuất chạy thử nghiệm (POC) miễn phí trong 30 ngày

### 3. Vấn đề & Thách thức (Problem Statement)
- Camera truyền thống: chỉ ghi, xem lại sau sự cố → **reactive, không proactive**
- Nhân sự giám sát: mệt mỏi, bỏ sót sự kiện, chi phí cao
- VMS thông thường: không có AI native, thêm AI sau thì chậm, rời rạc
- Scale khó: thêm camera = thêm máy chủ riêng biệt → chi phí phần cứng tăng vọt

### 4. Giải Pháp: VMSx Video Analytics Platform
#### 4.1 Kiến trúc tổng quan (có sơ đồ ASCII)
```
Camera (RTSP) → [VMSx Core — GPU]
                      ↓ 1 lần decode, nhiều AI song song
            ┌─────────────────────────────┐
            │ Nhánh 1: Phát hiện đối tượng│ → RTSP stream
            │ Nhánh 2: Nhận diện khuôn mặt│ → RTSP stream
            │ Nhánh 3: Nhận diện biển số  │ → RTSP stream
            └─────────────────────────────┘
                      ↓
              REST API → Hệ thống backend
```
#### 4.2 Điểm khác biệt cốt lõi (USP)
- **Xử lý song song, không redundant**: 1 lần decode → nhiều AI chạy cùng lúc (Multi-Branch Tee)
- **Quản lý camera real-time**: thêm/xoá không cần restart hệ thống
- **Pluggable AI**: dễ bổ sung module mới (fire, helmet, crowd,...)
- **Dual deployment**: chạy trên datacenter GPU hoặc edge device (Jetson)

### 5. Tính Năng & Khả Năng AI
| Tính năng | Công nghệ | Ứng dụng |
|-----------|-----------|----------|
| Phát hiện đối tượng | SCRFD 2.5G | Phát hiện người, phương tiện |
| Nhận diện khuôn mặt | ArcFace ResNet-100 | Chấm công, kiểm soát vào ra |
| Nhận diện biển số | YOLOv8 + OCR | Bãi giữ xe, kiểm soát phương tiện |
| Phát hiện cháy/khói | Multi-class model | An toàn khu công nghiệp |
| Giám sát vùng | ROI-based alerts | Cảnh báo xâm nhập khu cấm |
| Tracking đa camera | NvDCF Tracker | Theo dõi hành trình đối tượng |

### 6. Hiệu Năng & Khả Năng Mở Rộng
| Cấu hình | Số camera | Độ phân giải | GPU |
|----------|-----------|--------------|-----|
| Entry | 4 cameras | 1080p | T4 8GB |
| Standard | 8 cameras | 1080p | T4 16GB |
| Enterprise | 16+ cameras | 1080p | A100 |
| Edge | 2-4 cameras | 720p | Jetson Orin |

- Latency: <30ms per frame
- Zero-copy GPU memory sharing
- Hardware H.264 encoding

### 7. Tích Hợp & Triển Khai
- **Input**: Mọi camera RTSP/ONVIF tiêu chuẩn → không cần đổi camera
- **Output**: RTSP streams → kết nối với VMS frontend/NVR hiện có
- **API**: REST API chuẩn → tích hợp với hệ thống quản lý tòa nhà, ERP, HR
- **Deployment**: Docker container → triển khai nhanh, không phụ thuộc OS

### 8. So Sánh Cạnh Tranh
| Tiêu chí | VMSx | VMS truyền thống | Custom AI script |
|----------|------|-----------------|-----------------|
| AI native | ✅ | ❌ | ✅ |
| Multi-camera GPU | ✅ | ❌ | ❌ |
| Runtime management | ✅ | ⚠️ | ❌ |
| Production-ready | ✅ | ✅ | ❌ |
| Dễ mở rộng AI | ✅ | ❌ | ⚠️ |
| Edge deployment | ✅ | ❌ | ⚠️ |

### 9. Use Cases Thực Tế
- **Tòa nhà văn phòng**: nhận diện nhân viên + cảnh báo người lạ
- **Khu công nghiệp**: phát hiện cháy/khói, giám sát khu vực nguy hiểm
- **Bãi đỗ xe**: nhận diện biển số tự động, mở cổng không cần thẻ
- **Trung tâm thương mại**: đếm lượng khách, phân tích hành vi mua sắm
- **Tòa nhà chính phủ**: blacklist matching, kiểm soát ra vào nghiêm ngặt

### 10. Yêu Cầu Hạ Tầng
| Thành phần | Tối thiểu | Khuyến nghị |
|-----------|-----------|-------------|
| Server GPU | T4 8GB | A100 40GB |
| RAM hệ thống | 16GB | 32GB |
| Lưu trữ | 50GB SSD | 500GB NVMe |
| Mạng | 100Mbps | Gigabit |
| OS | Ubuntu 22.04 | Ubuntu 22.04 |

### 11. Lộ Trình Triển Khai (Roadmap)
```
Tuần 1-2:  Setup hạ tầng + kết nối camera thử nghiệm
Tuần 3-4:  Cấu hình AI branches theo yêu cầu
Tháng 2:   Tích hợp API với hệ thống backend
Tháng 3:   Fine-tune, tối ưu, đào tạo nhân sự vận hành
Tháng 4+:  Scale lên toàn bộ hệ thống camera
```

### 12. Kết Luận & Bước Tiếp Theo
- Tóm tắt giá trị: tiết kiệm nhân sự, phát hiện chủ động, không đổi hạ tầng camera
- Đề xuất: **POC 30 ngày** — kết nối 2-4 camera, demo detection + face recognition
- Thông tin liên hệ, điều khoản thử nghiệm

---

## Ghi Chú Viết
- **Tone**: Chuyên nghiệp nhưng dễ hiểu — không quá kỹ thuật
- **Nhấn mạnh**: ROI, tiết kiệm chi phí nhân sự, phát hiện chủ động vs bị động
- **Tránh**: thuật ngữ kỹ thuật sâu (GStreamer, CUDA, tee pipeline) ở phần đầu
- **Thêm**: screenshots/mockup giao diện, video demo nếu có
- **Độ dài**: 6-8 trang A4

## Files Tham Khảo Khi Viết Proposal
- `CLAUDE.md` — tổng quan API, deployment commands
- `apps/` — danh sách AI processors
- `src/api/` — REST API endpoints
- `configs/` — cấu hình pipeline mẫu
