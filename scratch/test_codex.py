import sys
import os
from pathlib import Path
import json

# Add src to path
sys.path.append(str(Path(__file__).resolve().parent.parent))

from src.services.codex_client import CodexLLMClient

def test_codex():
    # Load settings from .env manually for the test if needed, 
    # but here we just pass the paths directly.
    
    prompt_script = "./codex-docker/sandbox.py"
    
    client = CodexLLMClient(
        prompt_script_path=prompt_script,
        model=None,
        cwd=os.getcwd(),
        timeout_seconds=180
    )
    
    print(f"--- Testing Codex via {prompt_script} ---")
    system_prompt = "You are a helpful assistant."
    user_prompt = "Hello! Please return a JSON object with 'greeting': 'Hello from Codex!'."
    schema_hint = {
        "type": "object",
        "properties": {
            "greeting": {"type": "string"}
        },
        "required": ["greeting"]
    }
    
    try:
        print("Sending request...")
        result = client.generate_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_hint=schema_hint
        )
        print("\n[SUCCESS] Codex returned:")
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except Exception as e:
        print(f"\n[FAILED] Error: {e}")
        print("\nNote: Nếu lỗi 401, hãy kiểm tra OPENAI_API_KEY trong codex-docker/.env")

if __name__ == "__main__":
    test_codex()
