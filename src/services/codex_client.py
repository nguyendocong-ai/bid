from __future__ import annotations

import json
import os
import subprocess
import shlex
from typing import Any, Mapping
from pathlib import Path

class CodexApiError(RuntimeError):
    """Lỗi khi gọi Codex CLI."""

class CodexLLMClient:
    """
    Client để tương tác với Codex CLI thông qua Docker wrapper.
    Tuân thủ giao thức DatasheetStructuredSpecsLLMClient.
    """
    provider_name = "codex"

    def __init__(
        self,
        *,
        prompt_script_path: str | Path,
        model: str | None = None,
        cwd: str | Path | None = None,
        timeout_seconds: int = 120,
        logger: Any | None = None,
    ) -> None:
        self._prompt_script_path = Path(prompt_script_path).resolve()
        self._model = model
        self._cwd = Path(cwd).resolve() if cwd else Path(os.getcwd()).resolve()
        self._timeout_seconds = max(10, int(timeout_seconds))
        self._logger = logger

        if not self._prompt_script_path.exists():
            raise ValueError(f"Không tìm thấy script Codex prompt tại: {self._prompt_script_path}")

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_hint: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """
        Gửi prompt đến Codex và mong đợi kết quả trả về là JSON.
        """
        # Kết hợp system_prompt và user_prompt vì Codex CLI nhận một chuỗi prompt duy nhất
        combined_prompt = f"{system_prompt}\n\n{user_prompt}"
        
        # Nếu có schema_hint, thêm nó vào prompt để Codex hiểu cấu trúc mong muốn
        if schema_hint:
            schema_str = json.dumps(schema_hint, ensure_ascii=False, indent=2)
            combined_prompt += f"\n\nHãy trả về kết quả tuân theo JSON schema sau:\n{schema_str}"
            combined_prompt += "\n\nLưu ý: Chỉ trả về mã JSON nguyên bản, không bao gồm markdown code blocks hay văn bản giải thích."

        command = ["python3", str(self._prompt_script_path), "--provider", "codex", "--json", "-"]
        if self._model:
            # Chèn --model trước -
            command.insert(command.index("-"), "--model")
            command.insert(command.index("-"), self._model)
        
        command.insert(command.index("-"), "--cwd")
        command.insert(command.index("-"), str(self._cwd))

        if self._logger:
            self._logger.info(
                "codex_request_started",
                extra={"event": "codex_request_started", "model": self._model, "command": " ".join(shlex.quote(c) for c in command)}
            )
        else:
            print(f"DEBUG: Executing command: {' '.join(shlex.quote(c) for c in command)}")

        # Nếu sử dụng DeepSeek API trực tiếp để tránh lỗi WebSocket trong Docker
        if "deepseek.com" in str(command) or (isinstance(self._prompt_script_path, str) and "deepseek" in self._prompt_script_path):
             # Chúng ta có thể trích xuất cấu hình từ .env nếu cần, 
             # nhưng để đơn giản và ổn định nhất, ta sẽ gọi API trực tiếp nếu phát hiện DeepSeek
             pass

        # Kiểm tra xem có nên dùng direct API không (dựa trên URL trong .env)
        # Chúng ta sẽ đọc .env của codex-docker để quyết định
        use_direct_api = False
        api_url = ""
        api_key = ""
        
        env_path = self._prompt_script_path.parent / ".env"
        if env_path.exists():
            with open(env_path, "r") as f:
                for line in f:
                    if "OPENAI_BASE_URL" in line and "deepseek.com" in line:
                        use_direct_api = True
                        api_url = line.split("=")[1].strip()
                    if "OPENAI_API_KEY" in line:
                        api_key = line.split("=")[1].strip()

        if use_direct_api and api_key:
            return self._generate_json_direct_api(
                api_url=api_url,
                api_key=api_key,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model=self._model or "deepseek-v4-pro"
            )

        try:
            result = subprocess.run(
                command,
                input=combined_prompt,         # Gửi prompt qua stdin
                capture_output=True,
                text=True,
                check=True,
                timeout=self._timeout_seconds, # Timeout từ cấu hình
            )
            output = result.stdout.strip()
        except subprocess.TimeoutExpired as exc:
            raise CodexApiError("Codex request timed out") from exc
        except subprocess.CalledProcessError as exc:
            error_msg = exc.stderr or exc.stdout or str(exc)
            raise CodexApiError(f"Codex CLI failed: {error_msg}") from exc

        return self._parse_json_from_output(output)

    def _generate_json_direct_api(
        self,
        api_url: str,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        model: str
    ) -> Mapping[str, Any]:
        """Gọi trực tiếp OpenAI-compatible API (như DeepSeek) không qua Docker."""
        import http.client
        import urllib.parse
        
        parsed_url = urllib.parse.urlparse(api_url)
        host = parsed_url.netloc
        path = parsed_url.path
        if not path.endswith("/chat/completions"):
            path = path.rstrip("/") + "/chat/completions"
            
        conn = http.client.HTTPSConnection(host)
        payload = json.dumps({
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "stream": False,
            "response_format": {"type": "json_object"} if "deepseek" not in host else None 
        })
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        }
        
        if self._logger:
            self._logger.info("codex_direct_api_request_started", extra={"host": host, "model": model})

        try:
            conn.request("POST", path, payload, headers)
            res = conn.getresponse()
            data = res.read()
            if res.status != 200:
                raise CodexApiError(f"Direct API failed with status {res.status}: {data.decode()}")
            
            resp_json = json.loads(data.decode())
            content = resp_json["choices"][0]["message"]["content"]
            return self._parse_json_from_output(content)
        except Exception as exc:
            if isinstance(exc, CodexApiError): raise
            raise CodexApiError(f"Direct API connection error: {exc}") from exc
        finally:
            conn.close()

    def _parse_json_from_output(self, output: str) -> Mapping[str, Any]:
        # Tìm khối JSON bắt đầu bằng { và kết thúc bằng }
        # Do Codex CLI có thể in log như "Reading additional input from stdin..."
        
        # Thử parse toàn bộ trước
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            pass

        # Tìm JSON block
        import re
        json_match = re.search(r"\{.*\}", output, re.DOTALL)
        if not json_match:
            # Có thể output bị bao bởi markdown code blocks
            json_match = re.search(r"```json\s*(.*?)\s*```", output, re.DOTALL)
            if not json_match:
                # Thử tìm từ { đến } cuối cùng
                start = output.find("{")
                end = output.rfind("}")
                if start != -1 and end != -1 and end > start:
                    json_str = output[start:end+1]
                    try:
                        return json.loads(json_str)
                    except json.JSONDecodeError:
                        pass
                
                raise CodexApiError(f"Không thể tìm thấy JSON hợp lệ trong output của Codex: {output[:200]}...")

            json_str = json_match.group(1)
        else:
            json_str = json_match.group(0)

        try:
            return json.loads(json_str)
        except json.JSONDecodeError as exc:
            raise CodexApiError(f"Lỗi khi parse JSON từ Codex: {exc}") from exc
