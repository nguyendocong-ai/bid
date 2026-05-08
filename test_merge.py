import sys
import os

sys.path.append(os.path.join(os.getcwd(), 'src'))
from ai.spec_extractor import TechnicalSpecExtractor

lines = [
    "- Hỗ trợ AI bởi Camera: Phát hiện khuôn mặt",
    "- siêu dữ liệu (con người và phương tiện); bảo",
    "- vệ vành đai; SMD Plus; stereo analysis; đám",
    "- đông; đếm người; ANPR; mật độ phương tiện;",
    "- heat map"
]

merged = TechnicalSpecExtractor()._merge_wrapped_spec_lines(lines)
print("--- After merge wrapped lines ---")
for m in merged:
    print(m)

print("\n--- After dedupe ---")
deduped = TechnicalSpecExtractor()._dedupe_preserve_order(merged)
for d in deduped:
    print(d)

print("\n--- With single line raw text ---")
single_line = " ".join(lines)
print("Single:", single_line)
cleaned = TechnicalSpecExtractor()._dedupe_preserve_order([single_line])
for c in cleaned:
    print(c)
