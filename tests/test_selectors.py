from __future__ import annotations

import asyncio

from src.crawler.selectors import SelectorResolver


class _FakeLocator:
    def __init__(self, count_value: int) -> None:
        self._count_value = count_value
        self.first = self

    async def count(self) -> int:
        return self._count_value


class _FakeCandidate:
    def __init__(self, fillable: bool) -> None:
        self.fillable = fillable


class _FakeLocatorWithCandidates:
    def __init__(self, candidates: list[_FakeCandidate]) -> None:
        self._candidates = candidates
        self.first = candidates[0] if candidates else None

    async def count(self) -> int:
        return len(self._candidates)

    def nth(self, index: int):
        return self._candidates[index]


class _FakeLogger:
    def warning(self, *args, **kwargs):
        return None


def test_selector_resolver_returns_first_matching_strategy() -> None:
    resolver = SelectorResolver(logger=_FakeLogger())
    strategies = [
        ("role", lambda _: _FakeLocator(0)),
        ("placeholder", lambda _: _FakeLocator(2)),
        ("label", lambda _: _FakeLocator(1)),
    ]
    resolved = asyncio.run(resolver.resolve(page=object(), strategies=strategies))
    assert resolved.strategy_name == "placeholder"


def test_selector_resolver_skips_exception_and_continues() -> None:
    resolver = SelectorResolver(logger=_FakeLogger())

    def broken(_):
        raise RuntimeError("fail")

    strategies = [
        ("role", broken),
        ("placeholder", lambda _: _FakeLocator(1)),
    ]
    resolved = asyncio.run(resolver.resolve(page=object(), strategies=strategies))
    assert resolved.strategy_name == "placeholder"


def test_selector_resolver_uses_validator_to_skip_non_fillable_candidates() -> None:
    resolver = SelectorResolver(logger=_FakeLogger())
    strategies = [
        ("text", lambda _: _FakeLocatorWithCandidates([_FakeCandidate(fillable=False)])),
        ("structural", lambda _: _FakeLocatorWithCandidates([_FakeCandidate(fillable=True)])),
    ]

    async def validator(candidate) -> bool:
        return candidate.fillable

    resolved = asyncio.run(resolver.resolve(page=object(), strategies=strategies, validator=validator))
    assert resolved.strategy_name == "structural"
