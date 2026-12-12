"""Extractor para Century 21 Bolivia (https://c21.com.bo/).

Utiliza el endpoint JSON nativo `/v/resultados/...?json=true` (100 ítems/página,
límite de 15 páginas por consulta) con particionado automático por operación,
departamento y tipo de propiedad para cubrir el catálogo completo sin navegador.
"""

from __future__ import annotations

import logging
import math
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

BASE_URL = "https://c21.com.bo"
MAX_C21_PAGES = 15
ITEMS_PER_PAGE = 100

C21_STATES = [
    "santa-cruz",
    "la-paz",
    "cochabamba",
    "beni",
    "chuquisaca",
    "tarija",
    "oruro",
    "potosi",
    "pando",
]

# Sub-particiones para shards que superan 1,500 registros (p. ej. Santa Cruz venta)
C21_TYPES = [
    "casa",
    "casa-en-condominio",
    "departamento",
    "departamento-en-condominio",
    "penthouse",
    "terreno",
    "lote-residencial",
    "terreno-comercial",
    "oficina",
    "local",
    "comercial",
    "bodega",
    "edificio",
    "quinta",
    "finca",
    "hotel",
    "loft",
    "condo",
    "chalet",
    "propiedad-de-desarrollo",
    "restaurante-bar",
]

OP_MAP = {
    "alquiler": "renta",
    "venta": "venta",
}


def _parse_total_hits(raw: Any) -> int:
    if raw is None:
        return 0
    digits = re.sub(r"[^\d]", "", str(raw))
    return int(digits) if digits else 0


def parse_item(item: dict[str, Any], scraped_at: str, snapshot_date: str) -> dict[str, Any] | None:
    prop_id = item.get("id") or item.get("idPropiedadesDB")
    if not prop_id:
        return None

    precios = item.get("precios") or {}
    contrato = precios.get("contrato") or {}
    vista = precios.get("vista") or {}

    price = parse_float(contrato.get("precio")) or parse_float(item.get("precio"))
    currency = normalize_currency(contrato.get("moneda") or item.get("moneda"))

    price_bob = None
    price_usd = None
    for block in (contrato, vista):
        b_price = parse_float(block.get("precio"))
        b_curr = normalize_currency(block.get("moneda"))
        if b_price and b_curr == "BOB":
            price_bob = b_price
        elif b_price and b_curr == "USD":
            price_usd = b_price

    if item.get("ocultarPrecioInternet"):
        price = None
        price_bob = None
        price_usd = None

    title = item.get("encabezado") or item.get("tipoPropiedadEnTipoOperacion")
    op_raw = item.get("tipoOperacion") or item.get("tipoOperacionTxt")
    url_path = item.get("urlCorrectaPropiedad") or f"/propiedad/{prop_id}"
    url = url_path if url_path.startswith("http") else f"{BASE_URL}{url_path}"

    pets_val = item.get("mascotas")
    pets_allowed = bool(pets_val) if isinstance(pets_val, bool) else None

    raw = {
        "source": "c21",
        "source_id": str(prop_id),
        "url": url,
        "operation": normalize_operation(op_raw, title),
        "property_subtype_raw": item.get("tipoPropiedad"),
        "title": title,
        "price": price,
        "currency": currency,
        "price_bob": price_bob,
        "price_usd": price_usd,
        "maintenance_fee": item.get("cuotaMantenimiento"),
        "department": item.get("estado"),
        "municipality": item.get("municipio"),
        "zone": item.get("colonia"),
        "address": None if item.get("ocultarCalleInternet") else item.get("calle"),
        "latitude": item.get("lat"),
        "longitude": item.get("lon"),
        "bedrooms": item.get("recamaras"),
        "bathrooms": item.get("banos"),
        "parking_spaces": item.get("estacionamientos"),
        "area_built_m2": item.get("m2C"),
        "area_land_m2": item.get("m2T"),
        "pets_allowed": pets_allowed,
        "agency_name": item.get("nombreAfiliado"),
        "published_at": item.get("fechaAlta"),
        "updated_at": item.get("fechaModificacion"),
    }
    return finalize_record(raw, scraped_at, snapshot_date)


