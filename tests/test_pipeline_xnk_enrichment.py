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


def test_pipeline_retrieve_vector_matches_filters_monitor_brochure_preview_and_baby_monitor() -> None:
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
                    supplier="LG",
                    product_name="Outstanding Visibility",
                    datasheet_url="https://example.com/lg-brochure.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="m2",
                    product_type="Monitor",
                    supplier="Lenovo",
                    product_name='Lenovo ThinkVision T86 computer monitor 2.18 m (86") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black',
                    datasheet_url="https://example.com/lenovo-86.pdf",
                    score=0.83,
                ),
                ProductVectorMatch(
                    vector_key="m3",
                    product_type="Monitor",
                    supplier="VTech",
                    product_name="VTech DM1211 video baby monitor 75 m Radio White",
                    datasheet_url="https://example.com/baby-monitor.pdf",
                    score=0.79,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/lg-brochure.pdf": 'Outstanding Visibility\n55" FHD 1920 x 1080\nPower Type 100-240 V\nInput HDMI (2), DP, DVI-D, Audio, USB',
                "https://example.com/lenovo-86.pdf": 'Display diagonal: 2.18 m (86")\n3840 x 2160\nHDMI ports quantity: 5\nUSB hub version: 2.0 / 3.2',
                "https://example.com/baby-monitor.pdf": "video baby monitor\nPower: Battery\nRadio monitor",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Man hinh hien thi 75inch",
        product_type="Monitor",
        text="Kich thuoc man hinh: 75 inch\nDo phan giai: 3840 x 2160 (UHD)\nTan so quet: 60 Hz native\nKet noi: >= 3 x HDMI in; >= 2 x USB 2.0 Type A; 1 x RJ45; wifi\nNguon dien: AC 100 - 240 V ~, 50 / 60 Hz",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name is None
    assert matches[0].datasheet_url is None


def test_pipeline_retrieve_vector_matches_uses_keyword_fallback_for_large_monitor_when_vector_results_are_wrong_size() -> None:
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
                    supplier="LG",
                    product_name="Outstanding Visibility",
                    datasheet_url="https://example.com/lg-brochure.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="m2",
                    product_type="Monitor",
                    supplier="HP",
                    product_name="HP M22f FHD Monitor",
                    datasheet_url="https://example.com/hp-22.pdf",
                    score=0.84,
                ),
                ProductVectorMatch(
                    vector_key="m3",
                    product_type="Monitor",
                    supplier="Viewsonic",
                    product_name='Viewsonic XF2430 24” Open Frame Touch Monitor for 24/7 Continuous Operation',
                    datasheet_url="https://example.com/viewsonic-24.pdf",
                    score=0.79,
                ),
            ]

        @staticmethod
        def search_product_vector_matches_by_keyword(**kwargs):
            return [
                ProductVectorMatch(
                    vector_key="m4",
                    product_type="Monitor",
                    supplier="Lenovo",
                    product_name='Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black',
                    datasheet_url="https://example.com/lenovo-t75.pdf",
                    score=4.5,
                )
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/lg-brochure.pdf": 'Outstanding Visibility\n55" FHD 1920 x 1080\nPower Type 100-240 V',
                "https://example.com/hp-22.pdf": 'HP M22f FHD Monitor\nDisplay diagonal: 21.5"\n1920 x 1080',
                "https://example.com/viewsonic-24.pdf": 'Viewsonic XF2430 24" Open Frame Touch Monitor',
                "https://example.com/lenovo-t75.pdf": 'Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black\nHDMI ports quantity: 5\nBuilt-in speaker(s)\nRJ-45 ports quantity: 1',
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Man hinh hien thi 75inch",
        product_type="Monitor",
        text="Kich thuoc man hinh: 75 inch\nDo phan giai: 3840 x 2160 (UHD)\nTan so quet: 60 Hz native\nKet noi: >= 3 x HDMI in; >= 2 x USB 2.0 Type A; 1 x RJ45; wifi\nNguon dien: AC 100 - 240 V ~, 50 / 60 Hz",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == 'Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black'
    assert "https://example.com/lenovo-t75.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_rerank_prefers_requested_monitor_size_when_coc_html_contains_noisy_inches() -> None:
    class _RepositoryStub:
        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/lenovo-t75.pdf": "Commercial display preview",
                "https://example.com/samsung-55.pdf": 'Samsung 55" 3840 x 2160 monitor',
            }

        @staticmethod
        def get_datasheet_raw_text_map(urls, max_chars=12000):
            return {
                "https://example.com/lenovo-t75.pdf": (
                    'Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black\n'
                    'languages [{"id":"53"},{"id":"80"},{"id":"75"}]\n'
                    'more noisy tokens 944" 1585" 2160" 11424" 15285"\n'
                    'HDMI ports quantity: 5\n'
                    'Built-in speaker(s): Yes\n'
                    'RJ-45 ports quantity: 1'
                ),
                "https://example.com/samsung-55.pdf": (
                    'Samsung LS55CG970NLXZX computer monitor 139.7 cm (55") 3840 x 2160 pixels 4K Ultra HD LED Black\n'
                    "HDMI ports quantity: 3\n"
                    "RJ-45 ports quantity: 1"
                ),
            }

        @staticmethod
        def get_datasheet_structured_spec_map(urls):
            return {}

    matches = TbmtPipeline._rerank_matches_by_datasheet_relevance(
        repository=_RepositoryStub(),
        technical_spec_text=(
            "Man hinh hien thi 75inch\n"
            "Kich thuoc man hinh: 75 inch\n"
            "Do phan giai: 3840 x 2160 (UHD)\n"
            "Tan so quet: 60 Hz native\n"
            "Ket noi: >= 3 x HDMI in; >= 2 x USB 2.0 Type A; 1 x RJ45 in, wifi\n"
            "Nguon dien: AC 100 - 240 V ~, 50 / 60 Hz"
        ),
        product_type="Monitor",
        matches=[
            ProductVectorMatch(
                vector_key="lenovo-t75",
                product_type="Monitor",
                supplier="Lenovo",
                product_name='Lenovo ThinkVision T75 computer monitor 190.5 cm (75") 3840 x 2160 pixels 4K Ultra HD LED Touchscreen Black',
                datasheet_url="https://example.com/lenovo-t75.pdf",
                score=0.26,
            ),
            ProductVectorMatch(
                vector_key="samsung-55",
                product_type="Monitor",
                supplier="Samsung",
                product_name='Samsung LS55CG970NLXZX computer monitor 139.7 cm (55") 3840 x 2160 pixels 4K Ultra HD LED Black',
                datasheet_url="https://example.com/samsung-55.pdf",
                score=0.24,
            ),
        ],
    )

    assert [match.vector_key for match in matches][:1] == ["lenovo-t75"]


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


def test_build_vector_query_text_includes_tbmt_normalized_monitor_specs() -> None:
    query_text = TbmtPipeline.build_vector_query_text(
        block_label="Màn hình giám sát",
        block_text="Màn hình 27 inch\nĐộ sáng: 500 nits",
        product_type="Monitor",
        normalized_specs=[
            {
                "field_name": "screen_size_inch",
                "display_label": "Screen Size",
                "value": "27 inch",
                "normalized_value": "27",
                "value_kind": "number",
                "comparator": "numeric_exactish",
                "unit": "inch",
            },
            {
                "field_name": "brightness_nits",
                "display_label": "Brightness",
                "value": "500 nits",
                "normalized_value": "500",
                "value_kind": "number",
                "comparator": "numeric_min",
                "unit": "nits",
            },
        ],
    )

    assert "Screen Size: 27 inch" in query_text
    assert "Brightness: 500 nits" in query_text


def test_build_vector_query_text_uses_storage_drive_aliases_without_recorder_aliases() -> None:
    query_text = TbmtPipeline.build_vector_query_text(
        block_label="Ổ cứng lưu trữ dữ liệu",
        block_text=(
            "Dung lượng ổ cứng: 10TB\n"
            "Kích thước: 3.5inch\n"
            "Tốc độ quay: 7200rpm\n"
            "Chuẩn giao tiếp: SATA3\n"
            "Công nghệ AllFrame cho camera DVR/NVR"
        ),
        product_type="Storage device",
    )

    assert "hard drive hdd" in query_text
    assert "surveillance hard drive" in query_text
    assert "nas nvr dvr raid" not in query_text
    assert "Video recorder" not in query_text


