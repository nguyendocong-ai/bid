import logging
import sys
import os
import json
from pathlib import Path

# Thêm thư mục gốc vào sys.path
sys.path.append(str(Path(__file__).parent.parent))

from src.config import Settings
from src.services.openrouter_client import build_openrouter_requirement_llm_parser

def test_openrouter_new_fragment():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    logger = logging.getLogger("test_openrouter")

    os.environ["TBMT_LLM_OPENROUTER_ENABLED"] = "true"
    settings = Settings.from_env()
    llm_parser = build_openrouter_requirement_llm_parser(settings=settings, logger=logger)
    
    if llm_parser is None:
        print("❌ OpenRouter Parser không được khởi tạo.")
        return

    # Dữ liệu thực tế bạn vừa gửi
    fragmented_text = """
    - OPS: CPU Intel i5-4th processor, Memory: 4G, Storage: 128G. Cổng
    - kết nối: 1 x LAN port, USB3.0 port, USB2.0 port, 1 x MIC-IN port, 1 x HDMI port, 1 x VGA port, 1 x Audio port
    - Cổng
    - màn hình: cổng
    - màn hình: RJ45x1, USB type A x 2, HDMI x 1, Audio out
    """

    print(f"--- Đang xử lý đoạn văn bản mới (Model: {getattr(settings, 'openrouter_model', 'N/A')}) ---")
    try:
        draft = llm_parser.enrich_existing_blocks(
            request_id="test-new-fragment-123",
            raw_text=fragmented_text,
            existing_blocks=[{
                "index": 1,
                "label": "Thiết bị",
                "technical_spec_text": fragmented_text,
                "product_type": "monitor"
            }]
        )
        print("\n✅ KẾT QUẢ SAU LÀM SẠCH:")
        print(f"{draft.technical_spec_text}")
    except Exception as e:
        print(f"\n❌ LỖI: {str(e)}")

if __name__ == "__main__":
    test_openrouter_new_fragment()
