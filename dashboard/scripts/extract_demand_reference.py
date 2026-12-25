"""Extract compact, verified demand-side reference JSON from datos-bo sources.

Sources:
- Censo de Población y Vivienda 2024 (INE / datosbolivia/censos)
- Cartera de créditos a unidades económicas (ASFI / mauforonda, 2012–2021, USD)
- Tipos de cambio en Bolivia (BCB / Binance P2P / mauforonda/dolares, 2024–2026)

Outputs UTF-8 LF JSON at `dashboard/src/data/demanda_referencia.json`.
"""

from __future__ import annotations

import csv
import io
import json
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import duckdb

OUT_PATH = Path(__file__).resolve().parents[1] / "src" / "data" / "demanda_referencia.json"
INE_MUN_CSV = Path("/home/antigravity/datos-bo/knowledge/bundles/ine-dpa/municipios.csv")

CENSO_PRERESULTADOS_URL = (
    "https://github.com/datosbolivia/censos/releases/download/CPV2024_personas_v1.0.0/preresultados_csv.zip"
)
CENSO_VIVIENDA_URL = (
    "https://github.com/datosbolivia/censos/releases/download/CPV2024_personas_v1.0.0/vivienda_municipios_parquet.zip"
)
ASFI_CREDITOS_URL = (
    "https://raw.githubusercontent.com/mauforonda/cartera_de_creditos_en_bolivia/master/data/creditos.csv"
)
DOLARES_BASE = "https://raw.githubusercontent.com/mauforonda/dolares/main/datos"

