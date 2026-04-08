# Plan: Fix và cập nhật docs — Hot Reload trong `frontend-dev` Docker

## Context

User hỏi `frontend-dev` đang dùng hot reload gì, lấy ví dụ Vite cần config thêm `server.hmr` riêng.
Khi review lại docs hiện tại trong `PHASE-00_shared_components.md`, phát hiện **3 lỗi thiếu sót** khiến hot reload sẽ không hoạt động đúng khi implement thực tế:

1. `CMD ["npm", "run", "dev"]` — thiếu `--hostname 0.0.0.0`, Next.js sẽ bind vào `127.0.0.1` bên trong container → browser trên host **không kết nối được**
2. Thiếu `WATCHPACK_POLLING=true` trong `docker-compose.dev.yml` → file thay đổi trên host có thể **không được detect** (nhất là macOS/Windows Docker Desktop)
3. Docs mô tả sai: "hot-reload qua volume mount" — volume mount chỉ cho container _thấy_ file, không phải cơ chế hot reload

---

## Cơ chế hoạt động thực tế (cần ghi vào docs)

```
Host filesystem
    │  (chỉnh sửa file .tsx)
    │
    ▼
Volume mount ./:/app
    │  (container thấy file mới)
    │
    ▼
WATCHPACK_POLLING=true (polling ~1s)
    │  (Next.js/Turbopack detect thay đổi)
    │
    ▼
HMR WebSocket ws://localhost:3000/_next/webpack-hmr
    │  (browser nhận thông báo)
    │
    ▼
Browser hot-swap module (không reload trang)
```

### So sánh với Vite:
| | **Next.js Turbopack** | **Vite** |
|---|---|---|
| HMR port | Cùng với dev server (3000) | Riêng (default 24678) |
| HMR config | Không cần config thêm | Cần `server.hmr.port` + `server.hmr.host` |
| File watching | `WATCHPACK_POLLING=true` | `CHOKIDAR_USEPOLLING=true` |
| Host binding | `--hostname 0.0.0.0` | `--host 0.0.0.0` |

---

## Các thay đổi cần thực hiện trong docs

**File duy nhất cần sửa:** `docs/frontend_implement/PHASE-00_shared_components.md`

### Fix 1 — Task I-6-2: Dockerfile.dev (CMD)

**Cũ:**
```
CMD ["npm", "run", "dev"]         ← next dev --turbopack
```

**Mới:**
```
CMD ["npm", "run", "dev"]         ← next dev --turbopack --hostname 0.0.0.0
```
Và thêm ghi chú:
> `--hostname 0.0.0.0` là **bắt buộc** — không có flag này, `next dev` chỉ bind vào `127.0.0.1` bên trong container, browser trên host không thể kết nối (kể cả HMR WebSocket).

*(Thực tế script `"dev": "next dev --turbopack --hostname 0.0.0.0"` sẽ được define trong `package.json`. CMD trong Dockerfile chỉ gọi `npm run dev`.)*

### Fix 2 — Task I-6-4: docker-compose.dev.yml (thêm environment)

Thêm vào service `frontend-dev`:
```yaml
    environment:
      - WATCHPACK_POLLING=true      # polling thay vì inotify — cần thiết với Docker volume
      - NODE_ENV=development
      - NEXT_TELEMETRY_DISABLED=1
```

### Fix 3 — Thêm section giải thích "Cơ chế Hot Reload"

Thêm mục mới **ngay đầu Task I-6**, trước bảng quy ước đặt tên, nội dung:
- Sơ đồ luồng (Volume mount → Polling → HMR WebSocket → Browser)
- Giải thích WATCHPACK_POLLING và `--hostname 0.0.0.0`
- Bảng so sánh Next.js Turbopack vs Vite để làm rõ câu hỏi của user
- Lưu ý: HMR của Next.js chạy trên **cùng port 3000**, không cần mở thêm port như Vite

### Fix 4 — Cheat sheet (cuối Task I-6)

Thêm 2 dòng troubleshoot:
| Tình huống | Lệnh/Fix |
|---|---|
| HMR không kết nối được (WebSocket error) | Kiểm tra `--hostname 0.0.0.0` trong `package.json dev` script |
| File thay đổi không detect (không reload) | Kiểm tra `WATCHPACK_POLLING=true` trong `docker-compose.dev.yml` |

---

## Không thay đổi

- `00_INDEX.md` — không cần sửa
- Các PHASE-01 đến PHASE-08 — không liên quan
- Bất kỳ file nào ngoài `PHASE-00_shared_components.md`

---

## Verify

Sau khi implement (không trong scope của plan này vì frontend/ còn rỗng), kiểm tra:
1. `docker exec frontend-dev cat /app/package.json | grep '"dev"'` → thấy `--hostname 0.0.0.0`
2. `docker exec frontend-dev env | grep WATCHPACK` → thấy `WATCHPACK_POLLING=true`
3. Browser mở `http://localhost:3000`, DevTools → Network → WS → thấy connection `/_next/webpack-hmr`
4. Sửa bất kỳ `.tsx` file → browser hot-swap không reload trang
