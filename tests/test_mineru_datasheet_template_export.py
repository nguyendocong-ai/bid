from __future__ import annotations

from types import SimpleNamespace

from src.services.mineru_datasheet_template_export import MinerUSpecSection
from src.services.mineru_datasheet_template_export import (
    _accessory_model_table,
    _apply_section_overrides,
    _merge_pdfplumber_sections,
    _mounting_grid,
    _parse_spec_sections,
    _sections_from_pdfplumber_tables,
    _spec_value_text,
    _spec_section_html,
    find_mineru_markdown_path,
    render_mineru_datasheet_template_pdf,
)


def test_find_mineru_markdown_path_matches_model_under_txt_images(tmp_path):
    txt_dir = tmp_path / "mineru" / "DH-ABC123_Datasheet" / "txt"
    (txt_dir / "images").mkdir(parents=True)
    markdown_path = txt_dir / "DH-ABC123_Datasheet.md"
    markdown_path.write_text(
        "# DH-ABC123\n\n"
        "Network Camera\n\n"
        "Technical Specification\n"
        "<table><tr><td>Technical Specification</td></tr><tr><td>Camera</td></tr></table>\n"
        "<table><tr><td>Power</td></tr><tr><td>Power Supply</td><td>DC12V</td></tr></table>\n",
        encoding="utf-8",
    )

    result = find_mineru_markdown_path(
        datasheet_url="https://www.dahuasecurity.com/asset/upload/DH-ABC123_Datasheet.pdf",
        search_roots=(tmp_path / "mineru",),
    )

    assert result == markdown_path


def test_render_mineru_datasheet_template_ignores_non_dahua_url(tmp_path):
    result = render_mineru_datasheet_template_pdf(
        datasheet_url="https://example.com/DH-ABC123_Datasheet.pdf",
        source_pdf_bytes=b"%PDF-1.7\n",
        search_roots=(tmp_path,),
    )

    assert result is None


def test_apply_section_overrides_maps_ui_field_to_mineru_table_row():
    sections = (
        MinerUSpecSection(
            title="Camera",
            rows=(("Image Sensor", '1/2.8" STARVIS CMOS'), ("RAM", "1GB")),
        ),
    )

    updated = _apply_section_overrides(
        sections,
        (
            SimpleNamespace(
                field_name="camera_image_sensor",
                display_label="Image Sensor",
                source_label="Image Sensor",
                old_value='1/2.8" STARVIS CMOS',
                value='1/2.7" STARVIS\u2122 CMOS',
                is_deleted=False,
            ),
        ),
    )

    assert updated[0].rows[0] == ("Image Sensor", '1/2.7" STARVIS\u2122 CMOS')
    assert updated[0].rows[1] == ("RAM", "1GB")


def test_apply_section_overrides_keeps_same_label_in_other_section():
    sections = (
        MinerUSpecSection(title="Audio", rows=(("Compression", "G.711a"),)),
        MinerUSpecSection(title="Video", rows=(("Compression", "H.265"),)),
    )

    updated = _apply_section_overrides(
        sections,
        (
            SimpleNamespace(
                field_name="video_compression",
                display_label="Video - Compression",
                source_label="Compression",
                old_value="H.265",
                value="H.265/H.264",
                is_deleted=False,
            ),
        ),
    )

    assert updated[0].rows[0] == ("Compression", "G.711a")
    assert updated[1].rows[0] == ("Compression", "H.265/H.264")


def test_parse_spec_sections_keeps_mounting_rows_out_of_accessories():
    text = (
        "Technical Specification\n"
        "<table><tr><td>Accessories</td><td>PFB305W</td><td>Wall Mount</td></tr>"
        "<tr><td>PFA111</td><td>Mount Adapter</td></tr></table>\n"
        "<table><tr><td>Ceiling Mount</td><td>Junction Mount</td><td>Power Box Mount</td></tr>"
        "<tr><td>PFA111+PFB300C</td><td>PFB305W + PFA120</td><td>PFB305W + PFA140</td></tr>"
        "<tr><td>Pole Mount</td><td>Corner Mount</td><td>Parapet Mount</td></tr></table>\n"
    )

    sections = _parse_spec_sections(text)
    accessories = next(section for section in sections if section.title == "Accessories")

    assert accessories.rows == (("PFB305W", "Wall Mount"), ("PFA111", "Mount Adapter"))


