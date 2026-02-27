from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any


USER_AGENTS = [
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
]

VIEWPORTS = [
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1536, "height": 864},
    {"width": 1600, "height": 900},
]


@dataclass(frozen=True)
class SessionProfile:
    user_agent: str
    viewport: dict[str, int]
    locale: str
    timezone_id: str


def build_session_profile(locale: str, timezone_id: str) -> SessionProfile:
    return SessionProfile(
        user_agent=random.choice(USER_AGENTS),
        viewport=random.choice(VIEWPORTS),
        locale=locale,
        timezone_id=timezone_id,
    )


def chromium_launch_args() -> list[str]:
    return [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
        "--no-sandbox",
    ]


def random_delay_ms(min_delay_ms: int, max_delay_ms: int) -> int:
    lower = max(0, min(min_delay_ms, max_delay_ms))
    upper = max(lower, max(min_delay_ms, max_delay_ms))
    return random.randint(lower, upper)


async def human_pause(page: Any, min_delay_ms: int, max_delay_ms: int) -> None:
    await page.wait_for_timeout(random_delay_ms(min_delay_ms, max_delay_ms))


async def gradual_scroll(
    page: Any,
    min_delay_ms: int,
    max_delay_ms: int,
    steps: int = 3,
    step_pixels: int = 350,
) -> None:
    for _ in range(max(1, steps)):
        try:
            await page.mouse.wheel(0, step_pixels)
        except Exception:
            await page.evaluate(f"window.scrollBy(0, {step_pixels});")
        await human_pause(page, min_delay_ms, max_delay_ms)