DEPT_META = {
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

ASFI_DEPT_NORM = {
    "chuquisaca": "01",
    "la paz": "02",
    "cochabamba": "03",
    "oruro": "04",
    "potosi": "05",
    "potosí": "05",
    "tarija": "06",
    "santa cruz": "07",
    "beni": "08",
    "pando": "09",
}


def fetch_bytes(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "inmobiliaria-bo-explorer/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def load_ine_mun_names() -> dict[str, str]:
    names: dict[str, str] = {}
    if INE_MUN_CSV.is_file():
        with INE_MUN_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                cod = (row.get("codigo_ine") or "").strip().zfill(6)
                mun = (row.get("municipio") or "").strip()
                if cod and mun:
                    names[cod] = mun
    return names


def extract_censo_2024() -> dict:
    print("[censo-2024] downloading preresultados_csv.zip...")
    pre_zip = zipfile.ZipFile(io.BytesIO(fetch_bytes(CENSO_PRERESULTADOS_URL)))
    dep_pob: dict[str, int] = {}
    mun_pob: dict[str, int] = {}
    total_pob = 0
    with pre_zip.open("preresultados.csv") as f:
        for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8")):
            tipo = (row.get("TIPO") or "").strip()
            cod = (row.get("CODIGO") or "").strip()
            pob = int(float(row.get("POB") or 0))
            if tipo == "NA":
                total_pob = pob
            elif tipo == "DEP" and cod in DEPT_META:
                dep_pob[cod] = pob
            elif tipo == "MUN":
                mun_pob[cod.zfill(6)] = pob

    print("[censo-2024] downloading vivienda_municipios_parquet.zip...")
    import tempfile

    viv_zip = zipfile.ZipFile(io.BytesIO(fetch_bytes(CENSO_VIVIENDA_URL, timeout=90)))
    mun_names = load_ine_mun_names()

    con = duckdb.connect()
    with tempfile.TemporaryDirectory() as tmpdir:
        viv_zip.extractall(tmpdir)
        glob_path = f"{tmpdir}/municipio/**/*.parquet"
        print("[censo-2024] aggregating complete parquet partitions via DuckDB...")
        dep_rows = con.execute(
            f"""
            SELECT
                lpad(cast(DEPAR AS VARCHAR), 2, '0') AS dep,
                count(*) AS viviendas_totales,
                sum(CASE WHEN cast(URBRUR AS VARCHAR) = '1' THEN 1 ELSE 0 END) AS viviendas_urbanas,
                sum(CASE WHEN cast(V02_CONDOCUP AS VARCHAR) = '3' THEN 1 ELSE 0 END) AS desocupadas_mercado,
                sum(CASE WHEN cast(V02_CONDOCUP AS VARCHAR) = '4' THEN 1 ELSE 0 END) AS en_construccion,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) = '1' THEN 1 ELSE 0 END) AS tenencia_propia_pagada,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) = '2' THEN 1 ELSE 0 END) AS tenencia_propia_pagando,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) = '4' THEN 1 ELSE 0 END) AS tenencia_alquilada,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) IN ('5', '6') THEN 1 ELSE 0 END) AS tenencia_anticretico,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) IN ('3', '7', '8') THEN 1 ELSE 0 END) AS tenencia_otras,
                sum(CASE WHEN cast(V01_TIPOVIV AS VARCHAR) = '1' THEN 1 ELSE 0 END) AS tipo_casa,
                sum(CASE WHEN cast(V01_TIPOVIV AS VARCHAR) = '3' THEN 1 ELSE 0 END) AS tipo_departamento,
                sum(CASE WHEN cast(V01_TIPOVIV AS VARCHAR) = '4' THEN 1 ELSE 0 END) AS tipo_habitacion
            FROM read_parquet('{glob_path}', union_by_name=true, hive_partitioning=true)
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchall()

        mun_rows = con.execute(
            f"""
            SELECT
                lpad(cast(MUN AS VARCHAR), 6, '0') AS mun,
                count(*) AS viviendas_totales,
                sum(CASE WHEN cast(URBRUR AS VARCHAR) = '1' THEN 1 ELSE 0 END) AS viviendas_urbanas,
                sum(CASE WHEN cast(V02_CONDOCUP AS VARCHAR) = '3' THEN 1 ELSE 0 END) AS desocupadas_mercado,
                sum(CASE WHEN cast(V02_CONDOCUP AS VARCHAR) = '4' THEN 1 ELSE 0 END) AS en_construccion,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) = '1' THEN 1 ELSE 0 END) AS tenencia_propia_pagada,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) = '2' THEN 1 ELSE 0 END) AS tenencia_propia_pagando,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) = '4' THEN 1 ELSE 0 END) AS tenencia_alquilada,
                sum(CASE WHEN cast(V17_TENENCIA AS VARCHAR) IN ('5', '6') THEN 1 ELSE 0 END) AS tenencia_anticretico
            FROM read_parquet('{glob_path}', union_by_name=true, hive_partitioning=true)
            GROUP BY 1
            """
        ).fetchall()

    dep_stats = {
        str(r[0]): {
            "viviendas_totales": int(r[1] or 0),
            "viviendas_urbanas": int(r[2] or 0),
            "desocupadas_mercado": int(r[3] or 0),
            "en_construccion": int(r[4] or 0),
            "tenencia_propia_pagada": int(r[5] or 0),
            "tenencia_propia_pagando": int(r[6] or 0),
            "tenencia_alquilada": int(r[7] or 0),
            "tenencia_anticretico": int(r[8] or 0),
            "tenencia_otras": int(r[9] or 0),
            "tipo_casa": int(r[10] or 0),
            "tipo_departamento": int(r[11] or 0),
            "tipo_habitacion": int(r[12] or 0),
        }
        for r in dep_rows
    }

    mun_stats = {
        str(r[0]): {
            "viviendas_totales": int(r[1] or 0),
            "viviendas_urbanas": int(r[2] or 0),
            "desocupadas_mercado": int(r[3] or 0),
            "en_construccion": int(r[4] or 0),
            "tenencia_propia_pagada": int(r[5] or 0),
            "tenencia_propia_pagando": int(r[6] or 0),
            "tenencia_alquilada": int(r[7] or 0),
            "tenencia_anticretico": int(r[8] or 0),
        }
        for r in mun_rows
    }

    departamentos = []
    for dep_code, (iso, dep_name) in sorted(DEPT_META.items()):
        s = dep_stats.get(dep_code, {})
        departamentos.append(
            {
                "codigo": dep_code,
                "sigla": iso,
                "departamento": dep_name,
                "poblacion": dep_pob.get(dep_code, 0),
                **s,
            }
        )

    municipios_sorted = sorted(
        mun_stats.items(),
        key=lambda kv: mun_pob.get(kv[0], 0),
        reverse=True,
    )[:50]
    municipios_top = []
    for mun_code, s in municipios_sorted:
        dep_code = mun_code[:2]
        if dep_code not in DEPT_META:
            continue
        municipios_top.append(
            {
                "codigo": mun_code,
                "municipio": mun_names.get(mun_code, mun_code),
                "departamento": DEPT_META[dep_code][1],
                "poblacion": mun_pob.get(mun_code, 0),
                "viviendas_totales": s["viviendas_totales"],
                "viviendas_urbanas": s["viviendas_urbanas"],
                "desocupadas_mercado": s["desocupadas_mercado"],
                "en_construccion": s["en_construccion"],
                "tenencia_propia_pagada": s["tenencia_propia_pagada"],
                "tenencia_propia_pagando": s["tenencia_propia_pagando"],
                "tenencia_alquilada": s["tenencia_alquilada"],
                "tenencia_anticretico": s["tenencia_anticretico"],
            }
        )

    return {
        "fuente": "INE — Censo de Población y Vivienda 2024",
        "anio": 2024,
        "poblacion_total": total_pob,
        "departamentos": departamentos,
        "municipios_top": municipios_top,
    }


def extract_credito_asfi() -> dict:
    print("[credito-asfi] querying creditos.csv via DuckDB...")
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    # Save locally in memory/temp CSV to scan cleanly once
    raw_csv = fetch_bytes(ASFI_CREDITOS_URL, timeout=60)
    tmp_csv = OUT_PATH.parent / "_tmp_creditos.csv"
    tmp_csv.write_bytes(raw_csv)
    try:
        max_year = int(
            con.execute(f"SELECT max(year) FROM read_csv_auto('{tmp_csv}')").fetchone()[0]
        )
        serie_rows = con.execute(
            f"""
            SELECT
                year,
                round(sum(CASE WHEN lower(categoria) = 'construccion' THEN cartera ELSE 0 END), 2) AS construccion_usd,
                round(sum(CASE WHEN lower(categoria) = 'servicios inmobiliarios empresariales y de alquiler' THEN cartera ELSE 0 END), 2) AS inmobiliario_usd,
                round(sum(cartera), 2) AS total_usd,
                round(sum(CASE WHEN lower(categoria) = 'construccion' THEN prestatarios ELSE 0 END), 0) AS construccion_prest,
                round(sum(CASE WHEN lower(categoria) = 'servicios inmobiliarios empresariales y de alquiler' THEN prestatarios ELSE 0 END), 0) AS inmobiliario_prest
            FROM read_csv_auto('{tmp_csv}')
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchall()

        dept_rows = con.execute(
            f"""
            SELECT
                lower(trim(departamento)) AS dep,
                round(sum(CASE WHEN lower(categoria) = 'construccion' THEN cartera ELSE 0 END), 2) AS construccion_usd,
                round(sum(CASE WHEN lower(categoria) = 'servicios inmobiliarios empresariales y de alquiler' THEN cartera ELSE 0 END), 2) AS inmobiliario_usd,
                round(sum(cartera), 2) AS total_usd,
                round(sum(CASE WHEN lower(categoria) IN ('construccion', 'servicios inmobiliarios empresariales y de alquiler') THEN prestatarios ELSE 0 END), 0) AS prestatarios_sector
            FROM read_csv_auto('{tmp_csv}')
            WHERE year = {max_year}
            GROUP BY 1
            """
        ).fetchall()
    finally:
        tmp_csv.unlink(missing_ok=True)

    dept_list = []
    for dep_key, c_usd, i_usd, tot_usd, prest in dept_rows:
        code = ASFI_DEPT_NORM.get(dep_key)
        if not code:
            continue
        iso, name = DEPT_META[code]
        sector_usd = round((c_usd or 0.0) + (i_usd or 0.0), 2)
        dept_list.append(
            {
                "codigo": code,
                "sigla": iso,
                "departamento": name,
                "construccion_usd": float(c_usd or 0.0),
                "inmobiliario_usd": float(i_usd or 0.0),
                "sector_total_usd": sector_usd,
                "cartera_total_usd": float(tot_usd or 0.0),
                "participacion_pct": round((sector_usd / tot_usd * 100.0), 2) if tot_usd else 0.0,
                "prestatarios": int(prest or 0),
            }
        )
    dept_list.sort(key=lambda r: r["codigo"])

    return {
        "fuente": "ASFI — Cartera de créditos a unidades económicas (USD)",
        "nota": "Serie anual de créditos productivos y de servicios a empresas (no incluye vivienda social individual); último año reportado: "
        + str(max_year)
        + ".",
        "moneda": "USD",
        "anio_inicio": int(serie_rows[0][0]) if serie_rows else 2012,
        "anio_fin": max_year,
        "serie_anual": [
            {
                "anio": int(r[0]),
                "construccion_musd": round(float(r[1] or 0) / 1e6, 2),
                "inmobiliario_musd": round(float(r[2] or 0) / 1e6, 2),
                "sector_musd": round((float(r[1] or 0) + float(r[2] or 0)) / 1e6, 2),
                "total_musd": round(float(r[3] or 0) / 1e6, 2),
                "prestatarios_sector": int((r[4] or 0) + (r[5] or 0)),
            }
            for r in serie_rows
        ],
        "departamentos": dept_list,
    }


