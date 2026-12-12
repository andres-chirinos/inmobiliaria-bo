"""Extractor para Bien Inmuebles Bolivia (https://www.bieninmuebles.com.bo/).

Combina el arreglo embebido `const points = [...]` (coordenadas exactas, precio,
título y URL de todas las propiedades por modalidad) con las tarjetas HTML de
`/busqueda-mapa?modalidad={1,2,3}&familia[0]=0&pagina=N` para zona y detalles.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from bs4 import BeautifulSoup

from .common import (
    build_session,
    deduplicate_records,
    finalize_record,
    normalize_currency,
    normalize_operation,
    parse_float,
    parse_int,
    polite_sleep,
    utc_now_iso,
    utc_today_str,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://www.bieninmuebles.com.bo"

MODALIDADES: dict[str, int] = {
    "venta": 1,
    "alquiler": 2,
    "anticretico": 3,
}


def _parse_price_text(price_text: str | None) -> tuple[float | None, str | None]:
    if not price_text:
        return None, None
    return parse_float(price_text), normalize_currency(price_text)


def _extract_points(html: str) -> list[dict[str, Any]]:
    m = re.search(r"const\s+points\s*=\s*(\[.*?\]);", html, re.S)
    if not m:
        return []
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return []


def _extract_card_details(html: str) -> tuple[dict[str, dict[str, Any]], int]:
    soup = BeautifulSoup(html, "html.parser")
    details: dict[str, dict[str, Any]] = {}

    for card in soup.select(".map-property-card"):
        link = card.find("a", href=re.compile(r"/inmueble/(\d+)$"))
        if not link:
            continue
        m_id = re.search(r"/inmueble/(\d+)$", str(link.get("href", "")))
        if not m_id:
            continue
        pid = m_id.group(1)

        text = card.get_text(" ", strip=True)
        zone = None
        dept = None
        h4 = card.find("h4")
        if h4:
            p_loc = h4.find_next_sibling("p")
            if p_loc:
                loc = p_loc.get_text(" ", strip=True)
                if "," in loc:
                    parts = [x.strip() for x in loc.split(",")]
                    zone = parts[0] or None
                    dept = parts[-1] or None
                else:
                    dept = loc or None

        m_bed = re.search(r"(\d+)\s*(?:Hab|Dorm)", text, re.I)
        m_bath = re.search(r"(\d+(?:[.,]\d+)?)\s*Baño", text, re.I)
        m_area = re.search(r"(\d[\d.,]*)\s*m²", text, re.I)
        details[pid] = {
            "zone": zone,
            "department": dept,
            "bedrooms": parse_int(m_bed.group(1)) if m_bed else None,
            "bathrooms": parse_float(m_bath.group(1)) if m_bath else None,
            "area_m2": parse_float(m_area.group(1)) if m_area else None,
        }

    pags = [int(x) for x in re.findall(r"pagina=(\d+)", html)]
    max_pag = max(pags) if pags else 1
    return details, max_pag


def extract(
    operations: set[str] | None = None,
    max_pages: int | None = None,
    delay: float = 0.25,
) -> list[dict[str, Any]]:
    """Extrae propiedades de Bien Inmuebles Bolivia."""
    session = build_session()
    scraped_at = utc_now_iso()
    snapshot_date = utc_today_str()

    target_ops = [op for op in ("alquiler", "anticretico", "venta") if not operations or op in operations]
    all_records: list[dict[str, Any]] = []

    for op in target_ops:
        mod = MODALIDADES[op]
        url_p1 = f"{BASE_URL}/busqueda-mapa?modalidad={mod}&familia%5B0%5D=0&pagina=1"
        try:
            resp = session.get(url_p1)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("bieninmuebles %s p1 falló: %s", op, exc)
            continue

        points = _extract_points(resp.text)
        card_details, max_pag = _extract_card_details(resp.text)
        if max_pages is not None:
            max_pag = min(max_pag, max_pages)

        for page in range(2, max_pag + 1):
            polite_sleep(delay)
            try:
                r = session.get(f"{BASE_URL}/busqueda-mapa?modalidad={mod}&familia%5B0%5D=0&pagina={page}")
                r.raise_for_status()
                more, _ = _extract_card_details(r.text)
                card_details.update(more)
            except Exception as exc:
                logger.warning("bieninmuebles %s p%d falló: %s", op, page, exc)
                break

        logger.info("bieninmuebles %s: points=%d cards=%d", op, len(points), len(card_details))
        for pt in points:
            url = str(pt.get("url") or "").strip()
            m_id = re.search(r"/inmueble/(\d+)", url)
            if not m_id:
                continue
            pid = m_id.group(1)
            price, currency = _parse_price_text(pt.get("price"))
            extra = card_details.get(pid, {})
            title = pt.get("title")
            raw = {
                "source": "bieninmuebles",
                "source_id": pid,
                "url": url,
                "operation": normalize_operation(pt.get("type") or op, title),
                "title": title,
                "price": price,
                "currency": currency,
                "department": extra.get("department") or "Santa Cruz",
                "zone": extra.get("zone"),
                "latitude": pt.get("lat"),
                "longitude": pt.get("lng"),
                "bedrooms": extra.get("bedrooms"),
                "bathrooms": extra.get("bathrooms"),
                "area_m2": extra.get("area_m2"),
                "agency_name": "Bien Inmuebles",
            }
            all_records.append(finalize_record(raw, scraped_at, snapshot_date))

        polite_sleep(delay)

    deduped = deduplicate_records(all_records)
    logger.info("bieninmuebles total deduplicado: %d", len(deduped))
    return deduped


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = extract()
    print(f"Extraídos {len(rows)} registros de bieninmuebles.com.bo")
