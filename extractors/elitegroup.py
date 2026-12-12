"""Extractor para Elite Group Bolivia (https://elitegroup.com.bo/).

Consulta la API REST nativa de WordPress/Houzez (`/wp-json/wp/v2/properties`
y sus taxonomías `property_status`, `property_type`, `property_city`, `property_area`).
"""

from __future__ import annotations

import html as html_mod
import logging
from typing import Any

from .common import (
    build_session,
    deduplicate_records,
    finalize_record,
    normalize_currency,
    normalize_operation,
    parse_float,
    polite_sleep,
    utc_now_iso,
    utc_today_str,
)

logger = logging.getLogger(__name__)

API_BASE = "https://elitegroup.com.bo/wp-json/wp/v2"


def _fetch_taxonomy(session: Any, taxonomy: str) -> dict[int, str]:
    mapping: dict[int, str] = {}
    page = 1
    while True:
        r = session.get(f"{API_BASE}/{taxonomy}?per_page=100&page={page}", headers={"Accept": "application/json"})
        if r.status_code in (400, 404):
            break
        r.raise_for_status()
        items = r.json()
        if not items:
            break
        for it in items:
            mapping[int(it["id"])] = html_mod.unescape(str(it.get("name", ""))).strip()
        total_pages = int(r.headers.get("X-WP-TotalPages") or 1)
        if page >= total_pages:
            break
        page += 1
    return mapping


def _meta_first(meta: dict[str, Any], key: str) -> Any:
    val = meta.get(key)
    if isinstance(val, list):
        return val[0] if val else None
    return val


def parse_item(
    item: dict[str, Any],
    tax: dict[str, dict[int, str]],
    scraped_at: str,
    snapshot_date: str,
) -> dict[str, Any] | None:
    prop_id = item.get("id")
    if prop_id is None:
        return None

    statuses = [tax["status"].get(int(i), "") for i in (item.get("property_status") or [])]
    # Omite propiedades ya cerradas/vendidas
    if any("vendido" in s.lower() or "cerrado" in s.lower() for s in statuses):
        return None

    types = [tax["type"].get(int(i), "") for i in (item.get("property_type") or [])]
    cities = [tax["city"].get(int(i), "") for i in (item.get("property_city") or [])]
    areas = [tax["area"].get(int(i), "") for i in (item.get("property_area") or [])]

    title_raw = (item.get("title") or {}).get("rendered") or ""
    title = html_mod.unescape(title_raw).strip()

    meta = item.get("property_meta") or {}
    price = parse_float(_meta_first(meta, "fave_property_price"))
    currency = normalize_currency(_meta_first(meta, "fave_currency"))

    # Coordenadas Houzez suelen venir en fave_property_location como "lat,lon,zoom"
    lat, lon = None, None
    loc_str = _meta_first(meta, "fave_property_location")
    if isinstance(loc_str, str) and "," in loc_str:
        parts = [p.strip() for p in loc_str.split(",")]
        if len(parts) >= 2:
            lat, lon = parts[0], parts[1]

    op_raw = next((s for s in statuses if s), None)
    raw = {
        "source": "elitegroup",
        "source_id": str(prop_id),
        "url": item.get("link"),
        "operation": normalize_operation(op_raw, title),
        "property_subtype_raw": next((t for t in types if t), None),
        "title": title,
        "price": price,
        "currency": currency,
        "department": next((c for c in cities if c), None),
        "municipality": next((c for c in cities if c), None),
        "zone": next((a for a in areas if a), None),
        "address": _meta_first(meta, "fave_property_map_address") or _meta_first(meta, "fave_property_address"),
        "latitude": lat,
        "longitude": lon,
        "bedrooms": _meta_first(meta, "fave_property_bedrooms"),
        "bathrooms": _meta_first(meta, "fave_property_bathrooms"),
        "parking_spaces": _meta_first(meta, "fave_property_garage"),
        "area_built_m2": _meta_first(meta, "fave_property_size"),
        "area_land_m2": _meta_first(meta, "fave_property_land"),
        "agency_name": "Elite Group Bolivia",
        "published_at": item.get("date_gmt") or item.get("date"),
        "updated_at": item.get("modified_gmt") or item.get("modified"),
    }
    return finalize_record(raw, scraped_at, snapshot_date)


def extract(
    operations: set[str] | None = None,
    max_pages: int | None = None,
    delay: float = 0.2,
) -> list[dict[str, Any]]:
    """Extrae propiedades activas de Elite Group Bolivia vía WP REST API."""
    session = build_session()
    scraped_at = utc_now_iso()
    snapshot_date = utc_today_str()

    tax = {
        "status": _fetch_taxonomy(session, "property_status"),
        "type": _fetch_taxonomy(session, "property_type"),
        "city": _fetch_taxonomy(session, "property_city"),
        "area": _fetch_taxonomy(session, "property_area"),
    }

    all_records: list[dict[str, Any]] = []
    page = 1
    while True:
        if max_pages is not None and page > max_pages:
            break
        r = session.get(f"{API_BASE}/properties?per_page=100&page={page}", headers={"Accept": "application/json"})
        if r.status_code in (400, 404):
            break
        r.raise_for_status()
        items = r.json()
        if not items:
            break
        for it in items:
            rec = parse_item(it, tax, scraped_at, snapshot_date)
            if rec:
                all_records.append(rec)
        total_pages = int(r.headers.get("X-WP-TotalPages") or 1)
        if page >= total_pages:
            break
        page += 1
        polite_sleep(delay)

    deduped = deduplicate_records(all_records)
    if operations:
        deduped = [r for r in deduped if r["operation"] in operations]
    logger.info("elitegroup total deduplicado: %d", len(deduped))
    return deduped


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = extract()
    print(f"Extraídos {len(rows)} registros de elitegroup.com.bo")