def _fetch_shard(
    session: Any,
    path_prefix: str,
    scraped_at: str,
    snapshot_date: str,
    max_pages: int | None,
    delay: float,
) -> tuple[list[dict[str, Any]], int]:
    records: list[dict[str, Any]] = []
    first_url = f"{BASE_URL}/v/resultados/{path_prefix}?json=true"
    resp = session.get(first_url, headers={"Accept": "application/json"})
    if resp.status_code == 404:
        return [], 0
    resp.raise_for_status()
    data = resp.json()
    total_hits = _parse_total_hits(data.get("totalHits"))
    if total_hits == 0:
        return [], 0

    for item in data.get("results") or []:
        rec = parse_item(item, scraped_at, snapshot_date)
        if rec:
            records.append(rec)

    total_pages = min(MAX_C21_PAGES, math.ceil(total_hits / ITEMS_PER_PAGE))
    if max_pages is not None:
        total_pages = min(total_pages, max_pages)

    for page in range(2, total_pages + 1):
        polite_sleep(delay)
        page_url = f"{BASE_URL}/v/resultados/{path_prefix}/pagina_{page}?json=true"
        r = session.get(page_url, headers={"Accept": "application/json"})
        if r.status_code == 404:
            break
        r.raise_for_status()
        items = r.json().get("results") or []
        if not items:
            break
        for item in items:
            rec = parse_item(item, scraped_at, snapshot_date)
            if rec:
                records.append(rec)

    return records, total_hits


def extract(
    operations: set[str] | None = None,
    max_pages: int | None = None,
    delay: float = 0.25,
) -> list[dict[str, Any]]:
    """Extrae propiedades de Century 21 Bolivia."""
    session = build_session()
    scraped_at = utc_now_iso()
    snapshot_date = utc_today_str()

    # Selecciona operaciones C21 (anticrético suele listarse bajo renta o venta)
    c21_ops: list[str] = []
    if not operations:
        c21_ops = ["renta", "venta"]
    else:
        if operations & {"alquiler", "anticretico", "alquiler_temporal"}:
            c21_ops.append("renta")
        if operations & {"venta", "preventa"}:
            c21_ops.append("venta")

    all_records: list[dict[str, Any]] = []
    for c21_op in c21_ops:
        for state in C21_STATES:
            prefix = f"operacion_{c21_op}/en-pais_bolivia/en-estado_{state}"
            try:
                recs, hits = _fetch_shard(session, prefix, scraped_at, snapshot_date, max_pages, delay)
            except Exception as exc:
                logger.warning("c21 shard %s falló: %s", prefix, exc)
                continue
            all_records.extend(recs)
            logger.info("c21 %s: hits=%d extraídos=%d", prefix, hits, len(recs))

            # Si el shard excede el tope de 1,500 de C21 (p. ej. Santa Cruz venta), sub-particiona por tipo
            if hits > MAX_C21_PAGES * ITEMS_PER_PAGE and (max_pages is None or max_pages > 2):
                for ptype in C21_TYPES:
                    sub_prefix = f"{prefix}/tipo_{ptype}"
                    polite_sleep(delay)
                    try:
                        sub_recs, sub_hits = _fetch_shard(
                            session, sub_prefix, scraped_at, snapshot_date, max_pages, delay
                        )
                        if sub_recs:
                            all_records.extend(sub_recs)
                            logger.info("c21 sub-shard %s: hits=%d extraídos=%d", sub_prefix, sub_hits, len(sub_recs))
                    except Exception as exc:
                        logger.warning("c21 sub-shard %s falló: %s", sub_prefix, exc)
            polite_sleep(delay)

    deduped = deduplicate_records(all_records)
    if operations:
        deduped = [r for r in deduped if r["operation"] in operations]
    logger.info("c21 total deduplicado: %d", len(deduped))
    return deduped


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rows = extract(max_pages=1)
    print(f"Extraídos {len(rows)} registros de muestra de c21.com.bo")
