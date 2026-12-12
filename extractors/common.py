"""Esquema canónico, normalización boliviana y utilidades HTTP/IO para extractores."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import logging
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterable

import pyarrow as pa
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

# Bounding box geográfico de Bolivia (WGS84) con ligero margen fronterizo
BOLIVIA_LAT_MIN, BOLIVIA_LAT_MAX = -23.1, -9.5
BOLIVIA_LON_MIN, BOLIVIA_LON_MAX = -70.0, -57.0

CANONICAL_COLUMNS: list[str] = [
    "listing_uid",
    "source",
    "source_id",
    "url",
    "operation",
    "property_type",
    "property_subtype_raw",
    "title",
    "price",
    "currency",
    "price_bob",
    "price_usd",
    "exchange_rate_source",
    "maintenance_fee",
    "department_code",
    "department",
    "municipality",
    "zone",
    "address",
    "latitude",
    "longitude",
    "bedrooms",
    "bathrooms",
    "parking_spaces",
    "area_built_m2",
    "area_land_m2",
    "area_m2",
    "price_per_m2",
    "pets_allowed",
    "furnished",
    "agency_name",
    "published_at",
    "updated_at",
    "scraped_at",
    "snapshot_date",
]

ARROW_SCHEMA = pa.schema(
    [
        ("listing_uid", pa.string()),
        ("source", pa.string()),
        ("source_id", pa.string()),
        ("url", pa.string()),
        ("operation", pa.string()),
        ("property_type", pa.string()),
        ("property_subtype_raw", pa.string()),
        ("title", pa.string()),
        ("price", pa.float64()),
        ("currency", pa.string()),
        ("price_bob", pa.float64()),
        ("price_usd", pa.float64()),
        ("exchange_rate_source", pa.float64()),
        ("maintenance_fee", pa.float64()),
        ("department_code", pa.string()),
        ("department", pa.string()),
        ("municipality", pa.string()),
        ("zone", pa.string()),
        ("address", pa.string()),
        ("latitude", pa.float64()),
        ("longitude", pa.float64()),
        ("bedrooms", pa.int64()),
        ("bathrooms", pa.float64()),
        ("parking_spaces", pa.int64()),
        ("area_built_m2", pa.float64()),
        ("area_land_m2", pa.float64()),
        ("area_m2", pa.float64()),
        ("price_per_m2", pa.float64()),
        ("pets_allowed", pa.bool_()),
        ("furnished", pa.bool_()),
        ("agency_name", pa.string()),
        ("published_at", pa.string()),
        ("updated_at", pa.string()),
        ("scraped_at", pa.string()),
        ("snapshot_date", pa.string()),
    ]
)

HISTORY_COLUMNS: list[str] = [
    "snapshot_date",
    "listing_uid",
    "source",
    "operation",
    "property_type",
    "department_code",
    "price",
    "currency",
    "price_bob",
    "price_usd",
    "exchange_rate_source",
    "area_m2",
]

HISTORY_ARROW_SCHEMA = pa.schema(
    [
        ("snapshot_date", pa.string()),
        ("listing_uid", pa.string()),
        ("source", pa.string()),
        ("operation", pa.string()),
        ("property_type", pa.string()),
        ("department_code", pa.string()),
        ("price", pa.float64()),
        ("currency", pa.string()),
        ("price_bob", pa.float64()),
        ("price_usd", pa.float64()),
        ("exchange_rate_source", pa.float64()),
        ("area_m2", pa.float64()),
    ]
)

# Códigos oficiales INE DPA de los 9 departamentos de Bolivia
DEPARTMENTS: dict[str, tuple[str, str]] = {
    "chuquisaca": ("01", "Chuquisaca"),
    "sucre": ("01", "Chuquisaca"),
    "la paz": ("02", "La Paz"),
    "el alto": ("02", "La Paz"),
    "cochabamba": ("03", "Cochabamba"),
    "sacaba": ("03", "Cochabamba"),
    "quillacollo": ("03", "Cochabamba"),
    "tiquipaya": ("03", "Cochabamba"),
    "colcapirhua": ("03", "Cochabamba"),
    "vinto": ("03", "Cochabamba"),
    "oruro": ("04", "Oruro"),
    "potosi": ("05", "Potosí"),
    "tarija": ("06", "Tarija"),
    "yacuiba": ("06", "Tarija"),
    "santa cruz": ("07", "Santa Cruz"),
    "santa cruz de la sierra": ("07", "Santa Cruz"),
    "montero": ("07", "Santa Cruz"),
    "warnes": ("07", "Santa Cruz"),
    "la guardia": ("07", "Santa Cruz"),
    "cotoca": ("07", "Santa Cruz"),
    "porongo": ("07", "Santa Cruz"),
    "urubo": ("07", "Santa Cruz"),
    "beni": ("08", "Beni"),
    "trinidad": ("08", "Beni"),
    "riberalta": ("08", "Beni"),
    "pando": ("09", "Pando"),
    "cobija": ("09", "Pando"),
}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 "
        "ODKN-InmobiliariaBO/0.1 (+https://github.com/andres-chirinos/odkn)"
    ),
    "Accept-Language": "es-BO,es;q=0.9,en;q=0.5",
}


def utc_now_iso() -> str:
    """Devuelve timestamp UTC RFC 3339 sin microsegundos."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today_str() -> str:
    """Devuelve fecha UTC YYYY-MM-DD."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def build_session(timeout: int = 25, retries: int = 3) -> requests.Session:
    """Crea una sesión HTTP con reintentos exponenciales ante errores transitorios."""
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    retry = Retry(
        total=retries,
        connect=retries,
        read=retries,
        status=retries,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "HEAD"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.request = _wrap_timeout(session.request, timeout)  # type: ignore[method-assign]
    return session


def _wrap_timeout(func: Any, default_timeout: int) -> Any:
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", default_timeout)
        return func(*args, **kwargs)

    return wrapper


def polite_sleep(delay: float) -> None:
    if delay > 0:
        time.sleep(delay)


def fold_text(value: str | None) -> str:
    """Normaliza texto a minúsculas sin tildes ni espacios redundantes."""
    if not value:
        return ""
    norm = unicodedata.normalize("NFKD", str(value))
    ascii_only = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_only).strip().lower()


def clean_str(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def parse_float(value: Any) -> float | None:
    """Convierte números o cadenas con separadores de miles/decimales a float."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        val = float(value)
        return val if val == val else None  # excluye NaN
    raw = str(value).strip()
    if not raw:
        return None
    # Extrae bloque numérico
    m = re.search(r"-?\d[\d.,]*", raw)
    if not m:
        return None
    num = m.group(0)
    # Heurística de separadores:
    # - "1.555.000" -> puntos como miles
    # - "2,150,000" -> comas como miles
    # - "232.56" -> punto decimal
    # - "573,61" -> coma decimal
    # - "1.234,56" -> punto miles, coma decimal
    # - "1,234.56" -> coma miles, punto decimal
    if "." in num and "," in num:
        if num.rfind(",") > num.rfind("."):
            num = num.replace(".", "").replace(",", ".")
        else:
            num = num.replace(",", "")
    elif "." in num:
        parts = num.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) >= 1):
            num = num.replace(".", "")
    elif "," in num:
        parts = num.split(",")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) >= 1):
            num = num.replace(",", "")
        else:
            num = num.replace(",", ".")
    try:
        return float(num)
    except ValueError:
        return None


