from __future__ import annotations

from typing import Any, Callable, Sequence


def is_vector_match_compatible(
    *,
    match: Any,
    block_label: str,
    block_text: str,
    product_type: str | None,
    normalize_text_fn: Callable[[str | None], str],
    infer_target_type_from_block_context_fn: Callable[[str], str | None],
    video_recorder_candidate_is_device_fn: Callable[[str], bool],
    video_recorder_candidate_has_false_signal_fn: Callable[[str], bool],
    biometric_terminal_candidate_is_device_fn: Callable[[str], bool],
    measurement_instrument_candidate_is_device_fn: Callable[..., bool],
    computer_accessory_candidate_is_device_fn: Callable[[str], bool],
    monitor_candidate_is_device_fn: Callable[[str], bool],
    extract_max_display_inches_fn: Callable[[str], float | None],
    is_server_workstation_fallback_candidate_fn: Callable[[str], bool],
    server_block_allows_workstation_fallback_fn: Callable[[str], bool],
    has_requested_component_overlap_fn: Callable[..., bool],
    score_term_overlap_fn: Callable[..., int],
    storage_candidate_is_drive_fn: Callable[[str], bool],
    storage_candidate_is_recorder_fn: Callable[[str], bool],
    storage_block_prefers_drive_device_fn: Callable[[str], bool],
    storage_drive_matches_requested_specs_fn: Callable[[str, str], bool],
    conduit_candidate_has_false_signal_fn: Callable[[str], bool],
    conduit_candidate_is_device_fn: Callable[[str], bool],
    cable_block_prefers_connector_fn: Callable[[str], bool],
    cable_block_prefers_fiber_cable_fn: Callable[[str], bool],
    cable_block_prefers_electrical_cable_fn: Callable[[str], bool],
    electrical_cable_query_prefers_installation_wire_fn: Callable[[str], bool],
    electrical_cable_candidate_is_detachable_power_cord_fn: Callable[[str], bool],
    cable_candidate_is_connector_fn: Callable[[str], bool],
    cable_candidate_is_electrical_cable_fn: Callable[[str], bool],
    cable_block_prefers_networking_cable_fn: Callable[[str], bool],
    cable_candidate_is_networking_cable_fn: Callable[[str], bool],
    extract_cable_fiber_alias_groups_fn: Callable[[str], set[str]],
    camera_block_prefers_accessory_fn: Callable[[str], bool],
    extract_camera_subtypes_fn: Callable[[str], set[str]],
    camera_candidate_is_accessory_fn: Callable[[str], bool],
    has_computer_noise_signal_fn: Callable[[str], bool],
    computer_candidate_is_component_only_fn: Callable[[str], bool],
    computer_candidate_has_device_signal_fn: Callable[[str], bool],
    network_cabinet_candidate_has_false_signal_fn: Callable[[str], bool],
    network_cabinet_candidate_is_device_fn: Callable[[str], bool],
    extract_rack_unit_size_fn: Callable[[str], int | None],
    network_cabinet_query_prefers_wall_mount_fn: Callable[[str], bool],
    network_cabinet_candidate_has_wall_mount_signal_fn: Callable[[str], bool],
    network_cabinet_query_prefers_floor_standing_fn: Callable[[str], bool],
    fiber_enclosure_candidate_has_false_signal_fn: Callable[[str], bool],
    fiber_enclosure_candidate_is_device_fn: Callable[[str], bool],
    extract_fiber_enclosure_capacity_fn: Callable[[str], int | None],
    transceiver_candidate_is_device_fn: Callable[[str], bool],
    has_video_converter_false_signal_fn: Callable[[str], bool],
    video_converter_candidate_has_av_signal_fn: Callable[[str], bool],
    video_converter_candidate_has_network_signal_fn: Callable[[str], bool],
    video_converter_query_prefers_av_fn: Callable[[str], bool],
    video_converter_query_prefers_network_fn: Callable[[str], bool],
    media_converter_candidate_has_device_signal_fn: Callable[[str], bool],
    media_converter_candidate_is_module_only_fn: Callable[[str], bool],
    media_converter_query_prefers_module_fn: Callable[[str], bool],
    camera_terms: Sequence[str],
    monitor_terms: Sequence[str],
    monitor_device_signal_terms: Sequence[str],
    monitor_spare_part_terms: Sequence[str],
    switch_terms: Sequence[str],
    storage_terms: Sequence[str],
    storage_false_terms: Sequence[str],
    cable_terms: Sequence[str],
    cable_fiber_terms: Sequence[str],
    cable_non_fiber_terms: Sequence[str],
    server_device_terms: Sequence[str],
    server_component_terms: Sequence[str],
    server_false_terms: Sequence[str],
    computer_feature_terms: Sequence[str],
    video_converter_signal_terms: Sequence[str],
) -> bool:
    normalized_type = normalize_text_fn(product_type)
    declared_type = normalize_text_fn(getattr(match, "product_type", "") or "")
    candidate_text = normalize_text_fn(
        " ".join(
            value
            for value in (
                getattr(match, "product_name", "") or "",
                getattr(match, "datasheet_url", "") or "",
            )
            if value
        )
    )
    title_text = normalize_text_fn(getattr(match, "product_name", "") or "")
    block_context = normalize_text_fn(" ".join(value for value in (block_label, block_text) if value))
    if not candidate_text:
        return False

    has_camera_signal = any(token in candidate_text for token in camera_terms)
    has_monitor_signal = any(token in candidate_text for token in monitor_terms)
    has_computer_signal = computer_candidate_has_device_signal_fn(candidate_text)
    has_monitor_device_signal = any(token in candidate_text for token in monitor_device_signal_terms) or (
        "monitor" in candidate_text and not has_computer_signal
    )
    has_switch_signal = any(token in candidate_text for token in switch_terms)
    has_storage_signal = any(token in candidate_text for token in storage_terms)
    has_cable_signal = any(token in candidate_text for token in cable_terms)
    has_server_signal = any(token in candidate_text for token in server_device_terms)
    has_component_signal = any(token in candidate_text for token in server_component_terms)
    has_server_false_signal = any(token in candidate_text for token in server_false_terms)
    has_monitor_spare_signal = any(token in candidate_text for token in monitor_spare_part_terms)

    if normalized_type in {"", "hardware equipment"}:
        inferred_type = infer_target_type_from_block_context_fn(block_context)
        if inferred_type:
            return is_vector_match_compatible(
                match=match,
                block_label=block_label,
                block_text=block_text,
                product_type=inferred_type,
                normalize_text_fn=normalize_text_fn,
                infer_target_type_from_block_context_fn=infer_target_type_from_block_context_fn,
                video_recorder_candidate_is_device_fn=video_recorder_candidate_is_device_fn,
                video_recorder_candidate_has_false_signal_fn=video_recorder_candidate_has_false_signal_fn,
                biometric_terminal_candidate_is_device_fn=biometric_terminal_candidate_is_device_fn,
                measurement_instrument_candidate_is_device_fn=measurement_instrument_candidate_is_device_fn,
                computer_accessory_candidate_is_device_fn=computer_accessory_candidate_is_device_fn,
                monitor_candidate_is_device_fn=monitor_candidate_is_device_fn,
                extract_max_display_inches_fn=extract_max_display_inches_fn,
                is_server_workstation_fallback_candidate_fn=is_server_workstation_fallback_candidate_fn,
                server_block_allows_workstation_fallback_fn=server_block_allows_workstation_fallback_fn,
                has_requested_component_overlap_fn=has_requested_component_overlap_fn,
                score_term_overlap_fn=score_term_overlap_fn,
                storage_candidate_is_drive_fn=storage_candidate_is_drive_fn,
                storage_candidate_is_recorder_fn=storage_candidate_is_recorder_fn,
                storage_block_prefers_drive_device_fn=storage_block_prefers_drive_device_fn,
                storage_drive_matches_requested_specs_fn=storage_drive_matches_requested_specs_fn,
                conduit_candidate_has_false_signal_fn=conduit_candidate_has_false_signal_fn,
                conduit_candidate_is_device_fn=conduit_candidate_is_device_fn,
                cable_block_prefers_connector_fn=cable_block_prefers_connector_fn,
                cable_block_prefers_fiber_cable_fn=cable_block_prefers_fiber_cable_fn,
                cable_block_prefers_electrical_cable_fn=cable_block_prefers_electrical_cable_fn,
                electrical_cable_query_prefers_installation_wire_fn=electrical_cable_query_prefers_installation_wire_fn,
                electrical_cable_candidate_is_detachable_power_cord_fn=electrical_cable_candidate_is_detachable_power_cord_fn,
                cable_candidate_is_connector_fn=cable_candidate_is_connector_fn,
                cable_candidate_is_electrical_cable_fn=cable_candidate_is_electrical_cable_fn,
                cable_block_prefers_networking_cable_fn=cable_block_prefers_networking_cable_fn,
                cable_candidate_is_networking_cable_fn=cable_candidate_is_networking_cable_fn,
                extract_cable_fiber_alias_groups_fn=extract_cable_fiber_alias_groups_fn,
                camera_block_prefers_accessory_fn=camera_block_prefers_accessory_fn,
                extract_camera_subtypes_fn=extract_camera_subtypes_fn,
                camera_candidate_is_accessory_fn=camera_candidate_is_accessory_fn,
                has_computer_noise_signal_fn=has_computer_noise_signal_fn,
                computer_candidate_is_component_only_fn=computer_candidate_is_component_only_fn,
                computer_candidate_has_device_signal_fn=computer_candidate_has_device_signal_fn,
                network_cabinet_candidate_has_false_signal_fn=network_cabinet_candidate_has_false_signal_fn,
                network_cabinet_candidate_is_device_fn=network_cabinet_candidate_is_device_fn,
                extract_rack_unit_size_fn=extract_rack_unit_size_fn,
                network_cabinet_query_prefers_wall_mount_fn=network_cabinet_query_prefers_wall_mount_fn,
                network_cabinet_candidate_has_wall_mount_signal_fn=network_cabinet_candidate_has_wall_mount_signal_fn,
                network_cabinet_query_prefers_floor_standing_fn=network_cabinet_query_prefers_floor_standing_fn,
                fiber_enclosure_candidate_has_false_signal_fn=fiber_enclosure_candidate_has_false_signal_fn,
                fiber_enclosure_candidate_is_device_fn=fiber_enclosure_candidate_is_device_fn,
                extract_fiber_enclosure_capacity_fn=extract_fiber_enclosure_capacity_fn,
                transceiver_candidate_is_device_fn=transceiver_candidate_is_device_fn,
                has_video_converter_false_signal_fn=has_video_converter_false_signal_fn,
                video_converter_candidate_has_av_signal_fn=video_converter_candidate_has_av_signal_fn,
                video_converter_candidate_has_network_signal_fn=video_converter_candidate_has_network_signal_fn,
                video_converter_query_prefers_av_fn=video_converter_query_prefers_av_fn,
                video_converter_query_prefers_network_fn=video_converter_query_prefers_network_fn,
                media_converter_candidate_has_device_signal_fn=media_converter_candidate_has_device_signal_fn,
                media_converter_candidate_is_module_only_fn=media_converter_candidate_is_module_only_fn,
                media_converter_query_prefers_module_fn=media_converter_query_prefers_module_fn,
                camera_terms=camera_terms,
                monitor_terms=monitor_terms,
                monitor_device_signal_terms=monitor_device_signal_terms,
                monitor_spare_part_terms=monitor_spare_part_terms,
                switch_terms=switch_terms,
                storage_terms=storage_terms,
                storage_false_terms=storage_false_terms,
                cable_terms=cable_terms,
                cable_fiber_terms=cable_fiber_terms,
                cable_non_fiber_terms=cable_non_fiber_terms,
                server_device_terms=server_device_terms,
                server_component_terms=server_component_terms,
                server_false_terms=server_false_terms,
                computer_feature_terms=computer_feature_terms,
                video_converter_signal_terms=video_converter_signal_terms,
            )

    if normalized_type == "video recorder":
        candidate_is_video_recorder = video_recorder_candidate_is_device_fn(candidate_text)
        if has_switch_signal and not candidate_is_video_recorder:
            return False
        if video_recorder_candidate_has_false_signal_fn(candidate_text):
            return False
        return candidate_is_video_recorder or declared_type == "video recorder"

    if normalized_type == "biometric terminal":
        return biometric_terminal_candidate_is_device_fn(candidate_text)

    if normalized_type == "measurement instrument":
        return measurement_instrument_candidate_is_device_fn(
            block_context=block_context,
            candidate_text=candidate_text,
        )

    if normalized_type == "computer accessory":
        if has_camera_signal or has_switch_signal or has_server_signal:
            return False
        return computer_accessory_candidate_is_device_fn(candidate_text)

    if normalized_type == "monitor":
        if has_camera_signal or has_switch_signal or has_server_signal or has_monitor_spare_signal:
            return False
        if not monitor_candidate_is_device_fn(candidate_text):
            return False
        requested_size = extract_max_display_inches_fn(block_context)
        candidate_size = extract_max_display_inches_fn(candidate_text)
        if requested_size is not None and candidate_size is not None and requested_size >= 70 and candidate_size - requested_size > 8:
            return False
        return monitor_candidate_is_device_fn(candidate_text) or declared_type == "monitor"

    if normalized_type == "server":
        workstation_fallback = is_server_workstation_fallback_candidate_fn(candidate_text)
        if workstation_fallback:
            if not server_block_allows_workstation_fallback_fn(block_context):
                return False
            return has_requested_component_overlap_fn(
                block_context=block_context,
                candidate_text=candidate_text,
            ) or score_term_overlap_fn(
                block_context=block_context,
                candidate_text=candidate_text,
                terms=tuple(computer_feature_terms),
            ) > 0
        if has_camera_signal or has_monitor_signal or has_switch_signal or has_cable_signal or has_server_false_signal:
            return False
        if has_component_signal and not has_server_signal:
            return has_requested_component_overlap_fn(block_context=block_context, candidate_text=candidate_text)
        return has_server_signal

    if normalized_type == "storage device":
        if has_switch_signal:
            return False
        if has_monitor_signal and not storage_candidate_is_drive_fn(candidate_text):
            return False
        if has_camera_signal and not (has_storage_signal or storage_candidate_is_drive_fn(candidate_text) or storage_candidate_is_recorder_fn(candidate_text)):
            return False
        if any(token in candidate_text for token in storage_false_terms):
            return False
        if storage_block_prefers_drive_device_fn(block_context):
            candidate_is_drive = storage_candidate_is_drive_fn(candidate_text)
            candidate_is_recorder = storage_candidate_is_recorder_fn(candidate_text)
            if candidate_is_recorder and not candidate_is_drive:
                return False
            if not storage_drive_matches_requested_specs_fn(block_context, candidate_text):
                return False
            return candidate_is_drive
        return has_storage_signal or declared_type == "storage device"

    if normalized_type == "conduit":
        if conduit_candidate_has_false_signal_fn(candidate_text):
            return False
        return conduit_candidate_is_device_fn(candidate_text)

    if normalized_type == "cable":
        if cable_block_prefers_connector_fn(block_context):
            return cable_candidate_is_connector_fn(candidate_text)
        requested_fiber = cable_block_prefers_fiber_cable_fn(block_context)
        if cable_block_prefers_electrical_cable_fn(block_context):
            if electrical_cable_query_prefers_installation_wire_fn(block_context) and electrical_cable_candidate_is_detachable_power_cord_fn(candidate_text):
                return False
            return cable_candidate_is_electrical_cable_fn(candidate_text)
        if not requested_fiber and cable_block_prefers_networking_cable_fn(block_context):
            return cable_candidate_is_networking_cable_fn(candidate_text)
        candidate_fiber = any(token in candidate_text for token in cable_fiber_terms)
        if requested_fiber:
            if not candidate_fiber:
                return False
            if any(token in candidate_text for token in ("media converter", "ethernet to fiber", "fiber to ethernet", "fibre to ethernet", "quang dien", "transceiver")):
                return False
            requested_fiber_aliases = extract_cable_fiber_alias_groups_fn(block_context)
            candidate_fiber_aliases = extract_cable_fiber_alias_groups_fn(candidate_text)
            if requested_fiber_aliases and candidate_fiber_aliases and not requested_fiber_aliases.intersection(candidate_fiber_aliases):
                return False
            requested_non_fiber = {token for token in cable_non_fiber_terms if token in block_context}
            candidate_non_fiber = {token for token in cable_non_fiber_terms if token in candidate_text}
            if candidate_non_fiber and not requested_non_fiber.intersection(candidate_non_fiber):
                return False
        if has_camera_signal and not has_cable_signal:
            return False
        if (has_monitor_signal or has_switch_signal or has_server_signal) and not (has_cable_signal or declared_type == "cable"):
            return False
        return has_cable_signal or declared_type == "cable"

    if normalized_type == "network switch":
        if has_camera_signal or has_monitor_signal or has_cable_signal or has_server_signal:
            return False
        return has_switch_signal or declared_type == "network switch"

    if normalized_type == "network cabinet":
        if network_cabinet_candidate_has_false_signal_fn(candidate_text):
            return False
        if not network_cabinet_candidate_is_device_fn(candidate_text):
            return False
        requested_units = extract_rack_unit_size_fn(block_context)
        candidate_units = extract_rack_unit_size_fn(candidate_text)
        if requested_units is not None and candidate_units is not None and requested_units != candidate_units:
            return False
        if network_cabinet_query_prefers_wall_mount_fn(block_context) and not network_cabinet_candidate_has_wall_mount_signal_fn(candidate_text):
            return False
        if network_cabinet_query_prefers_floor_standing_fn(block_context) and network_cabinet_candidate_has_wall_mount_signal_fn(candidate_text):
            return False
        return True

    if normalized_type == "fiber enclosure":
        if fiber_enclosure_candidate_has_false_signal_fn(candidate_text):
            return False
        if not fiber_enclosure_candidate_is_device_fn(candidate_text):
            return False
        requested_capacity = extract_fiber_enclosure_capacity_fn(block_context)
        candidate_capacity = extract_fiber_enclosure_capacity_fn(candidate_text)
        if requested_capacity is not None and candidate_capacity is not None and requested_capacity != candidate_capacity:
            return False
        return True

    if normalized_type == "transceiver module":
        if has_camera_signal or has_monitor_signal or has_server_signal:
            return False
        return transceiver_candidate_is_device_fn(candidate_text)

    if normalized_type == "video converter":
        has_converter_signal = any(token in candidate_text for token in video_converter_signal_terms)
        candidate_av = video_converter_candidate_has_av_signal_fn(candidate_text)
        candidate_network = video_converter_candidate_has_network_signal_fn(candidate_text)
        if has_video_converter_false_signal_fn(candidate_text):
            return False
        if not has_converter_signal:
            return False
        if video_converter_query_prefers_av_fn(block_context):
            return candidate_av
        if video_converter_query_prefers_network_fn(block_context):
            return candidate_network
        return has_converter_signal or candidate_av or candidate_network

    if normalized_type == "media converter":
        has_converter_signal = media_converter_candidate_has_device_signal_fn(candidate_text)
        candidate_network = video_converter_candidate_has_network_signal_fn(candidate_text)
        if has_video_converter_false_signal_fn(candidate_text):
            return False
        if media_converter_candidate_is_module_only_fn(candidate_text) and not media_converter_query_prefers_module_fn(block_context):
            return False
        if not has_converter_signal:
            return False
        if video_converter_query_prefers_network_fn(block_context):
            return candidate_network
        return candidate_network

    if normalized_type == "camera accessory":
        if has_monitor_signal or has_switch_signal or has_server_signal:
            return False
        return camera_candidate_is_accessory_fn(candidate_text)

    if normalized_type == "camera":
        if has_monitor_signal or has_switch_signal or has_server_signal:
            return False
        if camera_block_prefers_accessory_fn(block_context):
            return camera_candidate_is_accessory_fn(candidate_text)
        if camera_candidate_is_accessory_fn(candidate_text):
            return False
        requested_camera_subtypes = extract_camera_subtypes_fn(block_context)
        candidate_camera_subtypes = extract_camera_subtypes_fn(candidate_text)
        if requested_camera_subtypes and candidate_camera_subtypes and not requested_camera_subtypes.intersection(candidate_camera_subtypes):
            return False
        return has_camera_signal or declared_type == "camera"

    if normalized_type == "computer":
        if has_camera_signal or has_switch_signal or has_server_signal:
            return False
        if has_computer_noise_signal_fn(candidate_text):
            return False
        if computer_candidate_is_component_only_fn(title_text):
            return False
        if has_monitor_device_signal and not has_computer_signal:
            return False
        if has_cable_signal and not has_computer_signal:
            return False
        if has_component_signal:
            if not has_computer_signal:
                return False
            return has_requested_component_overlap_fn(block_context=block_context, candidate_text=candidate_text)
        if has_storage_signal and not has_computer_signal:
            return False
        if has_computer_signal:
            return True
        return has_requested_component_overlap_fn(
            block_context=block_context,
            candidate_text=candidate_text,
        ) and score_term_overlap_fn(
            block_context=block_context,
            candidate_text=candidate_text,
            terms=tuple(computer_feature_terms),
        ) >= 2

    return True
