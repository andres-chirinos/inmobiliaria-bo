"""Extractor para RE/MAX Bolivia (https://remax.bo/).

Utiliza el protocolo JSON nativo de Laravel Inertia (`X-Inertia: true`,
`X-Inertia-Partial-Data: listingsData`) sobre `/search/{alquiler,anticretico,venta}`
sin necesidad de navegador. Incluye tipo de cambio de mercado reportado por el portal.
"""

from __future__ import annotations

import html as html_mod
import json
import logging
import re
from typing import Any

from .common import (
    build_session,
    deduplicate_records,
    finalize_record,
    normalize_operation,
    parse_float,
    polite_sleep,
    utc_now_iso,
    utc_today_str,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://remax.bo"

# currency_id en RE/MAX Bolivia: 1 = BOB, 2 = USD
CURRENCY_ID_MAP = {
    1: "BOB",
    2: "USD",
}


def parse_item(
    item: dict[str, Any],
    default_operation: str,
    scraped_at: str,
    snapshot_date: str,
) -> dict[str, Any] | None:
    listing_id = item.get("id")
    if listing_id is None:
        return None

    slug = item.get("slug") or str(listing_id)
    info = item.get("listing_information") or {}
    subtype = (info.get("subtype_property") or {}).get("name")
    tx = (item.get("transaction_type") or {}).get("name") or default_operation

    loc = item.get("location") or {}
    city = loc.get("city") or {}
    province = city.get("province") or {}
    state = province.get("state") or {}
    zone = loc.get("zone") or {}

    price_obj = item.get("price") or {}
    amount = None if item.get("hidden_price") else parse_float(price_obj.get("amount"))
    price_usd = None if item.get("hidden_price") else parse_float(price_obj.get("price_in_dollars"))
    fx = parse_float(price_obj.get("exchange_rate_amount"))
    if fx is None and isinstance(price_obj.get("exchange_rate"), dict):
        fx = parse_float(price_obj["exchange_rate"].get("amount"))

    curr_id = price_obj.get("currency_id")
    currency = CURRENCY_ID_MAP.get(curr_id)
    if currency is None and amount and price_usd:
        currency = "USD" if abs(amount - price_usd) < 1.0 else "BOB"

    price_bob = None
    if amount is not None and currency == "BOB":
        price_bob = amount
    elif price_usd is not None and fx is not None:
        price_bob = round(price_usd * fx, 2)

    # Título legible a partir del slug o metadatos (RE/MAX usa slug descriptivo)
    title_parts = [subtype or "Inmueble", f"en {tx}"]
    if zone.get("name"):
        title_parts.append(f"- {zone['name']}")
    elif city.get("name"):
        title_parts.append(f"- {city['name']}")
    title = " ".join(title_parts)

    url = f"{BASE_URL}/propiedad/{slug}" if not str(slug).startswith("http") else str(slug)

    raw = {
        "source": "remax",
        "source_id": str(item.get("MLSID") or listing_id),
        "url": url,
        "operation": normalize_operation(tx, slug),
        "property_subtype_raw": subtype,
        "title": title,
        "price": amount,
        "currency": currency,
        "price_bob": price_bob,
        "price_usd": price_usd,
        "exchange_rate_source": fx,
        "department": state.get("name"),
        "municipality": city.get("name") or province.get("name"),
        "zone": zone.get("name"),
        "address": loc.get("first_address"),
        "latitude": loc.get("latitude"),
        "longitude": loc.get("longitude"),
        "bedrooms": info.get("number_bedrooms"),
        "bathrooms": info.get("number_bathrooms"),
        "area_built_m2": info.get("construction_area_m"),
        "area_land_m2": info.get("land_m2"),
        "agency_name": "RE/MAX Bolivia",
        "published_at": item.get("date_of_listing"),
        "updated_at": price_obj.get("updated_at"),
    }
    return finalize_record(raw, scraped_at, snapshot_date)


def _extract_inertia_page(html: str) -> dict[str, Any] | None:
    m = re.search(r'data-page="([^"]+)"', html)
    if not m:
        return None
    return json.loads(html_mod.unescape(m.group(1)))


def extract(
    operations: set[str] | None = None,
    max_pages: int | None = None,
    delay: float = 0.25,
) -> list[dict[str, Any]]:
    """Extrae propiedades de RE/MAX Bolivia usando Inertia partial JSON."""
    session = build_session()
    scraped_at = utc_now_iso()
    snapshot_date = utc_today_str()

    target_ops = [op for op in ("alquiler", "anticretico", "venta") if not operations or op in operations]
    all_records: list[dict[str, Any]] = []

    for op in target_ops:
        first_url = f"{BASE_URL}/search/{op}"
        try:
            resp = session.get(first_url)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("remax %s p1 falló: %s", op, exc)
            continue

        payload = _extract_inertia_page(resp.text)
        if not payload:
            logger.warning("remax %s: no se encontró data-page Inertia", op)
            continue

        version = payload.get("version", "")
        component = payload.get("component", "Busqueda/Index")
        ld = (payload.get("props") or {}).get("listingsData") or {}
        last_page = int(ld.get("last_page") or 1)
        if max_pages is not None:
            last_page = min(last_page, max_pages)

        logger.info("remax %s: total=%s, páginas=%d", op, ld.get("total"), last_page)
        for item in ld.get("data") or []:
            rec = parse_item(item, op, scraped_at, snapshot_date)
            if rec:
                all_records.append(rec)

        inertia_headers = {
            "X-Inertia": "true",
            "X-Inertia-Version": version,
            "X-Inertia-Partial-Component": component,
            "X-Inertia-Partial-Data": "listingsData",
            "Accept": "application/json",
            "Referer": first_url,
        }

        for page in range(2, last_page + 1):
            polite_sleep(delay)
            try:
                r = session.get(f"{first_url}?page={page}", headers=inertia_headers)
                if r.status_code == 409:
                    # Cambio de versión de assets Inertia: refresca versión
                    refreshed = session.get(f"{first_url}?page={page}")
                    refreshed.raise_for_status()
                    p_new = _extract_inertia_page(refreshed.text)
                    if not p_new:
                        break
                    inertia_headers["X-Inertia-Version"] = p_new.get("version", "")
                    items = ((p_new.get("props") or {}).get("listingsData") or {}).get("data") or []
                else:
                    r.raise_for_status()
                    items = ((r.json().get("props") or {}).get("listingsData") or {}).get("data") or []
            except Exception as exc:
                logger.warning("remax %s p%d falló: %s", op, page, exc)
                break

            if not items:
                break
            for item in items:
                rec = parse_item(item, op, scraped_at, snapshot_date)
                if rec:
                    all_records.append(rec)

    deduped = deduplicate_records(all_records)
    logger.info("remax total deduplicado: %d", len(deduped))
    return deduped


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = extract(operations={"alquiler", "anticretico"}, max_pages=2)
    print(f"Extraídos {len(rows)} registros de muestra de remax.bo")
