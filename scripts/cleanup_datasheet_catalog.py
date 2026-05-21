from __future__ import annotations

import argparse
import csv
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.parse import unquote


KNOWN_DOMAIN_SUPPLIER = {
    "www.axis.com": "Axis",
    "axis.com": "Axis",
    "assets.hikvision.com": "Hikvision",
    "www.hikvision.com": "Hikvision",
    "pinfo.hikvision.com": "Hikvision",
    "www.dahuasecurity.com": "Dahua",
    "material.dahuasecurity.com": "Dahua",
    "materialfile.dahuasecurity.com": "Dahua",
    "www.panasonic.com": "Panasonic",
    "www.juniper.net": "Juniper",
    "www.seagate.com": "Seagate",
    "media.us.lg.com": "LG",
    "www.lg.com": "LG",
    "global.download.synology.com": "Synology",
    "www.fujitsu.com": "Fujitsu",
    "lenovopress.lenovo.com": "Lenovo",
    "www.corning.com": "Corning",
    "www.legrand.com": "Legrand",
    "documents.westerndigital.com": "Western Digital",
    "cdn.commerce.boschsecurity.com": "Bosch",
    "k.kramerav.com": "Kramer",
    "www.panduit.com": "Panduit",
    "business.toshiba.com": "Toshiba",
    "tbs.toshiba.com": "Toshiba",
    "www.supermicro.com": "Supermicro",
    "store.supermicro.com": "Supermicro",
    "pro.sony": "Sony",
}

