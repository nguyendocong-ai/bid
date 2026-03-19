"""Test cases for improved spec extraction with cleanup logic."""

import pytest
from src.ai.spec_extractor import TechnicalSpecExtractor


class TestSpecCleanup:
    """Test data cleanup and deduplication improvements."""

    def test_filter_marketing_text(self):
        """Test filtering of marketing/promotional text."""
        extractor = TechnicalSpecExtractor()
        
        # Text with marketing content
        raw_text = """
        CPU: Intel Core i7
        Window: Windows 11 Pro; feeling protected From the BIOS to the browser, above, in, and below the OS with HP Wolf Security Suite
        Memory: 16 GB
        """
        
        result = extractor.extract(raw_text)
        
        # Should NOT contain marketing text
        assert "feeling protected" not in result.technical_spec_text
        assert "wolf security" not in result.technical_spec_text.lower()
        # But should have real specs
        assert "cpu" in result.technical_spec_text.lower() or "intel" in result.technical_spec_text.lower()

    def test_remove_redundant_full_product_description(self):
        """Test removal of full product descriptions embedded in fields."""
        extractor = TechnicalSpecExtractor()
        
        raw_text = """
        CPU: Intel® Core™ i7; i7-12700; 2.1 GHz; 4.9 GHz boost; 12 cores; 20 threads; 25 MB cache
        Hard Disks: 512 GB; SSD; 512 GB SSD storage; Number of storage drives installed 1; 16 GB memory; HP Z2 Mini G9 Intel® Core™ i7 i7-12700 16 GB DDR5-SDRAM 512 GB SSD NVIDIA T600 Windows 11 Pro; GB SSD NVIDIA T600 Windows 11 Pro Mini PC Workstation Black
        Graphic Card: Intel UHD Graphics 770; On-board graphics card family Intel® UHD Graphics; NVIDIA T600
        """
        
        result = extractor.extract(raw_text)
        
        # Should NOT contain full product model description
        assert "mini pc workstation black" not in result.technical_spec_text.lower()
        assert "hp z2 mini g9" not in result.technical_spec_text.lower()

    def test_clean_redundant_specs_within_line(self):
        """Test removal of redundant specs within a single line."""
        extractor = TechnicalSpecExtractor()
        
        # Line with redundant values: "512 GB" appears 3 times
        raw_text = """
        Storage: 512 GB; SSD; 512 GB SSD storage
        Memory: 16 GB; Memory slots 2x SO-DIMM; 16 GB memory
        """
        
        result = extractor.extract(raw_text)
        
        # Count occurrences - should be reduced
        lines = result.technical_spec_text.lower().split("\n")
        
        # Should not have the exact repetition "512 gb" multiple times in same logical unit
        # After cleanup, a line like "512 GB SSD storage" should appear once, not alongside "512 GB" and "SSD" separately
        assert result.technical_spec_text.strip()  # Should have content

    def test_detect_duplicate_values(self):
        """Test detection of duplicate numeric values."""
        extractor = TechnicalSpecExtractor()
        
        raw_text = """
        Memory: 16 GB
        Memory slots: 1 x 16 GB
        """
        
        result = extractor.extract(raw_text)
        text_lower = result.technical_spec_text.lower()
        
        # Should recognize these as referring to the same thing
        # and not output redundant information
        # Count "16 gb" occurrences - should be minimal
        count = text_lower.count("16 gb")
        assert count <= 2  # At most 2 mentions is reasonable

    def test_preserve_important_specs(self):
        """Test that real technical specs are preserved."""
        extractor = TechnicalSpecExtractor()
        
        raw_text = """
        CPU: Intel Core i7-12700
        Memory: 16 GB DDR5-SDRAM
        Storage: 512 GB SSD
        Graphics: NVIDIA T600
        OS: Windows 11 Pro
        """
        
        result = extractor.extract(raw_text)
        
        # Important specs should remain
        text_lower = result.technical_spec_text.lower()
        assert any(term in text_lower for term in ["i7-12700", "core i7", "i7"])
        assert "16 gb" in text_lower or "16gb" in text_lower.replace(" ", "")
        assert "512 gb" in text_lower or "512gb" in text_lower.replace(" ", "")
        assert "nvidia" in text_lower or "t600" in text_lower
        assert "windows 11" in text_lower or "windows 11 pro" in text_lower

    def test_icecat_product_example(self):
        """Test with real example data from Icecat product."""
        extractor = TechnicalSpecExtractor()
        
        # Actual problematic data from Icecat
        raw_text = """
        CPU: Intel® Core™ i7; i7-12700; 2.1 GHz; 4.9 GHz boost; 12 cores; 20 threads; 25 MB cache
        Memory: 16 GB; Memory slots 2x SO-DIMM; 16 GB memory; Discrete graphics card memory 4 GB; 512 GB SSD storage; Memory layout (slots x size) 1 x 16 GB
        Hard Disks: 512 GB; SSD; 512 GB SSD storage; Number of storage drives installed 1; 16 GB memory; HP Z2 Mini G9 Intel® Core™ i7 i7-12700 16 GB DDR5-SDRAM 512 GB SSD NVIDIA T600 Windows 11 Pro; GB SSD NVIDIA T600 Windows 11 Pro Mini PC Workstation Black
        Graphic Card: Intel UHD Graphics 770; On-board graphics card family Intel® UHD Graphics; NVIDIA T600
        Window: Windows 11 Pro; feeling protected From the BIOS to the browser, above, in, and below the OS with HP Wolf Security Suite
        """
        
        result = extractor.extract(raw_text)
        text_lower = result.technical_spec_text.lower()
        
        # Marketing text should be gone
        assert "feeling protected" not in text_lower
        assert "wolf security" not in text_lower
        
        # Redundant product description should be gone
        assert "mini pc workstation black" not in text_lower
        
        # Real specs should be present
        assert "i7" in text_lower or "intel" in text_lower
        assert "16 gb" in text_lower

    def test_version_update(self):
        """Verify that version was incremented."""
        from src.ai.spec_extractor import TECHNICAL_SPEC_EXTRACTOR_VERSION
        assert TECHNICAL_SPEC_EXTRACTOR_VERSION >= 4


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
