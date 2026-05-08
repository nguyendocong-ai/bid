
import logging
import sys
from pathlib import Path
from src.files.extractor import DocumentTextExtractor
from src.ai.spec_extractor import TechnicalSpecExtractor

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger("evaluator")

def evaluate(file_path_str: str):
    file_path = Path(file_path_str)
    if not file_path.exists():
        print(f"Error: File {file_path_str} not found.")
        return

    print(f"--- Evaluating {file_path_str} ---")

    # 1. Raw Text Extraction
    # Try Docling specifically for comparison
    extractor_docling = DocumentTextExtractor(
        logger=logger, 
        try_docling_pdf=True,
        try_camelot_pdf=False,
        try_pdfplumber_pdf=False,
        enable_ocr_fallback=False
    )
    
    try:
        raw_text_docling = extractor_docling.extract_text(file_path)
        print(f"Docling extraction complete. Text length: {len(raw_text_docling)}")
    except Exception as e:
        print(f"Docling failed: {e}")
        raw_text_docling = ""

    # Using original settings (which picked camelot)
    extractor = DocumentTextExtractor(
        logger=logger, 
        try_docling_pdf=True, 
        try_pdfplumber_pdf=True, 
        try_camelot_pdf=True, 
        enable_ocr_fallback=True
    )
    
    try:
        raw_text = extractor.extract_text(file_path)
        used_backend = extractor.last_extraction_details.get("used_backend")
        print(f"Raw extraction complete using backend: {used_backend}")
        print(f"Raw text length: {len(raw_text)} characters")
    except Exception as e:
        print(f"Failed to extract raw text: {e}")
        return

    # 2. Technical Spec Extraction
    spec_extractor = TechnicalSpecExtractor()
    result = spec_extractor.extract(raw_text)
    
    print("\n--- Extraction Result (Default/Camelot) ---")
    print(f"Product Type: {result.product_type}")
    print("\nTechnical Specifications (Sample):")
    print("-" * 20)
    print("\n".join(result.technical_spec_text.splitlines()[:20]))
    print("-" * 20)

    if raw_text_docling:
        result_docling = spec_extractor.extract(raw_text_docling)
        print("\n--- Extraction Result (Docling) ---")
        print(f"Product Type: {result_docling.product_type}")
        print("\nTechnical Specifications (Sample):")
        print("-" * 20)
        print("\n".join(result_docling.technical_spec_text.splitlines()[:20]))
        print("-" * 20)
    else:
        result_docling = None

    # Save to file for further inspection
    output_path = Path("scratch/evaluation_result.txt")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(f"File: {file_path_str}\n")
        f.write(f"Used Backend (Default): {used_backend}\n")
        f.write(f"Product Type (Default): {result.product_type}\n")
        f.write("-" * 50 + "\n")
        f.write("Technical Specs (Default):\n")
        f.write(result.technical_spec_text)
        f.write("\n" + "=" * 50 + "\n")
        if result_docling:
            f.write(f"Product Type (Docling): {result_docling.product_type}\n")
            f.write("Technical Specs (Docling):\n")
            f.write(result_docling.technical_spec_text)
            f.write("\n" + "=" * 50 + "\n")
        f.write("Raw Text Sample (Default - first 2000 chars):\n")
        f.write(raw_text[:2000])
    
    print(f"\nFull result saved to {output_path}")

if __name__ == "__main__":
    target_file = "Chương V.pdf"
    evaluate(target_file)