def test_pipeline_retrieve_vector_matches_can_keyword_match_sparse_named_device() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=3,
        vector_retrieval_min_score=0.12,
        vector_url_quality_min_score=0.35,
        vector_url_quality_weight=0.35,
        vector_strict_product_type_matching=True,
    )
    pipeline._vector_indexer = SimpleNamespace(embed_text=lambda text: [0.2, 0.1])

    keyword_calls: list[dict] = []

    class _RepositoryStub:
        @staticmethod
        def search_product_vector_matches(**kwargs):
            return []

        @staticmethod
        def search_product_vector_matches_by_keyword(**kwargs):
            keyword_calls.append(kwargs)
            if "DAS-LPR393-RAD-IR8Z" not in kwargs.get("keywords", []):
                return []
            return [
                ProductVectorMatch(
                    vector_key="radar-kw-1",
                    product_type="Camera",
                    supplier="Dahua",
                    product_name="Dahua DAS-LPR393-RAD-IR8Z speed radar module for traffic camera",
                    datasheet_url="https://example.com/das-lpr393-rad-ir8z.pdf",
                    score=4.5,
                )
            ]

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=11,
        label="Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z",
        product_type="Measurement instrument",
        text="Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z",
    )

    matches = pipeline._retrieve_vector_matches([block])

    assert keyword_calls
    assert matches[0].matched_product_name == "Dahua DAS-LPR393-RAD-IR8Z speed radar module for traffic camera"
    assert "das-lpr393-rad-ir8z.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_measurement_instrument_compatibility_rejects_plain_camera_candidate() -> None:
    match = ProductVectorMatch(
        vector_key="radar-camera",
        product_type="Camera",
        supplier="TP-Link",
        product_name="TP-Link VIGI C345 Bullet IP security camera Outdoor 2688 x 1520 pixels Wall",
        datasheet_url="https://example.com/plain-camera.pdf",
        score=0.84,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z",
        block_text="Bo phan Radar do toc do dung cho Camera do toc do DAS-LPR393-RAD-IR8Z",
        product_type="Measurement instrument",
    )

    assert is_compatible is False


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


def test_pipeline_fiber_cable_block_rejects_laptop_lock_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="fiber-bad-lock",
        product_type="Cable",
        supplier="Manhattan",
        product_name="Manhattan Keyed Laptop Lock For Nano Security Slot Secure Anti-theft Notebook Lock, Two Included Keys, 1.5 m (5 ft.), Steel Cable, Translucent Black PVC Jacket, Silver",
        datasheet_url="https://example.com/laptop-lock.pdf",
        score=0.63,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Cap quang 8Fo Singlemode luon ong xoan chon dat",
        block_text="- Fiber OSP cable, PE, Gel-filled Central Tube, 8 fiber, Singlemode G.652.D and G.657.A1",
        product_type="Cable",
    ) is False


def test_pipeline_fiber_cable_block_rejects_media_converter_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="fiber-bad-converter",
        product_type="Media converter",
        supplier="TP-Link",
        product_name="TP-Link FC111PB-20 network media converter 100 Mbit/s Single-mode Black",
        datasheet_url="https://example.com/media-converter.pdf",
        score=0.63,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day thue bao quang ong long 2FO",
        block_text="- Duong kinh trung binh cua day thue bao: 4,0 ± 0,2 mm\n- Cau truc cua day thue bao: ong long loose tube, 2FO",
        product_type="Cable",
    ) is False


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


def test_pipeline_video_converter_block_rejects_plain_fiber_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="vc-bad-fiber",
        product_type="Media converter",
        supplier="Event",
        product_name="Event IM1421 InfiniBand/fibre optic cable 2 m SC FTTH White",
        datasheet_url="https://example.com/fiber-cable.pdf",
        score=0.63,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Thiet bi chuyen doi tin hieu quang",
        block_text="- Buoc song: 1310nm\n- Loai soi: MMF/SMF\n- Toc do truyen: 1 Gb\n- Khoang cach truyen: 10 km",
        product_type="Media converter",
    ) is False


def test_pipeline_video_converter_block_accepts_media_converter_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="vc-good-media",
        product_type="Media converter",
        supplier="Planet",
        product_name="Gigabit Ethernet to Fiber Media Converter SC 10 km",
        datasheet_url="https://example.com/media-converter.pdf",
        score=0.66,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Thiet bi chuyen doi tin hieu quang",
        block_text="- Buoc song: 1310nm\n- Loai soi: MMF/SMF\n- Toc do truyen: 1 Gb\n- Khoang cach truyen: 10 km",
        product_type="Media converter",
    ) is True


def test_pipeline_camera_block_with_fixed_lens_is_not_treated_as_accessory() -> None:
    block_text = (
        "Cam bien toi thieu 1/2.9 4MP PS CMOS, 4 MP (2688 x 1520) @25/30 fps\n"
        "Ho tro chuan H.265, H.264 encoding\n"
        "Ho tro toi thieu Dual stream, 3.6 mm Fixed Lens va dai IR toi thieu 30 Mtr\n"
        "Micro tich hop, toi thieu 1 kenh Audio input va 1 kenh Audio output.\n"
        "Ho tro cac giao thuc: IPv6, IPv4, RTP, HTTP, HTTPS, TCP/IP, ONVIF\n"
        "Dap ung chuan IP67 & IK10, 12 VDC/PoE (802.3af)"
    )

    assert TbmtPipeline._camera_block_prefers_accessory(
        TbmtPipeline._normalize_match_text(block_text)
    ) is False


def test_pipeline_camera_block_with_fixed_lens_accepts_matching_camera_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="camera-fixed-focal-dome",
        product_type="Camera",
        supplier="Dahua Technology",
        product_name="Dahua 5MP IR Fixed-focal Dome WizSense Network Camera",
        datasheet_url="https://example.com/dahua-fixed-focal-dome.pdf",
        score=0.67,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="IR Fixed-Focal Dome Network Camera",
        block_text=(
            "Cam bien toi thieu 1/2.9 4MP PS CMOS, 4 MP (2688 x 1520) @25/30 fps\n"
            "Ho tro chuan H.265, H.264 encoding\n"
            "Ho tro toi thieu Dual stream, 3.6 mm Fixed Lens va dai IR toi thieu 30 Mtr\n"
            "Micro tich hop, toi thieu 1 kenh Audio input va 1 kenh Audio output.\n"
            "Ho tro cac giao thuc: IPv6, IPv4, RTP, HTTP, HTTPS, TCP/IP, ONVIF\n"
            "Dap ung chuan IP67 & IK10, 12 VDC/PoE (802.3af)"
        ),
        product_type="Camera",
    ) is True


def test_pipeline_media_converter_block_rejects_transceiver_module_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="vc-bad-transceiver-module",
        product_type="Media converter",
        supplier="Legrand",
        product_name="Legrand SFP-GE-T-ASR-N-A network transceiver module Copper 1250 Mbit/s",
        datasheet_url="https://coc.icecat.biz/en/0b242b87-3b70-43bc-8dab-ccf71beec0b1",
        score=0.68,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Thiet bi chuyen doi tin hieu quang",
        block_text="- Buoc song: 1310nm\n- Loai soi: MMF/SMF\n- Kich thuoc loi: 62,5 um\n- Bang thong: 500 MHz\n- Toc do truyen: 1 Gb\n- Khoang cach truyen: 10 km",
        product_type="Media converter",
    ) is False


def test_pipeline_fiber_cable_block_rejects_network_cable_and_router_candidates() -> None:
    network_cable = ProductVectorMatch(
        vector_key="fiber-bad-network-cable",
        product_type="Cable",
        supplier="Lindy",
        product_name="Lindy 1m Cat.6A U/FTP Ultra Slim Network Cable, Grey",
        datasheet_url="https://example.com/lindy-cat6a.pdf",
        score=0.63,
    )
    router = ProductVectorMatch(
        vector_key="fiber-bad-router",
        product_type="Cable",
        supplier="TP-Link",
        product_name="TP-Link Omada Pro 4G+ Cat6 AX3000 Gigabit VPN Router",
        datasheet_url="https://example.com/router.pdf",
        score=0.62,
    )

    block_label = "Day quang 2FO ong long co gia cuong"
    block_text = (
        "- Chieu dai dat muc toi da: 5.000m\n"
        "- So luong soi quang: 2 soi\n"
        "- Chat lieu vo bao ve: Nhua HDPE mau den\n"
        "- Ban kinh cong dat nho nhat khi lap dat gap 20 lan duong kinh ngoai cua cap\n"
        "- Do dai tieu cu: Duong kinh cap giao dong tu 5,5mm den 8,5mm\n"
        "- Bao hanh: 12 Thang"
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=network_cable,
        block_label=block_label,
        block_text=block_text,
        product_type="Cable",
    ) is False
    assert TbmtPipeline._is_vector_match_compatible(
        match=router,
        block_label=block_label,
        block_text=block_text,
        product_type="Cable",
    ) is False


def test_pipeline_transceiver_module_block_rejects_fiber_jumper_cord_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="sfp-bad-fiber-jumper",
        product_type="Cable",
        supplier="StarTech.com",
        product_name="StarTech.com 3m LC to LC (UPC) OS2 Single Mode Simplex Fiber Optic Cable LSZH Fiber Jumper Cord",
        datasheet_url="https://example.com/fiber-jumper.pdf",
        score=0.61,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Module quang SFP 1GB",
        block_text="19 Module quang Module quang SFP 1GB",
        product_type="Transceiver module",
    ) is False


def test_pipeline_infer_target_type_from_block_context_recognizes_converter_quang_shorthand() -> None:
    inferred = TbmtPipeline._infer_target_type_from_block_context(
        TbmtPipeline._normalize_match_text(
            "Conver quang\n1 cong RJ45 tu dong dam phan 10/100/1000Mbps ho tro Auto-MDI/MDIX\nAp dung cong nghe WDM truyen va nhan du lieu tren mot soi quang duy nhat\nMo rong khoang cach cap quang len den 20 km"
        )
    )

    assert inferred == "Media converter"


