from src.files.extractor import DocumentTextExtractor
import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("test")

extractor = DocumentTextExtractor(logger=logger, try_docling_pdf=True, try_pdfplumber_pdf=True, try_camelot_pdf=True, enable_ocr_fallback=True)
result = extractor.extract_text(Path("Chương V- Yêu cầu kỹ thuật-Camera.pdf"))

with open("test_extraction_result.txt", "w", encoding="utf-8") as f:
    f.write(result)

print("Extraction complete. Used backend:", extractor.last_extraction_details.get("used_backend"))
