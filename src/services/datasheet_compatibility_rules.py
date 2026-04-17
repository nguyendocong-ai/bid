from __future__ import annotations

from typing import Callable


def score_monitor_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    monitor_accessory_terms: tuple[str, ...],
    monitor_device_signal_terms: tuple[str, ...],
    monitor_feature_terms: tuple[str, ...],
    monitor_candidate_has_false_signal_fn: Callable[[str], bool],
    monitor_candidate_is_device_fn: Callable[[str], bool],
    extract_max_display_inches_fn: Callable[[str], float | None],
    extract_monitor_candidate_size_fn: Callable[..., float | None],
    score_display_size_similarity_from_sizes_fn: Callable[..., int],
    score_interface_group_overlap_fn: Callable[..., int],
    score_term_overlap_fn: Callable[..., int],
) -> int:
    if monitor_candidate_has_false_signal_fn(candidate_text):
        return -3
    if not monitor_candidate_is_device_fn(candidate_text):
        return -3
    requested_size = extract_max_display_inches_fn(block_context)
    candidate_size = extract_monitor_candidate_size_fn(
        requested_size=requested_size,
        title_text=title_text,
        candidate_text=candidate_text,
    )
    if (
        requested_size is not None
        and candidate_size is not None
        and requested_size >= 70
        and candidate_size - requested_size > 8
    ):
        return -3
    device_hits = sum(1 for token in monitor_device_signal_terms if token in candidate_text)
    accessory_hits = sum(1 for token in monitor_accessory_terms if token in title_text)
    if accessory_hits and device_hits == 0:
        return -2
    score = 0
    if device_hits:
        score += 2
    if accessory_hits:
        score -= 1
    score += score_display_size_similarity_from_sizes_fn(
        requested_size=requested_size,
        candidate_size=candidate_size,
    )
    score += score_interface_group_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        require_overlap=False,
    )
    score += score_term_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        terms=monitor_feature_terms,
    )
    return score


def score_camera_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    camera_accessory_terms: tuple[str, ...],
    camera_device_signal_terms: tuple[str, ...],
    camera_block_prefers_accessory_fn: Callable[[str], bool],
    camera_candidate_is_accessory_fn: Callable[[str], bool],
    extract_camera_subtypes_fn: Callable[[str], set[str]],
) -> int:
    accessory_hits = sum(1 for token in camera_accessory_terms if token in title_text)
    device_hits = sum(1 for token in camera_device_signal_terms if token in candidate_text)
    requested_accessory = camera_block_prefers_accessory_fn(block_context)
    candidate_accessory = camera_candidate_is_accessory_fn(candidate_text)
    if accessory_hits and device_hits == 0:
        return -2
    if requested_accessory:
        if candidate_accessory:
            return 3
        if device_hits:
            return -3
        return -2
    if candidate_accessory:
        return -2
    score = 0
    if device_hits:
        score += 2
    if accessory_hits:
        score -= 1
    requested_subtypes = extract_camera_subtypes_fn(block_context)
    candidate_subtypes = extract_camera_subtypes_fn(candidate_text)
    if requested_subtypes and candidate_subtypes and requested_subtypes.intersection(candidate_subtypes):
        score += 2
    return score


