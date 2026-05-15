# AI Sandbox Docker

Chạy **Claude Code** (Anthropic) và **Codex** (OpenAI) trong Docker sandbox. Standalone, không phụ thuộc vào codebase ngoài.

---

## Quick start — Claude Code

```bash
cp .env.example .env
# Điền AI_PROVIDER=claude và ANTHROPIC_API_KEY=sk-ant-...

python3 sandbox.py "Tóm tắt repo này"
# Hoặc mở TUI tương tác:
./codex-docker.sh claude-tui
```

## Quick start — Codex

```bash
cp .env.example .env
# Điền AI_PROVIDER=codex và OPENAI_API_KEY=sk-...

python3 sandbox.py "Tóm tắt repo này"
```

---

## 1. Build image

Image đã bao gồm cả **Codex CLI** và **Claude Code CLI**. Chỉ cần build một lần:

```bash
./codex-docker.sh build
```

---

## 2. Cấu hình `.env`

```bash
cp .env.example .env
```

### Claude Code

```env
AI_PROVIDER=claude
AUTH_MODE=api-key
ANTHROPIC_API_KEY=sk-ant-...

# CLAUDE_MODEL=claude-sonnet-4-6
```

### Codex

```env
AI_PROVIDER=codex
AUTH_MODE=api-key
OPENAI_API_KEY=sk-...

# CODEX_MODEL=o4-mini
# OPENAI_BASE_URL=https://api.openai.com/v1
```

> `AUTH_MODE=api-key` — key trong `.env` được truyền thẳng vào container, không cần login thêm.  
> `AUTH_MODE=cli-login` — dùng credentials đã lưu từ lần login trước (xem mục 3).

---

## 3. Login (chỉ cần nếu `AUTH_MODE=cli-login`)

**Codex:**
```bash
./codex-docker.sh login          # device auth
./codex-docker.sh login-api-key  # dùng OPENAI_API_KEY từ .env
./codex-docker.sh status
```

**Claude Code:** chạy TUI lần đầu để hoàn tất auth:
```bash
./codex-docker.sh claude-tui
```

---

## 4. Chạy prompt — Python wrapper

`sandbox.py` là entry point thống nhất cho cả hai provider:

```bash
# Dùng provider đặt trong .env
python3 sandbox.py "Tóm tắt repo này"

# Override provider cho lần chạy này
python3 sandbox.py --provider claude "Giải thích file này"
python3 sandbox.py --provider codex  "Giải thích file này"

# Đọc từ stdin
echo "Kiểm tra lỗi trong main.py" | python3 sandbox.py -

# Chạy ở thư mục khác
python3 sandbox.py --cwd /path/to/project "Kiểm tra project này"

# Xem lệnh docker sẽ chạy (dry-run)
python3 sandbox.py --print-command "test"

# Chỉ đọc / tắt sandbox (Codex)
python3 sandbox.py --read-only "Giải thích cấu trúc repo"
python3 sandbox.py --yolo "Sửa lỗi này"
```

**Tham số đầy đủ:**

| Flag | Mô tả |
|---|---|
| `--provider claude\|codex` | Override `AI_PROVIDER` |
| `--auth api-key\|cli-login` | Override `AUTH_MODE` |
| `--model MODEL` | Override model cho lần chạy này |
| `--cwd PATH` | Thư mục workspace (mặc định: cwd hoặc `AI_WORKSPACE_DIR`) |
| `--env-file PATH` | Đường dẫn file env (mặc định: `.env` hoặc `AI_ENV_FILE`) |
| `--read-only` | Sandbox chỉ đọc (Codex) |
| `--yolo` | Tắt sandbox và approval (Codex, nguy hiểm) |
| `--json` | Output JSON từng dòng (Codex) |
| `--print-command` | In lệnh docker rồi thoát |

---

## 5. Shell wrapper

### Claude Code

```bash
./codex-docker.sh claude-run "Giải thích file này"
./codex-docker.sh claude-tui
```

### Codex

```bash
./codex-docker.sh run "Tóm tắt repo này"
./codex-docker.sh tui
```

---

## 6. HTTP service (Codex)

Khởi động service tại `http://127.0.0.1:8765`:

```bash
./codex-docker.sh serve
./codex-docker.sh stop
```

Gọi API:

```bash
curl -s http://127.0.0.1:8765/health

curl -s -X POST http://127.0.0.1:8765/prompt \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Tóm tắt repo này", "cwd": "/path/to/project"}'
```

---

## 7. Shell env overrides

Set ở shell (không đặt trong `.env`) để override giá trị mặc định:

| Biến | Mặc định | Mô tả |
|---|---|---|
| `AI_IMAGE` | `codex-cli-local:latest` | Docker image |
| `AI_ENV_FILE` | `.env` | Đường dẫn file env |
| `AI_CODEX_HOME` | `.codex-home/` | Thư mục config Codex |
| `AI_CLAUDE_HOME` | `.claude-home/` | Thư mục config Claude |
| `AI_SERVICE_NAME` | `ai-sandbox-service` | Tên container service |
| `AI_SERVICE_PORT` | `8765` | Port HTTP service |
| `AI_WORKSPACE_DIR` | `$PWD` | Workspace mặc định |

---

## 8. Cấu trúc file

| File | Mô tả |
|---|---|
| `codex-docker.sh` | Shell wrapper — build, login, run, tui, serve |
| `sandbox.py` | Python wrapper thống nhất cho Claude và Codex |
| `codex_service.js` | HTTP service chạy bên trong container |
| `Dockerfile` | Image với Codex CLI và Claude Code CLI |
| `.env.example` | Mẫu file cấu hình |
