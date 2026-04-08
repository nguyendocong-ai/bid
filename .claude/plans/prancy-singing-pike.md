# Brainstorm & Kiến trúc: 3.1 Sơ đồ Kiến trúc Tổng thể — Post-Event Pipeline

## Context

Hệ thống VMS đã có AI inference pipeline hoàn chỉnh (DeepStream + RTX A4000) và RTSP
streaming (MediaMTX). Phần còn thiếu là toàn bộ **downstream của event output**:
Rule Engine, Notification, Storage, WebSocket Dashboard. Yêu cầu: thiết kế kiến trúc
toàn diện, tận dụng Redis đã có trong stack, đảm bảo non-functional requirements tốt
nhất có thể trong ràng buộc on-premise + budget chặt.

---

## Kết quả Brainstorm: So sánh cơ chế Pub/Sub

| Tiêu chí | Redis Pub/Sub | Redis Streams | Redis Lists | asyncio.Queue | PG LISTEN/NOTIFY |
|---|---|---|---|---|---|
| **Persistence** | ❌ Mất khi crash | ✅ AOF/RDB | ✅ AOF/RDB | ❌ In-memory | ⚠️ Session only |
| **Replay** | ❌ | ✅ Bất kỳ offset | ❌ | ❌ | ❌ |
| **Consumer Groups** | ❌ All-or-nothing | ✅ Native | ⚠️ Manual | ❌ | ❌ |
| **Acknowledgment** | ❌ Fire-and-forget | ✅ XACK + PEL | ⚠️ LREM | ❌ | ❌ |
| **Dead Letter** | ❌ | ✅ XAUTOCLAIM | ❌ Manual | ❌ | ❌ |
| **Backpressure** | ❌ Drop | ✅ MAXLEN | ✅ LLEN | ✅ maxsize | ❌ |
| **Burst Buffering** | ❌ Drop | ✅ Absorbs | ✅ | ⚠️ | ❌ |
| **Fan-out 1→N** | ✅ Native | ✅ Via groups | ❌ | ❌ | ✅ |
| **Multi-process** | ✅ | ✅ | ✅ | ❌ | ✅ |
| **Latency** | ⚡ <1ms | ⚡ ~1ms | ⚡ ~1ms | ⚡ <1ms | ⚠️ 5-10ms |
| **Crash behavior** | 💀 Lost | ✅ Recoverable | ✅ | 💀 | 💀 |

**Kết luận:** Redis Streams làm backbone chính. Redis Pub/Sub chỉ dùng cho hot-path
WebSocket (chấp nhận mất message nếu không có client kết nối — đây không phải lỗi).

---

## Kiến trúc Đề xuất: Hybrid Redis Streams + Pub/Sub

### Quyết định chính

| # | Quyết định | Lựa chọn | Lý do |
|---|---|---|---|
| 1 | Primary event bus | **Redis Streams** | At-least-once, replay, PEL, consumer groups |
| 2 | WebSocket hot path | **Redis Pub/Sub** (secondary) | Sub-ms latency, không cần persist cho dashboard live |
| 3 | Rule Engine placement | **TRƯỚC fan-out** (filter on raw stream) | Giảm ~95% volume downstream, thêm routing metadata |
| 4 | Rule Engine state | **Stateless workers** + Redis external state | Scale ngang, zero coordination |
| 5 | Delivery guarantee | **At-least-once** + idempotent consumers | Exactly-once quá tốn; idempotency đủ |
| 6 | Dedup | Redis `SET NX` với TTL per rule | Atomic, nhanh, cấu hình per event type/zone |
| 7 | Storage | **TimescaleDB** hypertable + continuous aggregates | Time-series optimized, auto partitioning |
| 8 | Redis persistence | **AOF appendfsync everysec** + RDB 5min | Mất tối đa 1s event khi crash |
| 9 | Channel topology | Shared stream + `camera_id` field | Đơn giản hơn per-camera streams, scale dễ |
| 10 | Snapshot storage | Local disk Phase 1-2 → MinIO Phase 3 | Budget; swap = đổi env var |

---

## Flow Architecture Toàn Diện