def test_pipeline_infer_target_type_from_block_context_does_not_force_biometric_for_swing_barrier() -> None:
    inferred = TbmtPipeline._infer_target_type_from_block_context(
        TbmtPipeline._normalize_match_text(
            "Thiet bi Swing Barrier va canh cua chan rong 650mm, tao thanh 2 loi vao/ra\n"
            "Bo dieu khien truy cap va dau doc the tich hop\n"
            "Mo-dun nhan dang khuon mat tich hop"
        )
    )

    assert inferred is None


def test_pipeline_retrieve_vector_matches_prefers_media_converter_over_plain_fiber_cable() -> None:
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
                    vector_key="mc-bad-fiber",
                    product_type="Media converter",
                    supplier="Event",
                    product_name="Event IM1421 InfiniBand/fibre optic cable 2 m SC FTTH White",
                    datasheet_url="https://example.com/fiber-cable.pdf",
                    score=0.95,
                ),
                ProductVectorMatch(
                    vector_key="mc-good",
                    product_type="Media converter",
                    supplier="Planet",
                    product_name="Gigabit Ethernet to Fiber Media Converter SC 10 km",
                    datasheet_url="https://example.com/media-converter.pdf",
                    score=0.71,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/fiber-cable.pdf": "Fibre optic cable. Cladding diameter: 125 um.",
                "https://example.com/media-converter.pdf": "Gigabit Ethernet media converter. SC connector. 10 km transmission distance.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Thiet bi chuyen doi tin hieu quang",
        product_type="Media converter",
        text="- Buoc song: 1310nm\n- Loai soi: MMF/SMF\n- Toc do truyen: 1 Gb\n- Khoang cach truyen: 10 km",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Gigabit Ethernet to Fiber Media Converter SC 10 km"
    assert "media-converter.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_network_cabinet_block_rejects_false_signal_candidates() -> None:
    cable_throughput_candidate = ProductVectorMatch(
        vector_key="rack-bad-throughput",
        product_type="Network cabinet",
        supplier="Legrand",
        product_name="Airtight cable throughput Catalogue number(s)",
        datasheet_url="https://example.com/cable-throughput.pdf",
        score=0.72,
    )
    ups_candidate = ProductVectorMatch(
        vector_key="rack-bad-ups",
        product_type="Network cabinet",
        supplier="Legrand",
        product_name="Keor FLEX 1200 kVA Three-phase modular UPS system",
        datasheet_url="https://example.com/ups.pdf",
        score=0.71,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=cable_throughput_candidate,
        block_label="Tu rack 10U",
        block_text="- Kich thuoc: H500xW540xD500 (mm)\n- Tan nhiet: 01 Quat thong gio",
        product_type="Network cabinet",
    ) is False
    assert TbmtPipeline._is_vector_match_compatible(
        match=ups_candidate,
        block_label="Tu rack 10U",
        block_text="- Kich thuoc: H500xW540xD500 (mm)\n- Tan nhiet: 01 Quat thong gio",
        product_type="Network cabinet",
    ) is False


def test_pipeline_network_cabinet_block_rejects_mismatched_rack_unit_size() -> None:
    candidate = ProductVectorMatch(
        vector_key="rack-bad-4u",
        product_type="Network cabinet",
        supplier="Rackmount.IT",
        product_name="Rackmount.IT ER-E4-BLK rack cabinet 4U Wall mounted rack Black",
        datasheet_url="https://example.com/rack-4u.pdf",
        score=0.68,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Tu rack 10U",
        block_text="- Kich thuoc: H500xW540xD500 (mm)\n- Tan nhiet: 01 Quat thong gio",
        product_type="Network cabinet",
    ) is False


def test_pipeline_network_cabinet_block_rejects_wall_mounted_candidate_for_floor_standing_request() -> None:
    candidate = ProductVectorMatch(
        vector_key="rack-bad-wall",
        product_type="Network cabinet",
        supplier="Rackmount.IT",
        product_name="Rackmount.IT ER-E10-BLK rack cabinet 10U Wall mounted rack Black",
        datasheet_url="https://example.com/rack-10u-wall.pdf",
        score=0.68,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Tu rack 10U",
        block_text="- Kich thuoc: 60 x 54 x 50 cm\n- Phu kien bao gom: 04 banh xe",
        product_type="Network cabinet",
    ) is False


def test_pipeline_network_cabinet_block_rejects_catalog_page_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rack-bad-page",
        product_type="Network cabinet",
        supplier="Legrand",
        product_name="1/3",
        datasheet_url="https://example.com/catalog-page.pdf",
        score=0.67,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Tu rack 10U",
        block_text="- Kich thuoc: 60 x 54 x 50 cm\n- Phu kien bao gom: 04 banh xe",
        product_type="Network cabinet",
    ) is False


def test_pipeline_network_cabinet_block_rejects_storage_backplane_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rack-bad-storage-backplane",
        product_type="Network cabinet",
        supplier="StarTech.com",
        product_name="StarTech.com 4-Bay Backplane for U.2 Drives, Fits in a 5.25inch Bay, Quad-Bay Mobile Rack Enclosure for 2.5inch U.2 (SFF-8639) HDD/SSDs, Includes Mini-SAS HD Cables and Removeable Trays - Backplane with Fans",
        datasheet_url="https://example.com/u2-backplane.pdf",
        score=0.67,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Tu rack 10U",
        block_text="- Kich thuoc: H500xW540xD500 (mm)\n- Tan nhiet: 01 Quat thong gio\n- O dien: 03 O cam dien da nang",
        product_type="Network cabinet",
    ) is False


def test_pipeline_network_cabinet_block_accepts_matching_rack_cabinet_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rack-good-10u",
        product_type="Network cabinet",
        supplier="Mecer",
        product_name="Wall mounted rack cabinet 10U network cabinet 500 x 540 x 500 mm with fan tray",
        datasheet_url="https://example.com/rack-10u.pdf",
        score=0.69,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Tu rack 10U",
        block_text="- Kich thuoc: H500xW540xD500 (mm)\n- Tan nhiet: 01 Quat thong gio",
        product_type="Network cabinet",
    ) is True


def test_pipeline_fiber_enclosure_block_rejects_media_converter_cable_and_transceiver_candidates() -> None:
    media_converter_candidate = ProductVectorMatch(
        vector_key="odf-bad-converter",
        product_type="Fiber enclosure",
        supplier="TP-Link",
        product_name="TP-Link FC111PB-20 network media converter 100 Mbit/s Single-mode Black",
        datasheet_url="https://example.com/media-converter.pdf",
        score=0.73,
    )
    fiber_cable_candidate = ProductVectorMatch(
        vector_key="odf-bad-cable",
        product_type="Fiber enclosure",
        supplier="TP-Link",
        product_name="TP-Link Omada SM9220-1M InfiniBand/fibre optic cable QSFP28 Twinax Black",
        datasheet_url="https://example.com/fiber-cable.pdf",
        score=0.71,
    )
    transceiver_candidate = ProductVectorMatch(
        vector_key="odf-bad-transceiver",
        product_type="Fiber enclosure",
        supplier="ATGBICS",
        product_name="ATGBICS FTLF8519F2MTL Finisar Compatible Transceiver",
        datasheet_url="https://example.com/transceiver.pdf",
        score=0.69,
    )

    for candidate in (media_converter_candidate, fiber_cable_candidate, transceiver_candidate):
        assert TbmtPipeline._is_vector_match_compatible(
            match=candidate,
            block_label="Tu be phoi quang ngoai troi ODF 96FO",
            block_text="- Dung luong 96FO\n- Ho tro 6 loi cap vao va 1 loi cap vao phu",
            product_type="Fiber enclosure",
        ) is False


def test_pipeline_fiber_enclosure_block_accepts_matching_odf_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="odf-good",
        product_type="Fiber enclosure",
        supplier="CommScope",
        product_name="Outdoor optical distribution frame ODF 96FO fiber patch panel with splice tray",
        datasheet_url="https://example.com/odf-96fo.pdf",
        score=0.66,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Tu be phoi quang ngoai troi ODF 96FO",
        block_text="- Dung luong 96FO\n- Ho tro 6 loi cap vao va 1 loi cap vao phu",
        product_type="Fiber enclosure",
    ) is True


