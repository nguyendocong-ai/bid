"""Phát hiện dấu hiệu chặn truy cập như captcha, access denied hoặc rate limit."""

from __future__ import annotations

import re
from typing import Any


# Những cụm này là tín hiệu phổ biến cho biết page đã bị chặn.
BLOCK_PATTERNS = [
    re.compile(r"\bcaptcha\b", re.IGNORECASE),
    re.compile(r"\baccess denied\b", re.IGNORECASE),
    re.compile(r"\btemporarily blocked\b", re.IGNORECASE),
    re.compile(r"\btoo many requests\b", re.IGNORECASE),
    re.compile(r"\bverify you are human\b", re.IGNORECASE),
    re.compile(r"\bxac minh ban la nguoi\b", re.IGNORECASE),
]


class CrawlBlockedError(RuntimeError):
    """Bắn ra khi crawler phát hiện captcha hoặc trang bị chặn."""


def contains_block_signal(text: str) -> bool:
    # Chỉ cần một pattern khớp là coi như trang đã có dấu hiệu block.
    normalized = (text or "").strip()
    if not normalized:
        return False
    return any(pattern.search(normalized) for pattern in BLOCK_PATTERNS)


async def detect_block_signal(page: Any) -> bool:
    # Ưu tiên đọc body text; nếu thất bại thì fallback sang HTML thô.
    body_text = ""
    try:
        body_text = await page.inner_text("body")
    except Exception:
        try:
            html = await page.content()
            body_text = re.sub(r"<[^>]+>", " ", html or "")
        except Exception:
            body_text = ""
    return contains_block_signal(body_text)