def score_server_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    server_accessory_terms: tuple[str, ...],
    server_device_terms: tuple[str, ...],
    server_component_terms: tuple[str, ...],
    server_feature_terms: tuple[str, ...],
    computer_feature_terms: tuple[str, ...],
    has_requested_component_overlap_fn: Callable[..., bool],
    score_specific_hardware_overlap_fn: Callable[..., int],
    server_block_prefers_full_system_fn: Callable[[str], bool],
    is_server_workstation_fallback_candidate_fn: Callable[[str], bool],
    server_block_allows_workstation_fallback_fn: Callable[[str], bool],
    score_term_overlap_fn: Callable[..., int],
) -> int:
    accessory_hits = sum(1 for token in server_accessory_terms if token in title_text)
    device_hits = sum(1 for token in server_device_terms if token in candidate_text)
    requested_component_overlap = has_requested_component_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
    )
    specific_overlap_score = score_specific_hardware_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
    )
    prefers_full_system = server_block_prefers_full_system_fn(block_context)
    workstation_fallback = is_server_workstation_fallback_candidate_fn(candidate_text)
    if accessory_hits and device_hits == 0:
        return -2
    if workstation_fallback:
        if not server_block_allows_workstation_fallback_fn(block_context):
            return -2
        score = 1
        if has_requested_component_overlap_fn(block_context=block_context, candidate_text=candidate_text):
            score += 2
        score += score_term_overlap_fn(
            block_context=block_context,
            candidate_text=candidate_text,
            terms=computer_feature_terms,
        )
        return score
    if any(token in candidate_text for token in server_component_terms) and device_hits == 0:
        if not requested_component_overlap:
            return -2
        score = 2
        score += specific_overlap_score * 7
        if prefers_full_system:
            score -= 1
        score += score_term_overlap_fn(
            block_context=block_context,
            candidate_text=candidate_text,
            terms=server_feature_terms,
        )
        return score
    score = 0
    if device_hits:
        score += min(device_hits, 3)
    if device_hits and prefers_full_system:
        score += 2
    if accessory_hits:
        score -= 1
    if requested_component_overlap:
        score += 1 if prefers_full_system else 2
    score += score_term_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        terms=server_feature_terms,
    )
    score += specific_overlap_score
    return score


def score_computer_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    computer_feature_terms: tuple[str, ...],
    has_computer_noise_signal_fn: Callable[[str], bool],
    computer_candidate_is_component_only_fn: Callable[[str], bool],
    computer_candidate_has_device_signal_fn: Callable[[str], bool],
    has_requested_component_overlap_fn: Callable[..., bool],
    score_interface_group_overlap_fn: Callable[..., int],
    score_term_overlap_fn: Callable[..., int],
) -> int:
    if has_computer_noise_signal_fn(candidate_text):
        return -3
    if computer_candidate_is_component_only_fn(title_text):
        return -3
    if "computer monitor" in candidate_text or "display diagonal" in candidate_text:
        return -3
    has_device_signal = computer_candidate_has_device_signal_fn(candidate_text)
    requested_component_overlap = has_requested_component_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
    )
    if not has_device_signal and requested_component_overlap:
        return -1
    if not has_device_signal:
        return -2
    score = 2
    if has_requested_component_overlap_fn(block_context=block_context, candidate_text=candidate_text):
        score += 2
    score += score_interface_group_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        require_overlap=False,
    )
    score += score_term_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        terms=computer_feature_terms,
    )
    return score


def score_switch_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    switch_accessory_terms: tuple[str, ...],
    switch_feature_terms: tuple[str, ...],
    score_term_overlap_fn: Callable[..., int],
) -> int:
    accessory_hits = sum(1 for token in switch_accessory_terms if token in title_text)
    has_switch_device = any(token in candidate_text for token in ("switch", "managed switch", "ethernet switch"))
    if accessory_hits and not has_switch_device:
        return -2
    score = 2 if has_switch_device else 0
    if accessory_hits:
        score -= 1
    score += score_term_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        terms=switch_feature_terms,
    )
    return score


def score_storage_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    storage_accessory_terms: tuple[str, ...],
    storage_feature_terms: tuple[str, ...],
    storage_block_prefers_drive_device_fn: Callable[[str], bool],
    storage_candidate_is_drive_fn: Callable[[str], bool],
    storage_candidate_is_recorder_fn: Callable[[str], bool],
    storage_drive_matches_requested_specs_fn: Callable[[str, str], bool],
    score_term_overlap_fn: Callable[..., int],
) -> int:
    accessory_hits = sum(1 for token in storage_accessory_terms if token in title_text)
    has_storage_device = any(token in candidate_text for token in ("nas", "nvr", "dvr", "storage", "diskstation", "rackstation"))
    prefers_drive = storage_block_prefers_drive_device_fn(block_context)
    candidate_is_drive = storage_candidate_is_drive_fn(candidate_text)
    candidate_is_recorder = storage_candidate_is_recorder_fn(candidate_text)
    if accessory_hits and not has_storage_device:
        return -2
    if prefers_drive and candidate_is_recorder and not candidate_is_drive:
        return -3
    if prefers_drive and not storage_drive_matches_requested_specs_fn(block_context, candidate_text):
        return -3
    score = 2 if has_storage_device else 0
    if accessory_hits:
        score -= 1
    if prefers_drive:
        if candidate_is_drive:
            score += 3
        elif candidate_is_recorder:
            score -= 2
    score += score_term_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        terms=storage_feature_terms,
    )
    return score


