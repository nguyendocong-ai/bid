"""Chọn locator hợp lệ khi nhiều strategy selector có thể cùng khớp."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Sequence


LocatorFactory = Callable[[Any], Any | Awaitable[Any]]
LocatorValidator = Callable[[Any], bool | Awaitable[bool]]


class SelectorResolutionError(RuntimeError):
    """Bắn ra khi mọi strategy selector đều thất bại."""


@dataclass(frozen=True)
class ResolvedLocator:
    # Kết quả cuối cùng cho biết strategy nào thắng và locator nào dùng được.
    strategy_name: str
    locator: Any


class SelectorResolver:
    # Resolver này giúp crawler thử nhiều selector khác nhau mà không lặp code.
    def __init__(self, logger) -> None:
        self._logger = logger

    async def resolve(
        self,
        page: Any,
        strategies: Sequence[tuple[str, LocatorFactory]],
        validator: LocatorValidator | None = None,
    ) -> ResolvedLocator:
        # Thử từng strategy theo thứ tự ưu tiên cho đến khi tìm được locator hợp lệ.
        errors: list[str] = []
        for name, locator_factory in strategies:
            try:
                locator = locator_factory(page)
                if hasattr(locator, "__await__"):
                    locator = await locator
                count = await locator.count()
                if count > 0:
                    if validator is None:
                        return ResolvedLocator(strategy_name=name, locator=locator.first)

                    for index in range(count):
                        candidate = locator.nth(index)
                        is_valid = validator(candidate)
                        if hasattr(is_valid, "__await__"):
                            is_valid = await is_valid
                        if is_valid:
                            return ResolvedLocator(strategy_name=name, locator=candidate)
                    errors.append(f"{name}: no elements passed validator")
                    self._logger.warning(
                        "selector_failed",
                        extra={"event": "selector_failed", "strategy": name, "error": "no elements passed validator"},
                    )
                    continue
                errors.append(f"{name}: no elements matched")
            except Exception as exc:  # pragma: no cover - exact playwright errors vary
                message = f"{name}: {exc}"
                errors.append(message)
                self._logger.warning(
                    "selector_failed",
                    extra={"event": "selector_failed", "strategy": name, "error": str(exc)},
                )

        raise SelectorResolutionError("All selector strategies failed: " + " | ".join(errors))
