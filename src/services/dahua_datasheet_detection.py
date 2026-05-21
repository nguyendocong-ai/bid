from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class DahuaDetectionResult:
    is_dahua_datasheet: bool
    confidence: float
    signals: list[str]


class DahuaDatasheetDetector:
    """Service to detect if a datasheet belongs to Dahua."""

    DAHUA_KEYWORDS = {
        "dahua",
        "dahuasecurity",
        "dahua-security",
        "dahuavietnam",
    }
    COMPETITOR_HOST_KEYWORDS = (
        "axis.com",
        "hikvision.com",
        "panasonic.com",
        "juniper.net",
        "seagate.com",
        "lg.com",
        "synology.com",
        "fujitsu.com",
        "lenovo.com",
        "corning.com",
        "legrand.com",
        "westerndigital.com",
        "boschsecurity.com",
        "kramerav.com",
        "panduit.com",
        "toshiba.com",
        "supermicro.com",
    )
    NON_DATASHEET_PATH_RE = re.compile(
        r"(users?[-_\s]?manual|operation[-_\s]?manual|\bmanual\b|"
        r"catalog[_-]|[_-]catalog|\bcatalog(?:ue)?\b|"
        r"products?[-_\s]?selection|selection[-_\s]?guide|"
        r"leaflet[_-]|[_-]leaflet|\bleaflet\b|"
        r"brochure[_-]|[_-]brochure|\bbrochure\b|"
        r"application[-_\s]?guide|quick[-_\s]?start|installation[-_\s]?guide|\bqsg\b)",
        re.IGNORECASE,
    )

    def detect(
        self,
        *,
        datasheet_url: str | None = None,
        supplier: str | None = None,
        product_name: str | None = None,
        datasheet_spec_text: str | None = None,
        metadata_supplier: str | None = None,
    ) -> DahuaDetectionResult:
        signals = []
        score = 0.0

        if datasheet_url:
            parsed = urlparse(datasheet_url)
            host = parsed.netloc.lower()
            path = parsed.path.lower()
            if self.NON_DATASHEET_PATH_RE.search(path):
                return DahuaDetectionResult(
                    is_dahua_datasheet=False,
                    confidence=0.0,
                    signals=[f"non_datasheet_path: {parsed.path}"],
                )
            if any(keyword in host for keyword in self.COMPETITOR_HOST_KEYWORDS):
                return DahuaDetectionResult(
                    is_dahua_datasheet=False,
                    confidence=0.0,
                    signals=[f"competitor_host: {host}"],
                )

        # 1. Check metadata supplier (highest priority)
        if metadata_supplier and any(k in metadata_supplier.lower() for k in self.DAHUA_KEYWORDS):
            signals.append(f"metadata_supplier_match: {metadata_supplier}")
            score = max(score, 1.0)

        if supplier and any(k in supplier.lower() for k in self.DAHUA_KEYWORDS):
            signals.append(f"supplier_match: {supplier}")
            score = max(score, 1.0)

        # 2. Check URL
        if datasheet_url:
            url_lower = datasheet_url.lower()
            if any(k in url_lower for k in self.DAHUA_KEYWORDS):
                signals.append(f"url_match: {datasheet_url}")
                score = max(score, 0.95)

        # 3. Check product name (often starts with DH- or DHI-)
        if product_name:
            pn_upper = product_name.upper()
            if pn_upper.startswith(("DH-", "DHI-", "IPC-HFW", "IPC-HDW")):
                signals.append(f"product_name_prefix_match: {product_name}")
                score = max(score, 0.9)
            elif "DAHUA" in pn_upper:
                signals.append(f"product_name_keyword_match: {product_name}")
                score = max(score, 0.85)

        # 4. Check spec text (look for Dahua Technology, etc.)
        if datasheet_spec_text:
            text_upper = datasheet_spec_text.upper()
            text_lower = datasheet_spec_text.lower()
            if "DAHUA TECHNOLOGY" in text_upper:
                signals.append("spec_text_exact_match: DAHUA TECHNOLOGY")
                score = max(score, 0.9)
            elif "DAHUA" in text_upper:
                signals.append("spec_text_keyword_match")
                score = max(score, 0.7)
            
            # Check for common Dahua model prefixes
            dahua_patterns = ["ipc-hfw", "ipc-hdw", "ipc-hdbw", "dh-"]
            if any(p in text_lower for p in dahua_patterns):
                signals.append("spec_text_model_prefix_match")
                score = max(score, 0.8)

        is_dahua = score >= 0.8
        return DahuaDetectionResult(
            is_dahua_datasheet=is_dahua,
            confidence=score,
            signals=signals,
        )