def score_video_recorder_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    video_recorder_feature_terms: tuple[str, ...],
    video_recorder_candidate_has_false_signal_fn: Callable[[str], bool],
    video_recorder_candidate_is_device_fn: Callable[[str], bool],
    score_term_overlap_fn: Callable[..., int],
) -> int:
    del title_text
    if video_recorder_candidate_has_false_signal_fn(candidate_text):
        return -3
    if not video_recorder_candidate_is_device_fn(candidate_text):
        return -3
    score = 3
    score += score_term_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        terms=video_recorder_feature_terms,
    )
    if "32 kenh" in block_context and any(token in candidate_text for token in ("32-ch", "32 channel", "32 channels", "32ch")):
        score += 2
    return score


def score_video_converter_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    video_converter_signal_terms: tuple[str, ...],
    has_video_converter_false_signal_fn: Callable[[str], bool],
    video_converter_query_prefers_av_fn: Callable[[str], bool],
    video_converter_query_prefers_network_fn: Callable[[str], bool],
    video_converter_candidate_has_av_signal_fn: Callable[[str], bool],
    video_converter_candidate_has_network_signal_fn: Callable[[str], bool],
    extract_interface_groups_fn: Callable[[str], set[str]],
    score_interface_group_overlap_fn: Callable[..., int],
) -> int:
    requested_av = video_converter_query_prefers_av_fn(block_context)
    requested_network = video_converter_query_prefers_network_fn(block_context)
    candidate_av = video_converter_candidate_has_av_signal_fn(candidate_text)
    candidate_network = video_converter_candidate_has_network_signal_fn(candidate_text)
    has_converter_signal = any(token in title_text for token in video_converter_signal_terms) or candidate_av or candidate_network
    if has_video_converter_false_signal_fn(candidate_text):
        return -2
    if not has_converter_signal:
        return -1
    if requested_av and not candidate_av:
        return -2
    if requested_network and not candidate_network:
        return -2
    score = 2
    if requested_av and candidate_av:
        score += 2
    if requested_network and candidate_network:
        score += 2
    if requested_av and candidate_network and not candidate_av:
        score -= 2
    if requested_network and candidate_av and not candidate_network:
        score -= 1
    if "transceiver" in candidate_text and requested_av:
        score -= 2
    score += score_interface_group_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        require_overlap=bool(extract_interface_groups_fn(block_context)),
    )
    return score


def score_media_converter_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    has_video_converter_false_signal_fn: Callable[[str], bool],
    video_converter_query_prefers_network_fn: Callable[[str], bool],
    video_converter_candidate_has_network_signal_fn: Callable[[str], bool],
    media_converter_candidate_has_device_signal_fn: Callable[[str], bool],
    media_converter_query_prefers_module_fn: Callable[[str], bool],
    media_converter_candidate_is_module_only_fn: Callable[[str], bool],
    video_converter_candidate_has_av_signal_fn: Callable[[str], bool],
    extract_interface_groups_fn: Callable[[str], set[str]],
    score_interface_group_overlap_fn: Callable[..., int],
) -> int:
    del title_text
    requested_network = video_converter_query_prefers_network_fn(block_context)
    candidate_network = video_converter_candidate_has_network_signal_fn(candidate_text)
    has_device_signal = media_converter_candidate_has_device_signal_fn(candidate_text)
    prefers_module = media_converter_query_prefers_module_fn(block_context)
    if has_video_converter_false_signal_fn(candidate_text):
        return -2
    if media_converter_candidate_is_module_only_fn(candidate_text) and not prefers_module:
        return -3
    if not has_device_signal:
        return -3
    if not candidate_network:
        return -2
    score = 3
    if requested_network:
        score += 2
    if video_converter_candidate_has_av_signal_fn(candidate_text):
        score -= 1
    score += score_interface_group_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        require_overlap=bool(extract_interface_groups_fn(block_context)),
    )
    return score