def test_pipeline_retrieve_vector_matches_prefers_fiber_enclosure_over_converter_and_cable() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=4,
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
                    vector_key="odf-bad-converter",
                    product_type="Fiber enclosure",
                    supplier="TP-Link",
                    product_name="TP-Link FC111PB-20 network media converter 100 Mbit/s Single-mode Black",
                    datasheet_url="https://example.com/media-converter.pdf",
                    score=0.92,
                ),
                ProductVectorMatch(
                    vector_key="odf-bad-cable",
                    product_type="Fiber enclosure",
                    supplier="TP-Link",
                    product_name="TP-Link Omada SM9220-1M InfiniBand/fibre optic cable QSFP28 Twinax Black",
                    datasheet_url="https://example.com/fiber-cable.pdf",
                    score=0.89,
                ),
                ProductVectorMatch(
                    vector_key="odf-good",
                    product_type="Fiber enclosure",
                    supplier="CommScope",
                    product_name="Outdoor optical distribution frame ODF 96FO fiber patch panel with splice tray",
                    datasheet_url="https://example.com/odf-96fo.pdf",
                    score=0.67,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/media-converter.pdf": "Media converter. Single-mode fiber. 100 Mbit/s.",
                "https://example.com/fiber-cable.pdf": "Fibre optic cable QSFP28 Twinax.",
                "https://example.com/odf-96fo.pdf": "Optical distribution frame ODF 96FO. Splice tray. Outdoor cabinet.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Tu be phoi quang ngoai troi ODF 96FO",
        product_type="Fiber enclosure",
        text="- Dung luong 96FO\n- Ho tro 6 loi cap vao va 1 loi cap vao phu",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Outdoor optical distribution frame ODF 96FO fiber patch panel with splice tray"
    assert "odf-96fo.pdf" in (matches[0].datasheet_url or "")


def test_pipeline_conduit_block_rejects_fiber_and_display_cable_candidates() -> None:
    fiber_candidate = ProductVectorMatch(
        vector_key="conduit-bad-fiber",
        product_type="Conduit",
        supplier="Event",
        product_name="Event IM1426 InfiniBand/fibre optic cable 20 m SC FTTH White",
        datasheet_url="https://example.com/fiber-cable.pdf",
        score=0.73,
    )
    display_candidate = ProductVectorMatch(
        vector_key="conduit-bad-display",
        product_type="Conduit",
        supplier="CLUB3D",
        product_name="CLUB3D Mini DisplayPort to DisplayPort Bi-Directional Cable 1m",
        datasheet_url="https://example.com/display-cable.pdf",
        score=0.69,
    )

    for candidate in (fiber_candidate, display_candidate):
        assert TbmtPipeline._is_vector_match_compatible(
            match=candidate,
            block_label="Ong nhua gan xoan HDPE chay ngam va len tu ODF 96FO",
            block_text="- Ong nhua xoan HDPE phi 50/65",
            product_type="Conduit",
        ) is False


def test_pipeline_conduit_block_accepts_matching_hdpe_conduit_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="conduit-good",
        product_type="Conduit",
        supplier="Dura-Line",
        product_name="HDPE corrugated conduit pipe phi 50/65 underground duct",
        datasheet_url="https://example.com/hdpe-conduit.pdf",
        score=0.61,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Ong nhua gan xoan HDPE chay ngam va len tu ODF 96FO",
        block_text="- Ong nhua xoan HDPE phi 50/65",
        product_type="Conduit",
    ) is True


def test_pipeline_retrieve_vector_matches_prefers_conduit_over_wrong_cables() -> None:
    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(
        vector_retrieval_top_k=4,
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
                    vector_key="conduit-bad-fiber",
                    product_type="Conduit",
                    supplier="Event",
                    product_name="Event IM1426 InfiniBand/fibre optic cable 20 m SC FTTH White",
                    datasheet_url="https://example.com/fiber-cable.pdf",
                    score=0.92,
                ),
                ProductVectorMatch(
                    vector_key="conduit-bad-display",
                    product_type="Conduit",
                    supplier="CLUB3D",
                    product_name="CLUB3D Mini DisplayPort to DisplayPort Bi-Directional Cable 1m",
                    datasheet_url="https://example.com/display-cable.pdf",
                    score=0.88,
                ),
                ProductVectorMatch(
                    vector_key="conduit-good",
                    product_type="Conduit",
                    supplier="Dura-Line",
                    product_name="HDPE corrugated conduit pipe phi 50/65 underground duct",
                    datasheet_url="https://example.com/hdpe-conduit.pdf",
                    score=0.67,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/fiber-cable.pdf": "Fibre optic cable 20 m.",
                "https://example.com/display-cable.pdf": "Mini DisplayPort to DisplayPort cable.",
                "https://example.com/hdpe-conduit.pdf": "HDPE corrugated conduit pipe for underground installation. Phi 50/65.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="Ong nhua gan xoan HDPE chay ngam va len tu ODF 96FO",
        product_type="Conduit",
        text="- Ong nhua xoan HDPE phi 50/65",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "HDPE corrugated conduit pipe phi 50/65 underground duct"
    assert "hdpe-conduit.pdf" in (matches[0].datasheet_url or "")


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


def test_pipeline_retrieve_vector_matches_filters_console_server_for_server_type() -> None:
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
                    vector_key="srv-bad",
                    product_type="Server",
                    supplier="ATEN",
                    product_name="ATEN SN0116CO-AXA-U console server RJ-45/Mini-USB",
                    datasheet_url="https://example.com/console-server.pdf",
                    score=0.93,
                ),
                ProductVectorMatch(
                    vector_key="srv-good",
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
                "https://example.com/console-server.pdf": "Console server appliance with RJ-45 serial ports.",
                "https://example.com/r360.pdf": "Rack server with Xeon CPU and ECC memory.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="May chu rack",
        product_type="Server",
        text="May chu rack 1U, CPU Xeon, RAM ECC",
    )
    matches = pipeline._retrieve_vector_matches([block])
    assert len(matches) == 1
    assert matches[0].matched_product_name == "Dell PowerEdge R360 server"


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


def test_pipeline_computer_compatibility_rejects_router_candidate() -> None:
    match = ProductVectorMatch(
        vector_key="pc-router",
        product_type="Computer",
        supplier="TP-Link",
        product_name="TP-Link Archer GXE75 wireless router 2.5 Gigabit Ethernet Tri-band",
        datasheet_url="https://example.com/router.pdf",
        score=0.88,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="May tinh giam sat",
        block_text="CPU Intel Core i7, RAM 16GB, SSD 512GB, Windows 11 Pro, HDMI, DisplayPort",
        product_type="Computer",
    )

    assert is_compatible is False


def test_pipeline_computer_compatibility_rejects_display_adapter_cable_candidate() -> None:
    match = ProductVectorMatch(
        vector_key="pc-adapter",
        product_type="Computer",
        supplier="StarTech.com",
        product_name="StarTech.com 3m DisplayPort to HDMI Adapter Cable Active Video Converter DisplayPort Desktop to HDMI Monitor",
        datasheet_url="https://example.com/adapter.pdf",
        score=0.87,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Bo may tinh de ban",
        block_text="Intel Core i7, 16GB DDR5, 512GB SSD, Windows 11 Pro, HDMI, DisplayPort",
        product_type="Computer",
    )

    assert is_compatible is False


def test_pipeline_computer_compatibility_rejects_network_card_candidate_for_full_desktop() -> None:
    match = ProductVectorMatch(
        vector_key="pc-nic",
        product_type="Computer",
        supplier="StarTech.com",
        product_name=(
            "StarTech.com 1-Port 2.5GbE M.2 2280 Network Card, Multi-Gigabit Speeds "
            "(2.5G/1G/100M/10M), NBASE-T (802.3bz) NIC, M.2 B+M Key, PCIe Ethernet Interface, "
            "For SFF/Desktop PCs - TAA"
        ),
        datasheet_url="https://example.com/network-card.pdf",
        score=0.9,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Bo may tinh de ban",
        block_text=(
            "SLIM case, 250W, bo mach chu Chipset Intel H610, CPU Intel Core i7, "
            "4 x DDR4 DIMM, 1 x M.2 2280, 4 x SATA 6.0 Gb/s, Windows 11 Pro"
        ),
        product_type="Computer",
    )

    assert is_compatible is False


def test_pipeline_computer_compatibility_rejects_monitor_stand_candidate() -> None:
    match = ProductVectorMatch(
        vector_key="pc-stand",
        product_type="Computer",
        supplier="StarTech.com",
        product_name="StarTech.com Wall Mount Workstation VESA Mount Keyboard Tray with Desktop Computer PC Bracket",
        datasheet_url="https://example.com/workstation-mount.pdf",
        score=0.85,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Bo may tinh de ban",
        block_text="Intel Core i7, 16GB DDR5, 512GB SSD, Windows 11 Pro",
        product_type="Computer",
    )

    assert is_compatible is False


def test_pipeline_computer_compatibility_accepts_thinksmart_hub_all_in_one_pc() -> None:
    match = ProductVectorMatch(
        vector_key="pc-hub",
        product_type="Computer",
        supplier="Lenovo",
        product_name=(
            "Lenovo ThinkSmart Hub Intel Core i5 10.1 inch Touchscreen All-in-One PC "
            "16 GB DDR4-SDRAM 256 GB SSD Windows 11 IoT Enterprise"
        ),
        datasheet_url="https://example.com/thinksmart-hub.pdf",
        score=0.82,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="May tinh hop truc tuyen",
        block_text="Intel Core i5, 16GB RAM, 256GB SSD, Windows 11, touchscreen",
        product_type="Computer",
    )

    assert is_compatible is True


def test_pipeline_computer_accessory_compatibility_accepts_docking_station_candidate() -> None:
    match = ProductVectorMatch(
        vector_key="dock-1",
        product_type="Computer accessory",
        supplier="i-tec",
        product_name="i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
        datasheet_url="https://example.com/dock.pdf",
        score=0.84,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Thunderbolt 4 Docking Station",
        block_text="Thunderbolt 4, 2x DisplayPort, HDMI, Ethernet LAN, USB-C PD",
        product_type="Computer accessory",
    )

    assert is_compatible is True


