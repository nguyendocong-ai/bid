from __future__ import annotations

from dataclasses import dataclass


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
