# Plan: Thay thế nmap port scan bằng ONVIF WS-Discovery + nmap kết hợp

## Context

Hệ thống hiện tại dùng nmap để scan port (554, 8554, 5554...) rồi mới probe RTSP.
Vấn đề:
- nmap phải quét từng IP × từng port → chậm (~3 phút cho /24)
- Nhiều camera Hikvision/Dahua hỗ trợ ONVIF WS-Discovery: tự broadcast vị trí của mình qua UDP multicast
- ONVIF còn trả về RTSP URL trực tiếp qua SOAP → bỏ qua bước brute-force route

## Mục tiêu

1. Thêm **ONVIF WS-Discovery** làm layer đầu tiên (nhanh ~2-3 giây, không cần biết IP trước)
2. Từ ONVIF → lấy thẳng RTSP URL + brand + model (không cần probe routes)
3. nmap vẫn chạy song song → bắt các camera không hỗ trợ ONVIF
4. Merge kết quả, dedup theo IP:port
5. Kết quả: nhiều thiết bị hơn + nhanh hơn đáng kể

## So sánh ONVIF vs nmap

| | ONVIF WS-Discovery | nmap |
|---|---|---|
| Cách hoạt động | UDP multicast 239.255.255.250:3702 → camera tự trả lời | TCP connect từng IP:port |
| Tốc độ | ~2-5 giây | ~1-5 phút |
| Cần biết IP trước? | Không | Có |
| Cho RTSP URL? | Có (qua SOAP GetStreamUri) | Không |
| Bắt được tất cả camera? | Không (chỉ camera có ONVIF) | Gần như tất cả |
| Cần credentials? | Không (WS-Discovery) / Có (GetStreamUri) | Không |

**→ Dùng cả hai song song, lấy union của kết quả**

## Kiến trúc mới

```
Discovery Layer (chạy song song):
  ├── ONVIF WS-Discovery (UDP 3702)    → camera list + XAddr (SOAP endpoint)
  └── nmap port scan (TCP 554,8554...) → (ip, port) list

                    ↓ merge + dedup

Enrichment Layer (song song, mỗi camera):
  ├── Camera có ONVIF XAddr:
  │     → ONVIF GetDeviceInformation → brand, model
  │     → ONVIF GetProfiles + GetStreamUri → RTSP URL trực tiếp
  │     (nếu cần auth: thử credentials, hoặc để user nhập)
  └── Camera không có ONVIF:
        → probe RTSP routes như hiện tại (30+ routes)

                    ↓

Export JSON (ip, port, brand, model, rtsp_urls, auth_type, credentials)
```

## Chi tiết kỹ thuật ONVIF WS-Discovery

### Bước 1: Gửi UDP multicast Probe
```python
# Gửi WS-Discovery Probe đến 239.255.255.250:3702
# Dùng raw UDP socket, không cần thư viện ONVIF
PROBE_MSG = """<?xml version="1.0" encoding="utf-8"?>
<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
            xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
            xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
            xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
  <e:Header>
    <w:MessageID>uuid:{uuid}</w:MessageID>
    <w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
    <w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>
  </e:Header>
  <e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body>
</e:Envelope>"""
# Listen 3-5 giây cho responses
```

### Bước 2: Parse ProbeMatch responses
Mỗi camera trả về XAddrs (endpoint URL), scopes (brand/model hints):
```
XAddr: http://192.168.6.211/onvif/device_service
Scopes: onvif://www.onvif.org/name/K4256
        onvif://www.onvif.org/hardware/DS-2CD2043G2-I
```

### Bước 3: ONVIF SOAP GetStreamUri (nếu có XAddr)
```python
# POST to http://ip/onvif/media_service
# GetProfiles → lấy profile token
# GetStreamUri(profile_token) → rtsp://ip/Streaming/Channels/101
```
Nếu camera yêu cầu auth ONVIF (WS-Security) → thử credentials hoặc để pending.

## File thay đổi

### 1. Tạo mới: `onvif_discovery.py`
- `ws_discover(timeout=5)` → async, gửi UDP multicast, collect responses, trả về list camera
- `onvif_get_stream_uri(xaddr, username="", password="")` → SOAP call, trả về RTSP URL + device info
- Không dùng thư viện onvif-zeep (quá nặng) → raw XML/HTTP bằng `aiohttp` hoặc `urllib`

### 2. Sửa: `scanner.py` — hàm `_discover_ports()`
Thay đổi nhỏ: chạy ONVIF discovery song song với nmap, merge kết quả:
```python
async def _discover_ports(self):
    # Chạy song song
    onvif_task = asyncio.create_task(ws_discover())
    nmap_task  = asyncio.create_task(self._nmap_scan())

    onvif_cams, nmap_hosts = await asyncio.gather(onvif_task, nmap_task)

    # Camera có ONVIF → enrichment ngay từ XAddr
    # Camera chỉ có nmap → probe routes như cũ
    return merged_list
```

### 3. Sửa: `main.py` — endpoint `/api/scan`
- Nhận thêm field `use_onvif: bool = True` trong request body
- Pass xuống scanner

### 4. Sửa: `static/index.html`
- Thêm checkbox "ONVIF Discovery" (checked mặc định)
- Hiển thị badge "ONVIF" trên camera card nếu tìm được qua ONVIF
- Show model name từ ONVIF (hiện tại luôn là "Unknown")

## Dependencies mới

Không cần thêm package nào — dùng:
- `socket` (UDP multicast) — có sẵn
- `asyncio` — có sẵn
- `xml.etree.ElementTree` — có sẵn
- `urllib.request` hoặc `aiohttp` cho SOAP — `aiohttp` cần install

Hoặc dùng `urllib` thuần để tránh thêm dependency.

## Không thay đổi

- Toàn bộ RTSP probe logic (30+ routes, digest/basic auth) → giữ nguyên
- API endpoints → giữ nguyên
- UI layout → chỉ thêm checkbox + badge nhỏ
- Export JSON format → thêm field `onvif_xaddr`, `onvif_model`

## Verification

1. Chạy scanner với subnet `192.168.6.0/24`
2. Kiểm tra ONVIF tìm được ≥ camera mà nmap tìm được (đặc biệt .211 Hikvision)
3. Kiểm tra camera tìm qua ONVIF có `model` và `rtsp_urls` populated
4. Export JSON: field `discovery_method` = "onvif" hoặc "nmap"
5. So sánh thời gian: ONVIF discovery phải xong trong < 10 giây