def score_conduit_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    conduit_candidate_has_false_signal_fn: Callable[[str], bool],
    conduit_candidate_is_device_fn: Callable[[str], bool],
    extract_conduit_diameter_tokens_fn: Callable[[str], set[str]],
) -> int:
    del title_text
    if conduit_candidate_has_false_signal_fn(candidate_text):
        return -3
    if not conduit_candidate_is_device_fn(candidate_text):
        return -2
    score = 3
    requested_diameter_tokens = extract_conduit_diameter_tokens_fn(block_context)
    if requested_diameter_tokens and any(token in candidate_text for token in requested_diameter_tokens):
        score += 2
    if "hdpe" in block_context and "hdpe" in candidate_text:
        score += 1
    return score


def score_network_cabinet_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    network_cabinet_candidate_has_false_signal_fn: Callable[[str], bool],
    network_cabinet_candidate_is_device_fn: Callable[[str], bool],
    extract_rack_unit_size_fn: Callable[[str], int | None],
    network_cabinet_query_prefers_wall_mount_fn: Callable[[str], bool],
    network_cabinet_candidate_has_wall_mount_signal_fn: Callable[[str], bool],
) -> int:
    del title_text
    if network_cabinet_candidate_has_false_signal_fn(candidate_text):
        return -3
    if not network_cabinet_candidate_is_device_fn(candidate_text):
        return -2
    score = 3
    requested_units = extract_rack_unit_size_fn(block_context)
    candidate_units = extract_rack_unit_size_fn(candidate_text)
    if requested_units is not None:
        if candidate_units == requested_units:
            score += 4
        elif candidate_units is not None:
            score -= max(2, abs(candidate_units - requested_units))
    if network_cabinet_query_prefers_wall_mount_fn(block_context):
        if network_cabinet_candidate_has_wall_mount_signal_fn(candidate_text):
            score += 2
        else:
            score -= 2
    return score


