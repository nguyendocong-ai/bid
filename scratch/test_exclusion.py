
import sys
import os
from pathlib import Path
import logging

# Add src to path
sys.path.append(os.getcwd())

from src.ai.device_matcher import TbmtDeviceMatcher, DeviceSpecBlock
from src.services.requirement_parser import TechnicalRequirementParser
from src.files.extractor import DocumentTextExtractor

def test_exclusion_status():
    pdf_path = "Chuong V_TV.pdf"
    logger = logging.getLogger("test")
    extractor = DocumentTextExtractor(logger=logger)
    text = extractor.extract_text(Path(pdf_path))
    
    parser = TechnicalRequirementParser(logger=logger)
    result = parser.parse_text(
        request_id="test-request",
        raw_text=text,
    )
    
    from src.ai.spec_extractor import TechnicalSpecExtractor
    matcher = TbmtDeviceMatcher(spec_extractor=TechnicalSpecExtractor(), product_matcher=None)
    
    print(f"Checking exclusion status for {len(result.blocks)} blocks:")
    for i, block in enumerate(result.blocks, 1):
        # The parser result blocks are already filtered, but let's check the matcher logic
        # Actually, let's check if the parser excluded some blocks internally
        excluded = matcher.should_exclude_device_block(
            label=block.label,
            text=block.technical_spec_text,
            product_type=block.product_type
        )
        print(f"Block {i}: Label='{block.label}', Excluded={excluded}")

if __name__ == "__main__":
    test_exclusion_status()
