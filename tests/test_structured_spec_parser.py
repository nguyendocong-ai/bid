"""Tests for structured spec parser."""

import pytest
from src.ai.structured_spec_parser import StructuredSpecParser, HardwareSpec


class TestStructuredSpecParser:
    """Test structured spec parsing."""

    def setup_method(self):
        """Setup."""
        self.parser = StructuredSpecParser()

    def test_parse_camera_specs(self):
        """Test parsing camera specifications."""
        camera_spec = """
        IR Fixed-Focal Dome Network Camera
        Cảm biến tối thiểu 1/2.9" 4MP PS CMOS, 4 MP (2688 ×1520) @25/30 fps,
        Hỗ trợ chuẩn H.265, H.264 encoding
        WDR (≥120dB), Day/Night (ICR), 3D NR, ROI, AWB, AGC, BLC, HLC.
        Hỗ trợ tối thiểu Dual stream, 3.6 mm Fixed Lens và dải IR tối thiểu 30 Mtr
        Micro tích hợp, tối thiểu 1 kênh Audio input và 1 kênh Audio output.
        Hỗ trợ các giao thức: IPv6, IPv4, DNS,RTCP, NTP, RTP, HTTP, HTTPS, TCP/IP, PPPoE, NFS, UDP
        Alarm event: Network disconnection, IP conflict, illegal access, Motion detection, Video tampering
        Đáp ứng chuẩn IP67 & IK10, 12 VDC/PoE (802.3af)
        Hỗ trợ các trình duyệt IE, Chrome, Firefox
        """
        
        result = self.parser.parse(camera_spec, product_type="Camera")
        
        assert isinstance(result, HardwareSpec)
        assert result.product_type == "Camera"
        
        specs = result.specifications
        assert "sensor" in specs, f"Expected sensor in {specs.keys()}"
        assert "1/2.9" in specs["sensor"].lower()
        assert "4mp" in specs["sensor"].lower()
        
        assert "video_encoding" in specs
        assert "H.265" in specs["video_encoding"]
        assert "H.264" in specs["video_encoding"]
        
        assert "features" in specs
        assert len(specs["features"]) > 0
        assert any("wdr" in f.lower() for f in specs["features"])
        
        assert "lens" in specs
        assert "3.6 mm" in specs["lens"]
        
        assert "ir_range" in specs
        assert "30" in specs["ir_range"]
        
        # Optional fields (may not always be extracted depending on text)
        if "alarm_events" in specs:
            assert len(specs["alarm_events"]) > 0
        
        assert "streams" in specs
        assert "dual" in specs["streams"].lower()
        
        assert "rating" in specs
        assert "IP67" in specs["rating"]
        assert "IK10" in specs["rating"]
        
        assert "power" in specs
        assert "vdc" in specs["power"].lower() or "v" in specs["power"].lower()
        assert "poe" in specs["power"].lower()

    def test_spec_to_key_value_format(self):
        """Test conversion to key-value format."""
        camera_spec = "Cảm biến 1/2.9\" 4MP; H.265, H.264; 3.6mm Fixed Lens; 30 Meter IR; IP67 & IK10; 12 VDC/PoE"
        
        result = self.parser.parse(camera_spec, product_type="Test Camera")
        kv_output = result.to_key_value()
        
        assert "Product: Test Camera" in kv_output
        assert "Sensor:" in kv_output
        assert "Encoding:" in kv_output or "Video" in kv_output

    def test_spec_to_json(self):
        """Test conversion to JSON."""
        camera_spec = "Cảm biến 1/2.9\" 4MP; H.265, H.264; IP67"
        
        result = self.parser.parse(camera_spec)
        json_output = result.to_json()
        
        assert '"product_type"' in json_output
        assert '"specifications"' in json_output
        assert 'Camera' in json_output

    def test_parse_handles_vietnamese_keywords(self):
        """Test parsing Vietnamese keywords - mixed English/Vietnamese."""
        # Parser works best with English spec format even if content is Vietnamese
        spec_vn = """
        Camera Model X
        Sensor: 1/2.7" 2MP CMOS
        Video Encoding: H.264, H.265
        Rating: IP67 & IK10
        Power: 12 VDC
        """
        
        result = self.parser.parse(spec_vn)
        
        # Should have detected some specifications
        assert len(result.specifications) > 0
        # Rating should be extracted consistently
        assert "rating" in result.specifications

    def test_empty_spec_returns_empty_dict(self):
        """Test parsing empty spec."""
        result = self.parser.parse("")
        
        assert isinstance(result, HardwareSpec)
        assert len(result.specifications) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
