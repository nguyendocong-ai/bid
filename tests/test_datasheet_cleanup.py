"""Test datasheet cleanup improvements."""

import pytest
from src.services.datasheet_relevance import (
    summarize_datasheet_content,
    extract_relevant_datasheet_specs,
    format_technical_spec_text_for_display,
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

    def test_extract_relevant_datasheet_specs_keeps_inline_flattened_hdd_reliability_fields(self):
        """Flattened HDD requirement lines should still surface reliability/performance specs."""
        technical_spec = (
            "1.6 O cung HDD Dung luong: 8TB Cai 5 STT Danh muc hang hoa thiet bi "
            "Toc do quay o cung (RPM) >= 7200 RPM "
            "Thoi gian trung binh giua cac lan hong hoc (MTBF, hours) >= 2.000.000 gio "
            "Gio bat nguon moi nam (Power-On Hours per Year) >= 8,760 "
            "Bytes per Sector >= 512 "
            "Non-recoverable Read Errors per Bits Read: 1 sector per 10E15 "
            "Toc do truyen lien tuc OD >= 255MB/s "
            "Do tre trung binh (ms) <= 4.16"
        )
        datasheet_content = """
        HDD capacity: 8 TB
        HDD speed: 7200 RPM
        Mean time to failure (MTTF): 2000000 h
        Power-On Hours per Year: 8760
        Bytes per Sector: 512
        Non-recoverable Read Errors per Bits Read: 1 sector per 10E15
        Sustained transfer rate OD: 255 MB/s
        Average latency: 4.16 ms
        """

        formatted = format_technical_spec_text_for_display(technical_spec)
        extracted = extract_relevant_datasheet_specs(technical_spec, datasheet_content)

        assert "Toc do quay:" in formatted
        assert "MTBF:" in formatted
        assert "Gio bat nguon moi nam:" in formatted
        assert "Bytes per Sector:" in formatted
        assert "Read Errors:" in formatted or "Non-recoverable Read Errors per Bits Read:" in formatted
        assert "Toc do truyen OD:" in formatted
        assert "Do tre trung binh:" in formatted

        assert "7200 RPM" in extracted
        assert "2000000" in extracted
        assert "8760" in extracted
        assert "Bytes per Sector: 512" in extracted
        assert "1 sector per 10E15" in extracted
        assert "255 MB/s" in extracted
        assert "4.16 ms" in extracted


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