def _parse_fx_daily(url: str, value_col: str) -> dict[str, list[float]]:
    raw = fetch_bytes(url, timeout=30).decode("utf-8", errors="replace")
    by_day: dict[str, list[float]] = defaultdict(list)
    for row in csv.DictReader(io.StringIO(raw)):
        ts = (row.get("timestamp") or "").strip()
        val_s = (row.get(value_col) or "").strip()
        if not ts or not val_s:
            continue
        day = ts[:10]
        if day < "2024-01-01":
            continue
        try:
            by_day[day].append(float(val_s))
        except ValueError:
            continue
    return by_day


def _median(vals: list[float]) -> float:
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return 0.0
    m = n // 2
    return round((s[m - 1] + s[m]) / 2.0, 2) if n % 2 == 0 else round(s[m], 2)


def extract_tipo_cambio() -> dict:
    print("[dolares] downloading FX series...")
    p2p_days = _parse_fx_daily(f"{DOLARES_BASE}/binance/venta.csv", "median")
    ref_days = _parse_fx_daily(f"{DOLARES_BASE}/referencial_bcb/venta.csv", "value")
    of_compra_days = _parse_fx_daily(f"{DOLARES_BASE}/oficial/compra.csv", "value")
    of_venta_days = _parse_fx_daily(f"{DOLARES_BASE}/oficial/venta.csv", "value")

    # Group into monthly buckets (plus last 14 days daily!)
    monthly_p2p: dict[str, list[float]] = defaultdict(list)
    monthly_ref: dict[str, list[float]] = defaultdict(list)
    monthly_ofc: dict[str, list[float]] = defaultdict(list)

    for d, vals in p2p_days.items():
        monthly_p2p[d[:7]].extend(vals)
    for d, vals in ref_days.items():
        monthly_ref[d[:7]].extend(vals)
    for d, vals in of_compra_days.items():
        monthly_ofc[d[:7]].extend(vals)

    all_months = sorted(set(monthly_p2p) | set(monthly_ref) | set(monthly_ofc))
    serie_mensual = []
    for ym in all_months:
        p2p_m = _median(monthly_p2p[ym]) if ym in monthly_p2p else None
        ref_m = _median(monthly_ref[ym]) if ym in monthly_ref else None
        ofc_m = _median(monthly_ofc[ym]) if ym in monthly_ofc else None
        serie_mensual.append(
            {
                "periodo": ym,
                "fijo_historico": 6.96,
                "mercado_p2p": p2p_m,
                "referencial_bcb": ref_m,
                "oficial_compra": ofc_m,
                "brecha_pct": round(((p2p_m - 6.96) / 6.96) * 100.0, 1) if p2p_m else None,
            }
        )

    last_p2p_day = max(p2p_days) if p2p_days else ""
    last_ref_day = max(ref_days) if ref_days else ""
    last_ofc_day = max(of_compra_days) if of_compra_days else ""
    last_ofv_day = max(of_venta_days) if of_venta_days else ""

    latest_p2p = _median(p2p_days[last_p2p_day]) if last_p2p_day else None
    latest_ref = _median(ref_days[last_ref_day]) if last_ref_day else None
    latest_ofc = _median(of_compra_days[last_ofc_day]) if last_ofc_day else None
    latest_ofv = _median(of_venta_days[last_ofv_day]) if last_ofv_day else None

    return {
        "fuente": "BCB y mercado P2P (recopilación pública Mauricio Foronda)",
        "referencias": {
            "fijo_historico": 6.96,
            "referencial_bcb": latest_ref,
            "referencial_fecha": last_ref_day,
            "oficial_compra": latest_ofc,
            "oficial_compra_fecha": last_ofc_day,
            "oficial_venta_ultimo": latest_ofv,
            "oficial_venta_fecha": last_ofv_day,
            "mercado_p2p": latest_p2p,
            "mercado_p2p_fecha": last_p2p_day,
            "brecha_vs_fijo_pct": round(((latest_p2p - 6.96) / 6.96) * 100.0, 1)
            if latest_p2p
            else None,
        },
        "serie_mensual": serie_mensual,
    }


def main() -> None:
    payload = {
        "generado_en": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "censo_2024": extract_censo_2024(),
        "credito_asfi": extract_credito_asfi(),
        "tipo_cambio": extract_tipo_cambio(),
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Wrote {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
