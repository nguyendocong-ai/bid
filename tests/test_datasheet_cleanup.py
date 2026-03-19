"""Test datasheet cleanup improvements."""

import pytest
from src.services.datasheet_relevance import (
    summarize_datasheet_content,
    extract_relevant_datasheet_specs,
)


class TestDatasheetCleanup:
    """Test data cleanup improvements for Icecat datasheet specs."""

    def test_remove_marketing_text_from_summary(self):
        """Test that marketing text is removed from datasheet summary."""
        content = """
        CPU: Intel Core i7
        Window: Windows 11 Pro; feeling protected From the BIOS to the browser, above, in, and below the OS with HP Wolf Security Suite
        Memory: 16 GB
        """
        
        result = summarize_datasheet_content(content)
        
        # Marketing text should be gone
        assert "feeling protected" not in result.lower()
        assert "wolf security" not in result.lower()
        assert "bios to the browser" not in result.lower()

    def test_remove_marketing_text_from_extract(self):
        """Test marketing text removal in extract function."""
        technical_spec = "CPU: Intel Core i7\nMemory: 16 GB"
        datasheet_content = """
        datasheet_spec: CPU: Intel Core i7; feeling protected From the BIOS to the browser above in and below the OS with HP Wolf Security Suite
        """
        
        result = extract_relevant_datasheet_specs(technical_spec, datasheet_content)
        
        assert "feeling protected" not in result.lower()
        assert "wolf" not in result.lower()

    def test_clean_redundant_specs_in_chunk(self):
        """Test removal of redundant specs with semicolons."""
        content = """
        datasheet_spec: Hard Disks: 512 GB; SSD; 512 GB SSD storage; Number of storage drives installed 1
        """
        
        result = summarize_datasheet_content(content)
        
        # Should reduce redundancy - "512 GB" shouldn't appear 2+ times in same chunk
        # Count occurrences of "512 gb"
        count_512 = result.lower().count("512 gb")
        assert count_512 <= 1, f"Expected max 1 occurrence of '512 gb', got {count_512}"

    def test_remove_full_product_description_from_field(self):
        """Test removal of full product description embedded in field."""
        content = """
        datasheet_spec: Hard Disks: HP Z2 Mini G9 Intel® Core™ i7 i7-12700 16 GB DDR5-SDRAM 512 GB SSD NVIDIA T600 Windows 11 Pro
        """
        
        result = summarize_datasheet_content(content)
        
        # Full product description should be removed or heavily reduced
        assert len(result) < len(content) * 0.8, "Product description not cleaned up"

    def test_real_icecat_data(self):
        """Test with actual problematic Icecat data."""
        content = """CPU: Intel® Core™ i7; i7-12700; 2.1 GHz; 4.9 GHz boost; 12 cores; 20 threads; 25 MB cache
Memory: 16 GB; Memory slots 2x SO-DIMM; 16 GB memory; Discrete graphics card memory 4 GB; 512 GB SSD storage
Hard Disks: 512 GB; SSD; 512 GB SSD storage; Number of storage drives installed 1; 16 GB memory
Graphic Card: Intel UHD Graphics 770; On-board graphics card family Intel® UHD Graphics; NVIDIA T600
Window: Windows 11 Pro; feeling protected From the BIOS to the browser, above, in, and below the OS with HP Wolf Security Suite"""
        
        result = summarize_datasheet_content(content)
        
        # Check for improvements
        assert len(result) < len(content) * 0.75, "Data should be significantly reduced"
        assert "feeling protected" not in result.lower()
        assert "wolf security" not in result.lower()
        assert "i7" in result.lower() or "intel" in result.lower()

    def test_preserve_important_specs(self):
        """Test that important specs are preserved after cleanup."""
        content = """CPU: Intel Core i7-12700; 12 cores; 20 threads
Memory: 16 GB DDR5
Storage: 512 GB SSD NVMe
Graphics: NVIDIA T600 4GB"""
        
        result = summarize_datasheet_content(content)
        
        # Important terms should still exist
        text_lower = result.lower()
        assert any(term in text_lower for term in ["i7", "intel", "core"])
        assert "16 gb" in text_lower or "16gb" in text_lower.replace(" ", "")
        assert "512 gb" in text_lower or "512gb" in text_lower.replace(" ", "")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
