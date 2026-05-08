
import sys
import os

# Add current directory to path
sys.path.append(os.getcwd())
from src.ai.spec_extractor import TechnicalSpecExtractor

extractor = TechnicalSpecExtractor()

raw_text = """
• kết nối của
• màn hình: cổng
• kết nối phía sau
• màn hình: RJ45x1, USB type A x 2, HDMI x 1, Audio out. Cổng
• kết nối phía trước
"""

print("Testing TechnicalSpecExtractor.extract...")
# We need to simulate a list of lines because extract usually takes source_text and splits it
# Or we can just call _merge_wrapped_spec_lines directly
lines = [l.strip() for l in raw_text.strip().splitlines()]
merged = extractor._merge_wrapped_spec_lines(lines)

print("\nMerged lines:")
for line in merged:
    print(f"[{line}]")

from src.services.datasheet_relevance import format_technical_spec_text_for_display
technical_spec_text = "\n".join(merged)
formatted = format_technical_spec_text_for_display(technical_spec_text, product_type="monitor")
print("\nFormatted output:")
print(formatted)