def test_mounting_grid_rebuilds_collapsed_mineru_mounting_table(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?"
        b"\x00\x05\xfe\x02\xfeA\xde\xfc\x82\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    for name in ("junction.png", "power.png", "ceiling.png", "pole.png", "corner.png", "parapet.png"):
        (images / name).write_bytes(png)
    block = (
        '<table><tr><td>Ceiling Mount</td><td>Junction Mount</td><td>Power Box Mount</td></tr>'
        '<tr><td colspan="3">PFB305W + PFA120 PFB305W + PFA140'
        '<img src="images/junction.png"/><img src="images/power.png"/><img src="images/ceiling.png"/></td></tr>'
        '<tr><td>Pole Mount</td><td>Corner Mount</td><td>Parapet Mount</td></tr>'
        '<tr><td>PFB305W+PFA150</td><td>PFB305W+PFA151</td><td>PFA111+PFB303S</td></tr>'
        '<tr><td colspan="3"><img src="images/pole.png"/><img src="images/corner.png"/><img src="images/parapet.png"/></td></tr>'
        '</table>'
    )

    html = _mounting_grid(block, source_dir=tmp_path)

    assert html.count('class="mount-cell"') == 6
    assert html.index("Ceiling Mount") < html.index("Junction Mount") < html.index("Power Box Mount")
    assert "PFA111+PFB300C" in html


def test_parse_spec_sections_preserves_dori_columns():
    text = (
        "Technical Specification\n"
        "<table><tr><td>Focal Length</td><td>4.8 mm-120 mm</td></tr>"
        "<tr><td>DORI Distance</td><td>Detect</td><td>Observe</td><td>Recognize</td><td>Identify</td></tr>"
        "<tr><td>2540 m</td><td>1016 m</td><td>508 m</td><td>254 m</td></tr></table>"
    )

    sections = _parse_spec_sections(text)
    dori = next(section for section in sections if section.title == "DORI Distance")

    assert dori.rows == (
        ("Detect", "2540 m"),
        ("Observe", "1016 m"),
        ("Recognize", "508 m"),
        ("Identify", "254 m"),
    )
    html = _spec_section_html(dori)
    assert 'class="dori-label" rowspan="2">DORI Distance</td>' in html
    assert "<th>Detect</th>" in html
    assert "<td>1016 m</td>" in html


def test_spec_value_text_lets_resolution_wrap_without_hard_linebreaks():
    html = _spec_value_text(
        "Resolution",
        "1080P (1920 x __PDF_LINE_BREAK__ 1080); D1 (704 × __PDF_LINE_BREAK__ 576)",
    )

    assert "<br>" not in html
    assert "1920&nbsp;×&nbsp;1080" in html
    assert "704&nbsp;×&nbsp;576" in html


def test_parse_spec_sections_keeps_ptz_protocol_in_ptz_section():
    text = (
        "Technical Specification\n"
        "<table><tr><td>Pan/Tilt Range</td><td>Pan: 0-360</td></tr>"
        "<tr><td>Idle Motion</td><td>Preset/Tour/Pattern/Scanning</td></tr>"
        "<tr><td>Protocol</td><td>DH-SD Pelco-P/D</td></tr></table>"
        "<table><tr><td>Network</td></tr>"
        "<tr><td>Protocol</td><td>IPv4; HTTP; TCP</td></tr>"
        "<tr><td>Ethernet</td><td>RJ-45</td></tr></table>"
    )

    sections = _parse_spec_sections(text)
    ptz = next(section for section in sections if section.title == "PTZ")
    network = next(section for section in sections if section.title == "Network")

    assert ("Protocol", "DH-SD Pelco-P/D") in ptz.rows
    assert ("Protocol", "IPv4; HTTP; TCP") in network.rows


def test_ordering_information_renders_type_model_description_table():
    text = (
        "## Ordering Information\n"
        "<table><tr><td>Type</td><td>Model</td><td>Description</td></tr>"
        "<tr><td>4MP PTZ</td><td>DH-SD49425XB-HNR-G</td><td>PAL model</td></tr>"
        "<tr><td>DH-SD49425XBN-HNR-G</td><td></td></tr>"
        "<tr><td>D</td><td></td></tr>"
        "<tr><td>NTSC model</td></tr>"
        "<tr><td>Camera</td><td>SD49425XB-HNR-G</td><td>PAL short model</td></tr></table>"
    )

    sections = _parse_spec_sections(text)
    ordering = next(section for section in sections if section.title == "Ordering Information")
    html = _spec_section_html(ordering, tight=True)

    assert "<th>Type</th><th>Model</th><th>Description</th>" in html
    assert "4MP PTZ Camera" in html
    assert 'rowspan="3"' in html
    assert "<td>DH-SD49425XB-HNR-G</td>" in html
    assert "<td>PAL model</td>" in html
    assert "DH-SD49425XBN-HNR-G" in html
    assert "NTSC model" in html


def test_accessory_model_table_renders_rowspan_label():
    html = _accessory_model_table(
        MinerUSpecSection(
            title="Accessories",
            rows=(
                ("PFB305W", "Wall Mount"),
                ("PFA111", "Mount Adapter"),
                ("PFA140", "Power Box"),
            ),
        )
    )

    assert 'class="accessory-table"' in html
    assert 'class="accessory-table-label" rowspan="3">Accessories</td>' in html
    assert '<td class="accessory-model">PFB305W</td>' in html
    assert '<td class="accessory-desc">Wall Mount</td>' in html


def test_sections_from_pdfplumber_tables_parses_clean_sections():
    sections = _sections_from_pdfplumber_tables(
        (
            (
                ("Technical Specification", None),
                ("Camera", None),
                ("Image Sensor", '1/2.8" STARVIS\u2122 CMOS'),
                ("Lens", None),
                ("Focal Length", "4.8 mm-120 mm"),
            ),
            (
                ("General Intelligence", None),
                ("Event Trigger", "Motion detection\nIllegal Access"),
                ("General Intelligence", "Object Abandoned/Missing"),
                ("Artificial Intelligence", None),
                ("Perimeter Protection", "Tripwire and intrusion"),
                ("Video", None),
                ("White Balance", "Auto/Indoor/Outdoor"),
                ("Network", None),
                ("Protocol", "IPv4; HTTP; TCP"),
            ),
        )
    )

    assert next(section for section in sections if section.title == "Camera").rows == (
        ("Image Sensor", '1/2.8" STARVIS\u2122 CMOS'),
    )
    repaired_general = next(section for section in sections if section.title == "General Intelligence")
    assert repaired_general.rows == (
        ("Event Trigger", "Motion detection __PDF_LINE_BREAK__ Illegal Access"),
        ("General Intelligence", "Object Abandoned/Missing"),
    )
    html = _spec_section_html(repaired_general, tight=True)
    assert "Motion detection<br>Illegal Access" in html
    assert "Object Abandoned/Missing" in html
    assert ("Event Trigger", "Motion detection __PDF_LINE_BREAK__ Illegal Access") in next(
        section for section in sections if section.title == "General Intelligence"
    ).rows
    assert ("Protocol", "IPv4; HTTP; TCP") in next(section for section in sections if section.title == "Network").rows


def test_merge_pdfplumber_sections_prefers_clean_rows_for_page2_titles():
    original = (
        MinerUSpecSection(title="Camera", rows=(("Image Sensor", '1/2.8" STARVIS CMOS'),)),
        MinerUSpecSection(title="General Intelligence", rows=(("Event Trigger", "Motion n n ccess"),)),
        MinerUSpecSection(title="Video", rows=(("White Balance", "Auto/.../atural light/tet"),)),
        MinerUSpecSection(
            title="Network",
            rows=(
                ("Ethernet", "RJ-45"),
                ("4G Network Type", "LTE/WCDMA/GSM"),
                ("Protocol", "IPv4; HTTP"),
                ("Smart Phone", "IOS/Android"),
            ),
        ),
        MinerUSpecSection(title="Ordering Information", rows=(("Type", "Value"),)),
    )
    repaired = (
        MinerUSpecSection(title="General Intelligence", rows=(("Event Trigger", "Motion detection, Illegal Access"),)),
        MinerUSpecSection(title="Video", rows=(("White Balance", "Auto/Indoor/Outdoor/Track/Manual/Sodium lamp/Natural light/Street lamp"),)),
        MinerUSpecSection(
            title="Network",
            rows=(
                ("Ethernet", "RJ-45 (10/100Base-T)"),
                ("4G Network Type", "LTE/WCDMA/GSM"),
            ),
        ),
        MinerUSpecSection(title="Ordering Information", rows=(("Type", "Should stay original"),)),
    )

    merged = _merge_pdfplumber_sections(original, repaired)

    assert next(section for section in merged if section.title == "General Intelligence").rows == (
        ("Event Trigger", "Motion detection, Illegal Access"),
    )
    assert next(section for section in merged if section.title == "Video").rows == (
        ("White Balance", "Auto/Indoor/Outdoor/Track/Manual/Sodium lamp/Natural light/Street lamp"),
    )
    assert next(section for section in merged if section.title == "Network").rows == (
        ("Ethernet", "RJ-45 (10/100Base-T)"),
        ("4G Network Type", "LTE/WCDMA/GSM"),
        ("Protocol", "IPv4; HTTP"),
        ("Smart Phone", "IOS/Android"),
    )
    assert next(section for section in merged if section.title == "Ordering Information").rows == (
        ("Type", "Value"),
    )
