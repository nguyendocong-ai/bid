from src.services.datasheet_url_utils import normalize_datasheet_url


def test_normalize_datasheet_url_strips_icecat_html_locale_segment() -> None:
    assert normalize_datasheet_url("https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08") == (
        "https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08"
    )
    assert normalize_datasheet_url("https://coc.icecat.biz/en/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08") == (
        "https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08"
    )
    assert normalize_datasheet_url("https://coc.icecat.biz/vi/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08/") == (
        "https://coc.icecat.biz/4b15e8e4-6077-4550-b85d-2ebd6d8cbb08"
    )
