from __future__ import annotations

from src.ai.vector_index import SimpleVectorIndexer


def test_vector_indexer_builds_stable_vector_document() -> None:
    indexer = SimpleVectorIndexer(dimensions=64)
    document = indexer.build_document(
        ma_tbmt="TBMT-001",
        device_index=1,
        device_label="Camera IP Dome",
        product_type="Camera",
        supplier="Axis",
        product_name="AXIS P3265-LVE",
        datasheet_url="https://www.axis.com/datasheet.pdf",
        product_profile_text="model_hint: P3265-LVE",
    )

    assert document.vector_key.startswith("TBMT-001:1:camera:")
    assert "supplier: Axis" in document.content
    assert document.embedding_json.startswith("[")
    assert document.embedding_json.endswith("]")


def test_vector_indexer_returns_zero_vector_for_empty_text() -> None:
    indexer = SimpleVectorIndexer(dimensions=32)
    vector = indexer.embed_text("")
    assert len(vector) == 32
    assert all(value == 0.0 for value in vector)
