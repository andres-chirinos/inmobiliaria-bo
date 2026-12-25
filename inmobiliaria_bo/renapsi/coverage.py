"""Consulta DuckDB de cobertura formal RENAPSI del mercado inmobiliario.

Replica exactamente la lógica de ``odkn/computations/cobertura_renapsi_mercado.md``:
- ``all_varchar=true`` para leer clasificaciones y crosswalk sin alterar NITs.
- Clave hash determinística ``'ag_' || SUBSTR(LOWER(SHA256(TRIM(agency_name))), 1, 12)``.
- ``LEFT JOIN`` preservando ``no_registrada_1_0`` y ``sin_agencia``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import duckdb

from inmobiliaria_bo.renapsi.models import CoberturaResumen, RenapsiDataNotFoundError
from inmobiliaria_bo.renapsi.offline import (
    resolve_default_data_dir,
    resolve_default_odkn_dir,
)

_AGENCY_NORM_SQL = """
    NULLIF(
        TRIM(
            REGEXP_REPLACE(
                REGEXP_REPLACE(COALESCE(agency_name, ''), '(?s)' || CHR(60) || '!--.*?--' || CHR(62), '', 'g'),
                '[\\x{200b}\\x{200c}\\x{200d}\\x{feff}\\x{202a}-\\x{202e}\\x{2066}-\\x{2069}\\x{e0000}-\\x{e007f}]',
                '',
                'g'
            ),
            ' ' || CHR(9) || CHR(10) || CHR(13)
        ),
        ''
    )
