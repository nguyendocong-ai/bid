from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from src.ai.spec_extractor import TechnicalSpecExtractor
from src.ai.vector_index import SimpleVectorIndexer
from src.db.repository import (
    DatasheetMetadataInsertData,
    DatasheetNormalizedSpecInsertData,
    DatasheetStructuredSpecInsertData,
    DatasheetTextCacheInsertData,
    ProductVectorInsertData,
    TbmtHardwareRepository,
)
from src.files.extractor import DocumentTextExtractor, UnsupportedFormatError
from src.services.datasheet_metadata import infer_datasheet_metadata_enrichment
from src.services.datasheet_normalized_specs import (
    build_normalized_specs_content_hash,
    extract_normalized_structured_specs,
    serialize_normalized_datasheet_specs,
    supports_normalized_specs,
)
from src.services.datasheet_structured_specs import (
    build_structured_specs_content_hash,
    serialize_structured_datasheet_specs,
)

if TYPE_CHECKING:
    from src.config import Settings


@dataclass(frozen=True)
class LocalCatalogItem:
    product_type: str
    product_name: str
    supplier: str | None
    datasheet_url: str
    spec_text: str
    raw_text: str


class LocalCatalogBuilder:
    def __init__(self, settings: Settings, logger=None):
        self.settings = settings
        self.logger = logger
        self.extractor = DocumentTextExtractor(logger=logger, enable_ocr_fallback=True)
        self.spec_extractor = TechnicalSpecExtractor()
        self.vector_indexer = SimpleVectorIndexer.from_settings(settings)

    def process_directory(self, directory_path: str | Path) -> list[LocalCatalogItem]:
        root = Path(directory_path)
        if not root.is_dir():
            raise FileNotFoundError(f"Directory not found: {directory_path}")

        items: list[LocalCatalogItem] = []
        # Support PDF, DOCX, XLSX
        extensions = {".pdf", ".docx", ".xlsx"}
        
        files = [p for p in root.glob("**/*") if p.suffix.lower() in extensions]
        total_files = len(files)
        
        if self.logger:
            self.logger.info(f"Scanning directory {directory_path}, found {total_files} candidate files")

        for idx, file_path in enumerate(files, start=1):
            try:
                if self.logger:
                    self.logger.info(f"[{idx}/{total_files}] Processing {file_path.name}")
                
                item = self._process_file(file_path)
                if item:
                    items.append(item)
            except Exception as exc:
                if self.logger:
                    self.logger.error(f"Failed to process {file_path}: {exc}")
        
        return items

    def _process_file(self, file_path: Path) -> LocalCatalogItem | None:
        try:
            raw_text = self.extractor.extract_text(file_path)
        except UnsupportedFormatError:
            return None
        except Exception:
            return None

        if not raw_text or not raw_text.strip():
            return None

        spec_result = self.spec_extractor.extract(raw_text)
        
        # Heuristics for local catalog:
        # 1. Product Name: use filename stem by default
        # 2. Supplier: try to extract from text or use "Local"
        product_name = file_path.stem
        supplier = self._infer_supplier(raw_text)

        return LocalCatalogItem(
            product_type=spec_result.product_type,
            product_name=product_name,
            supplier=supplier,
            datasheet_url=file_path.absolute().as_uri(),
            spec_text=spec_result.technical_spec_text or raw_text,
            raw_text=raw_text
        )

    def _infer_supplier(self, text: str) -> str | None:
        # Very basic supplier inference for local files
        text_lower = text.lower()
        if "dahua" in text_lower:
            return "Dahua"
        if "hikvision" in text_lower:
            return "Hikvision"
        if "axis" in text_lower:
            return "Axis"
        if "bosch" in text_lower:
            return "Bosch"
        if "hanwha" in text_lower:
            return "Hanwha"
        if "hp" in text_lower:
            return "HP"
        if "dell" in text_lower:
            return "Dell"
        if "cisco" in text_lower:
            return "Cisco"
        return None

    def build_insert_data(
        self, 
        items: list[LocalCatalogItem],
        start_index: int = 1
    ) -> tuple[
        list[ProductVectorInsertData],
        list[DatasheetTextCacheInsertData],
        list[DatasheetMetadataInsertData],
        list[DatasheetStructuredSpecInsertData],
        list[DatasheetNormalizedSpecInsertData]
    ]:
        vector_rows: list[ProductVectorInsertData] = []
        text_rows: list[DatasheetTextCacheInsertData] = []
        metadata_rows: list[DatasheetMetadataInsertData] = []
        structured_rows: list[DatasheetStructuredSpecInsertData] = []
        normalized_rows: list[DatasheetNormalizedSpecInsertData] = []

        for idx, item in enumerate(items, start=start_index):
            ma_tbmt = "LOCAL-CATALOG"
            
            document = self.vector_indexer.build_document(
                ma_tbmt=ma_tbmt,
                device_index=idx,
                device_label=f"{item.product_type} | {item.supplier or 'Local'}",
                product_type=item.product_type,
                supplier=item.supplier,
                product_name=item.product_name,
                datasheet_url=item.datasheet_url,
                product_profile_text=item.spec_text,
            )
            
            vector_rows.append(
                ProductVectorInsertData(
                    vector_key=document.vector_key,
                    ma_tbmt=ma_tbmt,
                    device_index=document.device_index,
                    product_type=document.product_type,
                    supplier=document.supplier,
                    product_name=document.product_name,
                    datasheet_url=document.datasheet_url,
                    content=document.content,
                    embedding=document.embedding_json,
                )
            )
            
            text_rows.append(
                DatasheetTextCacheInsertData(
                    datasheet_url=item.datasheet_url,
                    raw_text=item.raw_text,
                )
            )
            
            metadata_enrichment = infer_datasheet_metadata_enrichment(
                product_type=item.product_type,
                product_name=item.product_name,
                datasheet_content=item.raw_text,
            )
            
            metadata_rows.append(
                DatasheetMetadataInsertData(
                    datasheet_url=item.datasheet_url,
                    product_type=item.product_type,
                    product_subtype=metadata_enrichment.product_subtype,
                    supplier=item.supplier,
                    product_name=item.product_name,
                    model_hint=None,
                    capabilities=metadata_enrichment.capabilities,
                    secondary_product_types=metadata_enrichment.secondary_product_types,
                    source_kind="local_catalog",
                    content_hash=hashlib.sha256(item.raw_text.encode("utf-8")).hexdigest(),
                )
            )
            
            # For now, we skip LLM-based structured extraction during bulk local ingestion
            # to keep it fast. Users can trigger backfill later if needed.
            
        return vector_rows, text_rows, metadata_rows, structured_rows, normalized_rows
