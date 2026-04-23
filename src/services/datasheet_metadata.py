"""Hàm trích và chuẩn hóa metadata hiển thị cho datasheet."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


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


@dataclass(frozen=True)
class DatasheetMetadataEnrichment:
    product_subtype: str | None = None
    capabilities: tuple[str, ...] = ()
    secondary_product_types: tuple[str, ...] = ()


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


def infer_datasheet_metadata_enrichment(
    *,
    product_type: str | None,
    product_name: str | None,
    datasheet_content: str | None = None,
) -> DatasheetMetadataEnrichment:
    normalized_type = normalize_datasheet_title_for_match(product_type)
    normalized_name = normalize_datasheet_title_for_match(product_name)
    signal_text = normalize_datasheet_title_for_match(" ".join(value for value in (product_name or "", datasheet_content or "") if value))

    capabilities: list[str] = []
    secondary_product_types: list[str] = []

    def _has_any_signal(*tokens: str) -> bool:
        return any(token in signal_text for token in tokens)

    def _has_word(token: str, *, text: str | None = None) -> bool:
        haystack = text if text is not None else signal_text
        return re.search(rf"\b{re.escape(token)}\b", haystack) is not None

    def _add_capability(value: str) -> None:
        cleaned = str(value or "").strip()
        if cleaned and cleaned not in capabilities:
            capabilities.append(cleaned)

    def _add_secondary_type(value: str) -> None:
        cleaned = str(value or "").strip()
        if cleaned and cleaned not in secondary_product_types:
            secondary_product_types.append(cleaned)

    if normalized_type == "monitor":
        is_baby_monitor = _has_any_signal(
            "baby monitor",
            "baby unit",
            "parent unit",
            "nursery unit",
            "radio monitor",
        ) or (
            _has_word("baby")
            and _has_any_signal(
                "sound detection",
                "cry detection",
                "room temperature",
                "temperature sensor",
                "soothing sounds",
                "lullabies",
                "night light",
            )
        )
        if is_baby_monitor:
            if _has_any_signal(
                "video baby monitor",
                "built in camera",
                "front camera resolution",
                "camera resolution",
                "night vision",
                "infrared vision",
                "infrared night vision",
                "pan tilt",
                "pan and tilt",
                "remote zoom",
                "1080p",
                "720p",
            ) or _has_word("camera"):
                _add_capability("video_monitoring")
                _add_secondary_type("Camera")
            if _has_any_signal(
                "audio baby monitor",
                "audio transmission",
                "clear audio",
                "dect",
                "sound activation",
                "sound detection",
                "cry detection",
                "radio monitor",
                "baby unit",
                "soothing sounds",
                "lullabies",
                "white noise",
                "microphone",
                "speaker",
            ):
                _add_capability("audio_monitoring")
            if _has_any_signal(
                "two way",
                "two way talk",
                "two way communication",
                "talk back",
                "talk to your baby",
                "talk to baby",
                "speaker and microphone",
                "microphone and speaker",
                "intercom",
            ):
                _add_capability("two_way_audio")
            return DatasheetMetadataEnrichment(
                product_subtype="baby_monitor",
                capabilities=tuple(capabilities),
                secondary_product_types=tuple(secondary_product_types),
            )

        has_intercom_station_pair = _has_any_signal(
            "outdoor station",
            "outdoor unit",
            "outdoor panel",
        ) and _has_any_signal(
            "indoor station",
            "indoor unit",
            "indoor panel",
            "indoor monitor",
            "indoor monitor display",
        )
        is_video_intercom = _has_any_signal(
            "video intercom",
            "door station",
            "villa door station",
            "door phone",
            "indoor monitor",
            "indoor monitor display",
        ) or has_intercom_station_pair or (
            _has_word("intercom")
            and _has_any_signal(
                "doorbell",
                "door release",
                "access control",
                "outdoor station",
                "indoor station",
            )
        )
        if is_video_intercom:
            _add_capability("video_intercom")
            if _has_any_signal(
                "access control",
                "unlock",
                "locks",
                "door release",
                "card reader",
                "rfid",
                "ic card",
                "nfc",
                "relay",
                "door opening",
            ):
                _add_capability("access_control")
            if _has_any_signal(
                "cmos",
                "fisheye",
                "image sensor",
                "low illumination",
                "2mp",
                "5mp",
                "megapixel",
                "lens",
                "wdr",
                "wide dynamic range",
                "night vision",
            ) or _has_word("camera") or _has_word("camera", text=normalized_name):
                _add_capability("camera_capture")
                _add_secondary_type("Camera")
            if _has_any_signal(
                "touch screen",
                "touchscreen",
                "capacitive touch screen",
                "touch panel",
                "capacitive touch",
            ):
                _add_capability("touch_display")
            if _has_any_signal(
                "two way audio",
                "two way talk",
                "microphone",
                "speaker",
                "echo cancellation",
                "noise suppression",
            ) or _has_word("intercom"):
                _add_capability("two_way_audio")
            return DatasheetMetadataEnrichment(
                product_subtype="video_intercom",
                capabilities=tuple(capabilities),
                secondary_product_types=tuple(secondary_product_types),
            )

    if normalized_type == "camera":
        is_surveillance_camera = _has_any_signal(
            "ip camera",
            "network camera",
            "surveillance camera",
            "security camera",
            "cctv",
            "bullet camera",
            "dome camera",
            "turret camera",
            "ptz camera",
            "fisheye camera",
            "pan tilt zoom",
        )
        if is_surveillance_camera:
            _add_capability("camera_capture")
            if _has_any_signal(
                "night vision",
                "color night vision",
                "infrared",
                "ir led",
                "ir distance",
                "0 lux",
                "low illumination",
                "starlight",
                "day night",
            ):
                _add_capability("night_vision")
            if _has_any_signal(
                "two way audio",
                "two way talk",
                "built in microphone",
                "built in speaker",
                "audio input",
                "audio output",
                "microphone",
                "speaker",
            ):
                _add_capability("two_way_audio")
            return DatasheetMetadataEnrichment(
                product_subtype="surveillance_camera",
                capabilities=tuple(capabilities),
                secondary_product_types=tuple(secondary_product_types),
            )

    return DatasheetMetadataEnrichment()
