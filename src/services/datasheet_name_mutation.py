from __future__ import annotations

import re
from collections.abc import Iterator


_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_MODEL_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Z]{2,6}-)?[A-Z0-9]+(?:-[A-Z0-9]+)+(?![A-Za-z0-9])")


def sanitize_pdf_filename_stem(value: str | None) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", str(value or "")).strip(". ")


def extract_product_model_token(value: str | None) -> str | None:
    text = str(value or "")
    matches = list(_MODEL_TOKEN_RE.finditer(text))
    if not matches:
        return None
    return max((match.group(0) for match in matches), key=len)


def iter_product_name_mutations(product_name: str | None, *, revision: int = 1) -> Iterator[str]:
    base = str(product_name or "").strip()
    if not base:
        return

    revision = max(1, int(revision or 1))
    for attempt in range(len(_ALPHABET) * len(_ALPHABET)):
        offset = (revision - 1 + attempt) % (len(_ALPHABET) * len(_ALPHABET))
        replacement = _ALPHABET[offset // len(_ALPHABET)]
        appended = _ALPHABET[offset % len(_ALPHABET)]
        yield base[:-1] + replacement + appended


def mutate_product_name_value(
    product_name: str | None,
    *,
    revision: int = 1,
    existing_values: set[str] | None = None,
) -> str:
    base = str(product_name or "").strip()
    if not base:
        return base

    existing_values = existing_values or set()
    for candidate in iter_product_name_mutations(base, revision=revision):
        if candidate != base and candidate not in existing_values:
            return candidate
    return f"{base}_{max(1, int(revision or 1))}"


def mutate_product_name_text(value: str | None, *, revision: int = 1) -> str:
    text = str(value or "").strip()
    if not text:
        return text

    model_token = extract_product_model_token(text)
    if not model_token:
        return mutate_product_name_value(text, revision=revision)

    mutated_token = mutate_product_name_value(model_token, revision=revision)
    return text.replace(model_token, mutated_token, 1)
