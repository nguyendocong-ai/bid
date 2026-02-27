from __future__ import annotations

from src.crawler.guard import contains_block_signal


def test_contains_block_signal_detects_captcha() -> None:
    assert contains_block_signal("Please verify you are human via captcha.") is True


def test_contains_block_signal_false_on_normal_page() -> None:
    assert contains_block_signal("Thong bao mua sam cong camera va thiet bi mang.") is False
