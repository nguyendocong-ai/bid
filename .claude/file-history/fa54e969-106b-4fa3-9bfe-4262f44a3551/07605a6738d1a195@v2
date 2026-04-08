# Kế hoạch: Chạy hết 9 file test còn lại (02–11)

## Context

### Trạng thái hiện tại (17/03/2026)
- ✅ **Đã chạy PASS**: `00_auth_middleware.md` (38 PASS / 1 SKIP) và `01_shared_components.md` (44 PASS / 5 SKIP / 0 FAIL)
- ✅ Frontend v2: 41 routes, UI 95% match wireframe, toàn bộ chạy với mock data
- ✅ Backend chưa có → tiếp tục hoàn thiện UI với mock data
- ❌ **Chưa chạy**: 9 file test còn lại (02–11), ước tính ~511 test cases

### Mục tiêu
Chạy và fix toàn bộ 9 file test còn lại để xác nhận UI/UX hoạt động đúng 100% trước khi kết nối backend thật.

---

## Chiến lược chạy song song (3 batch)

### Batch 1 — 3 agent song song (Admin full coverage)
| Agent | Files | Est. TC |
|-------|-------|---------|
| Agent A1 | `02_admin_layout_dashboard.md` + `03_admin_quan_ly_nguoi_dung.md` | 97 TC |
| Agent A2 | `04_admin_lop_truong.md` + `05_admin_diem_danh_thu_vien.md` | ~76 TC |
| Agent A3 | `06_admin_thi_baocao_hethong.md` | ~50 TC |

### Batch 2 — 3 agent song song (GV + HS)
| Agent | Files | Est. TC |
|-------|-------|---------|
| Agent B1 | `07_giaovien_layout_dashboard_diem_danh.md` | 63 TC |
| Agent B2 | `08_giaovien_noidung_baitap_thi_ketqua_thaoLuan_thuvien.md` | ~70 TC |
| Agent B3 | `09_hocsinh_layout_home_hoctap_baitap.md` + `10_hocsinh_thi_ketqua_thaoLuan_thuvien_diemdanh_hoso.md` | ~125 TC |

### Batch 3 — 1 agent (E2E cross-role, cần kết quả batch 1+2 làm context)
| Agent | Files | Est. TC |
|-------|-------|---------|
| Agent C1 | `11_e2e_cross_role_flows.md` | 78 TC |

---

## Pattern cho mỗi agent (đồng nhất với scripts đã làm)

Mỗi agent sẽ:
1. Đọc file test spec (`.md`)
2. Khám phá code component/page liên quan trong `frontend/src/`
3. Viết script `.mjs` vào `docs/test_v2/scripts/run_[scope]_tests.mjs`
4. Chạy: `node docs/test_v2/scripts/run_[scope]_tests.mjs`
5. Fix tất cả FAIL bằng cách sửa code trong `frontend/src/`
6. Chạy lại để confirm 0 FAIL
7. Cập nhật kết quả vào file `.md` tương ứng

---

## Files tham chiếu quan trọng

| Mục đích | Path |
|----------|------|
| Script mẫu đã có | `docs/test_v2/scripts/run_auth_tests.mjs` |
| Script mẫu 2 | `docs/test_v2/scripts/run_component_tests.mjs` |
| Test spec Admin layout | `docs/test_v2/02_admin_layout_dashboard.md` |
| Test spec Admin CRUD | `docs/test_v2/03_admin_quan_ly_nguoi_dung.md` |
| Test spec Admin lớp | `docs/test_v2/04_admin_lop_truong.md` |
| Test spec Admin điểm danh/TV | `docs/test_v2/05_admin_diem_danh_thu_vien.md` |
| Test spec Admin thi/báo cáo | `docs/test_v2/06_admin_thi_baocao_hethong.md` |
| Test spec GV | `docs/test_v2/07_giaovien_layout_dashboard_diem_danh.md` |
| Test spec GV nội dung | `docs/test_v2/08_giaovien_noidung_baitap_thi_ketqua_thaoLuan_thuvien.md` |
| Test spec HS | `docs/test_v2/09_hocsinh_layout_home_hoctap_baitap.md` |
| Test spec HS thi/kết quả | `docs/test_v2/10_hocsinh_thi_ketqua_thaoLuan_thuvien_diemdanh_hoso.md` |
| Test spec E2E | `docs/test_v2/11_e2e_cross_role_flows.md` |
| Routes frontend | `frontend/src/app/` |
| Mock API | `frontend/src/lib/mock/api.ts` |
| Base URL server | `http://0.0.0.0:3000` |

---

## Định nghĩa Done

- Tất cả 9 file test đã có kết quả chạy thực tế
- FAIL = 0 (hoặc ghi rõ lý do không fixable)
- SKIP ≤ 15% (do mock data limitation — chấp nhận được)
- Mỗi file `.md` được cập nhật với kết quả chạy + timestamp

---

## Verification

```bash
# Kiểm tra tất cả scripts đã tạo
ls /home/qv/projects/qh/docs/test_v2/scripts/

# Xem tổng kết nhanh
grep "TỔNG KẾT" /home/qv/projects/qh/docs/test_v2/*.md

# Đảm bảo server vẫn chạy
curl -s http://0.0.0.0:3000/login -o /dev/null -w "%{http_code}"
```

Kết quả mong đợi: PASS ≥ 90%, FAIL = 0 trên tổng ~593 test cases.
