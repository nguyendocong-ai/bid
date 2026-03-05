from __future__ import annotations

from src.crawler.search import TbmtSearchCrawler, extract_ma_tbmt


def _build_crawler() -> TbmtSearchCrawler:
    class _FakeLogger:
        def info(self, *args, **kwargs):
            return None

        def warning(self, *args, **kwargs):
            return None

    return TbmtSearchCrawler(
        base_url="https://muasamcong.mpi.gov.vn",
        timeout_ms=1000,
        headless=True,
        max_results=10,
        locale="vi-VN",
        timezone_id="Asia/Ho_Chi_Minh",
        min_action_delay_ms=1,
        max_action_delay_ms=1,
        logger=_FakeLogger(),
    )


def test_parse_reported_total_with_dot_separator() -> None:
    crawler = _build_crawler()
    assert crawler._parse_reported_total_from_text("Tìm thấy 1.758 kết quả") == 1758


def test_parse_reported_total_with_comma_separator() -> None:
    crawler = _build_crawler()
    assert crawler._parse_reported_total_from_text("Tìm thấy 12,345 kết quả") == 12345


def test_parse_reported_total_returns_none_when_missing() -> None:
    crawler = _build_crawler()
    assert crawler._parse_reported_total_from_text("Không có dữ liệu phù hợp") is None


def test_is_likely_detail_url_supports_contract_selection_view() -> None:
    crawler = _build_crawler()
    assert crawler._is_likely_detail_url(
        "https://muasamcong.mpi.gov.vn/web/guest/contractor-selection?render=view&id=123"
    )


def test_extract_url_from_onclick_window_open() -> None:
    crawler = _build_crawler()
    onclick = "window.open('/web/guest/contractor-selection?render=view&id=123', '_self')"
    assert crawler._extract_url_from_onclick(onclick) == "/web/guest/contractor-selection?render=view&id=123"


def test_extract_ma_tbmt_supports_ib_format() -> None:
    assert extract_ma_tbmt("Mã TBMT: IB2500123456") == "IB2500123456"


def test_derive_ma_tbmt_from_url_prefers_ib_code() -> None:
    crawler = _build_crawler()
    url = "https://muasamcong.mpi.gov.vn/web/guest/contractor-selection?render=view&bidNo=IB2500123456&id=12345"
    assert crawler._derive_ma_tbmt_from_url(url) == "IB2500123456"


def test_derive_ma_tbmt_from_url_reads_id_query() -> None:
    crawler = _build_crawler()
    url = "https://muasamcong.mpi.gov.vn/web/guest/contractor-selection?render=view&id=987654321"
    assert crawler._derive_ma_tbmt_from_url(url) == "987654321"


def test_derive_ma_tbmt_from_url_prefers_notify_no_over_other_numbers() -> None:
    crawler = _build_crawler()
    url = (
        "https://muasamcong.mpi.gov.vn/web/guest/contractor-selection?"
        "render=detail-v2&notifyNo=IB2600058026&planNo=PL2600032930&id=63ba3e9c-c472-4d78-8452-6352dedb34c6"
    )
    assert crawler._derive_ma_tbmt_from_url(url) == "IB2600058026"


def test_normalize_link_value_unescapes_ampersand_entities() -> None:
    crawler = _build_crawler()
    raw = (
        "/web/guest/contractor-selection?render=detail-v2&amp;notifyNo=IB2600058026"
        "&amp;notifyId=abc123&amp;stepCode=notify-contractor-step-2-kqmt"
    )
    normalized = crawler._normalize_link_value(raw)
    assert normalized is not None
    assert "&amp;" not in normalized
    assert "&notifyNo=IB2600058026" in normalized
    assert "&notifyId=abc123" in normalized
    assert "¬ifyId" not in normalized


def test_is_likely_detail_url_rejects_static_asset_url() -> None:
    crawler = _build_crawler()
    assert not crawler._is_likely_detail_url(
        "https://muasamcong.mpi.gov.vn/o/egp-portal-contractor-selection-v2/css/main.css"
        "?browserId=chrome&languageId=vi_VN&t=1772614532000"
    )