def test_pipeline_computer_accessory_compatibility_rejects_desktop_pc_candidate() -> None:
    match = ProductVectorMatch(
        vector_key="dock-bad-pc",
        product_type="Computer",
        supplier="Dell",
        product_name="Dell OptiPlex 7010 desktop computer Intel Core i7 16GB DDR5 512GB SSD Windows 11 Pro",
        datasheet_url="https://example.com/desktop.pdf",
        score=0.8,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Thunderbolt 4 Docking Station",
        block_text="Thunderbolt 4, 2x DisplayPort, HDMI, Ethernet LAN, USB-C PD",
        product_type="Computer accessory",
    )

    assert is_compatible is False


def test_pipeline_retrieve_vector_matches_filters_router_and_adapter_for_computer() -> None:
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
                    vector_key="pc-router",
                    product_type="Computer",
                    supplier="TP-Link",
                    product_name="TP-Link Archer GXE75 wireless router 2.5 Gigabit Ethernet Tri-band",
                    datasheet_url="https://example.com/router.pdf",
                    score=0.96,
                ),
                ProductVectorMatch(
                    vector_key="pc-adapter",
                    product_type="Computer",
                    supplier="StarTech.com",
                    product_name="StarTech.com 3m DisplayPort to HDMI Adapter Cable Active Video Converter DisplayPort Desktop to HDMI Monitor",
                    datasheet_url="https://example.com/adapter.pdf",
                    score=0.91,
                ),
                ProductVectorMatch(
                    vector_key="pc-nic",
                    product_type="Computer",
                    supplier="StarTech.com",
                    product_name=(
                        "StarTech.com 1-Port 2.5GbE M.2 2280 Network Card, Multi-Gigabit Speeds "
                        "(2.5G/1G/100M/10M), NBASE-T (802.3bz) NIC, M.2 B+M Key, PCIe Ethernet Interface, "
                        "For SFF/Desktop PCs - TAA"
                    ),
                    datasheet_url="https://example.com/network-card.pdf",
                    score=0.89,
                ),
                ProductVectorMatch(
                    vector_key="pc-good",
                    product_type="Computer",
                    supplier="Lenovo",
                    product_name="Lenovo ThinkCentre M90q Gen 5 Intel Core i7 16 GB DDR5 512 GB SSD Windows 11 Pro Mini PC",
                    datasheet_url="https://example.com/m90q.pdf",
                    score=0.79,
                ),
            ]

        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/router.pdf": "Wireless router with 2.5 Gigabit Ethernet and tri-band Wi-Fi.",
                "https://example.com/adapter.pdf": "DisplayPort to HDMI adapter cable with active video converter.",
                "https://example.com/network-card.pdf": (
                    "1-Port 2.5GbE M.2 2280 Network Card\n"
                    "PCIe Ethernet interface\n"
                    "NBASE-T NIC for SFF/Desktop PCs"
                ),
                "https://example.com/m90q.pdf": "Mini PC with Intel Core i7, 16 GB DDR5, 512 GB SSD, Windows 11 Pro.",
            }

    pipeline._repository = _RepositoryStub()

    block = SimpleNamespace(
        index=1,
        label="May tinh giam sat",
        product_type="Computer",
        text="Intel Core i7, RAM 16GB, SSD 512GB, Windows 11 Pro, HDMI, DisplayPort",
    )
    matches = pipeline._retrieve_vector_matches([block])

    assert len(matches) == 1
    assert matches[0].matched_product_name == "Lenovo ThinkCentre M90q Gen 5 Intel Core i7 16 GB DDR5 512 GB SSD Windows 11 Pro Mini PC"
    assert "m90q.pdf" in (matches[0].datasheet_url or "")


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


def test_pipeline_video_recorder_compatibility_accepts_nvr_for_recorder_request() -> None:
    match = ProductVectorMatch(
        vector_key="nvr1",
        product_type="Storage device",
        supplier="Hikvision",
        product_name="Hikvision DS-7632NI-K2 32-ch network video recorder",
        datasheet_url="https://example.com/ds-7632ni-k2.pdf",
        score=0.86,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Dau ghi hinh IP 32 kenh",
        block_text=(
            "Dau vao video IP: 32 kenh, bang thong vao 256 Mbps, bang thong ra 160 Mbps, "
            "dau ra HDMI 1 kenh 4K, dau ra VGA 1 kenh, giao dien mang 2 x RJ-45 10/100/1000 Mbps"
        ),
        product_type="Video recorder",
    )

    assert is_compatible is True


