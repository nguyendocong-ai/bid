# Codex Docker

Folder này là bộ standalone cho `codex-cli`. Không phụ thuộc vào codebase AutoSales.

## 1. Build image trên máy mới

Chạy ngay trong folder đang chứa `codex-docker/`:

```bash
./codex-docker/codex-docker.sh build
```

## 2. Login một lần

Nếu bạn chỉ muốn đăng nhập Codex bình thường, không cần file env:

```bash
./codex-docker/codex-docker.sh login
```

Kiểm tra trạng thái:

```bash
./codex-docker/codex-docker.sh status
```

## 3. Chỉ tạo file env nếu muốn login bằng API key

Tạo file `codex-docker/.env.codex`:

```env
OPENAI_API_KEY=sk-...
CODEX_HOME=/root/.codex
```

Nếu dùng endpoint riêng:

```env
OPENAI_BASE_URL=https://api.openai.com/v1
```

Sau đó login bằng API key:

```bash
./codex-docker/codex-docker.sh login-api-key
```

File env chỉ phục vụ cho flow `login-api-key` hoặc khi bạn cần truyền `OPENAI_BASE_URL` riêng vào container.

## 4. Dùng script Python

Sau khi login, cách dùng ngắn nhất là:

```bash
python3 ./codex-docker/codex_prompt.py "Tom tat repo nay"
```

Script Python sẽ tự bật local service tại `http://127.0.0.1:8765` nếu service chưa chạy.

Wrapper `run` da tu them `--skip-git-repo-check`, nen ban co the chay trong thu muc bat ky, khong can Git repo.

Chỉ đọc:

```bash
python3 ./codex-docker/codex_prompt.py --read-only "Chi doc repo va giai thich cau truc"
```

Chạy ở thư mục khác:

```bash
python3 ./codex-docker/codex_prompt.py --cwd /path/to/project "Kiem tra project nay"
```

Nếu muốn chạy trực tiếp shell wrapper thay vì Python:

```bash
./codex-docker/codex-docker.sh serve
./codex-docker/codex-docker.sh run "Tom tat repo nay"
./codex-docker/codex-docker.sh tui
./codex-docker/codex-docker.sh stop
```
