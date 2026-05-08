import requests
import os
from pathlib import Path

def list_models():
    # Tìm API Key từ .env
    api_key = None
    env_path = Path(".env")
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if line.startswith("TBMT_LLM_GEMINI_API_KEY="):
                api_key = line.split("=", 1)[1].strip()
                break
    
    if not api_key:
        print("❌ Không tìm thấy API Key trong .env")
        return

    print(f"--- Đang kiểm tra API Key: {api_key[:10]}... ---")
    
    # Thử cả v1 và v1beta
    for version in ["v1", "v1beta"]:
        url = f"https://generativelanguage.googleapis.com/{version}/models?key={api_key}"
        try:
            response = requests.get(url)
            if response.status_code == 200:
                models = response.json().get("models", [])
                print(f"\n✅ Danh sách model khả dụng ({version}):")
                for m in models:
                    print(f" - {m['name']} (Hỗ trợ: {m['supportedGenerationMethods']})")
            else:
                print(f"❌ Lỗi {version}: {response.status_code} - {response.text}")
        except Exception as e:
            print(f"❌ Lỗi kết nối {version}: {str(e)}")

if __name__ == "__main__":
    list_models()