def parse_int(value: Any) -> int | None:
    val = parse_float(value)
    if val is None or val < 0:
        return None
    return int(round(val))


def parse_positive_float(value: Any) -> float | None:
    val = parse_float(value)
    if val is None or val <= 0:
        return None
    return round(val, 4)


def parse_coords(lat: Any, lon: Any) -> tuple[float | None, float | None]:
    """Valida coordenadas WGS84 dentro de la envolvente de Bolivia."""
    try:
        la = float(lat) if lat not in (None, "", 0, "0") else None
        lo = float(lon) if lon not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        return None, None
    if la is None or lo is None:
        return None, None
    if BOLIVIA_LAT_MIN <= la <= BOLIVIA_LAT_MAX and BOLIVIA_LON_MIN <= lo <= BOLIVIA_LON_MAX:
        return round(la, 6), round(lo, 6)
    return None, None


def normalize_currency(raw: str | None) -> str | None:
    if not raw:
        return None
    low = fold_text(raw)
    if any(tok in low for tok in ("bob", "bs", "boliviano")):
        return "BOB"
    if any(tok in low for tok in ("usd", "u$s", "$us", "us$", "dolar", "dollar")) or low == "$":
        return "USD"
    return None


def normalize_operation(raw: str | None, title: str | None = None) -> str:
    """Mapea texto de operación al vocabulario controlado ODKN."""
    text = fold_text(raw)
    t_title = fold_text(title)
    if "anticret" in text or "anticret" in t_title:
        return "anticretico"
    if "temporal" in text or "vacacional" in text:
        return "alquiler_temporal"
    if any(k in text for k in ("alquil", "renta", "arriend")):
        return "alquiler"
    if "preventa" in text or "pre-venta" in text or "pre venta" in text:
        return "preventa"
    if "venta" in text or "compr" in text:
        return "venta"
    # Respaldo por título si raw vino vacío
    if any(k in t_title for k in ("en alquiler", "alquiler", "en renta")):
        return "alquiler"
    if "en venta" in t_title or "preventa" in t_title:
        return "venta"
    return "otro"