def test_pipeline_video_recorder_compatibility_rejects_hdd_for_recorder_request() -> None:
    match = ProductVectorMatch(
        vector_key="hdd1",
        product_type="Storage device",
        supplier="Western Digital",
        product_name="Deskstar NAS 3.5-Inch Hard Drive 10TB",
        datasheet_url="https://example.com/deskstar.pdf",
        score=0.87,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="Dau ghi hinh IP 32 kenh",
        block_text=(
            "Dau vao video IP: 32 kenh, bang thong vao 256 Mbps, bang thong ra 160 Mbps, "
            "dau ra HDMI 1 kenh 4K, dau ra VGA 1 kenh, giao dien mang 2 x RJ-45 10/100/1000 Mbps"
        ),
        product_type="Video recorder",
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


def test_pipeline_storage_compatibility_rejects_2_5_adapter_for_3_5_drive_request() -> None:
    match = ProductVectorMatch(
        vector_key="adapter1",
        product_type="Storage device",
        supplier="AISENS",
        product_name="AISENS SATA to USB-A USB3.0 Adapter for 2.5″ Hard Drives",
        datasheet_url="https://example.com/adapter.pdf",
        score=0.73,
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


def test_pipeline_storage_compatibility_rejects_external_portable_drive_for_internal_hard_drive_request() -> None:
    match = ProductVectorMatch(
        vector_key="portable1",
        product_type="Storage device",
        supplier="Seagate",
        product_name="EXTERNAL PORTABLE HARD DRIVE",
        datasheet_url="https://example.com/portable-drive.pdf",
        score=0.74,
    )

    is_compatible = TbmtPipeline._is_vector_match_compatible(
        match=match,
        block_label="O cung HDD",
        block_text="Dung luong: 8TB",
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


def test_pipeline_storage_drive_block_rejects_missing_drive_signal_and_drive_case() -> None:
    generic_match = ProductVectorMatch(
        vector_key="storage-generic-guide",
        product_type="Storage device",
        supplier="Seagate",
        product_name="Best-Fit Applications",
        datasheet_url="https://example.com/exos-guide.pdf",
        score=0.74,
    )
    case_match = ProductVectorMatch(
        vector_key="storage-drive-case",
        product_type="Storage device",
        supplier="Seagate",
        product_name="Case for Hard Drive",
        datasheet_url="https://example.com/drive-case.pdf",
        score=0.72,
    )

    block_text = (
        "Dung luong o cung 10TB, kich thuoc 3.5inch, toc do quay 7200rpm, "
        "bo nho cache 256MB, chuan giao tiep SATA3, cong nghe AllFrame, chuyen cho camera"
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=generic_match,
        block_label="O cung luu tru du lieu",
        block_text=block_text,
        product_type="Storage device",
    ) is False
    assert TbmtPipeline._is_vector_match_compatible(
        match=case_match,
        block_label="O cung luu tru du lieu",
        block_text=block_text,
        product_type="Storage device",
    ) is False


def test_pipeline_rerank_uses_structured_specs_when_preview_is_generic() -> None:
    class _RepositoryStub:
        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/generic-monitor.pdf": "summary: Commercial display",
                "https://example.com/monitor-4k.pdf": "summary: Commercial display",
            }

        @staticmethod
        def get_datasheet_structured_spec_map(urls):
            return {
                "https://example.com/monitor-4k.pdf": [
                    {"label": "Brightness", "value": "500 nits", "normalized_label": "brightness"},
                    {"label": "Resolution", "value": "3840 x 2160", "normalized_label": "resolution"},
                    {"label": "Screen size", "value": "27 inch", "normalized_label": "screen_size"},
                ]
            }

    matches = TbmtPipeline._rerank_matches_by_datasheet_relevance(
        repository=_RepositoryStub(),
        technical_spec_text="Man hinh 27 inch, 3840 x 2160, 500 nits",
        product_type="Monitor",
        matches=[
            ProductVectorMatch(
                vector_key="generic1",
                product_type="Monitor",
                supplier="LG",
                product_name="LG Commercial Display",
                datasheet_url="https://example.com/generic-monitor.pdf",
                score=0.91,
            ),
            ProductVectorMatch(
                vector_key="monitor4k",
                product_type="Monitor",
                supplier="LG",
                product_name="LG 27 inch UHD monitor",
                datasheet_url="https://example.com/monitor-4k.pdf",
                score=0.82,
            ),
        ],
    )

    assert [match.vector_key for match in matches][:1] == ["monitor4k"]


def test_pipeline_rerank_uses_normalized_schema_alignment_to_demote_mismatch() -> None:
    class _RepositoryStub:
        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/monitor-a.pdf": "summary: Commercial display",
                "https://example.com/monitor-b.pdf": "summary: Commercial display",
            }

        @staticmethod
        def get_datasheet_normalized_spec_map(urls):
            return {
                "https://example.com/monitor-a.pdf": [
                    {
                        "field_name": "screen_size_inch",
                        "display_label": "Screen Size",
                        "value": "27 inch",
                        "normalized_value": "27",
                        "value_kind": "number",
                        "comparator": "numeric_exactish",
                        "unit": "inch",
                    },
                    {
                        "field_name": "brightness_nits",
                        "display_label": "Brightness",
                        "value": "250 nits",
                        "normalized_value": "250",
                        "value_kind": "number",
                        "comparator": "numeric_min",
                        "unit": "nits",
                    },
                ],
                "https://example.com/monitor-b.pdf": [
                    {
                        "field_name": "screen_size_inch",
                        "display_label": "Screen Size",
                        "value": "27 inch",
                        "normalized_value": "27",
                        "value_kind": "number",
                        "comparator": "numeric_exactish",
                        "unit": "inch",
                    },
                    {
                        "field_name": "brightness_nits",
                        "display_label": "Brightness",
                        "value": "500 nits",
                        "normalized_value": "500",
                        "value_kind": "number",
                        "comparator": "numeric_min",
                        "unit": "nits",
                    },
                ],
            }

    matches = TbmtPipeline._rerank_matches_by_datasheet_relevance(
        repository=_RepositoryStub(),
        technical_spec_text="Man hinh 27 inch, do sang toi thieu 500 nits",
        product_type="Monitor",
        normalized_specs=[
            {
                "field_name": "screen_size_inch",
                "display_label": "Screen Size",
                "value": "27 inch",
                "normalized_value": "27",
                "value_kind": "number",
                "comparator": "numeric_exactish",
                "unit": "inch",
            },
            {
                "field_name": "brightness_nits",
                "display_label": "Brightness",
                "value": "500 nits",
                "normalized_value": "500",
                "value_kind": "number",
                "comparator": "numeric_min",
                "unit": "nits",
            },
        ],
        matches=[
            ProductVectorMatch(
                vector_key="monitor-a",
                product_type="Monitor",
                supplier="BrandA",
                product_name="BrandA 27 inch monitor 250 nits",
                datasheet_url="https://example.com/monitor-a.pdf",
                score=0.93,
            ),
            ProductVectorMatch(
                vector_key="monitor-b",
                product_type="Monitor",
                supplier="BrandB",
                product_name="BrandB 27 inch monitor 500 nits",
                datasheet_url="https://example.com/monitor-b.pdf",
                score=0.81,
            ),
        ],
    )

    assert [match.vector_key for match in matches][:1] == ["monitor-b"]


def test_pipeline_rerank_penalizes_missing_required_normalized_fields() -> None:
    class _RepositoryStub:
        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/monitor-missing.pdf": "summary: Commercial display",
                "https://example.com/monitor-complete.pdf": "summary: Commercial display",
            }

        @staticmethod
        def get_datasheet_normalized_spec_map(urls):
            return {
                "https://example.com/monitor-missing.pdf": [
                    {
                        "field_name": "brightness_nits",
                        "display_label": "Brightness",
                        "value": "500 nits",
                        "normalized_value": "500",
                        "value_kind": "number",
                        "comparator": "numeric_min",
                        "unit": "nits",
                    }
                ],
                "https://example.com/monitor-complete.pdf": [
                    {
                        "field_name": "screen_size_inch",
                        "display_label": "Screen Size",
                        "value": "27 inch",
                        "normalized_value": "27",
                        "value_kind": "number",
                        "comparator": "numeric_exactish",
                        "unit": "inch",
                    },
                    {
                        "field_name": "resolution",
                        "display_label": "Resolution",
                        "value": "3840 x 2160",
                        "normalized_value": "3840 x 2160",
                        "value_kind": "enum",
                        "comparator": "exact",
                    },
                ],
            }

    matches = TbmtPipeline._rerank_matches_by_datasheet_relevance(
        repository=_RepositoryStub(),
        technical_spec_text="Man hinh 27 inch, do phan giai 3840 x 2160",
        product_type="Monitor",
        normalized_specs=[
            {
                "field_name": "screen_size_inch",
                "display_label": "Screen Size",
                "value": "27 inch",
                "normalized_value": "27",
                "value_kind": "number",
                "comparator": "numeric_exactish",
                "unit": "inch",
                "required": True,
            },
            {
                "field_name": "resolution",
                "display_label": "Resolution",
                "value": "3840 x 2160",
                "normalized_value": "3840 x 2160",
                "value_kind": "enum",
                "comparator": "exact",
                "required": True,
            },
        ],
        matches=[
            ProductVectorMatch(
                vector_key="monitor-missing",
                product_type="Monitor",
                supplier="BrandA",
                product_name="BrandA monitor catalog page",
                datasheet_url="https://example.com/monitor-missing.pdf",
                score=0.95,
            ),
            ProductVectorMatch(
                vector_key="monitor-complete",
                product_type="Monitor",
                supplier="BrandB",
                product_name="BrandB 27 inch 4K monitor",
                datasheet_url="https://example.com/monitor-complete.pdf",
                score=0.80,
            ),
        ],
    )

    assert [match.vector_key for match in matches][:1] == ["monitor-complete"]


def test_pipeline_rerank_demotes_candidate_with_two_required_schema_failures() -> None:
    class _RepositoryStub:
        @staticmethod
        def get_datasheet_content_map(urls, max_chars=6000):
            return {
                "https://example.com/monitor-bad.pdf": "summary: Commercial display",
                "https://example.com/monitor-good.pdf": "summary: Commercial display",
            }

        @staticmethod
        def get_datasheet_normalized_spec_map(urls):
            return {
                "https://example.com/monitor-bad.pdf": [
                    {
                        "field_name": "screen_size_inch",
                        "display_label": "Screen Size",
                        "value": "43 inch",
                        "normalized_value": "43",
                        "value_kind": "number",
                        "comparator": "numeric_exactish",
                        "unit": "inch",
                    },
                    {
                        "field_name": "resolution",
                        "display_label": "Resolution",
                        "value": "1920 x 1080",
                        "normalized_value": "1920 x 1080",
                        "value_kind": "enum",
                        "comparator": "exact",
                    },
                ],
                "https://example.com/monitor-good.pdf": [
                    {
                        "field_name": "screen_size_inch",
                        "display_label": "Screen Size",
                        "value": "27 inch",
                        "normalized_value": "27",
                        "value_kind": "number",
                        "comparator": "numeric_exactish",
                        "unit": "inch",
                    },
                    {
                        "field_name": "resolution",
                        "display_label": "Resolution",
                        "value": "3840 x 2160",
                        "normalized_value": "3840 x 2160",
                        "value_kind": "enum",
                        "comparator": "exact",
                    },
                ],
            }

    matches = TbmtPipeline._rerank_matches_by_datasheet_relevance(
        repository=_RepositoryStub(),
        technical_spec_text="Man hinh 27 inch, do phan giai 3840 x 2160",
        product_type="Monitor",
        normalized_specs=[
            {
                "field_name": "screen_size_inch",
                "display_label": "Screen Size",
                "value": "27 inch",
                "normalized_value": "27",
                "value_kind": "number",
                "comparator": "numeric_exactish",
                "unit": "inch",
                "required": True,
            },
            {
                "field_name": "resolution",
                "display_label": "Resolution",
                "value": "3840 x 2160",
                "normalized_value": "3840 x 2160",
                "value_kind": "enum",
                "comparator": "exact",
                "required": True,
            },
        ],
        matches=[
            ProductVectorMatch(
                vector_key="monitor-bad",
                product_type="Monitor",
                supplier="BrandA",
                product_name="BrandA 43 inch FHD monitor",
                datasheet_url="https://example.com/monitor-bad.pdf",
                score=0.97,
            ),
            ProductVectorMatch(
                vector_key="monitor-good",
                product_type="Monitor",
                supplier="BrandB",
                product_name="BrandB 27 inch 4K monitor",
                datasheet_url="https://example.com/monitor-good.pdf",
                score=0.78,
            ),
        ],
    )

    assert [match.vector_key for match in matches] == ["monitor-good", "monitor-bad"]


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


def test_pipeline_camera_accessory_block_rejects_full_camera_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cam-box-bad",
        product_type="Camera",
        supplier="TP-Link",
        product_name="TP-Link VIGI C445 Turret IP security camera Indoor & outdoor 2688 x 1520 pixels Ceiling/wall",
        datasheet_url="https://example.com/camera.pdf",
        score=0.55,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Hop de Camera Chiec 59",
        block_text="- Hop noi day tu chong chay (co lo cho san)\n- Kich thuoc: 110x110x80 mm",
        product_type="Camera",
    ) is False