```
┌──────────────────────────────────────────────────────────────────────────┐
│  DEEPSTREAM PIPELINE  (đã có - production ready)                        │
│  20 IP Camera → RTSP → DeepStream → Detection: bbox, event_type,       │
│  confidence, object_id, camera_id, timestamp                            │
└────────────────────┬─────────────────────────────────────────────────────┘
                     │ GLib callback (C/Python probe)
                     ↓
┌──────────────────────────────────────────────────────────────────────────┐
│  EVENT BRIDGE SERVICE  (FastAPI async, mới xây)                         │
│  asyncio.Queue (maxsize=5000) — thread handoff GLib→asyncio             │
│  Async snapshot: JPEG encode → local disk (non-blocking)                │
│  Payload enrichment: server_ts, snapshot_url, seq_id, trace_id          │
│  XADD → vms:events:raw  (batch ≤10ms)                                  │
└────────────────────┬─────────────────────────────────────────────────────┘
                     │ Redis Stream: vms:events:raw  MAXLEN ~ 100,000
                     ↓ (Consumer Group "rule-engine")
┌──────────────────────────────────────────────────────────────────────────┐
│  RULE ENGINE SERVICE  (stateless, 1-3 workers, mới xây)                 │
│  1. Load rules từ PostgreSQL (cache Redis 30s)                          │
│  2. Evaluate: schedule, min_confidence, cooldown                        │
│  3. Dedup: SET NX dedup:{cam}:{zone}:{type}:{obj} EX cooldown_secs      │
│  4. Nếu match → enrich + XADD → vms:alerts:processed                   │
│     + PUBLISH → vms:alerts:hot  (hot path WS)                          │
│  5. XACK vms:events:raw                                                  │
└────────────────────┬─────────────────────────────────────────────────────┘
           ┌─────────┴──────────────────┐──────────────────┐
           │  Stream: vms:alerts:processed  MAXLEN ~ 50,000 │
           │  Consumer Groups độc lập                       │
     ┌─────┴──────┐    ┌──────────────┐    ┌───────────────┤
     ↓            ↓    ↓              ↓    ↓               ↓
  "storage"  "notifier"          "clip-recorder"    vms:alerts:hot
     │            │                   │            (Pub/Sub channel)
     ↓            ↓                   ↓                    ↓
PostgreSQL/  Notification         MediaMTX           WebSocket Server
TimescaleDB  Dispatcher           Clip Trigger       (FastAPI WS)
  XACK        Webhook/Email/Push   XACK               → tất cả WS clients
              Retry: Redis         RTSP segment        (JWT auth)
              SortedSet score=ts   save
              XACK
```

---

## Xử lý Non-Functional Requirements

### Reliability
| Điểm lỗi | Hành vi | Mitigation |
|---|---|---|
| Redis crash (Pub/Sub) | WS clients miss events | Chấp nhận — dashboard tự recover |
| Redis crash (Streams) | Events trong PEL, chưa XACK | AOF recovery, PEL tự động redeliver |
| Rule Engine crash | Messages ở PEL | XAUTOCLAIM sau idle_time → worker khác nhận |
| Notification crash | PEL giữ lại | XAUTOCLAIM redeliver tự động |
| Storage crash | PEL giữ lại + idempotency key | Unique index (camera_id, seq_id) tránh duplicate |
| DeepStream crash | Events lost từ GPU | Heartbeat monitor: Redis `SET hb:{cam} EX 15` → alert |

### Performance & Latency Budget (target <2s end-to-end)
```
DeepStream detection:         0 ms
GLib → asyncio.Queue:        <1 ms
Snapshot async capture:    50-200 ms (parallel, non-blocking)
XADD to Redis:              1-2 ms
Rule Engine eval:            2-5 ms
XADD alerts + PUBLISH:      1-2 ms
WebSocket push to client:   1-3 ms
─────────────────────────────────
Dashboard latency:       ~60-215 ms  ✅ Tốt hơn 2s rất nhiều

Webhook delivery:         50-500 ms
Email SMTP async:          1-30 s    ✅ Chấp nhận được
```

### Scalability (20 → 360 cameras)
- **Phase 1 → 2 (100 cameras):** Chỉ thêm Rule Engine workers vào consumer group, thêm Redis Sentinel, add TimescaleDB read replica. Không đổi topology.
- **Phase 2 → 3 (360 cameras):** Shard streams theo server (`vms:events:raw:srv1`, `:srv2`...) HOẶC Redis Cluster. Rule Engine horizontal scale hoàn toàn. Swap MinIO (env var).

### Deduplication Strategy
```
Key: dedup:{camera_id}:{zone_id}:{event_type}:{object_id}
TTL: rule.cooldown_secs (ví dụ 60s cho zone_intrusion)
Algorithm: SET NX EX → nil = đã có → suppress; OK = lần đầu → alert
Kết quả: 1 người qua zone 10 lần trong 60s = 1 alert
Ngoại lệ: face_recognized KHÔNG dedup by zone (khác camera = alert khác)
```

### Security
- WebSocket: JWT Bearer auth, validate trước khi subscribe
- Webhook outbound: HMAC-SHA256 signature header `X-VMS-Signature`
- Snapshot URLs: signed URL hoặc auth-gated endpoint
- Redis: bind localhost only, no external exposure