def score_fiber_enclosure_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    fiber_enclosure_candidate_has_false_signal_fn: Callable[[str], bool],
    fiber_enclosure_candidate_is_device_fn: Callable[[str], bool],
    extract_fiber_enclosure_capacity_fn: Callable[[str], int | None],
) -> int:
    del title_text
    if fiber_enclosure_candidate_has_false_signal_fn(candidate_text):
        return -3
    if not fiber_enclosure_candidate_is_device_fn(candidate_text):
        return -2
    score = 3
    requested_capacity = extract_fiber_enclosure_capacity_fn(block_context)
    candidate_capacity = extract_fiber_enclosure_capacity_fn(candidate_text)
    if requested_capacity is not None:
        if candidate_capacity == requested_capacity:
            score += 4
        elif candidate_capacity is not None:
            score -= max(2, abs(candidate_capacity - requested_capacity) // 8 or 1)
    if "ngoai troi" in block_context or "outdoor" in block_context:
        if any(token in candidate_text for token in ("outdoor", "ngoai troi")):
            score += 1
    return score


def score_cable_within_type(
    *,
    block_context: str,
    title_text: str,
    candidate_text: str,
    cable_feature_terms: tuple[str, ...],
    cable_fiber_terms: tuple[str, ...],
    cable_non_fiber_terms: tuple[str, ...],
    cable_block_prefers_connector_fn: Callable[[str], bool],
    cable_candidate_is_connector_fn: Callable[[str], bool],
    cable_block_prefers_electrical_cable_fn: Callable[[str], bool],
    cable_candidate_is_electrical_cable_fn: Callable[[str], bool],
    electrical_cable_query_prefers_installation_wire_fn: Callable[[str], bool],
    electrical_cable_candidate_is_detachable_power_cord_fn: Callable[[str], bool],
    cable_block_prefers_networking_cable_fn: Callable[[str], bool],
    cable_candidate_is_networking_cable_fn: Callable[[str], bool],
    score_interface_group_overlap_fn: Callable[..., int],
    score_term_overlap_fn: Callable[..., int],
    extract_cable_fiber_alias_groups_fn: Callable[[str], set[str]],
    extract_fiber_core_count_fn: Callable[[str], int | None],
    extract_interface_groups_fn: Callable[[str], set[str]],
) -> int:
    del title_text
    requested_connector = cable_block_prefers_connector_fn(block_context)
    candidate_connector = cable_candidate_is_connector_fn(candidate_text)
    if requested_connector:
        if not candidate_connector:
            return -3
    requested_electrical_cable = cable_block_prefers_electrical_cable_fn(block_context)
    candidate_electrical_cable = cable_candidate_is_electrical_cable_fn(candidate_text)
    if requested_electrical_cable and not requested_connector:
        if not candidate_electrical_cable:
            return -3
        if electrical_cable_query_prefers_installation_wire_fn(block_context) and electrical_cable_candidate_is_detachable_power_cord_fn(candidate_text):
            return -3
    requested_network_cable = cable_block_prefers_networking_cable_fn(block_context)
    candidate_network_cable = cable_candidate_is_networking_cable_fn(candidate_text)
    if requested_network_cable and not requested_connector:
        if not candidate_network_cable:
            return -3
    interface_score = score_interface_group_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        require_overlap=False,
    )
    term_score = score_term_overlap_fn(
        block_context=block_context,
        candidate_text=candidate_text,
        terms=cable_feature_terms,
    )
    requested_fiber = any(token in block_context for token in cable_fiber_terms)
    candidate_fiber = any(token in candidate_text for token in cable_fiber_terms)
    requested_fiber_aliases = extract_cable_fiber_alias_groups_fn(block_context)
    candidate_fiber_aliases = extract_cable_fiber_alias_groups_fn(candidate_text)
    requested_fiber_core_count = extract_fiber_core_count_fn(block_context)
    candidate_fiber_core_count = extract_fiber_core_count_fn(candidate_text)
    requested_non_fiber = {token for token in cable_non_fiber_terms if token in block_context}
    candidate_non_fiber = {token for token in cable_non_fiber_terms if token in candidate_text}
    if requested_fiber:
        if not candidate_fiber:
            return -2
        if any(
            token in candidate_text
            for token in (
                "media converter",
                "ethernet to fiber",
                "fiber to ethernet",
                "fibre to ethernet",
                "quang dien",
                "transceiver",
            )
        ):
            return -3
        term_score += 3
        if requested_fiber_aliases:
            alias_overlap = requested_fiber_aliases.intersection(candidate_fiber_aliases)
            if alias_overlap:
                term_score += len(alias_overlap) * 3
            elif "single_mode" in requested_fiber_aliases and "multimode" in candidate_fiber_aliases:
                term_score -= 4
            elif "multimode" in requested_fiber_aliases and "single_mode" in candidate_fiber_aliases:
                term_score -= 4
            else:
                term_score -= 1
        if requested_fiber_core_count is not None:
            if candidate_fiber_core_count == requested_fiber_core_count:
                term_score += 2
            elif candidate_fiber_core_count is not None:
                term_score -= 2
        if candidate_non_fiber and not requested_non_fiber.intersection(candidate_non_fiber):
            return -3
    if extract_interface_groups_fn(block_context) and interface_score <= 0 and term_score <= 0:
        return -2
    requested_terms = {term for term in cable_feature_terms if term in block_context}
    if requested_terms and interface_score <= 0 and term_score <= 0:
        return -2
    if requested_connector:
        connector_score = 3
        if "rj45" in block_context and "rj45" in candidate_text:
            connector_score += 1
        if any(token in block_context for token in ("cat5", "cat5e", "cat6", "cat6a")) and any(
            token in candidate_text for token in ("cat5", "cat5e", "cat6", "cat6a")
        ):
            connector_score += 1
        return interface_score + term_score + connector_score
    if requested_electrical_cable:
        electrical_score = 3
        if any(token in block_context for token in ("300/500v", "450/750v", "600/1000v")) and any(
            token in candidate_text for token in ("300/500v", "300/500 v", "450/750v", "450/750 v", "600/1000v", "600/1000 v")
        ):
            electrical_score += 2
        if any(token in block_context for token in ("pvc", "cach dien pvc", "vo ngoai pvc", "ruot dong", "dong")) and any(
            token in candidate_text for token in ("pvc", "copper", "conductor", "insulated", "sheath")
        ):
            electrical_score += 1
        return interface_score + term_score + electrical_score
    if requested_network_cable:
        network_score = 3
        if any(token in block_context for token in ("cat5", "cat5e", "cat6", "cat6a")) and any(
            token in candidate_text for token in ("cat5", "cat5e", "cat6", "cat6a")
        ):
            network_score += 2
        if any(token in block_context for token in ("utp", "ftp", "stp", "awg")) and any(
            token in candidate_text for token in ("utp", "ftp", "stp", "awg")
        ):
            network_score += 1
        return interface_score + term_score + network_score
    return interface_score + term_score