def normalize_property_type(raw: str | None, title: str | None = None) -> str:
    """Mapea tipo de inmueble al vocabulario controlado ODKN."""
    for candidate in (fold_text(raw), fold_text(title)):
        if not candidate:
            continue
        if any(k in candidate for k in ("departamento", "depto", "dpto", "penthouse", "monoambiente", "garzonier", "loft", "duplex", "condo", "apartamento", "suite")):
            return "departamento"
        if any(k in candidate for k in ("terreno", "lote", "parcela", "hectarea", "agricola", "ganader")):
            return "terreno"
        if any(k in candidate for k in ("quinta", "finca", "hacienda", "casa de campo")):
            return "quinta"
        if "oficina" in candidate or "consultorio" in candidate:
            return "oficina"
        if any(k in candidate for k in ("local", "tienda", "comercial", "restaurante", "salon", "negocio")):
            return "local_comercial"
        if any(k in candidate for k in ("galpon", "bodega", "deposito", "industrial", "nave", "tinglado", "baulera")):
            return "galpon"
        if any(k in candidate for k in ("edificio", "hotel", "hostal", "proyecto", "multifamiliar")):
            return "edificio"
        if any(k in candidate for k in ("parqueo", "garaje", "estacionamiento", "cochera")):
            return "parqueo"
        if any(k in candidate for k in ("habitacion", "cuarto", "pieza")):
            return "habitacion"
        if any(k in candidate for k in ("casa", "chalet", "vivienda", "residencia", "condominio", "mansion")):
            return "casa"
    return "otro"


def normalize_department(
    *candidates: str | None,
) -> tuple[str | None, str | None]:
    """Resuelve (department_code, department) usando el catálogo INE DPA."""
    for cand in candidates:
        low = fold_text(cand)
        if not low:
            continue
        low = low.replace("_", " ").replace("-", " ")
        if low in DEPARTMENTS:
            return DEPARTMENTS[low]
        for key, pair in DEPARTMENTS.items():
            if re.search(rf"\b{re.escape(key)}\b", low):
                return pair
    return None, None


def detect_furnished(title: str | None, extra: str | None = None) -> bool | None:
    text = fold_text(f"{title or ''} {extra or ''}")
    if not text:
        return None
    if any(k in text for k in ("sin amoblar", "no amoblado", "no amueblado")):
        return False
    if any(k in text for k in ("amoblado", "amoblada", "amueblado", "amueblada", "semi amoblado")):
        return True
    return None


def normalize_date(raw: Any) -> str | None:
    if not raw:
        return None
    text = str(raw).strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    return m.group(1) if m else None