### Observability (Prometheus metrics)
```
vms_events_ingested_total{camera_id, event_type}
vms_events_suppressed_total{reason}        # dedup, rule_no_match, confidence_low
vms_alerts_produced_total{severity, event_type}
vms_notification_sent_total{channel, status}
vms_notification_retry_total{channel, attempt}
vms_stream_pending_count{stream, group}    # Redis PEL size
vms_rule_eval_latency_seconds
vms_e2e_latency_seconds                   # detection → WS push
```

---

## Redis Key/Stream Naming Conventions

```
Streams (persistent):
  vms:events:raw              ← mọi detection từ DeepStream (high volume)
  vms:alerts:processed        ← post-rule-engine alerts
  vms:dlq:rule-engine         ← dead letter nếu eval lỗi
  vms:dlq:notifier            ← dead letter nếu notify lỗi
  vms:dlq:storage             ← dead letter nếu DB write lỗi

Pub/Sub channels (fire-and-forget):
  vms:alerts:hot              ← mirror của alerts:processed, cho WebSocket
  vms:system:camera-status    ← camera online/offline

Keys (state):
  dedup:{cam}:{zone}:{type}:{obj}   TTL=cooldown_secs
  hb:{camera_id}                    TTL=15s
  rule-cache:all                    TTL=30s
  notify:ratelimit:{ch}:{recip}     TTL=60s

Sorted Sets (retry):
  vms:notify:retry    Score=next_retry_unix_ts, Value=notification_payload
```

---

## PostgreSQL/TimescaleDB Schema (tóm tắt)

```sql
-- Hypertable chính (partition by detection_ts, 1-day chunks)
CREATE TABLE alerts (
  alert_id UUID PRIMARY KEY,
  trace_id UUID NOT NULL,
  seq_id BIGINT NOT NULL,
  camera_id SMALLINT NOT NULL,
  event_type TEXT NOT NULL,
  object_id INTEGER,
  confidence REAL NOT NULL,
  bbox INT4[4],
  zone_id TEXT,
  rule_id INTEGER,
  severity TEXT NOT NULL,        -- CRITICAL/HIGH/MEDIUM/LOW
  attributes JSONB,
  snapshot_path TEXT,
  suppressed_count INTEGER DEFAULT 0,
  detection_ts TIMESTAMPTZ NOT NULL,
  stored_ts TIMESTAMPTZ DEFAULT NOW()
);
UNIQUE INDEX: (camera_id, seq_id)  ← idempotency

-- Notification delivery log
CREATE TABLE notification_deliveries (
  alert_id UUID, channel TEXT, status TEXT,
  attempt_count SMALLINT, http_status SMALLINT,
  sent_at TIMESTAMPTZ
);

-- Continuous aggregate: alerts_hourly (time_bucket 1h per camera/type/severity)
```

---

## Error Handling per Layer

| Layer | Chiến lược |
|---|---|
| DeepStream → Bridge | Catch all GLib exceptions, log, discard; asyncio.Queue full → drop + metric |
| Event Bridge → Redis | Redis down → buffer in asyncio.Queue (5000 cap) |
| Rule Engine | Exception → XACK + DLQ entry; DB cache stale → dùng cache cũ |
| Storage | 3 retry + backoff; unique constraint → silent XACK (duplicate) |
| Notifier | Webhook: backoff 5 attempts; 4xx → DLQ ngay; Email/Push → retry sorted set |
| WebSocket | Client disconnect → remove from set; auth fail → close 4008 |

### Retry backoff (exponential + full jitter)
```
Attempt 1: ngay lập tức
Attempt 2: 5–7 giây
Attempt 3: 30–50 giây
Attempt 4: 5–7 phút
Attempt 5: 30–40 phút
→ DLQ
```

---

## Tác động đến Sơ đồ Kiến trúc (arch_overview.drawio.xml)

Sơ đồ hiện tại thiếu:
1. **Event Bridge Service** (giữa DeepStream và Redis)
2. **Redis Streams** topology (2 streams: raw → processed)
3. **Rule Engine** box riêng biệt
4. **Consumer groups** fan-out: Storage, Notifier, Clip Recorder, WebSocket
5. **DLQ streams** cho observability
6. **Notification Dispatcher** với retry logic

Cần cập nhật `arch_overview.drawio.xml` để bổ sung các component trên vào diagram.

---

## Verification / Kiểm thử

1. **Unit:** Rule Engine eval logic, dedup TTL behavior, retry backoff
2. **Integration:** DeepStream probe → XADD → XREAD consumer group roundtrip
3. **Load test:** 20 cameras × 25fps simulated events → measure PEL depth, latency
4. **Chaos:** Kill Rule Engine mid-stream → verify PEL redeliver khi restart
5. **End-to-end:** zone_intrusion event → WebSocket push ≤ 500ms trên LAN
6. **Idempotency:** Replay same seq_id → chỉ 1 row trong alerts table
