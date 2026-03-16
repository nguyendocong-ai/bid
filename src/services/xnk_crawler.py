from __future__ import annotations

import datetime as dt
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


COMTRADE_API_BASE_URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"
COMTRADE_SUBSCRIPTION_KEY_HEADER = "Ocp-Apim-Subscription-Key"


def crawl_un_comtrade(
    *,
    api_key: str,
    period: int,
    output_path: str,
    reporter_code: str = "704",
    flow_code: str = "M",
    partner_code: str = "0",
    cmd_code: str = "AG6",
    max_records: int = 2500,
    timeout_seconds: int = 45,
    max_pages: int = 20,
    include_desc: bool = True,
) -> dict:
    normalized_key = (api_key or "").strip()
    if not normalized_key:
        raise ValueError(
            "Missing UN Comtrade API key. Set --xnk-api-key or TBMT_XNK_COMTRADE_API_KEY."
        )

    period_value = int(period)
    page_size = max(1, int(max_records))
    page_limit = max(1, int(max_pages))

    headers = {
        "User-Agent": "tbmt-hardware-crawler/0.1",
        COMTRADE_SUBSCRIPTION_KEY_HEADER: normalized_key,
    }
    dataset: list[dict] = []
    pages_fetched = 0
    offset = 0
    last_payload: dict | list | None = None

    while pages_fetched < page_limit:
        query = urllib.parse.urlencode(
            {
                "reporterCode": reporter_code,
                "period": str(period_value),
                "flowCode": flow_code,
                "partnerCode": partner_code,
                "cmdCode": cmd_code,
                "format": "json",
                "includeDesc": "true" if include_desc else "false",
                "maxRecords": str(page_size),
                "offset": str(offset),
            }
        )
        url = f"{COMTRADE_API_BASE_URL}?{query}"
        payload = _fetch_json(url=url, headers=headers, timeout_seconds=timeout_seconds)
        last_payload = payload
        _raise_if_api_error_payload(payload)

        rows = _extract_dataset(payload)
        if not rows:
            break
        dataset.extend(rows)
        pages_fetched += 1
        if len(rows) < page_size:
            break
        offset += len(rows)

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = {
        "source": "UN Comtrade API",
        "api_base_url": COMTRADE_API_BASE_URL,
        "fetched_at": dt.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "request": {
            "reporterCode": reporter_code,
            "period": period_value,
            "flowCode": flow_code,
            "partnerCode": partner_code,
            "cmdCode": cmd_code,
            "includeDesc": bool(include_desc),
            "maxRecords": page_size,
            "maxPages": page_limit,
        },
        "pages_fetched": pages_fetched,
        "dataset": dataset,
    }
    target.write_text(json.dumps(content, ensure_ascii=True, indent=2), encoding="utf-8")

    return {
        "source": "UN Comtrade API",
        "output_path": str(target),
        "period": period_value,
        "pages_fetched": pages_fetched,
        "total_records": len(dataset),
        "max_records_per_page": page_size,
        "max_pages": page_limit,
        "include_desc": bool(include_desc),
        "last_payload_keys": sorted(last_payload.keys()) if isinstance(last_payload, dict) else [],
        "last_payload_count": _extract_payload_count(last_payload),
        "last_payload_error": _extract_payload_error(last_payload),
    }


def _fetch_json(*, url: str, headers: dict[str, str], timeout_seconds: int) -> dict | list:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=max(5, int(timeout_seconds))) as response:
            payload = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        message = f"Comtrade request failed with HTTP {exc.code}"
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                detail = (parsed.get("message") or "").strip()
                if detail:
                    message = f"{message}: {detail}"
        except json.JSONDecodeError:
            pass
        raise RuntimeError(message) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Comtrade request failed: {exc.reason}") from exc

    try:
        parsed_payload = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Comtrade response is not valid JSON.") from exc
    if not isinstance(parsed_payload, (dict, list)):
        raise RuntimeError("Comtrade response has unsupported JSON shape.")
    return parsed_payload


def _extract_dataset(payload: dict | list) -> list[dict]:
    if isinstance(payload, dict):
        for key in ("dataset", "data", "results", "items"):
            rows = payload.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
        return []
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    return []


def _raise_if_api_error_payload(payload: dict | list) -> None:
    if not isinstance(payload, dict):
        return
    status_code = payload.get("statusCode")
    message = payload.get("message")
    if isinstance(status_code, int) and status_code >= 400:
        detail = str(message or "Unknown API error").strip()
        raise RuntimeError(f"Comtrade API returned statusCode={status_code}: {detail}")
    error = payload.get("error")
    if not error:
        return
    if isinstance(error, str):
        detail = error.strip()
        if detail:
            raise RuntimeError(f"Comtrade API returned error: {detail}")
        return
    if isinstance(error, dict):
        nested_status_code = error.get("statusCode")
        nested_message = str(error.get("message") or error.get("detail") or "").strip()
        if isinstance(nested_status_code, int) and nested_status_code >= 400:
            raise RuntimeError(
                "Comtrade API returned error statusCode="
                f"{nested_status_code}: {nested_message or 'Unknown API error'}"
            )
        if nested_message:
            raise RuntimeError(f"Comtrade API returned error: {nested_message}")
        compact_error = json.dumps(error, ensure_ascii=True).strip()
        if compact_error and compact_error not in {"{}", "null"}:
            raise RuntimeError(f"Comtrade API returned error payload: {compact_error}")
        return
    compact_error = str(error).strip()
    if compact_error and compact_error.lower() not in {"none", "null", "false", "0", "[]", "{}"}:
        raise RuntimeError(f"Comtrade API returned error payload: {compact_error}")


def _extract_payload_count(payload: dict | list | None) -> int | None:
    if not isinstance(payload, dict):
        return None
    value = payload.get("count")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit():
            return int(stripped)
    return None


def _extract_payload_error(payload: dict | list | None):
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if not error:
        return ""
    if isinstance(error, str):
        return error.strip()
    if isinstance(error, (dict, list)):
        return json.dumps(error, ensure_ascii=True)
    return str(error).strip()
