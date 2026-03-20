from __future__ import annotations

from types import SimpleNamespace

from src.services.pipeline import TbmtPipeline
from src.services.xnk_spec import XnkSpecHintProfile
from src.db.repository import ProductVectorMatch


def _build_pipeline_stub(*, min_chars: int = 220, hints: dict[str, str] | None = None) -> TbmtPipeline:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(xnk_spec_enrichment_min_chars=min_chars)
    pipeline._xnk_spec_hints_by_product_type = hints or {}
    pipeline._xnk_hint_profiles = []
    return pipeline


def test_pipeline_xnk_fallback_when_spec_empty() -> None:
    pipeline = _build_pipeline_stub(hints={"Camera": "IP camera, 4MP, PoE"})
    spec_text, product_type, mode = pipeline._enrich_spec_with_xnk(
        title="Mua sắm camera giám sát",
        raw_text="Yeu cau camera cho toa nha",
        technical_spec_text="",
        product_type="Hardware equipment",
    )

    assert "camera" in spec_text.lower()
    assert product_type == "Camera"
    assert mode == "fallback_empty_spec"


def test_pipeline_xnk_append_when_spec_short() -> None:
    pipeline = _build_pipeline_stub(
        min_chars=80,
        hints={"Network switch": "L2/L3 switch; VLAN; PoE budget"},
    )
    spec_text, product_type, mode = pipeline._enrich_spec_with_xnk(
        title="Mua switch core",
        raw_text="switch 48 port uplink 10G",
        technical_spec_text="Switch 48 port",
        product_type="Network switch",
    )

    assert "XNK hint:" in spec_text
    assert product_type == "Network switch"
    assert mode == "append_short_spec"


def test_pipeline_xnk_updates_product_type_only_when_spec_is_long() -> None:
    pipeline = _build_pipeline_stub(
        min_chars=20,
        hints={"Camera": "IP camera, 4MP, PoE"},
    )
    spec_text, product_type, mode = pipeline._enrich_spec_with_xnk(
        title="Mua camera",
        raw_text="camera",
        technical_spec_text=(
            "Thong so ky thuat chi tiet da du dai de khong append. "
            "Ho tro day du cac tham so do phan giai, fps, ong kinh, WDR, va giao thuc mang."
        ),
        product_type="Hardware equipment",
    )

    assert "XNK hint:" not in spec_text
    assert product_type == "Camera"
    assert mode == "product_type_only"