NON_DATASHEET_CHECKS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\.(mp4|mov|avi|webm|zip|png|jpe?g|gif|webp)(?:$|[?#\s])", re.I), "media_or_archive"),
    (re.compile(r"^file:.*[/\\]tmp[/\\]test_catalog[/\\]", re.I), "test_catalog_fixture"),
    (re.compile(r"users?[-_\s]?manual|operation[-_\s]?manual|\bmanual\b", re.I), "manual"),
    (
        re.compile(
            r"catalog[_-]|[_-]catalog|\bcatalog(?:ue)?\b|"
            r"product[-_\s]?catalog(?:ue)?|project[-_\s]?product[-_\s]?catalog(?:ue)?",
            re.I,
        ),
        "catalog",
    ),
    (re.compile(r"products?[-_\s]?selection|selection[-_\s]?guide", re.I), "selection"),
    (re.compile(r"leaflet[_-]|[_-]leaflet|\bleaflet\b", re.I), "leaflet"),
    (re.compile(r"brochure[_-]|[_-]brochure|\bbrochure\b", re.I), "brochure"),
    (re.compile(r"application[-_\s]?guide", re.I), "application_guide"),
    (re.compile(r"quick[-_\s]?start|installation[-_\s]?guide|\bqsg\b", re.I), "install_guide"),
)

DATASHEET_URL_RE = re.compile(r"(datasheet|data[-_\s]?sheet|spec[-_\s]?sheet|technical[-_\s]?datasheet)", re.I)
XNK_SPEC_URL_PREFIX = "https://xnk.local/spec/"
GENERIC_PRODUCT_NAMES = {
    "axis",
    "dahua",
    "product overview",
    "best-fit applications",
    "best fit applications",
    "www.dahuasecurity.com",
    "www.fujitsu.com",
    "features:",
    "features\uff1a",
}


def normalize_url(url: str | None) -> str:
    return str(url or "").strip().rstrip("/").lower()


def domain(url: str | None) -> str:
    return urlparse(str(url or "")).netloc.lower()


def classify_non_datasheet(url: str | None, product_name: str | None) -> list[str]:
    url_text = str(url or "").lower()
    name_text = str(product_name or "").lower().strip()
    haystack = f"{url_text}\n{name_text}"
    reasons: list[str] = []

    for pattern, reason in NON_DATASHEET_CHECKS:
        if not pattern.search(haystack):
            continue
        # Some extracted product names contain incidental words like "installation guide"
        # while the URL is a real spec sheet. Keep those rows unless the URL itself is non-datasheet.
        if DATASHEET_URL_RE.search(url_text):
            url_only_match = bool(pattern.search(url_text))
            if not url_only_match:
                continue
            if reason == "catalog" and "catalogue number" in name_text:
                continue
        reasons.append(reason)

    return sorted(set(reasons))


def is_xnk_spec_url(url: str | None) -> bool:
    return normalize_url(url).startswith(XNK_SPEC_URL_PREFIX)


def normalize_product_name_for_cleanup(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def title_from_slug(value: str) -> str:
    tokens = [token for token in re.split(r"[-_\s]+", value) if token]
    output: list[str] = []
    for token in tokens:
        if re.fullmatch(r"[a-z]{1,4}\d+[a-z0-9]*", token, re.I):
            output.append(token.upper())
        elif re.fullmatch(r"\d+(?:tb|gb|mb|k)?", token, re.I):
            output.append(token.upper())
        elif len(token) <= 3 and token.isalpha():
            output.append(token.upper())
        else:
            output.append(token[:1].upper() + token[1:])
    return " ".join(output)


def infer_product_name_from_url_or_text(
    *,
    url: str | None,
    supplier: str | None,
    raw_text: str | None,
) -> str:
    raw = re.sub(r"\s+", " ", str(raw_text or "").strip())
    supplier_key = normalize_product_name_for_cleanup(supplier)
    parsed = urlparse(str(url or ""))
    file_stem = unquote((parsed.path.rsplit("/", 1)[-1] or "").rsplit(".", 1)[0])

    if "axis" in supplier_key and raw:
        match = re.search(
            r"\b(AXIS\s+.+?(?:Network Camera|Dome Network Camera|PTZ Dome Network Camera|"
            r"Box Camera|Panoramic Camera|Bullet Camera|Thermal Camera|Video Encoder|"
            r"Workstation|Network Speaker|Audio Bridge|Door Controller|Wall Mount|"
            r"Midspan|Sensor Unit|Main Unit|Relay Module|Audio Amplifier|Reader with Keypad))\b",
            raw,
            re.I,
        )
        if match:
            return re.sub(r"\s*-\s*", "-", re.sub(r"\s+", " ", match.group(1))).strip()

    if "dahua" in supplier_key:
        haystack = " ".join(value for value in (raw, file_stem) if value)
        match = re.search(r"\b(?:DH|DHI)-[A-Z0-9][A-Z0-9/-]*(?:-[A-Z0-9/-]+)*\b", haystack, re.I)
        if match:
            return match.group(0).upper()

    if "seagate" in supplier_key:
        lowered = file_stem.lower()
        lowered = re.sub(r"[-_]?ds\d+.*$", "", lowered)
        lowered = re.sub(r"[-_]?channel$", "", lowered)
        if lowered:
            return title_from_slug(lowered).replace("Firecuda", "FireCuda").replace("Skyhawk", "SkyHawk")

    if "juniper" in supplier_key:
        if re.search(r"\bWANDL\s+IP/MPLSView\b", raw, re.I):
            return "WANDL IP/MPLSView"
        stem = re.sub(r"(?i)-?datasheet$", "", file_stem)
        stem = re.sub(r"(?i)^datasheet[-_ ]?", "", stem)
        if stem and not re.fullmatch(r"\d+(?:[-_ ]?en)?", stem, re.I):
            return title_from_slug(stem)

    if "fujitsu" in supplier_key:
        stem = re.sub(r"(?i)-?data[-_ ]?sheet[-_ ]?\d*$", "", file_stem).strip("-_ ")
        if stem.lower() == "f-pro":
            return "PalmSecure-F Pro"
        if stem.lower() == "sdk":
            return "PalmSecure SDK"
        if stem and stem.lower() not in {"f", "sdk"}:
            return title_from_slug(stem)

    return ""


def infer_product_type_repair(
    *,
    supplier: str | None,
    product_name: str | None,
    product_type: str | None,
    url: str | None,
) -> str:
    supplier_key = normalize_product_name_for_cleanup(supplier)
    current = " ".join(str(product_type or "").split()).strip()
    current_key = normalize_product_name_for_cleanup(current)
    url_text = str(url or "").lower()
    name_key = normalize_product_name_for_cleanup(product_name)
    haystack = f"{url_text} {name_key}"

    def changed(value: str) -> str:
        return "" if normalize_product_name_for_cleanup(value) == current_key else value

    if "seagate" in supplier_key:
        return changed("Storage device")

    if "dahua" in supplier_key and re.search(
        r"\b(?:dh-)?(?:xvr|dvr|nvr)[a-z0-9/-]*\b|digital video recorder|network video recorder",
        haystack,
        re.I,
    ):
        return changed("Video recorder")

    if "fujitsu" in supplier_key and "f-pro-data-sheet" in url_text:
        return changed("Biometric terminal")
    if "fujitsu" in supplier_key and "sdk-data-sheet" in url_text:
        return changed("Service")

    if "axis" in supplier_key:
        if "camera-station" not in url_text and re.search(
            r"(?:network|dome|ptz|box|panoramic|bullet|thermal|fixed)[-_ ]*camera|"
            r"camera[-_ ]*en[-_ ]|panoramic[-_ ]*camera",
            haystack,
            re.I,
        ):
            return changed("Camera")

    if "juniper" in supplier_key:
        if (
            "/services/" in url_text
            or "/cloud-services/" in url_text
            or "/junos-os/" in url_text
            or "/network-edge-services/junos-" in url_text
            or name_key.startswith("junos ")
            or " services" in name_key
            or " support insights" in name_key
            or " ai care " in f" {name_key} "
        ):
            return changed("Service")
        if "/access-points/" in url_text or "access point" in name_key or "mist edge" in name_key:
            return changed("Network appliance")
        if "/switches/" in url_text and ("switch" in name_key or re.search(r"\b(?:ex|qfx)\d", haystack, re.I)):
            return changed("Network switch")
        if "/routers/" in url_text or " router" in f" {name_key} " or " routing" in f" {name_key} ":
            return changed("Network appliance")

    return ""


def backup_sqlite(db_path: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{db_path.stem}_before_datasheet_cleanup_{timestamp}{db_path.suffix}"
    shutil.copy2(db_path, backup_path)
    return backup_path


def load_metadata_rows(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute(
        """
        select normalized_url, datasheet_url, supplier, product_name, product_type
        from datasheet_metadata
        where datasheet_url is not null
          and trim(datasheet_url) <> ''
        order by supplier, product_type, product_name
        """
    ).fetchall()


def find_non_datasheet_rows(con: sqlite3.Connection) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    for row in load_metadata_rows(con):
        reasons = classify_non_datasheet(row["datasheet_url"], row["product_name"])
        if not reasons:
            continue
        output.append(
            {
                "action": "delete_non_datasheet",
                "normalized_url": normalize_url(row["datasheet_url"]),
                "datasheet_url": row["datasheet_url"],
                "supplier": row["supplier"] or "",
                "expected_supplier": "",
                "product_type": row["product_type"] or "",
                "product_name": row["product_name"] or "",
                "reasons": ",".join(reasons),
            }
        )
    return output


def find_supplier_corrections(con: sqlite3.Connection) -> list[dict[str, str]]:
    corrections_by_key: dict[tuple[str, str, str], dict[str, str]] = {}
    for table in ("datasheet_metadata", "product_vector_index"):
        rows = con.execute(
            f"""
            select datasheet_url, supplier, product_name, product_type, count(*) as row_count
            from {table}
            where datasheet_url is not null
              and trim(datasheet_url) <> ''
            group by lower(rtrim(trim(datasheet_url), '/')), supplier
            """
        ).fetchall()
        for row in rows:
            expected_supplier = KNOWN_DOMAIN_SUPPLIER.get(domain(row["datasheet_url"]))
            current_supplier = str(row["supplier"] or "").strip()
            if not expected_supplier or not current_supplier:
                continue
            if current_supplier.lower() == expected_supplier.lower():
                continue
            key = (normalize_url(row["datasheet_url"]), current_supplier.lower(), expected_supplier.lower())
            existing = corrections_by_key.get(key)
            if existing is None:
                corrections_by_key[key] = {
                    "action": "update_supplier",
                    "normalized_url": normalize_url(row["datasheet_url"]),
                    "datasheet_url": row["datasheet_url"],
                    "supplier": current_supplier,
                    "expected_supplier": expected_supplier,
                    "product_type": row["product_type"] or "",
                    "product_name": row["product_name"] or "",
                    "reasons": f"domain:{domain(row['datasheet_url'])}",
                    "tables": table,
                }
            else:
                existing["tables"] = f"{existing['tables']},{table}"
    return list(corrections_by_key.values())


def find_metadata_repairs(con: sqlite3.Connection) -> list[dict[str, str]]:
    repairs: list[dict[str, str]] = []
    rows = con.execute(
        """
        select normalized_url, datasheet_url, supplier, product_name, product_type, source_kind
        from datasheet_metadata
        where datasheet_url is not null
          and trim(datasheet_url) <> ''
        """
    ).fetchall()

    for row in rows:
        normalized_url = normalize_url(row["datasheet_url"])
        if is_xnk_spec_url(row["datasheet_url"]) and (row["source_kind"] or "") != "xnk_spec_hint":
            repairs.append(
                {
                    "action": "update_source_kind",
                    "normalized_url": normalized_url,
                    "datasheet_url": row["datasheet_url"],
                    "supplier": row["supplier"] or "",
                    "expected_supplier": "",
                    "product_type": row["product_type"] or "",
                    "product_name": row["product_name"] or "",
                    "reasons": "xnk_synthetic_spec_hint",
                    "old_value": row["source_kind"] or "",
                    "new_value": "xnk_spec_hint",
                }
            )
            continue

        inferred_name = ""
        product_name_key = normalize_product_name_for_cleanup(row["product_name"])
        if product_name_key in GENERIC_PRODUCT_NAMES:
            raw_row = con.execute(
                """
                select raw_text as text
                from datasheet_text_cache
                where lower(rtrim(trim(datasheet_url), '/')) = ?
                union all
                select content as text
                from product_vector_index
                where lower(rtrim(trim(datasheet_url), '/')) = ?
                limit 1
                """,
                (normalized_url, normalized_url),
            ).fetchone()
            inferred_name = infer_product_name_from_url_or_text(
                url=row["datasheet_url"],
                supplier=row["supplier"],
                raw_text=raw_row["text"] if raw_row else "",
            )
            if inferred_name and normalize_product_name_for_cleanup(inferred_name) != product_name_key:
                repairs.append(
                    {
                        "action": "update_product_name",
                        "normalized_url": normalized_url,
                        "datasheet_url": row["datasheet_url"],
                        "supplier": row["supplier"] or "",
                        "expected_supplier": "",
                        "product_type": row["product_type"] or "",
                        "product_name": row["product_name"] or "",
                        "reasons": "generic_product_name",
                        "old_value": row["product_name"] or "",
                        "new_value": inferred_name,
                    }
                )

        new_type = infer_product_type_repair(
            url=row["datasheet_url"],
            supplier=row["supplier"],
            product_name=inferred_name or row["product_name"],
            product_type=row["product_type"],
        )
        if new_type:
            repairs.append(
                {
                    "action": "update_product_type",
                    "normalized_url": normalized_url,
                    "datasheet_url": row["datasheet_url"],
                    "supplier": row["supplier"] or "",
                    "expected_supplier": "",
                    "product_type": row["product_type"] or "",
                    "product_name": row["product_name"] or "",
                    "reasons": "high_confidence_product_type_rule",
                    "old_value": row["product_type"] or "",
                    "new_value": new_type,
                }
            )

    return repairs


def write_audit(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "action",
        "normalized_url",
        "datasheet_url",
        "supplier",
        "expected_supplier",
        "product_type",
        "product_name",
        "reasons",
        "tables",
        "old_value",
        "new_value",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def delete_urls(con: sqlite3.Connection, normalized_urls: list[str]) -> dict[str, int]:
    if not normalized_urls:
        return {}
    placeholders = ",".join("?" for _ in normalized_urls)
    params = tuple(normalized_urls)
    delete_tables = (
        ("product_vector_index", "datasheet_url"),
        ("datasheet_metadata", "datasheet_url"),
        ("datasheet_structured_specs", "datasheet_url"),
        ("datasheet_normalized_specs", "datasheet_url"),
        ("datasheet_text_cache", "datasheet_url"),
        ("datasheet_spec_overrides", "datasheet_url"),
        ("datasheet_spec_override_events", "datasheet_url"),
        ("datasheet_pdf_exports", "datasheet_url"),
    )
    counts: dict[str, int] = {}
    for table, column in delete_tables:
        before = con.total_changes
        con.execute(
            f"delete from {table} where lower(rtrim(trim({column}), '/')) in ({placeholders})",
            params,
        )
        counts[table] = con.total_changes - before
    return counts


def chunks(values: list[str], size: int = 500) -> list[list[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def apply_supplier_corrections(con: sqlite3.Connection, corrections: list[dict[str, str]]) -> dict[str, int]:
    counts = {"datasheet_metadata": 0, "product_vector_index": 0}
    for correction in corrections:
        url = correction["normalized_url"]
        old_supplier = correction["supplier"]
        new_supplier = correction["expected_supplier"]
        for table in counts:
            before = con.total_changes
            con.execute(
                f"""
                update {table}
                set supplier = ?
                where lower(rtrim(trim(datasheet_url), '/')) = ?
                  and lower(trim(coalesce(supplier, ''))) = lower(?)
                """,
                (new_supplier, url, old_supplier),
            )
            counts[table] += con.total_changes - before
    return counts


def apply_metadata_repairs(con: sqlite3.Connection, repairs: list[dict[str, str]]) -> dict[str, int]:
    counts = {"datasheet_metadata": 0, "product_vector_index": 0}
    source_kind_urls_by_value: dict[str, list[str]] = {}
    for repair in repairs:
        if repair.get("action") == "update_source_kind":
            source_kind_urls_by_value.setdefault(repair["new_value"], []).append(repair["normalized_url"])

    for new_value, urls in source_kind_urls_by_value.items():
        for batch in chunks(urls):
            placeholders = ",".join("?" for _ in batch)
            before = con.total_changes
            con.execute(
                f"""
                update datasheet_metadata
                set source_kind = ?
                where lower(rtrim(trim(datasheet_url), '/')) in ({placeholders})
                """,
                (new_value, *batch),
            )
            counts["datasheet_metadata"] += con.total_changes - before

    for repair in repairs:
        action = repair.get("action")
        url = repair["normalized_url"]
        if action == "update_source_kind":
            continue

        if action == "update_product_name":
            old_value = repair["old_value"]
            new_value = repair["new_value"]
            for table in counts:
                before = con.total_changes
                con.execute(
                    f"""
                    update {table}
                    set product_name = ?
                    where lower(rtrim(trim(datasheet_url), '/')) = ?
                      and lower(trim(coalesce(product_name, ''))) = lower(?)
                    """,
                    (new_value, url, old_value),
                )
                counts[table] += con.total_changes - before
            continue

        if action == "update_product_type":
            old_value = repair["old_value"]
            new_value = repair["new_value"]
            before = con.total_changes
            con.execute(
                """
                update datasheet_metadata
                set product_type = ?
                where lower(rtrim(trim(datasheet_url), '/')) = ?
                  and lower(trim(coalesce(product_type, ''))) = lower(?)
                """,
                (new_value, url, old_value),
            )
            counts["datasheet_metadata"] += con.total_changes - before

            old_label = f"device_label: {old_value} | {repair.get('supplier', '')}"
            new_label = f"device_label: {new_value} | {repair.get('supplier', '')}"
            old_line = f"product_type: {old_value}"
            new_line = f"product_type: {new_value}"
            before = con.total_changes
            con.execute(
                """
                update product_vector_index
                set product_type = ?,
                    content = case
                        when content is null then content
                        else replace(replace(content, ?, ?), ?, ?)
                    end
                where lower(rtrim(trim(datasheet_url), '/')) = ?
                  and lower(trim(coalesce(product_type, ''))) = lower(?)
                """,
                (new_value, old_label, new_label, old_line, new_line, url, old_value),
            )
            counts["product_vector_index"] += con.total_changes - before
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean mislabeled/non-datasheet catalog rows from SQLite DB.")
    parser.add_argument("--db", default="tbmt_hardware.db", help="SQLite database path.")
    parser.add_argument("--apply", action="store_true", help="Apply changes. Without this flag, only writes audit CSV.")
    parser.add_argument("--audit", default="tmp/datasheet_cleanup_audit.csv", help="Audit CSV path.")
    parser.add_argument("--backup-dir", default="tmp/db_backups", help="Backup directory used with --apply.")
    args = parser.parse_args()

    db_path = Path(args.db)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row

    non_datasheet_rows = find_non_datasheet_rows(con)
    supplier_corrections = find_supplier_corrections(con)
    metadata_repairs = find_metadata_repairs(con)
    audit_rows = [*non_datasheet_rows, *supplier_corrections, *metadata_repairs]
    write_audit(Path(args.audit), audit_rows)

    print(f"audit={Path(args.audit).resolve()}")
    print(f"non_datasheet_urls={len(non_datasheet_rows)}")
    print(f"supplier_corrections={len(supplier_corrections)}")
    print(f"metadata_repairs={len(metadata_repairs)}")

    if not args.apply:
        con.close()
        print("dry_run=true")
        return 0

    backup_path = backup_sqlite(db_path, Path(args.backup_dir))
    print(f"backup={backup_path.resolve()}")

    delete_set = sorted({row["normalized_url"] for row in non_datasheet_rows})
    with con:
        delete_counts = delete_urls(con, delete_set)
        update_counts = apply_supplier_corrections(con, supplier_corrections)
        repair_counts = apply_metadata_repairs(con, metadata_repairs)

    print(f"deleted={delete_counts}")
    print(f"updated={update_counts}")
    print(f"repaired={repair_counts}")
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
