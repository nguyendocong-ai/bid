"""Parser for structured hardware specification extraction."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict
from typing import Any


@dataclass
class HardwareSpec:
    """Structured hardware specification."""

    product_type: str
    specifications: dict[str, Any]

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        """Convert to JSON."""
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    def to_key_value(self) -> str:
        """Convert to readable key-value format."""
        lines = [f"Product: {self.product_type}", ""]
        for key, value in self.specifications.items():
            if isinstance(value, list):
                lines.append(f"{key.replace('_', ' ').title()}: {', '.join(str(v) for v in value)}")
            else:
                lines.append(f"{key.replace('_', ' ').title()}: {value}")
        return "\n".join(lines)


class StructuredSpecParser:
    """Parser for converting unstructured hardware specs into key-value structure."""

    # Pattern recognition templates for common hardware categories
    CAMERA_KEYWORDS = {
        "sensor": (
            "cảm biến",
            "image sensor",
            "sensor",
            "cmos",
            "mp",
            "megapixel",
            "resolution",
        ),
        "encoding": (
            "encoding",
            "h.265",
            "h265",
            "h.264",
            "h264",
            "codec",
            "compression",
        ),
        "features": (
            "wdr",
            "day/night",
            "icr",
            "3d nr",
            "roi",
            "awb",
            "agc",
            "blc",
            "hlc",
            "image enhancement",
        ),
        "lens": (
            "lens",
            "focal",
            "mm",
            "fixed focal",
        ),
        "ir_range": (
            "ir",
            "infrared",
            "night vision",
            "illumination distance",
        ),
        "audio": (
            "micro",
            "microphone",
            "audio input",
            "audio output",
        ),
        "protocols": (
            "ipv6",
            "ipv4",
            "dns",
            "rtcp",
            "ntp",
            "rtp",
            "http",
            "https",
            "tcp/ip",
            "onvif",
            "rtsp",
        ),
        "alarm_events": (
            "alarm",
            "event",
            "tampering",
            "intrusion",
            "motion detection",
        ),
        "rating": (
            "ip67",
            "ip66",
            "ik10",
            "ik08",
            "protection level",
        ),
        "power": (
            "vdc",
            "poe",
            "802.3af",
            "802.3at",
            "power",
        ),
        "streams": ("stream", "dual stream", "sub-stream"),
        "browsers": ("browser", "ie", "chrome", "firefox"),
    }

    def parse(self, raw_spec_text: str, product_type: str = "Camera") -> HardwareSpec:
        """
        Parse unstructured spec text into structured format.

        Args:
            raw_spec_text: Unstructured specification text
            product_type: Type of hardware (e.g., "Camera", "Server")

        Returns:
            HardwareSpec with extracted key-value pairs
        """
        specs = self._extract_specifications(raw_spec_text)
        return HardwareSpec(product_type=product_type, specifications=specs)

    def _extract_specifications(self, text: str) -> dict[str, Any]:
        """Extract specifications from text."""
        specs: dict[str, Any] = {}
        lines = [line.strip() for line in text.split("\n") if line.strip()]
        text_lower = " ".join(lines).lower()

        # Extract sensor/resolution - improved pattern
        sensor_match = re.search(
            r"cảm biến.*?(\d+\.?\d*/\d+\.?\d*\"?\s*\d+\.?\d*\s*mp.*?)(?:,|hỗ trợ|encoding|support)",
            text,
            re.IGNORECASE,
        )
        if sensor_match:
            specs["sensor"] = self._clean_match(sensor_match.group(1))
        else:
            # Fallback: look for MP resolution pattern
            fallback_match = re.search(
                r"(\d+\.?\d*/\d+\.?\d*\".*?\d{3,4}\s*[×x]\s*\d{3,4}.*?fps)",
                text,
                re.IGNORECASE,
            )
            if fallback_match:
                specs["sensor"] = self._clean_match(fallback_match.group(1))

        # Extract video encoding
        encodings = []
        if re.search(r"h\.?265|hevc", text_lower):
            encodings.append("H.265")
        if re.search(r"h\.?264|avc", text_lower):
            encodings.append("H.264")
        if encodings:
            specs["video_encoding"] = encodings

        # Extract features (WDR, Day/Night, etc.) - find line with these keywords
        features_line_match = re.search(
            r"(wdr|day/night|icr|3d\s*nr).*?(?=hỗ trợ|support|\.)",
            text,
            re.IGNORECASE,
        )
        if features_line_match:
            features_text = features_line_match.group(0)
            features = [f.strip() for f in re.split(r"[,;]", features_text) if f.strip()]
            specs["features"] = features[:8]  # Limit to 8 features

        # Extract lens info
        lens_match = re.search(r"(\d+\.?\d*\s*mm\s*(?:fixed\s*)?(?:focal|lens)?)", text, re.IGNORECASE)
        if lens_match:
            specs["lens"] = self._clean_match(lens_match.group(1))

        # Extract IR range
        ir_match = re.search(r"ir.*?(\d+)\s*(?:mtr|meter|m)(?:\s|$)", text_lower)
        if ir_match:
            specs["ir_range"] = f"{ir_match.group(1)} Meter"

        # Extract audio capabilities - specific lines
        audio_match = re.search(
            r"(micro.*?(?:audio\s*(?:input|output))?.*?)(?:hỗ trợ|support|alarm)",
            text,
            re.IGNORECASE,
        )
        if audio_match:
            specs["audio"] = self._clean_match(audio_match.group(1))

        # Extract protocols - after "Hỗ trợ các giao thức:"
        proto_match = re.search(
            r"(?:giao\s*thức|protocol)[:;]?\s*(.+?)(?:alarm|event|security|\.|$)",
            text,
            re.IGNORECASE,
        )
        if proto_match:
            proto_text = proto_match.group(1)
            protocols = [p.strip() for p in re.split(r"[,;]", proto_text) if p.strip() and len(p.strip()) > 2]
            specs["protocols"] = protocols[:12]

        # Extract alarm events - specific section
        alarm_match = re.search(
            r"(?:alarm\s*event|sự\s*kiện)[:;]?\s*(.+?)(?:hỗ trợ|support|đáp\s*ứng|meet|\.)",
            text,
            re.IGNORECASE,
        )
        if alarm_match:
            alarm_text = alarm_match.group(1)
            events = [e.strip() for e in re.split(r"[,;]", alarm_text) if e.strip() and len(e.strip()) > 3]
            specs["alarm_events"] = events[:12]

        # Extract stream info
        stream_match = re.search(r"((?:\d+\s*)?(?:dual|triple|multi)\s*stream)", text, re.IGNORECASE)
        if stream_match:
            specs["streams"] = self._clean_match(stream_match.group(1))

        # Extract rating (IP67, IK10, etc.)
        rating_match = re.search(r"(ip\d+\s*&?\s*ik\d+|ip\d+|ik\d+)", text_lower)
        if rating_match:
            specs["rating"] = self._clean_match(rating_match.group(0)).upper()

        # Extract power info
        power_parts = []
        if re.search(r"\d+\s*vdc", text_lower):
            power_match = re.search(r"(\d+\s*vdc)", text_lower)
            if power_match:
                power_parts.append(self._clean_match(power_match.group(1)))
        if re.search(r"poe|802\.3", text_lower):
            poe_match = re.search(r"(poe|802\.3\w+)", text_lower)
            if poe_match:
                power_parts.append(self._clean_match(poe_match.group(1)))
        if power_parts:
            specs["power"] = " / ".join(power_parts)

        # Extract supported browsers
        browser_match = re.search(
            r"(?:trình\s*duyệt|browser)s?[:;]?\s*(.+?)(?:đáp\s*ứng|meet|\.)",
            text,
            re.IGNORECASE,
        )
        if browser_match:
            browser_text = browser_match.group(1)
            browsers = [b.strip() for b in re.split(r"[,;]", browser_text) if b.strip() and len(b.strip()) > 1]
            specs["browsers"] = browsers[:5]

        return specs

    @staticmethod
    def _extract_list_items(
        text: str,
        keywords: tuple[str, ...] | None = None,
        separator_patterns: list[str] | None = None,
    ) -> list[str]:
        """Extract list items from text."""
        if separator_patterns is None:
            separator_patterns = [r",", r";", r"and", "và"]

        if keywords:
            # Find lines containing keywords
            results = []
            for kw in keywords:
                if kw in text:
                    # Extract context around keyword
                    match = re.search(rf"\b{kw}[^\,\;\.]*", text)
                    if match:
                        results.append(match.group(0).strip())
            return results

        # Extract all comma/semicolon separated items
        pattern = r"[^,;]+"
        items = [item.strip() for item in re.findall(pattern, text) if item.strip()]
        return list(dict.fromkeys(items))[:15]  # Deduplicate and limit

    @staticmethod
    def _extract_section_after_keyword(
        text_lower: str,
        lines: list[str],
        keyword: str,
    ) -> str:
        """Extract text section after a keyword."""
        idx = text_lower.find(keyword)
        if idx < 0:
            return ""
        end_idx = min(idx + 500, len(text_lower))
        return text_lower[idx:end_idx]

    @staticmethod
    def _clean_match(text: str) -> str:
        """Clean matched text."""
        return re.sub(r"\s+", " ", text).strip()


# Example usage and test
if __name__ == "__main__":
    camera_spec = """
    IR Fixed-Focal Dome Network Camera
    1 | IR Fixed-Focal Dome Network Camera | IR Fixed-Focal Dome Network Camera | Cảm biến tối thiểu 1/2.9" 4MP PS CMOS, 4 MP (2688 ×1520) @25/30 fps,
    Hỗ trợ chuẩn H.265, H.264 encoding
    WDR (≥120dB), Day/Night (ICR), 3D NR, ROI, AWB, AGC, BLC, HLC.
    Hỗ trợ tối thiểu Dual stream, 3.6 mm Fixed Lens và dải IR tối thiểu 30 Mtr
    Micro tích hợp, tối thiểu 1 kênh Audio input và 1 kênh Audio output.
    Hỗ trợ các giao thức: IPv6, IPv4, DNS,RTCP, NTP, RTP, HTTP, HTTPS, TCP/IP, PPPoE, NFS, UDP, ICMP, SSL, DHCP, SMTP, RTSPS, ONVIF (Profie S, Profie G, Profie T); SFTP, NAS….
    Alarm event: Network disconnection, IP conflict, illegal access, Motion detection, Video tampering, Tripwire, Intrusion, Scene changing, Audio detection, External alarm, SMD, Security exception.
    Hỗ trợ SDK, API, và đáp ứng các tiêu chuẩn an toàn theo qui định.
    Hỗ trợ các trình duyệt IE, Chrome, Firefox
    Đáp ứng chuẩn IP67 & IK10, 12 VDC/PoE (802.3af)
    """

    parser = StructuredSpecParser()
    result = parser.parse(camera_spec, product_type="IR Fixed-Focal Dome Network Camera")

    print("=== JSON Format ===")
    print(result.to_json())
    print("\n=== Key-Value Format ===")
    print(result.to_key_value())