"""


def _sql_literal(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


def _resolve_tabular_source(
    con: duckdb.DuckDBPyConnection,
    pq_path: Path,
    csv_path: Path,
    *,
    is_empresas: bool = False,
) -> tuple[str, set[str], str]:
    if pq_path.exists():
        expr = f"read_parquet({_sql_literal(pq_path)})"
        try:
            cols_info = con.execute(f"DESCRIBE SELECT * FROM {expr}").fetchall()
            cols = {str(row[0]) for row in cols_info}
            return expr, cols, "e.unipersonal = false" if is_empresas else ""
        except duckdb.Error as exc:
            if csv_path.exists():
                print(
                    f"Advertencia: no se pudo leer {pq_path.name} ({type(exc).__name__}); "
                    f"usando respaldo {csv_path.name}.",
                    file=sys.stderr,
                )
            else:
                raise RenapsiDataNotFoundError(
                    f"No se pudo leer {pq_path} y no existe respaldo CSV."
                ) from None
    if csv_path.exists():
        expr = f"read_csv({_sql_literal(csv_path)}, header=true, all_varchar=true)"
        try:
            cols_info = con.execute(f"DESCRIBE SELECT * FROM {expr}").fetchall()
            cols = {str(row[0]) for row in cols_info}
        except duckdb.Error as exc:
            raise RenapsiDataNotFoundError(
                f"No se pudo leer {csv_path} ({type(exc).__name__})."
            ) from None
        return (
            expr,
            cols,
            "LOWER(TRIM(COALESCE(e.unipersonal, 'true'))) IN ('false', '0')" if is_empresas else "",
        )
    raise RenapsiDataNotFoundError(
        f"Faltan archivos requeridos para calcular cobertura RENAPSI: {pq_path}"
    )


def calcular_cobertura(
    *,
    data_dir: Path | str | None = None,
    odkn_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Ejecuta la consulta DuckDB y devuelve totales y desgloses estructurados."""
    resolved_data = resolve_default_data_dir(data_dir)
    resolved_odkn = resolve_default_odkn_dir(odkn_dir)

    listings_pq = resolved_data / "listings.parquet"
    listings_csv = resolved_data / "listings.csv"
    crosswalk_csv = resolved_odkn / "crosswalks" / "agencias_listings_renapsi.csv"
    empresas_pq = resolved_data / "renapsi_empresas.parquet"
    empresas_csv = resolved_data / "renapsi_empresas.csv"

    missing: list[Path] = []
    if not listings_pq.exists() and not listings_csv.exists():
        missing.append(listings_pq)
    if not crosswalk_csv.exists():
        missing.append(crosswalk_csv)
    if not empresas_pq.exists() and not empresas_csv.exists():
        missing.append(empresas_pq)
    if missing:
        names = ", ".join(str(p) for p in missing)
        raise RenapsiDataNotFoundError(
            f"Faltan archivos requeridos para calcular cobertura RENAPSI: {names}"
        )

    con = duckdb.connect(database=":memory:")
    try:
        listings_expr, available_cols, _ = _resolve_tabular_source(
            con, listings_pq, listings_csv, is_empresas=False
        )
        empresas_expr, _, empresas_filter = _resolve_tabular_source(
            con, empresas_pq, empresas_csv, is_empresas=True
        )

        base_cte = f"""
            WITH listings_norm AS (
                SELECT
                    source,
                    {"department," if "department" in available_cols else "'' AS department,"}
                    {_AGENCY_NORM_SQL} AS norm_agency
                FROM {listings_expr}
            ),
            listings_base AS (
                SELECT
                    source,
                    department,
                    CASE
                        WHEN norm_agency IS NULL THEN NULL
                        ELSE 'ag_' || SUBSTR(LOWER(SHA256(norm_agency)), 1, 12)
                    END AS agency_code
                FROM listings_norm
            ),
            joined AS (
                SELECT
                    l.source,
                    COALESCE(NULLIF(TRIM(CAST(l.department AS VARCHAR)), ''), 'sin_departamento') AS department,
                    l.agency_code,
                    CASE
                        WHEN l.agency_code IS NULL THEN 'sin_agencia'
                        WHEN c.cardinality IN ('1:1', 'N:1') AND e.nit IS NOT NULL THEN 'registrada_renapsi'
                        ELSE 'no_registrada_1_0'
                    END AS match_status
                FROM listings_base l
                LEFT JOIN read_csv({_sql_literal(crosswalk_csv)}, header=true, all_varchar=true) c
                    ON l.agency_code = c.source_code
                LEFT JOIN {empresas_expr} e
                    ON c.target_code = CAST(e.nit AS VARCHAR)
                   AND {empresas_filter}
            )
        """

        rows_source_status = con.execute(
            base_cte
            + """
            SELECT
                source,
                match_status,
                COUNT(*) AS n_listings,
                COUNT(DISTINCT agency_code) AS n_distinct_agencies,
                ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY source), 4) AS pct_of_source,
                ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 4) AS pct_of_total
            FROM joined
            GROUP BY source, match_status
            ORDER BY source, match_status
            """
        ).fetchall()

        by_source_status: list[dict[str, Any]] = []
        source_acc: dict[str, dict[str, Any]] = {}
        total_listings = 0
        matched_listings = 0
        unmatched_listings = 0
        sin_agencia_listings = 0

        for src, status, n_listings, n_distinct, pct_src, pct_tot in rows_source_status:
            n_val = int(n_listings)
            d_val = int(n_distinct)
            by_source_status.append(
                {
                    "source": str(src),
                    "match_status": str(status),
                    "n_listings": n_val,
                    "n_distinct_agencies": d_val,
                    "pct_of_source": float(pct_src),
                    "pct_of_total": float(pct_tot),
                }
            )
            bucket = source_acc.setdefault(
                str(src),
                {
                    "source": str(src),
                    "total_listings": 0,
                    "matched_listings": 0,
                    "unmatched_listings": 0,
                    "sin_agencia_listings": 0,
                },
            )
            bucket["total_listings"] += n_val
            total_listings += n_val
            if status == "registrada_renapsi":
                bucket["matched_listings"] += n_val
                matched_listings += n_val
            elif status == "sin_agencia":
                bucket["sin_agencia_listings"] += n_val
                sin_agencia_listings += n_val
            else:
                bucket["unmatched_listings"] += n_val
                unmatched_listings += n_val

        by_source: list[dict[str, Any]] = []
        for src in sorted(source_acc):
            entry = source_acc[src]
            tot = entry["total_listings"]
            entry["covered_listings_pct"] = (
                round(100.0 * entry["matched_listings"] / tot, 4) if tot else 0.0
            )
            by_source.append(entry)

        by_department: list[dict[str, Any]] = []
        if "department" in available_cols:
            dept_rows = con.execute(
                base_cte
                + """
                SELECT
                    department,
                    COUNT(*) AS total_listings,
                    SUM(CASE WHEN match_status = 'registrada_renapsi' THEN 1 ELSE 0 END) AS matched_listings,
                    SUM(CASE WHEN match_status = 'no_registrada_1_0' THEN 1 ELSE 0 END) AS unmatched_listings,
                    SUM(CASE WHEN match_status = 'sin_agencia' THEN 1 ELSE 0 END) AS sin_agencia_listings
                FROM joined
                GROUP BY department
                ORDER BY department
                """
            ).fetchall()
            for dept, tot, mat, unm, sin_ag in dept_rows:
                tot_i = int(tot)
                mat_i = int(mat)
                by_department.append(
                    {
                        "department": str(dept),
                        "total_listings": tot_i,
                        "matched_listings": mat_i,
                        "unmatched_listings": int(unm),
                        "sin_agencia_listings": int(sin_ag),
                        "covered_listings_pct": round(100.0 * mat_i / tot_i, 4) if tot_i else 0.0,
                    }
                )

        covered_pct = round(100.0 * matched_listings / total_listings, 4) if total_listings else 0.0
        resumen = CoberturaResumen(
            total_listings=total_listings,
            matched_listings=matched_listings,
            unmatched_listings=unmatched_listings,
            sin_agencia_listings=sin_agencia_listings,
            covered_listings_pct=covered_pct,
            by_source=by_source,
            by_source_status=by_source_status,
            by_department=by_department,
        )
        return resumen.to_dict()
    finally:
        con.close()