def test_pipeline_camera_accessory_block_accepts_junction_box_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cam-box-good",
        product_type="Camera",
        supplier="Hikvision",
        product_name="Hikvision Junction Box for Dome Camera",
        datasheet_url="https://example.com/junction-box.pdf",
        score=0.51,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Hop de Camera Chiec 59",
        block_text="- Hop noi day tu chong chay (co lo cho san)\n- Kich thuoc: 110x110x80 mm",
        product_type="Camera",
    ) is True


def test_pipeline_camera_type_rejects_security_camera_accessory_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cam-accessory-bad",
        product_type="Camera",
        supplier="Axis",
        product_name="AXIS security camera accessory wall mount",
        datasheet_url="https://example.com/camera-mount.pdf",
        score=0.58,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Camera giam sat",
        block_text="- Do phan giai: 4MP\n- Tam nhin ban dem: 50m",
        product_type="Camera",
    ) is False


def test_pipeline_camera_accessory_type_rejects_full_camera_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cam-mount-bad",
        product_type="Camera",
        supplier="Imou",
        product_name="Imou Bullet 3 IP security camera Outdoor 2304 x 1296 pixels Ceiling/wall",
        datasheet_url="https://example.com/camera.pdf",
        score=0.57,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Thanh gia bat camera",
        block_text="- Bang sat, thiet ke phu hop lap camera ngoai troi\n- Bao hanh: 12 thang",
        product_type="Camera accessory",
    ) is False


def test_pipeline_camera_accessory_type_accepts_wall_mount_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cam-mount-good",
        product_type="Camera",
        supplier="Axis",
        product_name="AXIS T91G61 Wall Mount",
        datasheet_url="https://example.com/wall-mount.pdf",
        score=0.54,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Thanh gia bat camera",
        block_text="- Bang sat, thiet ke phu hop lap camera ngoai troi\n- Bao hanh: 12 thang",
        product_type="Camera accessory",
    ) is True


def test_pipeline_cable_connector_block_rejects_hdmi_extender_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rj45-bad-extender",
        product_type="Cable",
        supplier="Marmitek",
        product_name="Marmitek MegaView 90 HDMI extender ethernet 100-120 m",
        datasheet_url="https://example.com/extender.pdf",
        score=0.52,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Dau mang RJ45 Cat5",
        block_text='- Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui',
        product_type="Cable",
    ) is False


def test_pipeline_cable_connector_block_rejects_bulk_network_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rj45-bad-cable",
        product_type="Cable",
        supplier="Dahua",
        product_name="Dahua Technology PFM922I-5EUN-C networking cable Orange 100 m Cat5e U/UTP (UTP)",
        datasheet_url="https://example.com/network-cable.pdf",
        score=0.54,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Dau mang RJ45 Cat5",
        block_text='- Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui',
        product_type="Cable",
    ) is False


def test_pipeline_cable_connector_block_rejects_usb_c_dock_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rj45-bad-dock",
        product_type="Cable",
        supplier="AISENS",
        product_name="AISENS USB-C Dock 8 in 1, USB-C A 1xHDMI, 1xVGA, 1xRJ45, 2xUSB-A, 2xUSB-C 5G",
        datasheet_url="https://example.com/usb-c-dock.pdf",
        score=0.53,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Dau mang RJ45 Cat5",
        block_text='- Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui',
        product_type="Cable",
    ) is False


def test_pipeline_cable_connector_block_rejects_usb_c_cable_with_awg_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rj45-bad-usb-cable",
        product_type="Cable",
        supplier="StarTech.com",
        product_name="StarTech.com 10ft (3m) White USB-C Charging Cable, USB C Cable, USB 2.0 Type-C Laptop Charger Cord, 60W 3A Power Delivery, TPE Jacket, USB-C Data Transfer Cable, M/M",
        datasheet_url="https://example.com/usb-c-cable.pdf",
        score=0.52,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Dau mang RJ45 Cat5",
        block_text='- Dau mang: Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui',
        product_type="Cable",
    ) is False


def test_pipeline_cable_connector_block_rejects_powercord_connector_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rj45-bad-powercord-connector",
        product_type="Cable",
        supplier="ACT",
        product_name="ACT Powercord mains connector CEE7/7 male (angled) - C15 (angled left) IEC60320 black 2 m",
        datasheet_url="https://example.com/powercord-connector.pdf",
        score=0.52,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Dau mang RJ45 Cat5",
        block_text='- Dau mang: Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui',
        product_type="Cable",
    ) is False


def test_pipeline_cable_connector_block_accepts_modular_plug_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="rj45-good",
        product_type="Cable",
        supplier="Commscope",
        product_name="RJ45 modular plug connector 8P8C Cat5e",
        datasheet_url="https://example.com/rj45-connector.pdf",
        score=0.51,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Dau mang RJ45 Cat5",
        block_text='- Bo phich cam mo-dun, 8P/8C, hinh bau duc det, giac cam cap co duong kinh ngoai toi da 2,54 x 8,89 mm, 8 vi tri, 100 cai/tui',
        product_type="Cable",
    ) is True


def test_pipeline_hat_mang_lan_block_rejects_rj45_patch_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="hat-mang-bad-patch-cable",
        product_type="Cable",
        supplier="ACT",
        product_name="ACT Industrial 12.50 meters Profinet cable RJ45 male to RJ45 male Superflex CAT6A SF/UTP TPE cable shielded",
        datasheet_url="https://example.com/profinet-patch-cable.pdf",
        score=0.57,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Hat mang LAN",
        block_text="14 | Hat mang LAN | RJ45 cat6 AMP | Cai | 20",
        product_type="Cable",
    ) is False


def test_pipeline_hat_mang_lan_block_rejects_bulk_networking_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="hat-mang-bad-networking-cable",
        product_type="Cable",
        supplier="Ugreen",
        product_name="Ugreen 20166 networking cable Black 20 m Cat6 U/UTP (UTP)",
        datasheet_url="https://example.com/ugreen-network-cable.pdf",
        score=0.55,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Hat mang LAN",
        block_text="14 | Hat mang LAN | RJ45 cat6 AMP | Cai | 20",
        product_type="Cable",
    ) is False


def test_pipeline_hat_mang_lan_block_accepts_rj45_connector_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="hat-mang-good-connector",
        product_type="Cable",
        supplier="AMP",
        product_name="AMP Cat6 RJ45 keystone jack connector",
        datasheet_url="https://example.com/amp-rj45-jack.pdf",
        score=0.56,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Hat mang LAN",
        block_text="14 | Hat mang LAN | RJ45 cat6 AMP | Cai | 20",
        product_type="Cable",
    ) is True


def test_pipeline_network_cable_block_rejects_usb_c_dock_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cat5e-bad-dock",
        product_type="Cable",
        supplier="i-tec",
        product_name="i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
        datasheet_url="https://example.com/dock.pdf",
        score=0.61,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day mang cat 5e cuon 305m",
        block_text="- Loi dan dong nguyen chat 0.40mm\n- Quy cach: 305m/cuon, mau trang, dong hop",
        product_type="Cable",
    ) is False


def test_pipeline_network_cable_block_rejects_usb_c_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cat5e-bad-usb",
        product_type="Cable",
        supplier="Nanocable",
        product_name="Nanocable USB-C 2.0 60W 3A Cable USB-C/M-USB-C/M White 2 m",
        datasheet_url="https://example.com/usb-c.pdf",
        score=0.58,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day mang cat 5e cuon 305m",
        block_text="- Loi dan dong nguyen chat 0.40mm\n- Quy cach: 305m/cuon, mau trang, dong hop",
        product_type="Cable",
    ) is False


def test_pipeline_network_cable_block_rejects_power_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cat5e-bad-power-cable",
        product_type="Cable",
        supplier="Microconnect",
        product_name="Microconnect PE030705W power cable White 0.5 m Power plug type C C7 coupler",
        datasheet_url="https://example.com/power-c7.pdf",
        score=0.58,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Cap mang",
        block_text="- Cau truc: F/UTP\n- So cap day: 4 doi\n- So luong day dan: 8 loi\n- Tiet dien loi: 23AWG\n- Bang thong: Len toi 500 MHz\n- Chieu dai cuon: 305m",
        product_type="Cable",
    ) is False


def test_pipeline_network_cable_block_accepts_cat5e_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="cat5e-good",
        product_type="Cable",
        supplier="Dahua Technology",
        product_name="Dahua Technology PFM922I-5EUN-C networking cable Orange 100 m Cat5e U/UTP (UTP)",
        datasheet_url="https://example.com/cat5e.pdf",
        score=0.52,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day mang cat 5e cuon 305m",
        block_text="- Loi dan dong nguyen chat 0.40mm\n- Quy cach: 305m/cuon, mau trang, dong hop",
        product_type="Cable",
    ) is True


def test_pipeline_electrical_cable_block_rejects_camera_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="power-cable-bad-camera",
        product_type="Camera",
        supplier="TP-Link",
        product_name="TP-Link VIGI C345 Bullet IP security camera Outdoor 2688 x 1520 pixels Wall",
        datasheet_url="https://example.com/camera.pdf",
        score=0.66,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day dien 2x1.5 - 300/500V",
        block_text="- Tiet dien: 2 x 1.5 mm2\n- Cap dien ap: 300/500V\n- Vat lieu: Ruot dong, cach dien PVC, vo ngoai PVC\n- Tieu chuan: TCVN 6610-4/IEC 60227-4 va TCVN 6612/IEC 60228",
        product_type="Cable",
    ) is False


