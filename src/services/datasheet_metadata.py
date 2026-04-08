"""Hàm trích và chuẩn hóa metadata hiển thị cho datasheet."""

from __future__ import annotations

import re
import unicodedata


# Các giá trị kiểu "best fit applications" không phải tên model thật nên cần
# bị coi là tên chung chung để tránh hiển thị sai.
GENERIC_DATASHEET_PRODUCT_NAME_VALUES = {
    "best-fit applications",
    "best fit applications",
    "application guide",
    "selection guide",
    "product overview",
    "contents page",
}

# Một số datasheet nhét luôn mảnh thông số vào trường tên sản phẩm.
# Những prefix này giúp nhận ra đó là fragment, không phải model thật.
SPEC_FRAGMENT_PREFIXES: tuple[str, ...] = (
    "kg ",
    "g ",
    "mm ",
    "cm ",
    "m ",
    "inch ",
    "in ",
    "port ",
    "ports ",
    "gen1 ports",
    "gen 1 ports",
    "gen2 ports",
    "gen 2 ports",
    "weight ",
    "dimensions ",
    "gia treo",
)

# Token phụ để nhận diện tên dạng mảnh thông số hoặc nhãn catalog.
SPEC_FRAGMENT_TOKENS: tuple[str, ...] = (
    "mid board",
    "mid-board",
    "back panel",
    "front panel",
    "rear panel",
    "ports at",
    "catalogue number",
    "gia treo",
    "mount bracket",
    "mounting bracket",
    "vesa mount",
)


def normalize_datasheet_title_for_match(value: str | None) -> str:
    # Chuẩn hóa về chữ thường không dấu để so khớp tên ổn định hơn.
    decomposed = unicodedata.normalize("NFD", str(value or ""))
    ascii_like = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    ascii_like = ascii_like.replace("\u0111", "d").replace("\u0110", "D")
    return re.sub(r"[^a-z0-9]+", " ", ascii_like.lower()).strip()


def is_generic_datasheet_product_name(value: str | None) -> bool:
    # Tên quá ngắn, quá chung, hoặc chứa fragment thông số thì không nên
    # xem là tên sản phẩm thật.
    original = re.sub(r"\s+", " ", str(value or "").strip())
    normalized = normalize_datasheet_title_for_match(original)
    if not normalized:
        return True
    if re.fullmatch(r"\d+\s*/\s*\d+", normalized):
        return True
    if normalized in GENERIC_DATASHEET_PRODUCT_NAME_VALUES:
        return True
    if any(normalized.startswith(prefix) for prefix in SPEC_FRAGMENT_PREFIXES):
        return True
    if "port" in normalized and any(token in normalized for token in SPEC_FRAGMENT_TOKENS):
        return True
    if "catalogue number" in normalized:
        return True
    return False


def extract_datasheet_content_field(datasheet_content: str | None, *labels: str) -> str:
    # Quét text thô theo dạng "label: value" để lấy metadata trực tiếp từ body.
    content = datasheet_content or ""
    for label in labels:
        match = re.search(
            rf"(?im)^\s*{re.escape(label)}\s*:\s*(?P<value>.+?)\s*$",
            content,
        )
        if not match:
            continue
        value = re.sub(r"\s+", " ", match.group("value") or "").strip(" -:|")
        if value:
            return value
    return ""


def extract_datasheet_product_name(datasheet_content: str | None) -> str:
    # Ưu tiên lấy tên model thật từ các field đã được extract sẵn.
    content = datasheet_content or ""
    generic_candidate = ""
    for label in ("product_name", "icecat product", "summary"):
        value = extract_datasheet_content_field(content, label)
        if not value:
            continue
        if not is_generic_datasheet_product_name(value):
            return value
        if not generic_candidate:
            generic_candidate = value
    return generic_candidate


def resolve_datasheet_display_product_name(
    *,
    product_name: str | None,
    supplier: str | None = None,
    datasheet_content: str | None = None,
) -> str:
    # Nếu tên hiện tại quá chung chung thì thử thay bằng tên trích từ nội dung
    # hoặc ghép supplier + model hint để UI đỡ hiển thị mơ hồ.
    cleaned_product_name = re.sub(r"\s+", " ", str(product_name or "").strip())
    cleaned_supplier = re.sub(r"\s+", " ", str(supplier or "").strip())
    model_hint = extract_datasheet_content_field(datasheet_content, "model_hint")

    if cleaned_product_name and not is_generic_datasheet_product_name(cleaned_product_name):
        return cleaned_product_name

    extracted_name = extract_datasheet_product_name(datasheet_content)
    if extracted_name and not is_generic_datasheet_product_name(extracted_name):
        return extracted_name

    if model_hint:
        return " ".join(value for value in (cleaned_supplier, model_hint) if value).strip()

    return ""
