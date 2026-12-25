"""Read-only sync script for the editorial real estate supply & demand explorer.

Reads:
- `data/listings.parquet`
- `data/price_history.parquet`
- `data/renapsi_empresas.parquet`
- `data/renapsi_agentes_vinculados.parquet`
- `dashboard/src/data/demanda_referencia.json`

Writes friendly, jargon-free JSON and downloadable CSV files into
`dashboard/public/data/` without mutating `data/` or `odkn/`.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
DEMANDA_REF = Path(__file__).resolve().parents[1] / "src" / "data" / "demanda_referencia.json"
OUT_DIR = Path(__file__).resolve().parents[1] / "public" / "data"

OP_LABELS = {
    "venta": "Venta",
    "alquiler": "Alquiler",
    "anticretico": "Anticrético",
    "alquiler_temporal": "Temporal",
    "preventa": "Preventa",
}

TYPE_LABELS = {
    "departamento": "Departamento",
    "casa": "Casa",
    "terreno": "Terreno",
    "local_comercial": "Local comercial",
    "oficina": "Oficina",
    "quinta": "Quinta",
    "galpon": "Galpón",
    "edificio": "Edificio",
    "habitacion": "Habitación",
    "parqueo": "Parqueo",
    "otro": "Otro",
}

SOURCE_LABELS = {
    "infocasas": "InfoCasas",
    "c21": "Century 21",
    "remax": "RE/MAX",
    "alfa": "ALFA Inmobiliaria",
    "bieninmuebles": "Bien Inmuebles",
    "elitegroup": "Elite Group",
}

DEPT_CODE_TO_META = {
    "01": ("CH", "Chuquisaca"),
    "02": ("LP", "La Paz"),
    "03": ("CB", "Cochabamba"),
    "04": ("OR", "Oruro"),
    "05": ("PT", "Potosí"),
    "06": ("TJ", "Tarija"),
    "07": ("SC", "Santa Cruz"),
    "08": ("BE", "Beni"),
    "09": ("PD", "Pando"),
}

DEPT_NAME_TO_CODE = {v[1]: k for k, v in DEPT_CODE_TO_META.items()}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-()]{6,}\d)")


def clean_agency(raw: Any) -> str:
    txt = str(raw or "").strip()
    if not txt or "redacted" in txt.lower():
        return "Sin especificar"
    txt = EMAIL_RE.sub("", txt)
    txt = PHONE_RE.sub("", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" -·|,;:/")
    return txt or "Sin especificar"


def clean_text(raw: Any, fallback: str = "") -> str:
    txt = str(raw or "").strip()
    if not txt:
        return fallback
    return re.sub(r"\s+", " ", txt)


def rnum(val: Any, digits: int = 1) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, digits)


def write_json(name: str, payload: Any) -> None:
    path = OUT_DIR / name
    path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def write_csv(name: str, headers: list[str], rows: list[list[Any]]) -> None:
    path = OUT_DIR / name
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ref = json.loads(DEMANDA_REF.read_text(encoding="utf-8"))
    fx_refs = ref["tipo_cambio"]["referencias"]
    fx_market = float(fx_refs.get("oficial_compra") or fx_refs.get("mercado_p2p") or 11.68)
    fx_fixed = float(fx_refs.get("fijo_historico") or 6.96)
    fx_p2p = float(fx_refs.get("mercado_p2p") or 11.50)

    con = duckdb.connect()
    listings_path = str(DATA_DIR / "listings.parquet")
    history_path = str(DATA_DIR / "price_history.parquet")
    empresas_path = str(DATA_DIR / "renapsi_empresas.parquet")
    agentes_path = str(DATA_DIR / "renapsi_agentes_vinculados.parquet")

    # Normalized listings view with both market FX and legacy fixed parity
    con.execute(f"""
        CREATE VIEW raw_listings AS
        SELECT
            listing_uid,
            source,
            operation,
            property_type,
            title,
            price,
            currency,
            CASE
                WHEN currency = 'USD' THEN price
                WHEN currency = 'BOB' AND price > 0 THEN price / {fx_market}
                ELSE price_usd
            END AS usd_mercado,
            CASE
                WHEN currency = 'USD' THEN price
                WHEN currency = 'BOB' AND price > 0 THEN price / {fx_fixed}
                ELSE price_usd
            END AS usd_fijo,
            CASE
                WHEN currency = 'BOB' THEN price
                WHEN currency = 'USD' AND price > 0 THEN price * {fx_market}
                ELSE price_bob
            END AS bob_mercado,
            department_code,
            department,
            municipality,
            zone,
            latitude,
            longitude,
            bedrooms,
            bathrooms,
            area_m2,
            CASE
                WHEN area_m2 >= 10 AND area_m2 <= 50000 AND usd_mercado > 0 THEN usd_mercado / area_m2
                ELSE NULL
            END AS m2_usd_mercado,
            CASE
                WHEN area_m2 >= 10 AND area_m2 <= 50000 AND usd_fijo > 0 THEN usd_fijo / area_m2
                ELSE NULL
            END AS m2_usd_fijo,
            pets_allowed,
            furnished,
            agency_name,
            published_at,
            updated_at,
            snapshot_date,
            url
        FROM read_parquet('{listings_path}')
    """)

    # Price history dynamics view (baseline starts 2026-12-14 when all 6 portals stabilized)
    snap_dates = [
        r[0]
        for r in con.execute(
            f"SELECT DISTINCT snapshot_date FROM read_parquet('{history_path}') ORDER BY 1"
        ).fetchall()
    ]
    latest_snap = snap_dates[-1] if snap_dates else "2026-12-24"
    stable_start = "2026-12-14" if "2026-12-14" in snap_dates else snap_dates[0]

    con.execute(f"""
        CREATE TABLE listing_dynamics AS
        WITH bounds AS (
            SELECT
                listing_uid,
                arg_max(source, snapshot_date) AS source,
                arg_max(operation, snapshot_date) AS operation,
                arg_max(property_type, snapshot_date) AS property_type,
                arg_max(department_code, snapshot_date) AS department_code,
                arg_min(price_usd, snapshot_date) AS first_usd,
                arg_max(price_usd, snapshot_date) AS last_usd,
                arg_min(price, snapshot_date) AS first_price,
                arg_max(price, snapshot_date) AS last_price,
                arg_max(currency, snapshot_date) AS currency,
                min(snapshot_date) AS first_dt,
                max(snapshot_date) AS last_dt,
                count(DISTINCT snapshot_date) AS cortes
            FROM read_parquet('{history_path}')
            WHERE snapshot_date >= '{stable_start}' AND price > 0
            GROUP BY 1
        )
        SELECT
            *,
            (last_dt < '{latest_snap}') AS salio,
            (first_dt > '{stable_start}') AS ingreso_nuevo,
            (first_price > 0 AND last_price < first_price * 0.99) AS rebaja,
            (first_price > 0 AND last_price > first_price * 1.01) AS subida,
            CASE
                WHEN first_price > 0 THEN round((last_price - first_price) / first_price * 100.0, 1)
                ELSE 0.0
            END AS var_pct
        FROM bounds
    """)

    # 1. Headline KPIs & resumen.json
    total_listings, with_coords, usd_count, bob_count, no_price_count = con.execute("""
        SELECT
            count(*),
            sum(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 1 ELSE 0 END),
            sum(CASE WHEN currency = 'USD' THEN 1 ELSE 0 END),
            sum(CASE WHEN currency = 'BOB' THEN 1 ELSE 0 END),
            sum(CASE WHEN currency IS NULL OR currency = '' THEN 1 ELSE 0 END)
        FROM raw_listings
    """).fetchone()

    dyn_total, dyn_exited, dyn_new, dyn_cuts, dyn_hikes = con.execute("""
        SELECT
            count(*),
            sum(CASE WHEN salio THEN 1 ELSE 0 END),
            sum(CASE WHEN ingreso_nuevo THEN 1 ELSE 0 END),
            sum(CASE WHEN rebaja THEN 1 ELSE 0 END),
            sum(CASE WHEN subida THEN 1 ELSE 0 END)
        FROM listing_dynamics
    """).fetchone()

    empresas_count = int(
        con.execute(f"SELECT count(*) FROM read_parquet('{empresas_path}')").fetchone()[0]
    )
    agentes_count = int(
        con.execute(f"SELECT count(*) FROM read_parquet('{agentes_path}')").fetchone()[0]
    )

    op_rows = con.execute("""
        SELECT
            operation,
            count(*) AS avisos,
            sum(CASE WHEN currency = 'USD' THEN 1 ELSE 0 END) AS usd_n,
            sum(CASE WHEN currency = 'BOB' THEN 1 ELSE 0 END) AS bob_n,
            median(CASE WHEN usd_mercado > 0 THEN usd_mercado END) AS med_usd_m,
            median(CASE WHEN usd_fijo > 0 THEN usd_fijo END) AS med_usd_f,
            median(CASE WHEN m2_usd_mercado > 0 AND m2_usd_mercado < 20000 THEN m2_usd_mercado END) AS med_m2_m,
            median(CASE WHEN m2_usd_fijo > 0 AND m2_usd_fijo < 20000 THEN m2_usd_fijo END) AS med_m2_f,
            median(CASE WHEN area_m2 >= 10 AND area_m2 <= 50000 THEN area_m2 END) AS med_area
        FROM raw_listings
        GROUP BY 1
        ORDER BY 2 DESC
    """).fetchall()

    op_dyn = {
        r[0]: {
            "rastreados": int(r[1]),
            "salidas": int(r[2]),
            "ingresos": int(r[3]),
            "rebajas": int(r[4]),
            "subidas": int(r[5]),
            "rotacion_pct": round(r[2] / r[1] * 100.0, 1) if r[1] else 0.0,
            "rebaja_pct": round(r[4] / r[1] * 100.0, 1) if r[1] else 0.0,
        }
        for r in con.execute("""
            SELECT operation, count(*),
                   sum(CASE WHEN salio THEN 1 ELSE 0 END),
                   sum(CASE WHEN ingreso_nuevo THEN 1 ELSE 0 END),
                   sum(CASE WHEN rebaja THEN 1 ELSE 0 END),
                   sum(CASE WHEN subida THEN 1 ELSE 0 END)
            FROM listing_dynamics
            GROUP BY 1
        """).fetchall()
    }

    operaciones = []
    for op, n, usd_n, bob_n, mu_m, mu_f, mm_m, mm_f, ma in op_rows:
        d = op_dyn.get(op, {})
        operaciones.append(
            {
                "clave": op,
                "nombre": OP_LABELS.get(op, op.title()),
                "avisos": int(n),
                "participacion_pct": round(n / total_listings * 100.0, 1),
                "usd_n": int(usd_n),
                "bob_n": int(bob_n),
                "dolarizacion_pct": round(usd_n / max(usd_n + bob_n, 1) * 100.0, 1),
                "mediana_usd_mercado": rnum(mu_m, 0),
                "mediana_usd_fijo": rnum(mu_f, 0),
                "mediana_m2_mercado": rnum(mm_m, 0),
                "mediana_m2_fijo": rnum(mm_f, 0),
                "superficie_mediana": rnum(ma, 0),
                "rotacion_pct": d.get("rotacion_pct", 0.0),
                "rebaja_pct": d.get("rebaja_pct", 0.0),
                "salidas": d.get("salidas", 0),
                "ingresos": d.get("ingresos", 0),
            }
        )

    portal_dyn = {
        r[0]: (int(r[1]), int(r[2]), int(r[3]))
        for r in con.execute("""
            SELECT source, count(*),
                   sum(CASE WHEN salio THEN 1 ELSE 0 END),
                   sum(CASE WHEN rebaja THEN 1 ELSE 0 END)
            FROM listing_dynamics
            GROUP BY 1
        """).fetchall()
    }

    portales = []
    for src, n, usd_n, bob_n, med_v_m, med_v_m2, med_a_m in con.execute("""
        SELECT
            source,
            count(*),
            sum(CASE WHEN currency = 'USD' THEN 1 ELSE 0 END),
            sum(CASE WHEN currency = 'BOB' THEN 1 ELSE 0 END),
            median(CASE WHEN operation = 'venta' AND usd_mercado > 0 THEN usd_mercado END),
            median(CASE WHEN operation = 'venta' AND m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END),
            median(CASE WHEN operation = 'alquiler' AND usd_mercado > 0 THEN usd_mercado END)
        FROM raw_listings
        GROUP BY 1
        ORDER BY 2 DESC
    """).fetchall():
        dt, ds, dr = portal_dyn.get(src, (0, 0, 0))
        portales.append(
            {
                "clave": src,
                "nombre": SOURCE_LABELS.get(src, src.title()),
                "avisos": int(n),
                "participacion_pct": round(n / total_listings * 100.0, 1),
                "dolarizacion_pct": round(usd_n / max(usd_n + bob_n, 1) * 100.0, 1),
                "venta_mediana_usd": rnum(med_v_m, 0),
                "venta_m2_usd": rnum(med_v_m2, 0),
                "alquiler_mediana_usd": rnum(med_a_m, 0),
                "rotacion_pct": round(ds / dt * 100.0, 1) if dt else 0.0,
                "rebaja_pct": round(dr / dt * 100.0, 1) if dt else 0.0,
            }
        )

    tipologias = []
    for tp, n, v_med, a_med, m2_med, area_med in con.execute("""
        SELECT
            property_type,
            count(*),
            median(CASE WHEN operation = 'venta' AND usd_mercado > 0 THEN usd_mercado END),
            median(CASE WHEN operation = 'alquiler' AND usd_mercado > 0 THEN usd_mercado END),
            median(CASE WHEN operation = 'venta' AND m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END),
            median(CASE WHEN area_m2 >= 10 AND area_m2 <= 50000 THEN area_m2 END)
        FROM raw_listings
        GROUP BY 1
        ORDER BY 2 DESC
    """).fetchall():
        tipologias.append(
            {
                "clave": tp or "otro",
                "nombre": TYPE_LABELS.get(tp or "otro", str(tp).title()),
                "avisos": int(n),
                "participacion_pct": round(n / total_listings * 100.0, 1),
                "venta_mediana_usd": rnum(v_med, 0),
                "alquiler_mediana_usd": rnum(a_med, 0),
                "m2_mediana_usd": rnum(m2_med, 0),
                "superficie_mediana": rnum(area_med, 0),
            }
        )

    venta_m2_global = con.execute("""
        SELECT
            median(CASE WHEN m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END),
            median(CASE WHEN m2_usd_fijo > 0 AND m2_usd_fijo < 15000 THEN m2_usd_fijo END)
        FROM raw_listings
        WHERE operation = 'venta'
    """).fetchone()

    censo_pob_total = int(ref["censo_2024"]["poblacion_total"])
    censo_alquiler = sum(r["tenencia_alquilada"] for r in ref["censo_2024"]["departamentos"])
    censo_anticretico = sum(r["tenencia_anticretico"] for r in ref["censo_2024"]["departamentos"])
    censo_vacantes = sum(r["desocupadas_mercado"] for r in ref["censo_2024"]["departamentos"])
    censo_pagando = sum(r["tenencia_propia_pagando"] for r in ref["censo_2024"]["departamentos"])
    censo_viviendas = sum(r["viviendas_totales"] for r in ref["censo_2024"]["departamentos"])

    resumen = {
        "actualizado_en": latest_snap,
        "ventana_inicio": stable_start,
        "ventana_fin": latest_snap,
        "cortes_totales": len(snap_dates),
        "kpis": {
            "avisos_activos": int(total_listings),
            "con_coordenadas": int(with_coords),
            "venta_m2_mercado": rnum(venta_m2_global[0], 0),
            "venta_m2_fijo": rnum(venta_m2_global[1], 0),
            "dolarizacion_pct": round(usd_count / max(usd_count + bob_count, 1) * 100.0, 1),
            "usd_count": int(usd_count),
            "bob_count": int(bob_count),
            "sin_precio": int(no_price_count),
            "rotacion_pct": round(dyn_exited / dyn_total * 100.0, 1) if dyn_total else 0.0,
            "salidas_periodo": int(dyn_exited),
            "ingresos_periodo": int(dyn_new),
            "rebajas_periodo": int(dyn_cuts),
            "subidas_periodo": int(dyn_hikes),
            "rastreados_periodo": int(dyn_total),
            "empresas_registradas": empresas_count,
            "agentes_vinculados": agentes_count,
            "poblacion_2024": censo_pob_total,
            "viviendas_2024": censo_viviendas,
            "hogares_alquiler": censo_alquiler,
            "hogares_anticretico": censo_anticretico,
            "hogares_pagando": censo_pagando,
            "vacantes_mercado": censo_vacantes,
        },
        "tipo_cambio": {
            "fijo_historico": fx_fixed,
            "referencial_bcb": fx_refs.get("referencial_bcb"),
            "referencial_fecha": fx_refs.get("referencial_fecha"),
            "oficial_compra": fx_market,
            "oficial_compra_fecha": fx_refs.get("oficial_compra_fecha"),
            "mercado_p2p": fx_p2p,
            "mercado_p2p_fecha": fx_refs.get("mercado_p2p_fecha"),
            "portal_implicito": 11.68,
            "brecha_vs_fijo_pct": fx_refs.get("brecha_vs_fijo_pct"),
        },
        "operaciones": operaciones,
        "portales": portales,
        "tipologias": tipologias,
    }
    write_json("resumen.json", resumen)

    # 2. oferta.json (facets + top 40 zones + RENAPSI companies with linked agents)
    facet_rows = con.execute("""
        SELECT
            coalesce(department, 'Sin especificar') AS dept,
            operation,
            coalesce(property_type, 'otro') AS ptype,
            count(*) AS n,
            median(CASE WHEN usd_mercado > 0 THEN usd_mercado END) AS med_m,
            quantile_cont(CASE WHEN usd_mercado > 0 THEN usd_mercado END, 0.25) AS p25_m,
            quantile_cont(CASE WHEN usd_mercado > 0 THEN usd_mercado END, 0.75) AS p75_m,
            median(CASE WHEN usd_fijo > 0 THEN usd_fijo END) AS med_f,
            median(CASE WHEN area_m2 >= 10 AND area_m2 <= 50000 THEN area_m2 END) AS med_area,
            median(CASE WHEN m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END) AS med_m2_m,
            median(CASE WHEN m2_usd_fijo > 0 AND m2_usd_fijo < 15000 THEN m2_usd_fijo END) AS med_m2_f
        FROM raw_listings
        WHERE department IS NOT NULL
        GROUP BY 1, 2, 3
        HAVING count(*) >= 3
        ORDER BY 4 DESC
    """).fetchall()

    facetas = [
        {
            "departamento": r[0],
            "operacion": OP_LABELS.get(r[1], r[1].title()),
            "tipologia": TYPE_LABELS.get(r[2], r[2].title()),
            "avisos": int(r[3]),
            "mediana_mercado": rnum(r[4], 0),
            "p25_mercado": rnum(r[5], 0),
            "p75_mercado": rnum(r[6], 0),
            "mediana_fijo": rnum(r[7], 0),
            "superficie_mediana": rnum(r[8], 0),
            "m2_mercado": rnum(r[9], 0),
            "m2_fijo": rnum(r[10], 0),
        }
        for r in facet_rows
    ]

    # Bedroom distribution (residential: departamento & casa)
    dorm_rows = con.execute("""
        SELECT
            operation,
            CASE
                WHEN bedrooms IS NULL OR bedrooms <= 0 THEN 'Estudio / s/d'
                WHEN bedrooms = 1 THEN '1'
                WHEN bedrooms = 2 THEN '2'
                WHEN bedrooms = 3 THEN '3'
                WHEN bedrooms = 4 THEN '4'
                ELSE '5+'
            END AS dorms,
            count(*) AS n,
            median(CASE WHEN usd_mercado > 0 THEN usd_mercado END) AS med_usd,
            median(CASE WHEN area_m2 >= 15 AND area_m2 <= 5000 THEN area_m2 END) AS med_area
        FROM raw_listings
        WHERE property_type IN ('departamento', 'casa') AND operation IN ('venta', 'alquiler', 'anticretico')
        GROUP BY 1, 2
        ORDER BY 1, 2
    """).fetchall()

    dormitorios = [
        {
            "operacion": OP_LABELS.get(r[0], r[0]),
            "dormitorios": r[1],
            "avisos": int(r[2]),
            "mediana_usd": rnum(r[3], 0),
            "superficie_mediana": rnum(r[4], 0),
        }
        for r in dorm_rows
    ]

    # Top 40 urban zones
    zona_rows = con.execute("""
        SELECT
            trim(zone) AS z,
            coalesce(trim(municipality), '') AS mun,
            department,
            count(*) AS n,
            sum(CASE WHEN operation = 'venta' THEN 1 ELSE 0 END) AS n_venta,
            sum(CASE WHEN operation = 'alquiler' THEN 1 ELSE 0 END) AS n_alquiler,
            sum(CASE WHEN operation = 'anticretico' THEN 1 ELSE 0 END) AS n_anticretico,
            median(CASE WHEN operation = 'venta' AND usd_mercado > 0 THEN usd_mercado END) AS v_med,
            median(CASE WHEN operation = 'alquiler' AND usd_mercado > 0 THEN usd_mercado END) AS a_med,
            median(CASE WHEN operation = 'venta' AND m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END) AS m2_med,
            median(CASE WHEN area_m2 >= 10 AND area_m2 <= 50000 THEN area_m2 END) AS area_med
        FROM raw_listings
        WHERE zone IS NOT NULL AND trim(zone) != '' AND department IS NOT NULL
        GROUP BY 1, 2, 3
        HAVING count(*) >= 15
        ORDER BY 4 DESC
        LIMIT 40
    """).fetchall()

    zonas = [
        {
            "zona": clean_text(r[0]),
            "municipio": clean_text(r[1], r[2]),
            "departamento": r[2],
            "avisos": int(r[3]),
            "venta": int(r[4]),
            "alquiler": int(r[5]),
            "anticretico": int(r[6]),
            "venta_mediana_usd": rnum(r[7], 0),
            "alquiler_mediana_usd": rnum(r[8], 0),
            "m2_usd": rnum(r[9], 0),
            "superficie_mediana": rnum(r[10], 0),
        }
        for r in zona_rows
    ]

    # Sample scatter points of price vs area (stratified <= 600 points for smooth SVG)
    scatter_rows = con.execute("""
        SELECT operation, property_type, department,
               round(area_m2, 0), round(usd_mercado, 0), round(m2_usd_mercado, 0)
        FROM (
            SELECT *, row_number() OVER (PARTITION BY operation ORDER BY hash(listing_uid)) AS rn
            FROM raw_listings
            WHERE department IS NOT NULL
              AND property_type IN ('departamento', 'casa', 'terreno')
              AND area_m2 >= 20 AND area_m2 <= 1000
              AND (
                (operation = 'venta' AND usd_mercado BETWEEN 15000 AND 650000)
                OR (operation = 'alquiler' AND usd_mercado BETWEEN 100 AND 3500)
                OR (operation = 'anticretico' AND usd_mercado BETWEEN 5000 AND 120000)
              )
        )
        WHERE (operation = 'venta' AND rn <= 220)
           OR (operation = 'alquiler' AND rn <= 160)
           OR (operation = 'anticretico' AND rn <= 120)
    """).fetchall()

    dispersion = [
        {
            "operacion": OP_LABELS.get(r[0], r[0]),
            "tipologia": TYPE_LABELS.get(r[1], r[1]),
            "departamento": r[2],
            "area": float(r[3]),
            "precio_usd": float(r[4]),
            "m2_usd": float(r[5]) if r[5] is not None else None,
        }
        for r in scatter_rows
    ]

    # RENAPSI corporate registry & linked agents (no CIs!)
    agentes_by_emp: dict[str, list[dict[str, str]]] = defaultdict(list)
    for eid, anom, desde in con.execute(
        f"SELECT empresa_id, agente_nombre, vinculado_desde FROM read_parquet('{agentes_path}') ORDER BY vinculado_desde DESC, agente_nombre ASC"
    ).fetchall():
        agentes_by_emp[str(eid)].append(
            {"nombre": clean_text(anom), "desde": clean_text(desde)}
        )

    empresas_rows = con.execute(
        f"SELECT id, nit, razon_social, vigente, fecha_vigencia, agentes_count FROM read_parquet('{empresas_path}') ORDER BY agentes_count DESC, razon_social ASC"
    ).fetchall()
    empresas = [
        {
            "nit": str(nit),
            "razon_social": clean_text(rs),
            "estado": "Vigente" if vig else "No vigente",
            "vigencia": clean_text(fvig),
            "agentes_count": int(ac or 0),
            "agentes": agentes_by_emp.get(str(eid), []),
        }
        for eid, nit, rs, vig, fvig, ac in empresas_rows
    ]

    write_json(
        "oferta.json",
        {
            "facetas": facetas,
            "dormitorios": dormitorios,
            "zonas": zonas,
            "dispersion": dispersion,
            "empresas": empresas,
        },
    )

    # 3. demanda.json (absorption, price changes, price tiers, tenure mismatch, FX & credit series)
    daily_series = [
        {
            "fecha": str(r[0]),
            "activos": int(r[1]),
            "venta": int(r[2]),
            "alquiler": int(r[3]),
            "anticretico": int(r[4]),
            "mediana_venta_usd": rnum(r[5], 0),
            "mediana_alquiler_usd": rnum(r[6], 0),
        }
        for r in con.execute(f"""
            SELECT
                snapshot_date,
                count(*) AS activos,
                sum(CASE WHEN operation = 'venta' THEN 1 ELSE 0 END),
                sum(CASE WHEN operation = 'alquiler' THEN 1 ELSE 0 END),
                sum(CASE WHEN operation = 'anticretico' THEN 1 ELSE 0 END),
                median(CASE WHEN operation = 'venta' AND price_usd > 0 THEN price_usd END),
                median(CASE WHEN operation = 'alquiler' AND price_usd > 0 THEN price_usd END)
            FROM read_parquet('{history_path}')
            GROUP BY 1
            ORDER BY 1
        """).fetchall()
    ]

    # Absorption & price adjustment by price bracket
    tier_rows = con.execute("""
        SELECT
            operation,
            CASE
                WHEN operation = 'venta' AND last_usd < 50000 THEN '1. Hasta USD 50k'
                WHEN operation = 'venta' AND last_usd < 100000 THEN '2. USD 50k–100k'
                WHEN operation = 'venta' AND last_usd < 200000 THEN '3. USD 100k–200k'
                WHEN operation = 'venta' THEN '4. Más de USD 200k'
                WHEN operation = 'alquiler' AND last_usd < 350 THEN '1. Hasta USD 350'
                WHEN operation = 'alquiler' AND last_usd < 700 THEN '2. USD 350–700'
                WHEN operation = 'alquiler' AND last_usd < 1200 THEN '3. USD 700–1.200'
                WHEN operation = 'alquiler' THEN '4. Más de USD 1.200'
                ELSE 'General'
            END AS rango,
            count(*) AS rastreados,
            sum(CASE WHEN salio THEN 1 ELSE 0 END) AS salidas,
            sum(CASE WHEN ingreso_nuevo THEN 1 ELSE 0 END) AS ingresos,
            sum(CASE WHEN rebaja THEN 1 ELSE 0 END) AS rebajas,
            sum(CASE WHEN subida THEN 1 ELSE 0 END) AS subidas
        FROM listing_dynamics
        WHERE operation IN ('venta', 'alquiler', 'anticretico') AND last_usd > 0
        GROUP BY 1, 2
        ORDER BY 1, 2
    """).fetchall()

    tramos = [
        {
            "operacion": OP_LABELS.get(r[0], r[0]),
            "rango": re.sub(r"^\d+\.\s*", "", r[1]),
            "orden": r[1],
            "rastreados": int(r[2]),
            "salidas": int(r[3]),
            "ingresos": int(r[4]),
            "rebajas": int(r[5]),
            "subidas": int(r[6]),
            "rotacion_pct": round(r[3] / r[2] * 100.0, 1) if r[2] else 0.0,
            "rebaja_pct": round(r[5] / r[2] * 100.0, 1) if r[2] else 0.0,
        }
        for r in tier_rows
    ]

    # Listing age distribution (published_at months/year bucket)
    age_rows = con.execute(f"""
        SELECT
            CASE
                WHEN published_at IS NULL OR published_at = '' THEN 'Sin fecha'
                WHEN try_cast(published_at AS DATE) >= DATE '{latest_snap}' - INTERVAL 30 DAY THEN '0–30 días'
                WHEN try_cast(published_at AS DATE) >= DATE '{latest_snap}' - INTERVAL 90 DAY THEN '1–3 meses'
                WHEN try_cast(published_at AS DATE) >= DATE '{latest_snap}' - INTERVAL 180 DAY THEN '3–6 meses'
                WHEN try_cast(published_at AS DATE) >= DATE '{latest_snap}' - INTERVAL 365 DAY THEN '6–12 meses'
                ELSE 'Más de 1 año'
            END AS tramo,
            count(*) AS n
        FROM raw_listings
        GROUP BY 1
    """).fetchall()
    age_order = ["0–30 días", "1–3 meses", "3–6 meses", "6–12 meses", "Más de 1 año", "Sin fecha"]
    age_map = {r[0]: int(r[1]) for r in age_rows}
    antiguedad = [
        {"tramo": k, "avisos": age_map.get(k, 0), "pct": round(age_map.get(k, 0) / total_listings * 100.0, 1)}
        for k in age_order
    ]

    # Tenure mismatch (Censo 2024 vs Oferta activa)
    censo_tot_no_propia = censo_alquiler + censo_anticretico + censo_pagando
    supply_by_op = {o["clave"]: o["avisos"] for o in operaciones}
    supply_core_total = (
        supply_by_op.get("venta", 0)
        + supply_by_op.get("alquiler", 0)
        + supply_by_op.get("anticretico", 0)
    )
    brecha_tenencia = [
        {
            "modalidad": "Alquiler",
            "hogares_censo": censo_alquiler,
            "censo_pct": round(censo_alquiler / censo_tot_no_propia * 100.0, 1),
            "avisos_portales": supply_by_op.get("alquiler", 0),
            "oferta_pct": round(supply_by_op.get("alquiler", 0) / supply_core_total * 100.0, 1),
        },
        {
            "modalidad": "Anticrético",
            "hogares_censo": censo_anticretico,
            "censo_pct": round(censo_anticretico / censo_tot_no_propia * 100.0, 1),
            "avisos_portales": supply_by_op.get("anticretico", 0),
            "oferta_pct": round(supply_by_op.get("anticretico", 0) / supply_core_total * 100.0, 1),
        },
        {
            "modalidad": "Compra / Pago",
            "hogares_censo": censo_pagando,
            "censo_pct": round(censo_pagando / censo_tot_no_propia * 100.0, 1),
            "avisos_portales": supply_by_op.get("venta", 0),
            "oferta_pct": round(supply_by_op.get("venta", 0) / supply_core_total * 100.0, 1),
        },
    ]

    write_json(
        "demanda.json",
        {
            "ventana": {"inicio": stable_start, "fin": latest_snap},
            "serie_diaria": daily_series,
            "tramos": tramos,
            "antiguedad": antiguedad,
            "brecha_tenencia": brecha_tenencia,
            "credito_asfi": ref["credito_asfi"],
            "tipo_cambio": ref["tipo_cambio"],
            "censo_resumen": {
                "fuente": ref["censo_2024"]["fuente"],
                "poblacion_total": censo_pob_total,
                "viviendas_totales": censo_viviendas,
                "alquilada": censo_alquiler,
                "anticretico": censo_anticretico,
                "propia_pagando": censo_pagando,
                "vacantes_mercado": censo_vacantes,
                "en_construccion": sum(r["en_construccion"] for r in ref["censo_2024"]["departamentos"]),
            },
        },
    )

    # 4. territorio.json (9 departments + top 40 municipalities + binned GPS grid)
    dept_supply_rows = con.execute("""
        SELECT
            department_code,
            count(*) AS avisos,
            sum(CASE WHEN operation = 'venta' THEN 1 ELSE 0 END) AS venta,
            sum(CASE WHEN operation = 'alquiler' THEN 1 ELSE 0 END) AS alquiler,
            sum(CASE WHEN operation = 'anticretico' THEN 1 ELSE 0 END) AS anticretico,
            sum(CASE WHEN currency = 'USD' THEN 1 ELSE 0 END) AS usd_n,
            sum(CASE WHEN currency = 'BOB' THEN 1 ELSE 0 END) AS bob_n,
            median(CASE WHEN operation = 'venta' AND usd_mercado > 0 THEN usd_mercado END) AS venta_med_usd,
            median(CASE WHEN operation = 'alquiler' AND usd_mercado > 0 THEN usd_mercado END) AS alq_med_usd,
            median(CASE WHEN operation = 'anticretico' AND usd_mercado > 0 THEN usd_mercado END) AS ant_med_usd,
            median(CASE WHEN operation = 'venta' AND m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END) AS m2_mercado,
            median(CASE WHEN operation = 'venta' AND m2_usd_fijo > 0 AND m2_usd_fijo < 15000 THEN m2_usd_fijo END) AS m2_fijo
        FROM raw_listings
        WHERE department_code IS NOT NULL
        GROUP BY 1
    """).fetchall()
    dept_supply = {str(r[0]).zfill(2): r for r in dept_supply_rows}

    dept_dyn_rows = con.execute("""
        SELECT
            department_code,
            count(*) AS rastreados,
            sum(CASE WHEN salio THEN 1 ELSE 0 END) AS salidas,
            sum(CASE WHEN rebaja THEN 1 ELSE 0 END) AS rebajas
        FROM listing_dynamics
        WHERE department_code IS NOT NULL
        GROUP BY 1
    """).fetchall()
    dept_dyn = {str(r[0]).zfill(2): r for r in dept_dyn_rows}

    censo_by_code = {r["codigo"]: r for r in ref["censo_2024"]["departamentos"]}
    asfi_by_code = {r["codigo"]: r for r in ref["credito_asfi"]["departamentos"]}

    departamentos = []
    for code in sorted(DEPT_CODE_TO_META):
        iso, name = DEPT_CODE_TO_META[code]
        sup = dept_supply.get(code)
        dyn = dept_dyn.get(code)
        cen = censo_by_code.get(code, {})
        asf = asfi_by_code.get(code, {})
        avisos = int(sup[1]) if sup else 0
        venta = int(sup[2]) if sup else 0
        alquiler = int(sup[3]) if sup else 0
        anticretico = int(sup[4]) if sup else 0
        usd_n = int(sup[5]) if sup else 0
        bob_n = int(sup[6]) if sup else 0
        pob = int(cen.get("poblacion") or 0)
        alq_hog = int(cen.get("tenencia_alquilada") or 0)
        ant_hog = int(cen.get("tenencia_anticretico") or 0)
        vac_mer = int(cen.get("desocupadas_mercado") or 0)
        en_con = int(cen.get("en_construccion") or 0)
        viv_tot = int(cen.get("viviendas_totales") or 0)
        dt = int(dyn[1]) if dyn else 0
        ds = int(dyn[2]) if dyn else 0
        dr = int(dyn[3]) if dyn else 0
        dem_alq_ant = alq_hog + ant_hog
        of_alq_ant = alquiler + anticretico
        departamentos.append(
            {
                "codigo": code,
                "sigla": iso,
                "departamento": name,
                "avisos": avisos,
                "venta": venta,
                "alquiler": alquiler,
                "anticretico": anticretico,
                "dolarizacion_pct": round(usd_n / max(usd_n + bob_n, 1) * 100.0, 1) if avisos else 0.0,
                "venta_mediana_usd": rnum(sup[7], 0) if sup else None,
                "alquiler_mediana_usd": rnum(sup[8], 0) if sup else None,
                "anticretico_mediana_usd": rnum(sup[9], 0) if sup else None,
                "m2_mercado": rnum(sup[10], 0) if sup else None,
                "m2_fijo": rnum(sup[11], 0) if sup else None,
                "rotacion_pct": round(ds / dt * 100.0, 1) if dt else 0.0,
                "rebaja_pct": round(dr / dt * 100.0, 1) if dt else 0.0,
                "salidas": ds,
                "poblacion": pob,
                "viviendas": viv_tot,
                "hogares_alquiler": alq_hog,
                "hogares_anticretico": ant_hog,
                "hogares_pagando": int(cen.get("tenencia_propia_pagando") or 0),
                "vacantes_mercado": vac_mer,
                "en_construccion": en_con,
                "avisos_por_10k_hab": round(avisos / pob * 10000.0, 1) if pob else 0.0,
                "presion_alquiler": round(dem_alq_ant / of_alq_ant, 1) if of_alq_ant else None,
                "cobertura_vacantes_pct": round(avisos / vac_mer * 100.0, 1) if vac_mer else 0.0,
                "credito_sector_musd": round(float(asf.get("sector_total_usd") or 0) / 1e6, 1),
                "credito_construccion_musd": round(float(asf.get("construccion_usd") or 0) / 1e6, 1),
                "credito_inmobiliario_musd": round(float(asf.get("inmobiliario_usd") or 0) / 1e6, 1),
                "prestatarios_sector": int(asf.get("prestatarios") or 0),
            }
        )

    # Top municipalities merged with Censo 2024
    mun_listings = {}
    for dep_name, mun_name, n, v_med, a_med, m2_med in con.execute("""
        SELECT
            department,
            trim(municipality) AS mun,
            count(*) AS n,
            median(CASE WHEN operation = 'venta' AND usd_mercado > 0 THEN usd_mercado END),
            median(CASE WHEN operation = 'alquiler' AND usd_mercado > 0 THEN usd_mercado END),
            median(CASE WHEN operation = 'venta' AND m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END)
        FROM raw_listings
        WHERE department IS NOT NULL AND municipality IS NOT NULL AND trim(municipality) != ''
        GROUP BY 1, 2
    """).fetchall():
        key = (dep_name.lower(), mun_name.lower())
        mun_listings[key] = (int(n), rnum(v_med, 0), rnum(a_med, 0), rnum(m2_med, 0))

    municipios = []
    for m in ref["censo_2024"]["municipios_top"]:
        dep_n = m["departamento"]
        mun_n = m["municipio"]
        # Match municipality name flexibly (exact or prefix like La Paz vs Nuestra Señora de La Paz)
        hit = mun_listings.get((dep_n.lower(), mun_n.lower()))
        if not hit:
            for (dk, mk), val in mun_listings.items():
                if dk == dep_n.lower() and (mk in mun_n.lower() or mun_n.lower() in mk):
                    if not hit or val[0] > hit[0]:
                        hit = val
        avisos = hit[0] if hit else 0
        dem_alq_ant = m["tenencia_alquilada"] + m["tenencia_anticretico"]
        municipios.append(
            {
                "municipio": mun_n,
                "departamento": dep_n,
                "poblacion": m["poblacion"],
                "viviendas": m["viviendas_totales"],
                "hogares_alquiler": m["tenencia_alquilada"],
                "hogares_anticretico": m["tenencia_anticretico"],
                "vacantes_mercado": m["desocupadas_mercado"],
                "avisos": avisos,
                "venta_mediana_usd": hit[1] if hit else None,
                "alquiler_mediana_usd": hit[2] if hit else None,
                "m2_usd": hit[3] if hit else None,
                "avisos_por_10k_hab": round(avisos / m["poblacion"] * 10000.0, 1) if m["poblacion"] else 0.0,
                "presion_referencial": round(dem_alq_ant / max(avisos, 1), 1) if avisos else None,
            }
        )

    # Binned GPS density grid across Bolivia
    celdas_rows = con.execute("""
        SELECT
            round(latitude * 10) / 10.0 AS lat,
            round(longitude * 10) / 10.0 AS lon,
            arg_max(department, department_code) AS dept,
            count(*) AS avisos,
            median(CASE WHEN operation = 'venta' AND m2_usd_mercado > 0 AND m2_usd_mercado < 15000 THEN m2_usd_mercado END) AS m2_med
        FROM raw_listings
        WHERE latitude BETWEEN -23.0 AND -9.5
          AND longitude BETWEEN -70.0 AND -57.0
          AND department IS NOT NULL
        GROUP BY 1, 2
        HAVING count(*) >= 2
        ORDER BY 4 DESC
        LIMIT 350
    """).fetchall()

    celdas = [
        {
            "lat": float(r[0]),
            "lon": float(r[1]),
            "departamento": r[2],
            "avisos": int(r[3]),
            "m2_usd": rnum(r[4], 0),
        }
        for r in celdas_rows
    ]

    write_json(
        "territorio.json",
        {
            "departamentos": departamentos,
            "municipios": municipios[:35],
            "celdas": celdas,
        },
    )

    # 5. catalogo_avisos.json (stratified 1,500 listings) + downloadable CSVs
    sample_rows = con.execute("""
        SELECT
            source, operation, property_type, title, price, currency,
            usd_mercado, bob_mercado, department, municipality, zone,
            bedrooms, area_m2, m2_usd_mercado, agency_name, published_at, url
        FROM (
            SELECT *, row_number() OVER (PARTITION BY operation, source ORDER BY published_at DESC NULLS LAST, hash(listing_uid)) AS rn
            FROM raw_listings
            WHERE department IS NOT NULL AND price > 0
        )
        WHERE rn <= 75
        ORDER BY published_at DESC NULLS LAST
        LIMIT 1500
    """).fetchall()

    catalogo_avisos = []
    avisos_csv_rows = []
    for src, op, pt, title, price, curr, usd_m, bob_m, dept, mun, zone, beds, area, m2, ag, pub, url in sample_rows:
        safe_url = str(url or "").strip()
        if not safe_url.startswith("https://"):
            safe_url = ""
        item = {
            "portal": SOURCE_LABELS.get(src, src),
            "operacion": OP_LABELS.get(op, op),
            "tipologia": TYPE_LABELS.get(pt or "otro", str(pt)),
            "titulo": clean_text(title, "Inmueble publicado")[:96],
            "departamento": dept,
            "municipio": clean_text(mun, dept),
            "zona": clean_text(zone, "—"),
            "moneda": curr or "USD",
            "precio_original": rnum(price, 0),
            "precio_usd": rnum(usd_m, 0),
            "precio_bob": rnum(bob_m, 0),
            "superficie": rnum(area, 0),
            "usd_m2": rnum(m2, 0),
            "dormitorios": int(beds) if beds is not None and beds >= 0 else None,
            "inmobiliaria": clean_agency(ag),
            "fecha": clean_text(pub, "—"),
            "enlace": safe_url,
        }
        catalogo_avisos.append(item)
        avisos_csv_rows.append(
            [
                item["portal"],
                item["operacion"],
                item["tipologia"],
                item["titulo"],
                item["departamento"],
                item["municipio"],
                item["zona"],
                item["moneda"],
                item["precio_original"],
                item["precio_usd"],
                item["precio_bob"],
                item["superficie"],
                item["usd_m2"],
                item["dormitorios"],
                item["inmobiliaria"],
                item["fecha"],
                item["enlace"],
            ]
        )

    write_json("catalogo_avisos.json", catalogo_avisos)
    write_csv(
        "avisos_resumen.csv",
        [
            "Portal",
            "Operación",
            "Tipología",
            "Título",
            "Departamento",
            "Municipio",
            "Zona",
            "Moneda",
            "Precio original",
            "Precio USD (mercado)",
            "Precio BOB (mercado)",
            "Superficie m2",
            "USD por m2",
            "Dormitorios",
            "Inmobiliaria",
            "Fecha publicación",
            "Enlace",
        ],
        avisos_csv_rows,
    )
    write_csv(
        "empresas_registradas.csv",
        ["NIT", "Razón social", "Estado", "Vigente hasta", "Agentes vinculados"],
        [[e["nit"], e["razon_social"], e["estado"], e["vigencia"], e["agentes_count"]] for e in empresas],
    )
    write_csv(
        "indicadores_departamentales.csv",
        [
            "Departamento",
            "Avisos activos",
            "Venta",
            "Alquiler",
            "Anticrético",
            "Dolarización (%)",
            "Mediana venta (USD)",
            "Mediana alquiler (USD)",
            "Mediana USD/m2 (mercado)",
            "Rotación 10 días (%)",
            "Rebajas 10 días (%)",
            "Población 2024",
            "Viviendas 2024",
            "Hogares en alquiler",
            "Hogares en anticrético",
            "Viviendas vacantes de mercado",
            "Avisos por 10 mil habitantes",
            "Presión alquiler/anticrético por aviso",
            "Crédito construcción e inmobiliario (M USD, 2021)",
            "Prestatarios del sector (2021)",
        ],
        [
            [
                d["departamento"],
                d["avisos"],
                d["venta"],
                d["alquiler"],
                d["anticretico"],
                d["dolarizacion_pct"],
                d["venta_mediana_usd"],
                d["alquiler_mediana_usd"],
                d["m2_mercado"],
                d["rotacion_pct"],
                d["rebaja_pct"],
                d["poblacion"],
                d["viviendas"],
                d["hogares_alquiler"],
                d["hogares_anticretico"],
                d["vacantes_mercado"],
                d["avisos_por_10k_hab"],
                d["presion_alquiler"],
                d["credito_sector_musd"],
                d["prestatarios_sector"],
            ]
            for d in departamentos
        ],
    )

    # 6. search_index.json for navbar Buscar dialog
    search_index = []
    for d in departamentos:
        search_index.append(
            {
                "tipo": "Departamento",
                "titulo": d["departamento"],
                "subtitulo": f"{d['avisos']:,} avisos · {d['poblacion']:,} habitantes".replace(",", "."),
                "ruta": f"territorio/?depto={d['sigla']}",
            }
        )
    for m in municipios[:25]:
        search_index.append(
            {
                "tipo": "Municipio",
                "titulo": m["municipio"],
                "subtitulo": f"{m['departamento']} · {m['poblacion']:,} hab · {m['avisos']:,} avisos".replace(",", "."),
                "ruta": "territorio/#municipios",
            }
        )
    for z in zonas[:30]:
        search_index.append(
            {
                "tipo": "Zona",
                "titulo": z["zona"],
                "subtitulo": f"{z['municipio']}, {z['departamento']} · {z['avisos']} avisos",
                "ruta": "oferta/#zonas",
            }
        )
    for p in portales:
        search_index.append(
            {
                "tipo": "Portal",
                "titulo": p["nombre"],
                "subtitulo": f"{p['avisos']:,} avisos ({p['participacion_pct']}%)".replace(",", "."),
                "ruta": "datos/",
            }
        )
    for e in empresas:
        search_index.append(
            {
                "tipo": "Inmobiliaria",
                "titulo": e["razon_social"],
                "subtitulo": f"NIT {e['nit']} · {e['agentes_count']} agentes vinculados",
                "ruta": f"oferta/?nit={e['nit']}#registro",
            }
        )
    write_json("search_index.json", search_index)

    print(
        f"Synced dashboard/public/data/ at {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} "
        f"({len(departamentos)} depts, {len(zonas)} zones, {len(empresas)} empresas, {len(catalogo_avisos)} sample avisos)"
    )


if __name__ == "__main__":
    main()