def finalize_record(raw: dict[str, Any], scraped_at: str, snapshot_date: str) -> dict[str, Any]:
    """Construye un registro canónico completo con derivaciones y limpieza."""
    source = str(raw["source"]).strip().lower()
    source_id = str(raw["source_id"]).strip()
    title = clean_str(raw.get("title"))
    operation = raw.get("operation") or normalize_operation(raw.get("operation_raw"), title)
    prop_subtype_raw = clean_str(raw.get("property_subtype_raw"))
    property_type = raw.get("property_type") or normalize_property_type(prop_subtype_raw, title)

    price = parse_positive_float(raw.get("price"))
    currency = normalize_currency(raw.get("currency")) if raw.get("currency") else None
    price_bob = parse_positive_float(raw.get("price_bob"))
    price_usd = parse_positive_float(raw.get("price_usd"))
    fx = parse_positive_float(raw.get("exchange_rate_source"))

    if price is not None and currency == "BOB" and price_bob is None:
        price_bob = price
    if price is not None and currency == "USD" and price_usd is None:
        price_usd = price
    if fx is None and price_bob and price_usd and price_usd > 0:
        ratio = price_bob / price_usd
        if 5.0 <= ratio <= 25.0:
            fx = round(ratio, 4)

    area_built = parse_positive_float(raw.get("area_built_m2"))
    area_land = parse_positive_float(raw.get("area_land_m2"))
    area_m2 = parse_positive_float(raw.get("area_m2"))
    if area_m2 is None:
        if property_type in ("terreno", "quinta"):
            area_m2 = area_land or area_built
        else:
            area_m2 = area_built or area_land

    price_per_m2 = None
    if price is not None and area_m2 is not None and area_m2 >= 5.0:
        price_per_m2 = round(price / area_m2, 2)

    dept_code, dept_name = normalize_department(
        raw.get("department"),
        raw.get("municipality"),
        raw.get("zone"),
        raw.get("address"),
    )
    lat, lon = parse_coords(raw.get("latitude"), raw.get("longitude"))

    pets = raw.get("pets_allowed")
    if not isinstance(pets, bool):
        pets = None

    furnished = raw.get("furnished")
    if not isinstance(furnished, bool):
        furnished = detect_furnished(title, raw.get("furnished_hint"))

    bedrooms = parse_int(raw.get("bedrooms"))
    if bedrooms is not None and bedrooms > 50:
        bedrooms = None
    bathrooms = parse_float(raw.get("bathrooms"))
    if bathrooms is not None and (bathrooms < 0 or bathrooms > 50):
        bathrooms = None
    parking = parse_int(raw.get("parking_spaces"))
    if parking is not None and parking > 100:
        parking = None

    return {
        "listing_uid": f"{source}:{source_id}",
        "source": source,
        "source_id": source_id,
        "url": clean_str(raw.get("url")),
        "operation": operation,
        "property_type": property_type,
        "property_subtype_raw": prop_subtype_raw,
        "title": title,
        "price": price,
        "currency": currency,
        "price_bob": price_bob,
        "price_usd": price_usd,
        "exchange_rate_source": fx,
        "maintenance_fee": parse_positive_float(raw.get("maintenance_fee")),
        "department_code": dept_code,
        "department": dept_name,
        "municipality": clean_str(raw.get("municipality")),
        "zone": clean_str(raw.get("zone")),
        "address": clean_str(raw.get("address")),
        "latitude": lat,
        "longitude": lon,
        "bedrooms": bedrooms,
        "bathrooms": bathrooms,
        "parking_spaces": parking,
        "area_built_m2": area_built,
        "area_land_m2": area_land,
        "area_m2": area_m2,
        "price_per_m2": price_per_m2,
        "pets_allowed": pets,
        "furnished": furnished,
        "agency_name": clean_str(raw.get("agency_name")),
        "published_at": normalize_date(raw.get("published_at")),
        "updated_at": normalize_date(raw.get("updated_at")),
        "scraped_at": scraped_at,
        "snapshot_date": snapshot_date,
    }


def deduplicate_records(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplica por listing_uid preservando el registro más completo/reciente."""
    by_uid: dict[str, dict[str, Any]] = {}
    for rec in records:
        uid = rec["listing_uid"]
        existing = by_uid.get(uid)
        if existing is None:
            by_uid[uid] = rec
            continue
        # Conserva el que tenga más campos no nulos
        if sum(v is not None for v in rec.values()) >= sum(v is not None for v in existing.values()):
            by_uid[uid] = rec
    return sorted(by_uid.values(), key=lambda r: (r["source"], r["source_id"]))


def write_csv(records: list[dict[str, Any]], path: Path, columns: list[str] = CANONICAL_COLUMNS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for rec in records:
            row = {}
            for col in columns:
                val = rec.get(col)
                if isinstance(val, bool):
                    row[col] = "true" if val else "false"
                elif val is None:
                    row[col] = ""
                else:
                    row[col] = val
            writer.writerow(row)


def write_parquet(
    records: list[dict[str, Any]],
    path: Path,
    schema: pa.Schema = ARROW_SCHEMA,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns_data: dict[str, list[Any]] = {field.name: [] for field in schema}
    for rec in records:
        for field in schema:
            columns_data[field.name].append(rec.get(field.name))
    table = pa.table(columns_data, schema=schema)
    pq.write_table(table, path, compression="zstd")


def read_parquet_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    table = pq.read_table(path)
    return table.to_pylist()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