def test_pipeline_electrical_cable_block_accepts_electrical_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="power-cable-good",
        product_type="Cable",
        supplier="Cadivi",
        product_name="Electrical cable 300/500V copper conductor PVC insulated PVC sheathed cable 2 x 1.5 mm2",
        datasheet_url="https://example.com/power-cable.pdf",
        score=0.64,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day dien 2x1.5 - 300/500V",
        block_text="- Tiet dien: 2 x 1.5 mm2\n- Cap dien ap: 300/500V\n- Vat lieu: Ruot dong, cach dien PVC, vo ngoai PVC\n- Tieu chuan: TCVN 6610-4/IEC 60227-4 va TCVN 6612/IEC 60228",
        product_type="Cable",
    ) is True


def test_pipeline_electrical_cable_block_rejects_usb_c_dock_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="power-cable-bad-dock",
        product_type="Cable",
        supplier="i-tec",
        product_name="i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
        datasheet_url="https://example.com/dock.pdf",
        score=0.63,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day dien",
        block_text="- Day dien 2x1,5\n- Dien ap dinh danh: 450/750V hoac 300/500V\n- Mat cat dinh danh cua day dan: Tu 0.75 len den 10mm2",
        product_type="Cable",
    ) is False


def test_pipeline_electrical_cable_block_rejects_usb_c_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="power-cable-bad-usb-c",
        product_type="Cable",
        supplier="Nanocable",
        product_name="Nanocable USB-C 2.0 60W 3A Cable, USB-C/M-USB-C/M, White, 2 m",
        datasheet_url="https://example.com/usb-c.pdf",
        score=0.61,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day dien",
        block_text="- Day dien 2x1,5\n- Dien ap dinh danh: 450/750V hoac 300/500V\n- Mat cat dinh danh cua day dan: Tu 0.75 len den 10mm2",
        product_type="Cable",
    ) is False


def test_pipeline_electrical_cable_block_rejects_detachable_power_cord_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="power-cable-bad-c7",
        product_type="Cable",
        supplier="Microconnect",
        product_name="Microconnect PE030705W power cable White 0.5 m Power plug type C C7 coupler",
        datasheet_url="https://example.com/power-c7.pdf",
        score=0.62,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day dien",
        block_text=(
            "- Day dien 2x1,5\n"
            "- Ruot dan: Gom nhieu soi dong mem duoc xoan lai voi nhau\n"
            "- Dien ap dinh danh: 450/750V hoac 300/500V\n"
            "- Mat cat dinh danh cua day dan: Tu 0.75 len den 10mm2"
        ),
        product_type="Cable",
    ) is False


def test_pipeline_electrical_cable_block_rejects_m12_power_cable_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="power-cable-bad-m12",
        product_type="Cable",
        supplier="Zebra",
        product_name="Zebra CBL-PWRD035-M12M12 power cable Black 3.5 m M12",
        datasheet_url="https://example.com/power-m12.pdf",
        score=0.63,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Day dien",
        block_text=(
            "- Day dien 2x1,5\n"
            "- Ruot dan: Gom nhieu soi dong mem duoc xoan lai voi nhau\n"
            "- Dien ap dinh danh: 450/750V hoac 300/500V\n"
            "- Mat cat dinh danh cua day dan: Tu 0.75 len den 10mm2"
        ),
        product_type="Cable",
    ) is False


def test_pipeline_electrical_cable_block_rejects_usb_c_dock_candidate_with_accented_vietnamese_text() -> None:
    candidate = ProductVectorMatch(
        vector_key="power-cable-bad-dock-accented",
        product_type="Cable",
        supplier="i-tec",
        product_name="i-tec Thunderbolt 4 Dual DisplayPort Docking Station PRO + Power Delivery 92 W",
        datasheet_url="https://example.com/dock.pdf",
        score=0.63,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Dây điện",
        block_text="- Dây điện 2x1,5\n- Điện áp định danh: 450/ 750V hoặc 300/ 500V\n- Mặt cắt định danh của dây dẫn: Từ 0.75 lên đến 10mm2",
        product_type="Cable",
    ) is False


def test_pipeline_biometric_terminal_block_rejects_camera_candidate() -> None:
    candidate = ProductVectorMatch(
        vector_key="face-bad-camera",
        product_type="Camera",
        supplier="TP-Link",
        product_name="TP-Link VIGI C355 Bullet IP security camera Outdoor 2880 x 1620 pixels Wall",
        datasheet_url="https://example.com/camera.pdf",
        score=0.66,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Cham cong khuon mat",
        block_text="- Man hinh cam ung: LCD 7 inch\n- Ho tro nhan dang: Mot nguoi va nhieu nguoi\n- Luu tru: Dung luong 10.000 khuon mat, 10.000 dau van tay",
        product_type="Biometric terminal",
    ) is False


def test_pipeline_biometric_terminal_block_accepts_face_terminal_candidate_even_if_catalog_typed_as_camera() -> None:
    candidate = ProductVectorMatch(
        vector_key="face-good-terminal",
        product_type="Camera",
        supplier="Hikvision",
        product_name="Face recognition attendance terminal with 7 inch touchscreen and fingerprint reader",
        datasheet_url="https://example.com/face-terminal.pdf",
        score=0.64,
    )

    assert TbmtPipeline._is_vector_match_compatible(
        match=candidate,
        block_label="Cham cong khuon mat",
        block_text="- Man hinh cam ung: LCD 7 inch\n- Ho tro nhan dang: Mot nguoi va nhieu nguoi\n- Luu tru: Dung luong 10.000 khuon mat, 10.000 dau van tay",
        product_type="Biometric terminal",
    ) is True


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


def test_pipeline_upsert_product_vectors_persists_datasheet_artifacts() -> None:
    class _RepositoryStub:
        def __init__(self) -> None:
            self.vector_rows = []
            self.raw_text_rows = []
            self.metadata_rows = []
            self.structured_rows = []
            self.normalized_rows = []
            self.commit_calls = 0

        def upsert_product_vectors(self, rows, *, commit=True):
            assert commit is False
            self.vector_rows.extend(rows)
            return len(rows)

        def upsert_datasheet_text_cache(self, rows, *, commit=True):
            assert commit is False
            self.raw_text_rows.extend(rows)
            return len(rows)

        def upsert_datasheet_metadata(self, rows, *, commit=True):
            assert commit is False
            self.metadata_rows.extend(rows)
            return len(rows)

        def upsert_datasheet_structured_specs(self, rows, *, commit=True):
            assert commit is False
            self.structured_rows.extend(rows)
            return len(rows)

        def upsert_datasheet_normalized_specs(self, rows, *, commit=True):
            assert commit is False
            self.normalized_rows.extend(rows)
            return len(rows)

        def commit(self):
            self.commit_calls += 1
            return True

    class _ProductMatcherStub:
        @staticmethod
        def supplier_hints_for_product_type(product_type):
            return ("Sony",)

        @staticmethod
        def search_datasheet_by_product_type(**kwargs):
            return "https://example.com/spec-real.pdf"

        @staticmethod
        def build_product_profile(**kwargs):
            return SimpleNamespace(
                product_type="Monitor",
                supplier="Sony",
                product_name="Sony 27 inch Office Monitor",
                datasheet_url=kwargs["datasheet_url"],
                summary_text="Sony 27 inch office monitor",
                model_hint="OFFICE-27",
            )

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
                vector_key=f"{ma_tbmt}:{device_index}",
                device_index=device_index,
                product_type=product_type,
                supplier=supplier,
                product_name=product_name,
                datasheet_url=datasheet_url,
                content=f"{device_label}\n{product_profile_text or ''}",
                embedding_json="[]",
            )

    pipeline = object.__new__(TbmtPipeline)
    pipeline._settings = SimpleNamespace(vector_index_enabled=True)
    pipeline._repository = _RepositoryStub()
    pipeline._product_matcher = _ProductMatcherStub()
    pipeline._vector_indexer = _VectorIndexerStub()
    pipeline._logger = SimpleNamespace(info=lambda *args, **kwargs: None)
    pipeline._extract_datasheet_text = lambda **kwargs: (
        "Display diagonal: 27 inch\n"
        "Display resolution: 3840 x 2160\n"
        "Panel type: IPS\n"
    )

    upserted = pipeline._upsert_product_vectors(
        "TBMT-TEST",
        [SimpleNamespace(product_type="Monitor")],
    )

    assert upserted == 1
    assert len(pipeline._repository.vector_rows) == 1
    assert len(pipeline._repository.raw_text_rows) == 1
    assert len(pipeline._repository.metadata_rows) == 1
    assert len(pipeline._repository.structured_rows) == 1
    assert len(pipeline._repository.normalized_rows) == 1
    assert pipeline._repository.raw_text_rows[0].datasheet_url == "https://example.com/spec-real.pdf"
    assert pipeline._repository.metadata_rows[0].source_kind == "tbmt_pipeline"
    assert pipeline._repository.metadata_rows[0].product_type == "Monitor"
    assert pipeline._repository.commit_calls == 1
