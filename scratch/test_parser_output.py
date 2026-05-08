
import sys
import os
from pathlib import Path
import logging

# Add src to path
sys.path.append(os.getcwd())

from src.services.requirement_parser import TechnicalRequirementParser
from src.files.extractor import DocumentTextExtractor

def test_parser_output():
    pdf_path = "Chuong V_TV.pdf"
    # logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("test")
    extractor = DocumentTextExtractor(logger=logger)
    text = extractor.extract_text(Path(pdf_path))
    
    parser = TechnicalRequirementParser(logger=logger)
    result = parser.parse_text(
        request_id="test-request",
        raw_text=text,
    )
    
    print(f"TOTAL_BLOCKS_IN_PARSER_RESULT: {len(result.blocks)}")
    for i, block in enumerate(result.blocks, 1):
        print(f"Block {i}: Label='{block.label}', ProductType='{block.product_type}'")

if __name__ == "__main__":
    test_parser_output()
