# Hướng dẫn sử dụng AI Sandbox Docker

Chạy **Claude Code** (Anthropic) và **Codex** (OpenAI) bên trong Docker container, cách ly hoàn toàn với hệ thống host.

---

## Mục lục

1. [Yêu cầu hệ thống](#1-yêu-cầu-hệ-thống)
2. [Cài đặt lần đầu](#2-cài-đặt-lần-đầu)
3. [Cấu hình `.env`](#3-cấu-hình-env)
4. [Xác thực (Authentication)](#4-xác-thực-authentication)
5. [Chạy prompt — `sandbox.py`](#5-chạy-prompt--sandboxpy)
6. [Shell wrapper — `codex-docker.sh`](#6-shell-wrapper--codex-dockersh)
7. [Shell trong container](#7-shell-trong-container)
8. [Dùng endpoint tùy chỉnh (DeepSeek, v.v.)](#8-dùng-endpoint-tùy-chỉnh-deepseek-vv)
9. [HTTP Service (Codex)](#9-http-service-codex)
10. [Shell env overrides](#10-shell-env-overrides)
11. [Cấu trúc file](#11-cấu-trúc-file)
12. [Xử lý lỗi thường gặp](#12-xử-lý-lỗi-thường-gặp)

---

## 1. Yêu cầu hệ thống

| Phần mềm | Phiên bản tối thiểu |
|---|---|
| Docker | 20.10+ |
| Python | 3.9+ |
| Bash | 4.0+ |

---

## 2. Cài đặt lần đầu

```bash
# Clone hoặc tải project về
cd codex-docker

# Build Docker image (chỉ cần làm một lần)
./codex-docker.sh build

# Tạo file cấu hình
cp .env.example .env
```

---

## 3. Cấu hình `.env`

Tất cả cấu hình người dùng đặt trong file `.env`. CLI flags có thể override từng lần chạy.

### Cấu hình cơ bản

```env
# Provider: claude hoặc codex
AI_PROVIDER=claude

# Auth mode: api-key hoặc cli-login
AUTH_MODE=api-key
```

### Claude Code — dùng Anthropic API key

```env
AI_PROVIDER=claude
AUTH_MODE=api-key
ANTHROPIC_API_KEY=sk-ant-...

# Ghim model cụ thể (tùy chọn)
# CLAUDE_MODEL=claude-sonnet-4-6
```

### Claude Code — dùng tài khoản đã login (Claude.ai subscription)

```env
AI_PROVIDER=claude
AUTH_MODE=cli-login

# Không cần ANTHROPIC_API_KEY khi dùng cli-login
```

> Xem mục [4. Xác thực](#4-xác-thực-authentication) để biết cách login.

### Codex — dùng OpenAI API key

```env
AI_PROVIDER=codex
AUTH_MODE=api-key
OPENAI_API_KEY=sk-...

# Tùy chọn
# CODEX_MODEL=o4-mini
# OPENAI_BASE_URL=https://api.openai.com/v1
```

### Claude Code — dùng endpoint tùy chỉnh (DeepSeek, v.v.)

```env
AI_PROVIDER=claude
AUTH_MODE=api-key
ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
ANTHROPIC_AUTH_TOKEN=sk-...
ANTHROPIC_DEFAULT_HAIKU_MODEL=deepseek-v4-pro[1m]
ANTHROPIC_DEFAULT_SONNET_MODEL=deepseek-v4-pro[1m]
ANTHROPIC_DEFAULT_OPUS_MODEL=claude-opus-4.7
CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1
```

> Xem thêm mục [8. Dùng endpoint tùy chỉnh](#8-dùng-endpoint-tùy-chỉnh-deepseek-vv).

---

## 4. Xác thực (Authentication)

Có hai chế độ xác thực: `api-key` và `cli-login`.

### Chế độ `api-key`

Truyền API key trực tiếp từ `.env` vào container. Không cần login trước.

- **Claude**: cần `ANTHROPIC_API_KEY` hoặc `ANTHROPIC_AUTH_TOKEN` trong `.env`
- **Codex**: cần `OPENAI_API_KEY` trong `.env`

### Chế độ `cli-login`

Dùng credentials đã lưu từ lần login trước. Credentials được lưu trong thư mục `.claude-home/` hoặc `.codex-home/` trên host và mount vào container mỗi lần chạy.

#### Login Claude Code (OAuth / Claude.ai subscription)

```bash
# Mở shell trong container Claude
./codex-docker.sh claude-shell

# Bên trong container, chạy lệnh login
/login
# Làm theo hướng dẫn (mở trình duyệt, xác nhận)

# Thoát container
exit
```

Sau khi login, đặt `.env`:
```env
AI_PROVIDER=claude
AUTH_MODE=cli-login
```

#### Login Codex — device auth

```bash
./codex-docker.sh login
# Làm theo hướng dẫn trên màn hình
```

#### Login Codex — API key

```bash
# Đặt OPENAI_API_KEY trong .env trước, rồi chạy:
./codex-docker.sh login-api-key
```

#### Kiểm tra trạng thái login Codex

```bash
./codex-docker.sh status
```

---

## 5. Chạy prompt — `sandbox.py`

`sandbox.py` là entry point thống nhất, hỗ trợ cả Claude và Codex.

### Cú pháp

```bash
python3 sandbox.py [flags] "<prompt>"
python3 sandbox.py [flags] -    # đọc từ stdin
```

### Ví dụ thực tế

```bash
# Dùng provider đặt trong .env
python3 sandbox.py "Tóm tắt repo này"

# Override provider cho lần chạy này
python3 sandbox.py --provider claude "Giải thích file main.py"
python3 sandbox.py --provider codex  "Tìm bug trong code"

# Override model cho lần chạy này
python3 sandbox.py --model claude-opus-4-7 "Phân tích kiến trúc hệ thống"

# Đọc prompt từ stdin
echo "Kiểm tra lỗi trong main.py" | python3 sandbox.py -
cat prompt.txt | python3 sandbox.py -

# Chạy trên thư mục project khác
python3 sandbox.py --cwd /path/to/myproject "Review code này"

# Dùng file .env khác
python3 sandbox.py --env-file /path/to/other.env "Test"

# Xem lệnh docker sẽ chạy (dry-run, không thực thi)
python3 sandbox.py --print-command "test prompt"

# Codex: sandbox chỉ đọc (không cho phép ghi file)
python3 sandbox.py --read-only "Giải thích cấu trúc repo"

# Codex: tắt sandbox hoàn toàn (nguy hiểm — cho phép mọi thao tác)
python3 sandbox.py --yolo "Sửa tất cả lỗi trong project"

# Codex: output JSON từng dòng
python3 sandbox.py --json "Tóm tắt repo"
```

### Toàn bộ flags

| Flag | Mô tả |
|---|---|
| `--provider claude\|codex` | Override `AI_PROVIDER` trong `.env` |
| `--auth api-key\|cli-login` | Override `AUTH_MODE` trong `.env` |
| `--model MODEL` | Override model cho lần chạy này |
| `--cwd PATH` | Thư mục workspace (mặc định: `$PWD` hoặc `AI_WORKSPACE_DIR`) |
| `--env-file PATH` | Đường dẫn file env (mặc định: `.env` bên cạnh script) |
| `--read-only` | Sandbox chỉ đọc — Codex không được ghi file |
| `--yolo` | Tắt sandbox và approval — Codex làm mọi thứ không cần xác nhận |
| `--json` | Output JSON từng dòng (Codex) |
| `--print-command` | In lệnh docker ra stdout rồi thoát, không chạy thực |

> `--read-only` và `--yolo` loại trừ nhau.

---

## 6. Shell wrapper — `codex-docker.sh`

Wrapper bash với các lệnh tiện lợi, phù hợp dùng trực tiếp trên terminal.

### Build

```bash
# Build Docker image
./codex-docker.sh build

# Xem version Codex trong image
./codex-docker.sh version
```

### Claude Code

```bash
# Chạy prompt một lần (non-interactive)
./codex-docker.sh claude-run "Giải thích file này"
./codex-docker.sh claude-run --model claude-opus-4-7 "Phân tích kiến trúc"

# Mở TUI tương tác (giống dùng claude trực tiếp)
./codex-docker.sh claude-tui
./codex-docker.sh claude-tui --model claude-sonnet-4-6

# Mở bash shell trong container (dùng để login, debug)
./codex-docker.sh claude-shell
```

### Codex

```bash
# Chạy prompt một lần
./codex-docker.sh run "Tóm tắt repo này"
./codex-docker.sh run --model o4-mini "Giải thích code"

# Mở TUI tương tác
./codex-docker.sh tui

# Mở bash shell trong container
./codex-docker.sh codex-shell

# Login
./codex-docker.sh login           # device auth
./codex-docker.sh login-api-key   # dùng OPENAI_API_KEY từ .env
./codex-docker.sh status          # kiểm tra trạng thái login
```

### HTTP Service (Codex)

```bash
./codex-docker.sh serve   # khởi động service tại http://127.0.0.1:8765
./codex-docker.sh stop    # dừng service
```

---

## 7. Shell trong container

`claude-shell` và `codex-shell` mở bash shell bên trong container với đầy đủ volume mounts. Mọi thay đổi trong `/claude-home` hoặc `/codex-home` sẽ **lưu lại** trên host (trong `.claude-home/` và `.codex-home/`). Còn lại (file ngoài workspace) sẽ mất khi thoát.

### Dùng shell để login Claude

```bash
./codex-docker.sh claude-shell

# Bên trong container:
/login                          # OAuth login (mở browser)
claude "Hello"                  # test nhanh
claude --version                # kiểm tra version
exit
```

### Dùng shell để debug

```bash
./codex-docker.sh claude-shell

# Kiểm tra env vars
printenv | grep ANTHROPIC
printenv CLAUDE_CONFIG_DIR

# Chạy claude thủ công với options tùy chỉnh
claude --model claude-opus-4-7 "Test"
exit
```

### Lưu ý về persistence

| Thư mục trong container | Tương ứng trên host | Lưu lại sau exit? |
|---|---|---|
| `/claude-home` | `.claude-home/` | Có |
| `/codex-home` | `.codex-home/` | Có |
| `/workspace` | Thư mục workspace | Có (là thư mục thật) |
| Mọi nơi khác | — | Không |

---

## 8. Dùng endpoint tùy chỉnh (DeepSeek, v.v.)

Claude Code hỗ trợ chuyển hướng request đến API endpoint tương thích Anthropic. Ví dụ: DeepSeek.

### Cách 1 — Đặt trong `.env` (dùng thường xuyên)

```env
AI_PROVIDER=claude
AUTH_MODE=api-key

ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
ANTHROPIC_AUTH_TOKEN=sk-048ac148...
ANTHROPIC_DEFAULT_HAIKU_MODEL=deepseek-v4-pro[1m]
ANTHROPIC_DEFAULT_SONNET_MODEL=deepseek-v4-pro[1m]
ANTHROPIC_DEFAULT_OPUS_MODEL=claude-opus-4.7
CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1
```

```bash
python3 sandbox.py "Tóm tắt repo này"
```

### Cách 2 — Export trong shell (override tạm thời)

Shell env vars được tự động forward vào container, ghi đè giá trị trong `.env`.

```bash
export ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic"
export ANTHROPIC_AUTH_TOKEN="sk-048ac148..."
export ANTHROPIC_DEFAULT_HAIKU_MODEL="deepseek-v4-pro[1m]"
export ANTHROPIC_DEFAULT_SONNET_MODEL="deepseek-v4-pro[1m]"
export CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1

python3 sandbox.py "Tóm tắt repo này"

# Khi xong, bỏ override
unset ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN
```

### Thứ tự ưu tiên

```
Shell env vars  >  .env file  >  giá trị mặc định của CLI
```

### Biến được forward từ shell

**Claude:** `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_API_KEY`, `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`

**Codex:** `OPENAI_BASE_URL`, `OPENAI_API_KEY`

---

## 9. HTTP Service (Codex)

Chạy Codex như một HTTP service ổn định, nhận prompt qua REST API.

### Khởi động và dừng

```bash
./codex-docker.sh serve   # bắt đầu, chạy nền
./codex-docker.sh stop    # dừng
```

Service chạy tại `http://127.0.0.1:8765` và tự khởi động lại nếu crash (`--restart unless-stopped`).

### Endpoints

#### `GET /health`

Kiểm tra service còn sống không.

```bash
curl -s http://127.0.0.1:8765/health
# {"ok":true}
```

#### `POST /prompt`

Gửi prompt và nhận kết quả.

```bash
curl -s -X POST http://127.0.0.1:8765/prompt \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Tóm tắt repo này",
    "cwd": "/home/user/myproject"
  }'
```

**Request body:**

| Field | Kiểu | Bắt buộc | Mô tả |
|---|---|---|---|
| `prompt` | string | Có | Prompt gửi cho Codex |
| `cwd` | string | Không | Đường dẫn tuyệt đối trên host (mặc định: `/`) |
| `model` | string | Không | Override model |
| `read_only` | boolean | Không | Sandbox chỉ đọc (mặc định: false) |
| `yolo` | boolean | Không | Tắt sandbox (mặc định: false) |
| `json` | boolean | Không | Output JSON (mặc định: false) |
| `skip_git_repo_check` | boolean | Không | Bỏ qua kiểm tra git repo (mặc định: true) |

**Response:**

```json
{
  "exit_code": 0,
  "stdout": "Kết quả từ Codex...",
  "stderr": ""
}
```

> Output bị cắt nếu vượt quá 10 MB, kèm thông báo `[stdout truncated]`.

---

## 10. Shell env overrides

Các biến này đặt ở shell (không phải trong `.env`) để override cấu hình deployment. Hữu ích khi chạy nhiều instance hoặc dùng image khác.

| Biến | Mặc định | Mô tả |
|---|---|---|
| `AI_IMAGE` | `codex-cli-local:latest` | Docker image sẽ dùng |
| `AI_ENV_FILE` | `.env` bên cạnh script | Đường dẫn file env |
| `AI_CODEX_HOME` | `.codex-home/` bên cạnh script | Thư mục lưu config Codex |
| `AI_CLAUDE_HOME` | `.claude-home/` bên cạnh script | Thư mục lưu config Claude |
| `AI_SERVICE_NAME` | `ai-sandbox-service` | Tên container HTTP service |
| `AI_SERVICE_PORT` | `8765` | Port HTTP service |
| `AI_WORKSPACE_DIR` | `$PWD` | Workspace mặc định khi không dùng `--cwd` |

### Ví dụ

```bash
# Dùng image khác
AI_IMAGE=my-custom-image:v2 python3 sandbox.py "Test"

# Dùng project khác làm workspace mặc định
AI_WORKSPACE_DIR=/home/user/myproject python3 sandbox.py "Review code"

# Chạy HTTP service trên port khác
AI_SERVICE_PORT=9000 ./codex-docker.sh serve
```

---

## 11. Cấu trúc file

```
codex-docker/
├── Dockerfile          # Image: Node 22 + Codex CLI + Claude Code CLI
├── codex-docker.sh     # Shell wrapper: build, login, run, tui, serve, shell
├── sandbox.py          # Python wrapper thống nhất (Claude + Codex)
├── codex_service.js    # HTTP service chạy bên trong container (Codex)
├── .env                # Cấu hình người dùng (tạo từ .env.example)
├── .env.example        # Mẫu cấu hình
├── .claude-home/       # Credentials Claude Code (tạo tự động, mount vào container)
└── .codex-home/        # Credentials Codex (tạo tự động, mount vào container)
```

---

## 12. Xử lý lỗi thường gặp

### `Invalid API key`

**Nguyên nhân:** `.env` có `ANTHROPIC_API_KEY=sk-ant-...` (placeholder) nhưng `AUTH_MODE=api-key`.

**Cách sửa:**
- Nếu có API key thật: điền vào `ANTHROPIC_API_KEY` trong `.env`
- Nếu dùng tài khoản Claude.ai: đặt `AUTH_MODE=cli-login` và login theo [mục 4](#4-xác-thực-authentication)

---

### `AI_PROVIDER not set`

**Nguyên nhân:** Chưa có file `.env` hoặc thiếu `AI_PROVIDER`.

**Cách sửa:**
```bash
cp .env.example .env
# Điền AI_PROVIDER=claude hoặc AI_PROVIDER=codex
```

---

### `--cwd is not a directory`

**Nguyên nhân:** Đường dẫn truyền vào `--cwd` không tồn tại.

**Cách sửa:** Kiểm tra lại đường dẫn:
```bash
python3 sandbox.py --cwd /đường/dẫn/đúng "prompt"
```

---

### `Missing prompt`

**Nguyên nhân:** Không truyền prompt và stdin là terminal (không có pipe).

**Cách sửa:**
```bash
python3 sandbox.py "Prompt của bạn ở đây"
# hoặc
echo "prompt" | python3 sandbox.py -
```

---

### Container build thất bại

**Cách debug:**
```bash
./codex-docker.sh build
# Xem log lỗi, thường do mạng hoặc npm registry
```

---

### Kiểm tra lệnh docker thực tế

Dùng `--print-command` để xem chính xác lệnh sẽ chạy mà không thực thi:

```bash
python3 sandbox.py --print-command "test prompt"
```

Output mẫu:
```
docker run --rm -it --env-file /path/.env --user 1000:1000 \
  -e CLAUDE_CONFIG_DIR=/claude-home -v /path/.claude-home:/claude-home \
  -e ANTHROPIC_API_KEY= \
  -v /workspace:/workspace -w /workspace \
  codex-cli-local:latest claude --print test prompt
```
