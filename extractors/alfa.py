"""Extractor para ALFA Inmobiliaria Bolivia (https://alfa.bo/).

Parsea el catálogo SSR de `/propiedades?tipo_operacion_id={1,2,3}&page=N`
(12 tarjetas por página) sin necesidad de navegador headless.
"""

from __future__ import annotations

import logging
import math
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

BASE_URL = "https://alfa.bo"
ITEMS_PER_PAGE = 12

OPERATION_IDS: dict[str, int] = {
    "venta": 1,
    "alquiler": 2,
    "anticretico": 3,
}

SLUG_TYPE_PREFIXES = (
    ("local-comercial", "Local Comercial"),
    ("galpon-industrial", "Galpón o Industrial"),
    ("departamento", "Departamento"),
    ("monoambiente", "Monoambiente"),
    ("garzonier", "Garzonier"),
    ("penthouse", "Penthouse"),
    ("casa", "Casa"),
    ("terreno", "Terreno"),
    ("lote", "Lote"),
    ("oficina", "Oficina"),
    ("local", "Local Comercial"),
    ("galpon", "Galpón"),
    ("edificio", "Edificio"),
    ("quinta", "Quinta"),
    ("garaje", "Garaje"),
    ("habitacion", "Habitación"),
)


def _subtype_from_slug(slug: str) -> str | None:
    low = slug.lower()
    for prefix, label in SLUG_TYPE_PREFIXES:
        if low.startswith(prefix + "-") or low == prefix:
            return label
    return None


def parse_listing_page(
    html: str,
    default_operation: str,
    scraped_at: str,
    snapshot_date: str,
) -> tuple[list[dict[str, Any]], int | None]:
    """Parsea una página de resultados HTML de alfa.bo y devuelve (registros, total_estimado)."""
    soup = BeautifulSoup(html, "html.parser")

    total_count: int | None = None
    m_tot = re.search(r"(\d[\d.,]*)\s*propiedades", soup.get_text(" ", strip=True), re.I)
    if m_tot:
        digits = re.sub(r"[^\d]", "", m_tot.group(1))
        if digits:
            total_count = int(digits)

    records: list[dict[str, Any]] = []
    for art in soup.find_all("article"):
        fav_btn = art.find("button", attrs={"data-fav-btn": True})
        link_el = art.find("a", href=re.compile(r"^/propiedades/"))
        if not link_el:
            continue
        href = str(link_el.get("href", "")).strip()
        if href == "/propiedades/mapa":
            continue
        slug = (
            str(fav_btn.get("data-slug", "")).strip()
            if fav_btn and fav_btn.get("data-slug")
            else href.rstrip("/").split("/")[-1]
        )
        if not slug:
            continue

        # Título
        h3 = art.find("h3")
        title = (
            h3.get_text(" ", strip=True)
            if h3
            else (str(fav_btn.get("data-title", "")).strip() if fav_btn else None)
        )

        # Operación desde insignia superior izquierda
        op_raw = default_operation
        for sp in art.find_all("span"):
            txt = sp.get_text(strip=True)
            if txt.lower() in ("venta", "alquiler", "anticrético", "anticretico"):
                op_raw = txt
                break

        # Moneda y precio
        currency_raw = None
        price_raw = fav_btn.get("data-price") if fav_btn else None
        for sp in art.find_all("span"):
            txt = sp.get_text(strip=True)
            if txt in ("Bs", "Bs.", "BOB", "$", "USD", "$us", "U$S"):
                currency_raw = txt
                nxt = sp.find_next_sibling("span")
                if nxt and not price_raw:
                    price_raw = nxt.get_text(strip=True)
                elif nxt:
                    price_raw = nxt.get_text(strip=True)
                break

        # Ubicación ("Municipio, Departamento")
        municipality = None
        department = None
        p_loc = art.find("p")
        if p_loc:
            loc_txt = p_loc.get_text(" ", strip=True)
            if "," in loc_txt:
                parts = [p.strip() for p in loc_txt.split(",")]
                municipality = parts[0] or None
                department = parts[-1] or None
            else:
                department = loc_txt or None

        # Atributos ("6 hab · 3 baños · 250.00 m²")
        card_text = art.get_text(" ", strip=True)
        m_bed = re.search(r"(\d+)\s*hab\b", card_text, re.I)
        m_bath = re.search(r"(\d+(?:[.,]\d+)?)\s*bañ", card_text, re.I)
        m_area = re.search(r"(\d[\d.,]*)\s*m²", card_text, re.I)
        pets_allowed = True if art.find(attrs={"title": re.compile(r"mascota", re.I)}) else None

        raw = {
            "source": "alfa",
            "source_id": slug,
            "url": f"{BASE_URL}{href}",
            "operation": normalize_operation(op_raw, title),
            "property_subtype_raw": _subtype_from_slug(slug),
            "title": title,
            "price": parse_float(price_raw),
            "currency": normalize_currency(currency_raw),
            "department": department,
            "municipality": municipality,
            "bedrooms": parse_int(m_bed.group(1)) if m_bed else None,
            "bathrooms": parse_float(m_bath.group(1)) if m_bath else None,
            "area_m2": parse_float(m_area.group(1)) if m_area else None,
            "pets_allowed": pets_allowed,
            "agency_name": "ALFA Inmobiliaria",
        }
        records.append(finalize_record(raw, scraped_at, snapshot_date))

    return records, total_count


def extract(
    operations: set[str] | None = None,
    max_pages: int | None = None,
    delay: float = 0.25,
) -> list[dict[str, Any]]:
    """Extrae propiedades de ALFA Inmobiliaria Bolivia."""
    session = build_session()
    scraped_at = utc_now_iso()
    snapshot_date = utc_today_str()

    target_ops = [op for op in ("alquiler", "anticretico", "venta") if not operations or op in operations]
    all_records: list[dict[str, Any]] = []

    for op in target_ops:
        op_id = OPERATION_IDS[op]
        seen_op_ids: set[str] = set()
        page = 1
        max_for_op: int | None = max_pages

        while True:
            if max_for_op is not None and page > max_for_op:
                break
            url = f"{BASE_URL}/propiedades?tipo_operacion_id={op_id}&page={page}"
            try:
                resp = session.get(url)
                if resp.status_code == 404:
                    break
                resp.raise_for_status()
                resp.encoding = "utf-8"
            except Exception as exc:
                logger.warning("alfa %s p%d falló: %s", op, page, exc)
                break

            page_recs, total_count = parse_listing_page(resp.text, op, scraped_at, snapshot_date)
            if page == 1 and total_count:
                est_pages = max(1, math.ceil(total_count / ITEMS_PER_PAGE))
                max_for_op = min(est_pages, max_pages) if max_pages is not None else est_pages
                logger.info("alfa %s: total=%d (~%d páginas)", op, total_count, est_pages)

            if not page_recs:
                break

            new_ids = [r["source_id"] for r in page_recs if r["source_id"] not in seen_op_ids]
            if not new_ids:
                break
            seen_op_ids.update(new_ids)
            all_records.extend(page_recs)

            page += 1
            polite_sleep(delay)

        logger.info("alfa %s extraídos únicos: %d", op, len(seen_op_ids))

    deduped = deduplicate_records(all_records)
    logger.info("alfa total deduplicado: %d", len(deduped))
    return deduped


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = extract(operations={"alquiler", "anticretico"}, max_pages=2)
    print(f"Extraídos {len(rows)} registros de muestra de alfa.bo")
