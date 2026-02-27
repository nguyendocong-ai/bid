from __future__ import annotations

import re
from typing import Any


BLOCK_PATTERNS = [
    re.compile(r"\bcaptcha\b", re.IGNORECASE),
    re.compile(r"\baccess denied\b", re.IGNORECASE),
    re.compile(r"\btemporarily blocked\b", re.IGNORECASE),
    re.compile(r"\btoo many requests\b", re.IGNORECASE),
    re.compile(r"\bverify you are human\b", re.IGNORECASE),
    re.compile(r"\bxac minh ban la nguoi\b", re.IGNORECASE),
]


class CrawlBlockedError(RuntimeError):
    """Raised when crawler detects captcha or blocked page."""


def contains_block_signal(text: str) -> bool:
    normalized = (text or "").strip()
    if not normalized:
        return False
    return any(pattern.search(normalized) for pattern in BLOCK_PATTERNS)


async def detect_block_signal(page: Any) -> bool:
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
