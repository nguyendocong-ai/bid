from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from src.services.datasheet_compatibility import (
    score_camera_subtype_compatibility,
    score_within_type_compatibility,
)
from src.services.datasheet_url_utils import (
    normalize_match_text,
)


@dataclass(frozen=True)
class DatasheetCompatibilityRuntime:
    within_type_score_fn: Callable[..., int]
    camera_subtype_score_fn: Callable[..., int]


def build_pipeline_datasheet_compatibility_runtime() -> DatasheetCompatibilityRuntime:
    from src.services.pipeline import TbmtPipeline

    score_handlers = {
        "monitor": TbmtPipeline._score_monitor_within_type,
        "biometric terminal": TbmtPipeline._score_biometric_terminal_within_type,
        "measurement instrument": TbmtPipeline._score_measurement_instrument_within_type,
        "computer accessory": TbmtPipeline._score_computer_accessory_within_type,
        "camera": TbmtPipeline._score_camera_within_type,
        "server": TbmtPipeline._score_server_within_type,
        "computer": TbmtPipeline._score_computer_within_type,
        "network switch": TbmtPipeline._score_switch_within_type,
        "network cabinet": TbmtPipeline._score_network_cabinet_within_type,
        "video recorder": TbmtPipeline._score_video_recorder_within_type,
        "fiber enclosure": TbmtPipeline._score_fiber_enclosure_within_type,
        "storage device": TbmtPipeline._score_storage_within_type,
        "conduit": TbmtPipeline._score_conduit_within_type,
        "cable": TbmtPipeline._score_cable_within_type,
        "video converter": TbmtPipeline._score_video_converter_within_type,
        "media converter": TbmtPipeline._score_media_converter_within_type,
    }

    within_type_score_fn = lambda **kwargs: score_within_type_compatibility(
        normalize_text_fn=normalize_match_text,
        score_handlers=score_handlers,
        **kwargs,
    )
    camera_subtype_score_fn = lambda **kwargs: score_camera_subtype_compatibility(
        normalize_text_fn=normalize_match_text,
        extract_camera_subtypes_fn=TbmtPipeline._extract_camera_subtypes,
        **kwargs,
    )
    return DatasheetCompatibilityRuntime(
        within_type_score_fn=within_type_score_fn,
        camera_subtype_score_fn=camera_subtype_score_fn,
    )
