from __future__ import annotations

from src.services.dahua_datasheet_detection import DahuaDatasheetDetector


class CatalogAuthority:
    """Service to determine permissions and capabilities for catalog items."""

    def __init__(self):
        self.dahua_detector = DahuaDatasheetDetector()

    def is_editable(
        self,
        *,
        datasheet_url: str | None = None,
        supplier: str | None = None,
        is_debug: bool = False
    ) -> bool:
        """
        Check if a datasheet's specifications are allowed to be edited.
        Currently allowed:
        1. Local catalog items (file:// URL)
        2. Dahua datasheets
        3. Any datasheet in debug mode
        """
        if is_debug:
            return True
        
        if not datasheet_url:
            return False

        # Ensure it is a PDF by checking the URL extension
        # We check the path part of the URL to ignore query parameters
        from urllib.parse import urlparse
        parsed = urlparse(datasheet_url)
        path = parsed.path.lower()
        if not path.endswith(".pdf") and not datasheet_url.lower().startswith("file://"):
            # If it's a file:// URL, we might want to be more lenient, 
            # but usually they also end in .pdf. 
            # For now, let's enforce .pdf extension unless it's a local file that might have no extension but is a PDF.
            # Actually, let's just check for .pdf for all to be safe.
            if not datasheet_url.lower().endswith(".pdf"):
                return False

        # 1. Local catalog items are always editable (if they passed the PDF check or we allow them anyway)
        if datasheet_url.lower().startswith("file://"):
            return True

        # 2. Dahua datasheets are editable
        detection = self.dahua_detector.detect(
            datasheet_url=datasheet_url,
            supplier=supplier
        )
        if detection.is_dahua_datasheet:
            return True

        return False
