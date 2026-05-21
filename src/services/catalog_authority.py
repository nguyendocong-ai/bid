from __future__ import annotations

from urllib.parse import urlparse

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
        product_name: str | None = None,
        datasheet_spec_text: str | None = None,
        is_debug: bool = False,
    ) -> bool:
        """
        Check if a datasheet's specifications are allowed to be edited.
        Only Dahua PDF datasheets are editable.
        """
        if not datasheet_url:
            return False

        parsed = urlparse(datasheet_url)
        path = parsed.path.lower()

        # Check the path first so query parameters do not hide the extension.
        if not path.endswith(".pdf") and not datasheet_url.lower().startswith("file://"):
            if not datasheet_url.lower().endswith(".pdf"):
                return False

        detection = self.dahua_detector.detect(
            datasheet_url=datasheet_url,
            supplier=supplier,
            product_name=product_name,
            datasheet_spec_text=datasheet_spec_text,
        )
        return detection.is_dahua_datasheet
