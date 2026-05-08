from __future__ import annotations

import json
import os
import subprocess
import shlex
from typing import Any, Mapping, Any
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
        logger: Any | None = None,
    ) -> None:
        self._prompt_script_path = Path(prompt_script_path).resolve()
        self._model = model
        self._cwd = Path(cwd).resolve() if cwd else Path(os.getcwd()).resolve()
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

        command = ["python3", str(self._prompt_script_path), combined_prompt]
        if self._model:
            command.extend(["--model", self._model])
        
        # Mặc định codex_prompt.py chạy ở cwd hiện tại nếu không chỉ định --cwd
        # Chúng ta có thể thêm --cwd nếu cần mount workspace cụ thể
        command.extend(["--cwd", str(self._cwd)])

        if self._logger:
            self._logger.info(
                "codex_request_started",
                extra={"event": "codex_request_started", "model": self._model}
            )

        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=True,
                timeout=120 # Timeout cho Codex xử lý
            )
            output = result.stdout.strip()
        except subprocess.TimeoutExpired as exc:
            raise CodexApiError("Codex request timed out") from exc
        except subprocess.CalledProcessError as exc:
            error_msg = exc.stderr or exc.stdout or str(exc)
            raise CodexApiError(f"Codex CLI failed: {error_msg}") from exc

        # Codex CLI thường in ra một số thông tin log trước khi in kết quả
        # Chúng ta cần tìm khối JSON trong output
        return self._parse_json_from_output(output)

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