def test_pipeline_retrieve_vector_matches_does_not_force_xnk_when_repo_has_no_match() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=5,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(search_product_vector_matches=lambda **kwargs: [])

    block = SimpleNamespace(
        index=1,
        label="Camera dome",
        product_type="Camera",
        text="Yeu cau camera 4MP PoE",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name is None


def test_pipeline_retrieve_vector_matches_filters_camera_for_monitor_block() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=5,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="m1",
                product_type="Monitor",
                supplier="Panasonic",
                product_name="4MP Fixed Mini Dome IP Camera",
                datasheet_url="https://example.com/camera.pdf",
                score=0.95,
            ),
            ProductVectorMatch(
                vector_key="m2",
                product_type="Monitor",
                supplier="Samsung",
                product_name="Samsung 27 inch office monitor",
                datasheet_url="https://example.com/monitor.pdf",
                score=0.88,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="Màn hình giám sát",
        product_type="Monitor",
        text="Yêu cầu màn hình 27 inch Full HD",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Samsung 27 inch office monitor"
    assert "monitor.pdf" in (matches[0].datasheet_url or "")
    assert "camera.pdf" not in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_filters_camera_subtype_by_name() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=5,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="c1",
                product_type="Camera",
                supplier="Hikvision",
                product_name="4 MP Fixed Dome Network Camera",
                datasheet_url="https://example.com/dome.pdf",
                score=0.95,
            ),
            ProductVectorMatch(
                vector_key="c2",
                product_type="Camera",
                supplier="Hikvision",
                product_name="4 MP Fixed Bullet Network Camera",
                datasheet_url="https://example.com/bullet.pdf",
                score=0.90,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="Camera Bullet ngoài",
        product_type="Camera",
        text="Camera Bullet ngoài, 4MP, hồng ngoại",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "4 MP Fixed Bullet Network Camera"
    assert "bullet.pdf" in (matches[0].datasheet_url or "")
    assert "dome.pdf" not in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_filters_server_components() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=5,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="s1",
                product_type="Server",
                supplier="HP",
                product_name="HP Intel Xeon Silver 4510 processor 2.4 GHz",
                datasheet_url="https://example.com/cpu.pdf",
                score=0.94,
            ),
            ProductVectorMatch(
                vector_key="s2",
                product_type="Server",
                supplier="Dell",
                product_name="Dell rack server chassis 2U",
                datasheet_url="https://example.com/server.pdf",
                score=0.86,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="Thiết bị máy chủ",
        product_type="Server",
        text="Yêu cầu máy chủ rack",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Dell rack server chassis 2U"
    assert "server.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_accepts_requested_server_processor_component() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=5,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="s1",
                product_type="Server",
                supplier="HP",
                product_name="HP Intel Xeon Silver 4510 processor 2.4 GHz",
                datasheet_url="https://example.com/cpu.pdf",
                score=0.94,
            ),
            ProductVectorMatch(
                vector_key="s2",
                product_type="Server",
                supplier="Dell",
                product_name="Dell rack server chassis 2U",
                datasheet_url="https://example.com/server.pdf",
                score=0.86,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="Thiáº¿t bá»‹ mÃ¡y chá»§",
        product_type="Server",
        text="YÃªu cáº§u mÃ¡y chá»§ rack 1U, processor Intel Xeon Silver 4510, RAM 16GB",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "HP Intel Xeon Silver 4510 processor 2.4 GHz"
    assert "cpu.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_accepts_requested_server_storage_component() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=5,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="s1",
                product_type="Server",
                supplier="Dell",
                product_name="Dell 1.92TB internal solid state drive",
                datasheet_url="https://example.com/ssd.pdf",
                score=0.91,
            ),
            ProductVectorMatch(
                vector_key="s2",
                product_type="Server",
                supplier="Dell",
                product_name="Dell rack server chassis 2U",
                datasheet_url="https://example.com/server.pdf",
                score=0.86,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="Thiáº¿t bá»‹ mÃ¡y chá»§",
        product_type="Server",
        text="YÃªu cáº§u mÃ¡y chá»§ rack 1U, 2 x 1.92TB SSD RAID 1, RAM 16GB",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Dell 1.92TB internal solid state drive"
    assert "ssd.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_server_can_fallback_to_workstation_computer() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    def _search_product_vector_matches(**kwargs):
        if kwargs.get("product_type") == "Server":
            return []
        if kwargs.get("product_type") == "Computer":
            return [
                ProductVectorMatch(
                    vector_key="w1",
                    product_type="Computer",
                    supplier="Lenovo",
                    product_name="Lenovo ThinkStation P3 Tower Workstation Intel Core i7 32GB DDR5 1TB SSD",
                    datasheet_url="https://example.com/thinkstation-p3.pdf",
                    score=0.79,
                )
            ]
        return []

    pipeline._repository = SimpleNamespace(search_product_vector_matches=_search_product_vector_matches)

    block = SimpleNamespace(
        index=1,
        label="Thiáº¿t bá»‹ mÃ¡y chá»§",
        product_type="Server",
        text="CPU Intel Core i7, RAM 32GB, SSD 1TB, ethernet 1GbE",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == "Lenovo ThinkStation P3 Tower Workstation Intel Core i7 32GB DDR5 1TB SSD"
    assert "thinkstation-p3.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_server_does_not_fallback_to_desktop_computer() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    def _search_product_vector_matches(**kwargs):
        if kwargs.get("product_type") == "Server":
            return []
        if kwargs.get("product_type") == "Computer":
            return [
                ProductVectorMatch(
                    vector_key="d1",
                    product_type="Computer",
                    supplier="Dell",
                    product_name="Dell OptiPlex 7010 desktop computer Intel Core i7 16GB DDR5 512GB SSD HDMI DisplayPort",
                    datasheet_url="https://example.com/optiplex.pdf",
                    score=0.81,
                )
            ]
        return []

    pipeline._repository = SimpleNamespace(search_product_vector_matches=_search_product_vector_matches)

    block = SimpleNamespace(
        index=1,
        label="Thiáº¿t bá»‹ mÃ¡y chá»§",
        product_type="Server",
        text="CPU Intel Core i7, RAM 16GB, SSD 512GB, ethernet 1GbE",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name is None
    assert matches[0].datasheet_url is None


def test_pipeline_retrieve_vector_matches_server_does_not_fallback_to_workstation_for_rack_requirements() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    def _search_product_vector_matches(**kwargs):
        if kwargs.get("product_type") == "Server":
            return []
        if kwargs.get("product_type") == "Computer":
            return [
                ProductVectorMatch(
                    vector_key="w1",
                    product_type="Computer",
                    supplier="Lenovo",
                    product_name="Lenovo ThinkStation P3 Tower Workstation Intel Core i7 32GB DDR5 1TB SSD",
                    datasheet_url="https://example.com/thinkstation-p3.pdf",
                    score=0.79,
                )
            ]
        return []

    pipeline._repository = SimpleNamespace(search_product_vector_matches=_search_product_vector_matches)

    block = SimpleNamespace(
        index=1,
        label="Thiáº¿t bá»‹ mÃ¡y chá»§",
        product_type="Server",
        text="MÃ¡y chá»§ rack 1U, RAID 1, redundant power, RAM 32GB",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name is None
    assert matches[0].datasheet_url is None


def test_pipeline_retrieve_vector_matches_uses_deeper_scoped_pool_for_xnk_server_hint() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    def _search_product_vector_matches(**kwargs):
        assert kwargs["top_k"] >= 25
        return [
            ProductVectorMatch(
                vector_key="s1",
                product_type="Server",
                supplier="HP",
                product_name="HP Intel Xeon Silver 4510 processor 2.4 GHz",
                datasheet_url="https://example.com/cpu.pdf",
                score=0.94,
            ),
            ProductVectorMatch(
                vector_key="s2",
                product_type="Server",
                supplier="Dell",
                product_name="Dell 1.92TB internal solid state drive",
                datasheet_url="https://example.com/ssd.pdf",
                score=0.88,
            ),
            ProductVectorMatch(
                vector_key="s3",
                product_type="Server",
                supplier=None,
                product_name="XNK spec hint - Server",
                datasheet_url="https://xnk.local/spec/server",
                score=0.31,
            ),
        ]

    pipeline._repository = SimpleNamespace(search_product_vector_matches=_search_product_vector_matches)

    block = SimpleNamespace(
        index=1,
        label="Thiáº¿t bá»‹ mÃ¡y chá»§",
        product_type="Server",
        text="YÃªu cáº§u mÃ¡y chá»§ rack 1U, 16GB RAM, RAID 1",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "XNK spec hint - Server"
    assert "xnk.local/spec/server" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_falls_back_without_product_type_when_strict_mode_disabled() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        vector_strict_product_type_matching=False,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    def _search_product_vector_matches(**kwargs):
        if kwargs.get("product_type") == "Monitor":
            return [
                ProductVectorMatch(
                    vector_key="m1",
                    product_type="Monitor",
                    supplier="Panasonic",
                    product_name="4MP Fixed Mini Dome IP Camera",
                    datasheet_url="https://example.com/camera.pdf",
                    score=0.95,
                )
            ]
        return [
            ProductVectorMatch(
                vector_key="m2",
                product_type="Camera",
                supplier="Panasonic",
                product_name="4MP Fixed Mini Dome IP Camera",
                datasheet_url="https://example.com/camera.pdf",
                score=0.93,
            ),
            ProductVectorMatch(
                vector_key="m3",
                product_type="Monitor",
                supplier=None,
                product_name="XNK HS6 spec hint - 852849 - Monitor",
                datasheet_url="https://xnk.local/spec/hs6/852849/monitor",
                score=0.30,
            ),
        ]

    pipeline._repository = SimpleNamespace(search_product_vector_matches=_search_product_vector_matches)

    block = SimpleNamespace(
        index=1,
        label="MÃ n hÃ¬nh giÃ¡m sÃ¡t",
        product_type="Monitor",
        text="MÃ n hÃ¬nh 65 inch, 4K UHD, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "XNK HS6 spec hint - 852849 - Monitor"
    assert "852849/monitor" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_keeps_monitor_empty_when_strict_mode_enabled() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    def _search_product_vector_matches(**kwargs):
        if kwargs.get("product_type") == "Monitor":
            return [
                ProductVectorMatch(
                    vector_key="m1",
                    product_type="Monitor",
                    supplier="Panasonic",
                    product_name="4MP Fixed Mini Dome IP Camera",
                    datasheet_url="https://example.com/camera.pdf",
                    score=0.95,
                )
            ]
        return [
            ProductVectorMatch(
                vector_key="m2",
                product_type="Camera",
                supplier="Panasonic",
                product_name="4MP Fixed Mini Dome IP Camera",
                datasheet_url="https://example.com/camera.pdf",
                score=0.93,
            ),
            ProductVectorMatch(
                vector_key="m3",
                product_type="Monitor",
                supplier=None,
                product_name="XNK HS6 spec hint - 852849 - Monitor",
                datasheet_url="https://xnk.local/spec/hs6/852849/monitor",
                score=0.30,
            ),
        ]

    pipeline._repository = SimpleNamespace(search_product_vector_matches=_search_product_vector_matches)

    block = SimpleNamespace(
        index=1,
        label="MÃƒÂ n hÃƒÂ¬nh giÃƒÂ¡m sÃƒÂ¡t",
        product_type="Monitor",
        text="MÃƒÂ n hÃƒÂ¬nh 65 inch, 4K UHD, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name is None
    assert matches[0].datasheet_url is None


def test_pipeline_retrieve_vector_matches_filters_monitor_spare_parts() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=5,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="m1",
                product_type="Monitor",
                supplier="ASUS",
                product_name="ASUS SIC2706297LCD0 monitor spare part Display",
                datasheet_url="https://example.com/spare.pdf",
                score=0.95,
            ),
            ProductVectorMatch(
                vector_key="m2",
                product_type="Monitor",
                supplier="Samsung",
                product_name="Samsung 27 inch office monitor",
                datasheet_url="https://example.com/monitor.pdf",
                score=0.88,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="MÃ n hÃ¬nh giÃ¡m sÃ¡t",
        product_type="Monitor",
        text="YÃªu cáº§u mÃ n hÃ¬nh 27 inch Full HD",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Samsung 27 inch office monitor"
    assert "monitor.pdf" in (matches[0].datasheet_url or "")
    assert "spare.pdf" not in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_filters_monitor_accessory_floor_stand() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="m1",
                    product_type="Monitor",
                    supplier="ACT",
                    product_name="ACT Mobile TV/monitor floor stand, 50” to 86”, VESA",
                    datasheet_url="https://example.com/floor-stand.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="m2",
                    product_type="Monitor",
                    supplier="Philips",
                    product_name="Philips 5000 series 49B2U5900CH/73 computer monitor 124 cm (48.8\")",
                    datasheet_url="https://example.com/real-monitor.pdf",
                    score=0.70,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/floor-stand.pdf": "TV/monitor floor stand with VESA mount, supports 50 to 86 inch.",
                "https://example.com/real-monitor.pdf": "computer monitor\nDisplay diagonal: 48.8 inch\nDisplay resolution: 5120 x 1440\nHDMI, DisplayPort",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃƒÂ n hÃƒÂ¬nh giÃƒÂ¡m sÃƒÂ¡t",
        product_type="Monitor",
        text="MÃƒÂ n hÃƒÂ¬nh 49 inch, Dual QHD, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name.startswith("Philips 5000 series 49B2U5900CH/73")
    assert "real-monitor.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_filters_monitor_docking_station_and_cable() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="m1",
                    product_type="Monitor",
                    supplier="ACT",
                    product_name="ACT USB-C 4K MST docking station for 2 HDMI monitors, Ethernet, USB-C, 3x USB-A",
                    datasheet_url="https://example.com/dock.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="m2",
                    product_type="Monitor",
                    supplier="StarTech.com",
                    product_name="StarTech.com 7m Premium Certified High Speed HDMI Cable, 4K 60Hz UHD Monitor Cord",
                    datasheet_url="https://example.com/cable.pdf",
                    score=0.93,
                ),
                ProductVectorMatch(
                    vector_key="m3",
                    product_type="Monitor",
                    supplier="Gigabyte",
                    product_name='GIGABYTE GS27U 27" UHD Gaming Monitor',
                    datasheet_url="https://example.com/monitor-27.pdf",
                    score=0.88,
                ),
                ProductVectorMatch(
                    vector_key="m4",
                    product_type="Monitor",
                    supplier="Samsung",
                    product_name='Samsung LS57CG950NLXZX computer monitor 57" 7680 x 2160 pixels Dual UHD',
                    datasheet_url="https://example.com/monitor-57.pdf",
                    score=0.70,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/dock.pdf": "MST docking station with HDMI, Ethernet, USB-A and USB-C ports.",
                "https://example.com/cable.pdf": "Certified HDMI cable for monitor and display connectivity.",
                "https://example.com/monitor-27.pdf": "27 inch monitor\n3840 x 2160\nPorts: HDMI, DisplayPort",
                "https://example.com/monitor-57.pdf": "57 inch monitor\nDual UHD 7680 x 2160\nPorts: HDMI, DisplayPort",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃƒÂ n hÃƒÂ¬nh hiá»ƒn thá»‹",
        product_type="Monitor",
        text="MÃƒÂ n hÃƒÂ¬nh 75 inch, 4K UHD, 60Hz, HDMI, USB, RJ45",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == 'Samsung LS57CG950NLXZX computer monitor 57" 7680 x 2160 pixels Dual UHD'
    assert "monitor-57.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_prefers_monitor_closest_in_size_for_large_display_request() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="m1",
                    product_type="Monitor",
                    supplier="Origin Storage",
                    product_name="Origin Storage 24inch LED 4K Monitor with VGA/HDMI/DP",
                    datasheet_url="https://example.com/monitor-24.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="m2",
                    product_type="Monitor",
                    supplier="Gigabyte",
                    product_name="GIGABYTE GS27U 27 inch UHD Gaming Monitor",
                    datasheet_url="https://example.com/monitor-27.pdf",
                    score=0.90,
                ),
                ProductVectorMatch(
                    vector_key="m3",
                    product_type="Monitor",
                    supplier="Samsung",
                    product_name="Samsung LS57CG950NUXEN 57 inch Dual UHD Monitor",
                    datasheet_url="https://example.com/monitor-57.pdf",
                    score=0.70,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/monitor-24.pdf": "computer monitor\nDisplay diagonal: 24 inch\nDisplay resolution: 3840 x 2160\nInputs: VGA, HDMI, DisplayPort",
                "https://example.com/monitor-27.pdf": "gaming monitor\nResolution: 3840 x 2160\nInputs: HDMI, DisplayPort",
                "https://example.com/monitor-57.pdf": "57 inch monitor\nDual UHD 7680 x 2160\nPorts: HDMI, DisplayPort",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃƒÂ n hÃƒÂ¬nh giÃƒÂ¡m sÃƒÂ¡t",
        product_type="Monitor",
        text="MÃƒÂ n hÃƒÂ¬nh 65-inch, 4K UHD, HDMI, USB, VGA, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == "Samsung LS57CG950NUXEN 57 inch Dual UHD Monitor"
    assert "monitor-57.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_reranks_cable_by_requested_interface() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="c1",
                    product_type="Cable",
                    supplier="Ugreen",
                    product_name="Ugreen USB-C TO USB-C 2M DATA CABLE 60W USB cable",
                    datasheet_url="https://example.com/usb-c.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="c2",
                    product_type="Cable",
                    supplier="Lindy",
                    product_name="Lindy Cat6 RJ45 Ethernet Cable 5m",
                    datasheet_url="https://example.com/cat6.pdf",
                    score=0.70,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/usb-c.pdf": "USB-C cable for charging and data transfer.",
                "https://example.com/cat6.pdf": "Cat6 RJ45 Ethernet networking cable.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="CÃƒÂ¡p máº¡ng",
        product_type="Cable",
        text="CÃƒÂ¡p máº¡ng Cat6 RJ45",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Lindy Cat6 RJ45 Ethernet Cable 5m"
    assert "cat6.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_reranks_fiber_cable_over_usb_cable() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="c1",
                    product_type="Cable",
                    supplier="Lindy",
                    product_name="Lindy 1.5m USB 3.2 Right-Angled USB-C to Right-Angled USB-C Cable, 10Gbps",
                    datasheet_url="https://example.com/usb-c.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="c2",
                    product_type="Cable",
                    supplier="StarTech.com",
                    product_name="StarTech.com 5m LC to SC (UPC) OS2 Single Mode Simplex Fiber Optic Cable",
                    datasheet_url="https://example.com/fiber.pdf",
                    score=0.72,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/usb-c.pdf": "USB-C cable for charging and data transfer.",
                "https://example.com/fiber.pdf": "OS2 single mode simplex fiber optic cable. LC to SC UPC. Fiber jumper cord.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Cap quang Single Mode 8FO",
        product_type="Cable",
        text="Cap quang Single Mode 8FO",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "StarTech.com 5m LC to SC (UPC) OS2 Single Mode Simplex Fiber Optic Cable"
    assert "fiber.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_prefers_os2_single_mode_over_mmf_aoc() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="c1",
                    product_type="Cable",
                    supplier="Origin Storage",
                    product_name="Origin Storage Active Optical Cable 40GBase QSFP+ (850nm MMF 20m)",
                    datasheet_url="https://example.com/mmf-aoc.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="c2",
                    product_type="Cable",
                    supplier="StarTech.com",
                    product_name="StarTech.com LC to SC OS2 Single Mode Fiber Optic Cable 8 core",
                    datasheet_url="https://example.com/os2.pdf",
                    score=0.72,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/mmf-aoc.pdf": "Active optical cable. MMF 850nm QSFP+ 40G.",
                "https://example.com/os2.pdf": "OS2 single mode fiber optic cable. 8 core. LC to SC.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Cap quang Single Mode 8FO",
        product_type="Cable",
        text="Cap quang Single Mode 8FO",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "StarTech.com LC to SC OS2 Single Mode Fiber Optic Cable 8 core"
    assert "os2.pdf" in (matches[0].datasheet_url or "")


def test_build_vector_query_text_enriches_vietnamese_fiber_queries() -> None:
    query_text = TbmtPipeline.build_vector_query_text(
        block_label="Cáp quang Cáp quang Single Mode 8FO",
        block_text="17 Cáp quang Cáp quang Single Mode 8FO",
        product_type="Cable",
    )

    assert "Cable" in query_text
    assert "17 Cáp quang" not in query_text
    assert "cap quang cap quang single mode 8fo" in query_text
    assert "fiber optic cable" in query_text
    assert "single mode os2" in query_text
    assert "8 core 8 fiber" in query_text


def test_build_vector_query_text_does_not_strip_1u_server_specs() -> None:
    query_text = TbmtPipeline.build_vector_query_text(
        block_label="Thiết bị máy chủ",
        block_text="1U Rack server, RAID controller, dual PSU",
        product_type="Server",
    )

    assert "1U Rack server" in query_text
    assert all(not line.startswith("U Rack server") for line in query_text.splitlines())


def test_pipeline_retrieve_vector_matches_prefers_om4_multimode_over_os2() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="c1",
                    product_type="Cable",
                    supplier="StarTech.com",
                    product_name="StarTech.com LC to SC OS2 Single Mode Fiber Optic Cable",
                    datasheet_url="https://example.com/os2.pdf",
                    score=0.92,
                ),
                ProductVectorMatch(
                    vector_key="c2",
                    product_type="Cable",
                    supplier="Lindy",
                    product_name="Lindy OM4 Multimode Fiber Optic Cable LC to LC",
                    datasheet_url="https://example.com/om4.pdf",
                    score=0.74,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/os2.pdf": "OS2 single mode fiber optic cable.",
                "https://example.com/om4.pdf": "OM4 multimode fiber optic patch cable. LC to LC.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Cap quang multimode OM4",
        product_type="Cable",
        text="Cap quang multimode OM4",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Lindy OM4 Multimode Fiber Optic Cable LC to LC"
    assert "om4.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_reranks_video_converter_by_port_overlap() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="v1",
                    product_type="Video converter",
                    supplier="StarTech.com",
                    product_name="Gigabit Fiber to RJ45 Ethernet Media Converter Dongle",
                    datasheet_url="https://example.com/media-converter.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="v2",
                    product_type="Video converter",
                    supplier="StarTech.com",
                    product_name="HDMI to VGA Adapter, Active Video Converter",
                    datasheet_url="https://example.com/hdmi-vga.pdf",
                    score=0.72,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/media-converter.pdf": "Media converter with fiber uplink and RJ45 Ethernet port.",
                "https://example.com/hdmi-vga.pdf": "Active video converter. HDMI source to VGA monitor/display/projector.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Bá»™ chuyá»ƒn Ä‘iá»•i tÃ­n hiá»‡u",
        product_type="Video converter",
        text="Bá»™ chuyá»ƒn Ä‘iá»•i HDMI sang VGA",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "HDMI to VGA Adapter, Active Video Converter"
    assert "hdmi-vga.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_filters_video_converter_console_noise() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="v-console",
                    product_type="Video converter",
                    supplier="Sony",
                    product_name="Sony PlayStation 5 Digital 1 TB Wi-Fi Black, White",
                    datasheet_url="https://example.com/ps5.pdf",
                    score=0.97,
                ),
                ProductVectorMatch(
                    vector_key="v-av",
                    product_type="Video converter",
                    supplier="StarTech.com",
                    product_name="HDMI to VGA Adapter, Active Video Converter",
                    datasheet_url="https://example.com/hdmi-vga.pdf",
                    score=0.71,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/ps5.pdf": "Game console with 1 TB storage and Wi-Fi.",
                "https://example.com/hdmi-vga.pdf": "Active video converter. HDMI source to VGA monitor/display/projector.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Bo chuyen doi tin hieu",
        product_type="Video converter",
        text="Bo chuyen doi HDMI sang VGA",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "HDMI to VGA Adapter, Active Video Converter"
    assert "hdmi-vga.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_prefers_desktop_over_mobile_workstation_for_computer() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="c-mobile",
                    product_type="Computer",
                    supplier="Dell",
                    product_name="DELL Precision 5690 Mobile workstation 16 inch 32GB 1TB SSD HDMI",
                    datasheet_url="https://example.com/mobile-workstation.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="c-mini",
                    product_type="Computer",
                    supplier="Lenovo",
                    product_name="Lenovo ThinkCentre Neo Ultra mini PC Intel Core i7 32GB 1TB SSD HDMI DisplayPort",
                    datasheet_url="https://example.com/mini-pc.pdf",
                    score=0.81,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/mobile-workstation.pdf": "Mobile workstation with 16 inch display.",
                "https://example.com/mini-pc.pdf": "Mini PC with HDMI, DisplayPort, SSD and Intel Core i7.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="May tinh giam sat",
        product_type="Computer",
        text="Intel Core i7, RAM 32GB, SSD 1TB, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Lenovo ThinkCentre Neo Ultra mini PC Intel Core i7 32GB 1TB SSD HDMI DisplayPort"
    assert "mini-pc.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_prefers_server_system_over_generic_memory_module() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="s-mem",
                product_type="Server",
                supplier="Fujitsu",
                product_name="Fujitsu memory module 32 GB DDR5 ECC",
                datasheet_url="https://example.com/memory.pdf",
                score=0.93,
            ),
            ProductVectorMatch(
                vector_key="s-sys",
                product_type="Server",
                supplier="Dell",
                product_name="Dell PowerEdge rack server chassis 1U 2 x SSD RAID redundant power",
                datasheet_url="https://example.com/server.pdf",
                score=0.82,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="Thiet bi may chu",
        product_type="Server",
        text="May chu rack 1U, RAID 1, redundant power, RAM 32GB, SSD 1TB",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Dell PowerEdge rack server chassis 1U 2 x SSD RAID redundant power"
    assert "server.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_filters_camera_lens_within_camera_type() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="cam1",
                    product_type="Camera",
                    supplier="Canon",
                    product_name="Canon RF 70-200mm F2.8L IS USM Z MILC Telephoto zoom lens",
                    datasheet_url="https://example.com/lens.pdf",
                    score=0.94,
                ),
                ProductVectorMatch(
                    vector_key="cam2",
                    product_type="Camera",
                    supplier="Hikvision",
                    product_name="DS-2CD1123G2-LIU(F)",
                    datasheet_url="https://example.com/dome-camera.pdf",
                    score=0.71,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/lens.pdf": "Telephoto zoom lens for mirrorless camera systems.",
                "https://example.com/dome-camera.pdf": "Network camera. Image sensor: CMOS. Video compression: H.265. Dome camera.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Camera Dome",
        product_type="Camera",
        text="Camera dome 4MP H.265",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "DS-2CD1123G2-LIU(F)"
    assert "dome-camera.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_keeps_monitoring_pc_empty_when_only_wrong_generic_candidates_exist() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])
    pipeline._repository = SimpleNamespace(
        search_product_vector_matches=lambda **kwargs: [
            ProductVectorMatch(
                vector_key="g1",
                product_type="Camera",
                supplier="Axis",
                product_name="AXIS F1035-E",
                datasheet_url="https://example.com/camera.pdf",
                score=0.91,
            ),
            ProductVectorMatch(
                vector_key="g2",
                product_type="Storage device",
                supplier="Synology",
                product_name="DiskStation DS3018xs",
                datasheet_url="https://example.com/nas.pdf",
                score=0.88,
            ),
        ]
    )

    block = SimpleNamespace(
        index=1,
        label="MÃ¡y tÃ­nh giÃ¡m sÃ¡t",
        product_type="Hardware equipment",
        text="CPU Intel Core i7, RAM 16GB, SSD 1TB, Windows 11 Pro",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name is None
    assert matches[0].datasheet_url is None


def test_pipeline_retrieve_vector_matches_can_use_computer_candidates_for_monitoring_pc() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="pc1",
                    product_type="Computer",
                    supplier="Dell",
                    product_name="Dell OptiPlex 7010 desktop computer Intel Core i7 16GB DDR5 512GB SSD HDMI DisplayPort",
                    datasheet_url="https://example.com/optiplex.pdf",
                    score=0.78,
                ),
                ProductVectorMatch(
                    vector_key="srv1",
                    product_type="Server",
                    supplier="Dell",
                    product_name="Dell PowerEdge R360 server",
                    datasheet_url="https://example.com/r360.pdf",
                    score=0.82,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/optiplex.pdf": (
                    "Desktop computer\nIntel Core i7\n16 GB DDR5\n512 GB SSD\nWindows 11 Pro\nHDMI\nDisplayPort"
                ),
                "https://example.com/r360.pdf": "Rack server with Xeon CPU and ECC memory.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃƒÂ¡y tÃƒÂ­nh giÃƒÂ¡m sÃƒÂ¡t",
        product_type="Computer",
        text="CPU Intel Core i7, RAM 16GB, SSD 512GB, Windows 11 Pro, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name.startswith("Dell OptiPlex 7010 desktop computer")
    assert "optiplex.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_computer_compatibility_allows_desktop_with_monitor_ports() -> None:
    match = ProductVectorMatch(
        vector_key="pc1",
        product_type="Computer",
        supplier="Dell",
        product_name="Dell OptiPlex 7010 desktop computer Intel Core i7 16GB DDR5 512GB SSD HDMI DisplayPort",
        datasheet_url="https://example.com/optiplex.pdf",
        score=0.78,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="May tinh giam sat",
        block_text="CPU Intel Core i7, RAM 16GB, SSD 512GB, Windows 11 Pro, HDMI, DisplayPort",
        product_type="Computer",
    )

    assert is_compatible is True


def test_pipeline_storage_compatibility_rejects_dvr_for_hard_drive_request() -> None:
    match = ProductVectorMatch(
        vector_key="dvr1",
        product_type="Storage device",
        supplier="Dahua",
        product_name="Dahua Technology DH-XVR1B08-I(512G) digital video recorder (DVR) Black",
        datasheet_url="https://example.com/dvr.pdf",
        score=0.78,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="O cung luu tru du lieu",
        block_text=(
            "Dung luong o cung 10TB, kich thuoc 3.5inch, toc do quay 7200rpm, "
            "bo nho cache 256MB, chuan giao tiep SATA3, cong nghe AllFrame, cho camera"
        ),
        product_type="Storage device",
    )

    assert is_compatible is False


def test_pipeline_storage_compatibility_rejects_enclosure_for_hard_drive_request() -> None:
    match = ProductVectorMatch(
        vector_key="enc1",
        product_type="Storage device",
        supplier="InLine",
        product_name="InLine Magnetic USB-C enclosure for SATA III & NVMe M.2 SSDs",
        datasheet_url="https://example.com/enclosure.pdf",
        score=0.78,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="O cung luu tru du lieu",
        block_text=(
            "Dung luong o cung 10TB, kich thuoc 3.5inch, toc do quay 7200rpm, "
            "bo nho cache 256MB, chuan giao tiep SATA3, cong nghe AllFrame, cho camera"
        ),
        product_type="Storage device",
    )

    assert is_compatible is False


def test_pipeline_rerank_prefers_hard_drive_over_dvr_for_storage_request() -> None:
    class _RepositoryStub:
        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/dvr.pdf": "Digital video recorder DVR for surveillance cameras with HDMI output.",
                "https://example.com/wd-purple.pdf": (
                    "HDD capacity 10 TB\n"
                    "HDD size 3.5 inch\n"
                    "HDD speed 7200 RPM\n"
                    "Buffer size 256 MB\n"
                    "HDD interface SATA III\n"
                    "AllFrame surveillance drive for 24/7 workloads"
                ),
            }

    matches = TbmtPipeline._rerank_matches_by_datasheet_relevance(
        repository=_RepositoryStub(),
        technical_spec_text=(
            "O cung luu tru du lieu 10TB, 3.5inch, 7200rpm, 256MB cache, SATA3, "
            "AllFrame, chuyen cho camera"
        ),
        product_type="Storage device",
        matches=[
            ProductVectorMatch(
                vector_key="dvr1",
                product_type="Storage device",
                supplier="Dahua",
                product_name="Dahua Technology DH-XVR1B08-I(512G) digital video recorder (DVR) Black",
                datasheet_url="https://example.com/dvr.pdf",
                score=0.92,
            ),
            ProductVectorMatch(
                vector_key="hdd1",
                product_type="Storage device",
                supplier="Western Digital",
                product_name="Western Digital Purple surveillance hard drive 10TB 3.5 inch SATA III 7200 RPM 256MB cache",
                datasheet_url="https://example.com/wd-purple.pdf",
                score=0.81,
            ),
        ],
    )

    assert [match.vector_key for match in matches] == ["hdd1"]


def test_pipeline_retrieve_vector_matches_prefers_datasheet_with_better_spec_relevance() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="xnk1",
                    product_type="Monitor",
                    supplier=None,
                    product_name="XNK HS6 spec hint - 852849 - Monitor",
                    datasheet_url="https://xnk.local/spec/hs6/852849/monitor",
                    score=0.35,
                ),
                ProductVectorMatch(
                    vector_key="ice1",
                    product_type="Monitor",
                    supplier="Samsung",
                    product_name="Samsung 65 inch UHD monitor",
                    datasheet_url="https://example.com/monitor.pdf",
                    score=0.31,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://xnk.local/spec/hs6/852849/monitor": (
                    "Summary: Monitor for automatic data processing systems.\n"
                    "HS6 evidence: 852849."
                ),
                "https://example.com/monitor.pdf": (
                    "Display size: 65 inch\n"
                    "Resolution: 3840 x 2160 UHD\n"
                    "Refresh rate: 60 Hz native\n"
                    "Inputs: 3 x HDMI, DisplayPort, USB"
                ),
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃ n hÃ¬nh giÃ¡m sÃ¡t",
        product_type="Monitor",
        text="MÃ n hÃ¬nh 65 inch, 4K UHD, 60 Hz, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Samsung 65 inch UHD monitor"
    assert "example.com/monitor.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_filters_camera_subtype_by_datasheet_content() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="cam1",
                    product_type="Camera",
                    supplier="Hikvision",
                    product_name="DS-2CD1123G2-LIU(F)",
                    datasheet_url="https://example.com/generic-dome.pdf",
                    score=0.39,
                ),
                ProductVectorMatch(
                    vector_key="cam2",
                    product_type="Camera",
                    supplier="Hikvision",
                    product_name="DS-2CD1043G0-I",
                    datasheet_url="https://example.com/generic-bullet.pdf",
                    score=0.34,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/generic-dome.pdf": "datasheet_spec: 2 MP Fixed Dome Network Camera",
                "https://example.com/generic-bullet.pdf": "datasheet_spec: 4 MP Fixed Bullet Network Camera",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Camera Bullet trong",
        product_type="Camera",
        text="Camera Bullet trong nhà, 4MP, hồng ngoại",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "DS-2CD1043G0-I"
    assert "generic-bullet.pdf" in (matches[0].datasheet_url or "")
    assert "generic-dome.pdf" not in (matches[0].datasheet_url or "")


def test_pipeline_extract_camera_subtypes_does_not_treat_hong_ngoai_as_bullet() -> None:
    subtypes = TbmtPipeline._extract_camera_subtypes("Camera trong nha, hong ngoai, 4MP")

    assert "bullet" not in subtypes


def test_pipeline_retrieve_vector_matches_can_exclude_xnk_results() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        xnk_retrieval_enabled=False,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="xnk1",
                    product_type="Monitor",
                    supplier=None,
                    product_name="XNK HS6 spec hint - 852849 - Monitor",
                    datasheet_url="https://xnk.local/spec/hs6/852849/monitor",
                    score=0.80,
                ),
                ProductVectorMatch(
                    vector_key="pdf1",
                    product_type="Monitor",
                    supplier="Samsung",
                    product_name="Samsung 65 inch UHD monitor",
                    datasheet_url="https://example.com/monitor.pdf",
                    score=0.50,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/monitor.pdf": "Display size: 65 inch\nResolution: 3840 x 2160 UHD",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃ n hÃ¬nh giÃ¡m sÃ¡t",
        product_type="Monitor",
        text="MÃ n hÃ¬nh 65 inch, 4K UHD",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == "Samsung 65 inch UHD monitor"
    assert "xnk.local" not in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_expands_pool_when_top_monitor_results_are_incompatible() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        xnk_retrieval_enabled=False,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    incompatible = [
        ProductVectorMatch(
            vector_key=f"bad{i}",
            product_type="Monitor",
            supplier="Panasonic",
            product_name=f"4MP Fixed Mini Dome IP Camera {i}",
            datasheet_url=f"https://example.com/camera-{i}.pdf",
            score=0.40 - (i * 0.001),
        )
        for i in range(24)
    ]
    xnk_item = ProductVectorMatch(
        vector_key="xnk1",
        product_type="Monitor",
        supplier=None,
        product_name="XNK HS6 spec hint - 852849 - Monitor",
        datasheet_url="https://xnk.local/spec/hs6/852849/monitor",
        score=0.30,
    )
    real_monitor = ProductVectorMatch(
        vector_key="good1",
        product_type="Monitor",
        supplier="Samsung",
        product_name="Samsung 32 inch 4K monitor",
        datasheet_url="https://example.com/monitor.pdf",
        score=0.22,
    )
    all_rows = incompatible + [xnk_item, real_monitor]

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return all_rows[: kwargs["top_k"]]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/monitor.pdf": "Display size: 32 inch\nResolution: 3840 x 2160 UHD\nInputs: HDMI, DisplayPort",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃ n hÃ¬nh giÃ¡m sÃ¡t",
        product_type="Monitor",
        text="MÃ n hÃ¬nh 65 inch, 4K UHD, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == "Samsung 32 inch 4K monitor"
    assert "monitor.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_scans_deeper_for_large_monitor_requests() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        xnk_retrieval_enabled=False,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    smaller_monitors = [
        ProductVectorMatch(
            vector_key=f"small{i}",
            product_type="Monitor",
            supplier="Brand",
            product_name=f"Brand {i} 27 inch 4K monitor HDMI VGA DisplayPort",
            datasheet_url=f"https://example.com/monitor-small-{i}.pdf",
            score=0.50 - (i * 0.0005),
        )
        for i in range(570)
    ]
    larger_monitor = ProductVectorMatch(
        vector_key="large1",
        product_type="Monitor",
        supplier="Samsung",
        product_name='Samsung LS57CG950NLXZX computer monitor 57" 7680 x 2160 Dual UHD',
        datasheet_url="https://example.com/monitor-57.pdf",
        score=0.193,
    )
    all_rows = smaller_monitors + [larger_monitor]

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return all_rows[: kwargs["top_k"]]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            content = {
                "https://example.com/monitor-57.pdf": "57 inch monitor\nDual UHD 7680 x 2160\nPorts: HDMI, DisplayPort",
            }
            for url in urls:
                content.setdefault(
                    url,
                    "27 inch monitor\n3840 x 2160\nInputs: VGA, HDMI, DisplayPort",
                )
            return content

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃƒÂ n hÃƒÂ¬nh giÃƒÂ¡m sÃƒÂ¡t",
        product_type="Monitor",
        text="MÃƒÂ n hÃƒÂ¬nh 65-inch, 4K UHD, HDMI, USB, VGA, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == 'Samsung LS57CG950NLXZX computer monitor 57" 7680 x 2160 Dual UHD'
    assert "monitor-57.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_dedupes_same_monitor_product_variants() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        xnk_retrieval_enabled=False,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="o1",
                    product_type="Monitor",
                    supplier="Origin Storage",
                    product_name="Origin Storage 24inch LED 1080p HD Monitor with VGA/HDMI/DP & Height Adjustable",
                    datasheet_url="https://example.com/origin-1.pdf",
                    score=0.91,
                ),
                ProductVectorMatch(
                    vector_key="o2",
                    product_type="Monitor",
                    supplier="Origin Storage",
                    product_name="Origin Storage 24inch LED 1080p HD Monitor with VGA/HDMI/DP & Height Adjustable",
                    datasheet_url="https://example.com/origin-2.pdf",
                    score=0.90,
                ),
                ProductVectorMatch(
                    vector_key="o3",
                    product_type="Monitor",
                    supplier="Origin Storage",
                    product_name="Origin Storage 24inch LED 1080p HD Monitor with VGA/HDMI/DP & Height Adjustable",
                    datasheet_url="https://example.com/origin-3.pdf",
                    score=0.89,
                ),
                ProductVectorMatch(
                    vector_key="a1",
                    product_type="Monitor",
                    supplier="AOC",
                    product_name='AOC B3 U27B3CF computer monitor 68.6 cm (27") 3840 x 2160 pixels 4K Ultra HD LCD Black',
                    datasheet_url="https://example.com/aoc.pdf",
                    score=0.88,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/origin-1.pdf": "24 inch monitor\n1920 x 1080\nVGA HDMI DisplayPort",
                "https://example.com/origin-2.pdf": "24 inch monitor\n1920 x 1080\nVGA HDMI DisplayPort",
                "https://example.com/origin-3.pdf": "24 inch monitor\n1920 x 1080\nVGA HDMI DisplayPort",
                "https://example.com/aoc.pdf": "27 inch monitor\n3840 x 2160\nHDMI DisplayPort",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃƒÆ’Ã‚Â n hÃƒÆ’Ã‚Â¬nh giÃƒÆ’Ã‚Â¡m sÃƒÆ’Ã‚Â¡t",
        product_type="Monitor",
        text="MÃƒÆ’Ã‚Â n hÃƒÆ’Ã‚Â¬nh 65-inch, 4K UHD, HDMI, USB, VGA, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert (matches[0].datasheet_url or "").count("https://example.com/origin-") == 1
    assert "https://example.com/aoc.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_retrieve_vector_matches_expands_when_top_results_are_duplicate_products() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        xnk_retrieval_enabled=False,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    duplicate_rows = [
        ProductVectorMatch(
            vector_key=f"dup{i}",
            product_type="Monitor",
            supplier="AOC",
            product_name='AOC B3 U27B3CF computer monitor 68.6 cm (27") 3840 x 2160 pixels 4K Ultra HD LCD Black',
            datasheet_url=f"https://example.com/aoc-{i}.pdf",
            score=0.90 - (i * 0.001),
        )
        for i in range(25)
    ]
    distinct_rows = [
        ProductVectorMatch(
            vector_key="sam1",
            product_type="Monitor",
            supplier="Samsung",
            product_name='Samsung S80UD 27" 4K monitor',
            datasheet_url="https://example.com/samsung.pdf",
            score=0.82,
        ),
        ProductVectorMatch(
            vector_key="len1",
            product_type="Monitor",
            supplier="Lenovo",
            product_name='Lenovo ThinkVision 27 4K monitor',
            datasheet_url="https://example.com/lenovo.pdf",
            score=0.81,
        ),
    ]
    all_rows = duplicate_rows + distinct_rows

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return all_rows[: kwargs["top_k"]]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            content = {}
            for url in urls:
                if "samsung" in url:
                    content[url] = "27 inch monitor\n3840 x 2160\nHDMI DisplayPort USB"
                elif "lenovo" in url:
                    content[url] = "27 inch monitor\n3840 x 2160\nHDMI DisplayPort USB-C"
                else:
                    content[url] = "27 inch monitor\n3840 x 2160\nHDMI DisplayPort"
            return content

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="MÃƒÆ’Ã‚Â n hÃƒÆ’Ã‚Â¬nh giÃƒÆ’Ã‚Â¡m sÃƒÆ’Ã‚Â¡t",
        product_type="Monitor",
        text="MÃƒÆ’Ã‚Â n hÃƒÆ’Ã‚Â¬nh 27 inch, 4K UHD, HDMI, USB, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    datasheet_text = matches[0].datasheet_url or ""
    assert datasheet_text.count("https://example.com/aoc-") == 1
    assert "https://example.com/samsung.pdf" in datasheet_text
    assert "https://example.com/lenovo.pdf" in datasheet_text


def test_pipeline_upsert_xnk_spec_hint_vectors_includes_hs6_profiles() -> None:
    class _RepositoryStub:
        def __init__(self) -> None:
            self.rows = []

        def upsert_product_vectors(self, rows):
            self.rows.extend(rows)
            return len(rows)

    class _VectorIndexerStub:
        @staticmethod
        def build_document(
            *,
            ma_tbmt,
            device_index,
            device_label,
            product_type,
            supplier,
            product_name,
            datasheet_url,
            product_profile_text=None,
        ):
            return SimpleNamespace(
                vector_key=f"{ma_tbmt}:{device_index}:{datasheet_url}",
                device_index=device_index,
                product_type=product_type,
                supplier=supplier,
                product_name=product_name,
                datasheet_url=datasheet_url,
                content=f"{device_label}\n{product_profile_text or ''}",
                embedding_json="[]",
            )

    pipeline = object.__new__(TbmtPipeline)
    pipeline._repository = _RepositoryStub()
    pipeline._vector_indexer = _VectorIndexerStub()
    pipeline._logger = SimpleNamespace(info=lambda *args, **kwargs: None)
    pipeline._xnk_hint_profiles = [
        XnkSpecHintProfile(
            product_type="Camera",
            technical_spec_text="IP camera, 4MP",
            hs6_code=None,
            classification_mode=None,
        ),
        XnkSpecHintProfile(
            product_type="Network switch",
            technical_spec_text="HS6 evidence: 851762. Managed switch",
            hs6_code="851762",
            classification_mode="classified",
        ),
    ]

    upserted = pipeline._upsert_xnk_spec_hint_vectors()

    assert upserted == 2
    assert len(pipeline._repository.rows) == 2
    ma_tbmt_values = {row.ma_tbmt for row in pipeline._repository.rows}
    assert "XNK-SPEC-HINTS" in ma_tbmt_values
    assert "XNK-HS6-SPEC-HINTS" in ma_tbmt_values
    hs6_rows = [row for row in pipeline._repository.rows if row.ma_tbmt == "XNK-HS6-SPEC-HINTS"]
    assert len(hs6_rows) == 1
    assert "/hs6/851762/" in (hs6_rows[0].datasheet_url or "")
