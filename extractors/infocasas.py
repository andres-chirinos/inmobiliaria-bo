"""Extractor para InfoCasas Bolivia (https://www.infocasas.com.bo/).

Extrae el bloque JSON estructurado `__NEXT_DATA__` (`fetchResult.searchFast`)
de las páginas SSR `/alquiler`, `/anticretico`, `/alquiler-temporal` y `/venta`.
"""

from __future__ import annotations

import json
import logging
import re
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

BASE_URL = "https://www.infocasas.com.bo"

OPERATION_PATHS: dict[str, str] = {
    "alquiler": "alquiler",
    "anticretico": "anticretico",
    "alquiler_temporal": "alquiler-temporal",
    "venta": "venta",
}


def _first_loc_name(loc_dict: dict[str, Any], key: str) -> str | None:
    val = loc_dict.get(key)
    if isinstance(val, list) and val:
        first = val[0]
        if isinstance(first, dict):
            return first.get("name")
    elif isinstance(val, dict):
        return val.get("name")
    return None


def parse_item(
    item: dict[str, Any],
    default_operation: str,
    scraped_at: str,
    snapshot_date: str,
) -> dict[str, Any] | None:
    prop_id = item.get("id")
    if prop_id is None:
        return None

    price_obj = item.get("price") or {}
    hide_price = bool(item.get("hidePrice") or price_obj.get("hidePrice"))
    amount = None if hide_price else parse_float(price_obj.get("amount"))
    curr_raw = (price_obj.get("currency") or {}).get("name") or item.get("currency")
    currency = normalize_currency(curr_raw)
    price_usd = None if hide_price else parse_float(item.get("price_amount_usd"))

    locs = item.get("locations") or {}
    dept = _first_loc_name(locs, "state")
    muni = _first_loc_name(locs, "city") or _first_loc_name(locs, "locality")
    zone = _first_loc_name(locs, "neighbourhood") or _first_loc_name(locs, "zone")

    op_raw = (item.get("operation_type") or {}).get("name") or default_operation
    ptype_raw = (item.get("property_type") or {}).get("name")
    title = item.get("title")
    link = item.get("link") or f"/{prop_id}"
    url = link if str(link).startswith("http") else f"{BASE_URL}{link}"

    owner = item.get("owner") or {}
    agency = owner.get("name") if owner.get("type") == "inmobiliaria" else None

    raw = {
        "source": "infocasas",
        "source_id": str(prop_id),
        "url": url,
        "operation": normalize_operation(op_raw, title),
        "property_subtype_raw": ptype_raw,
        "title": title,
        "price": amount,
        "currency": currency,
        "price_usd": price_usd,
        "maintenance_fee": item.get("commonExpenses"),
        "department": dept,
        "municipality": muni,
        "zone": zone,
        "address": item.get("address") if item.get("showAddress") else None,
        "latitude": item.get("latitude"),
        "longitude": item.get("longitude"),
        "bedrooms": item.get("bedrooms") or item.get("rooms"),
        "bathrooms": item.get("bathrooms"),
        "parking_spaces": item.get("garage"),
        "area_built_m2": item.get("m2Built") or item.get("m2apto"),
        "area_land_m2": item.get("m2Terrain"),
        "area_m2": item.get("m2"),
        "agency_name": agency,
        "published_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
    }
    return finalize_record(raw, scraped_at, snapshot_date)


def _extract_next_data(html: str) -> dict[str, Any] | None:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    return json.loads(m.group(1))


def extract(
    operations: set[str] | None = None,
    max_pages: int | None = None,
    delay: float = 0.4,
) -> list[dict[str, Any]]:
    """Extrae propiedades de InfoCasas Bolivia."""
    session = build_session(timeout=35)
    scraped_at = utc_now_iso()
    snapshot_date = utc_today_str()

    target_ops = [
        op
        for op in ("alquiler", "anticretico", "alquiler_temporal", "venta")
        if not operations or op in operations
    ]
    all_records: list[dict[str, Any]] = []

    for op in target_ops:
        path = OPERATION_PATHS[op]
        page = 1
        last_page: int | None = max_pages

        while True:
            if last_page is not None and page > last_page:
                break
            url = f"{BASE_URL}/{path}" if page == 1 else f"{BASE_URL}/{path}/pagina{page}"
            try:
                resp = session.get(url)
                if resp.status_code == 404:
                    break
                resp.raise_for_status()
            except Exception as exc:
                logger.warning("infocasas %s p%d falló: %s", op, page, exc)
                break

            nd = _extract_next_data(resp.text)
            if not nd:
                logger.warning("infocasas %s p%d: sin __NEXT_DATA__", op, page)
                break

            sf = ((nd.get("props") or {}).get("pageProps") or {}).get("fetchResult", {}).get("searchFast") or {}
            pi = sf.get("paginatorInfo") or {}
            items = sf.get("data") or []

            if page == 1:
                total_pages = int(pi.get("lastPage") or 1)
                last_page = min(total_pages, max_pages) if max_pages is not None else total_pages
                logger.info("infocasas %s: total=%s, páginas=%d", op, pi.get("total"), last_page)

            if not items:
                break

            for item in items:
                rec = parse_item(item, op, scraped_at, snapshot_date)
                if rec:
                    all_records.append(rec)

            if not pi.get("hasMorePages"):
                break
            page += 1
            polite_sleep(delay)

    deduped = deduplicate_records(all_records)
    logger.info("infocasas total deduplicado: %d", len(deduped))
    return deduped


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = extract(operations={"alquiler", "anticretico"}, max_pages=2)
    print(f"Extraídos {len(rows)} registros de muestra de infocasas.com.bo")
