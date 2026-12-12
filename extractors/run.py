"""Punto de entrada unificado para extractores inmobiliarios de Bolivia (ODKN).

Ejemplos de uso:
  python -m extractors.run --source c21 --max-pages 2
  python -m extractors.run --source all --operations alquiler,anticretico --consolidate --sync-odkn
  python -m extractors.run --consolidate --sync-odkn
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from . import alfa, bieninmuebles, c21, elitegroup, infocasas, remax
from .common import (
    HISTORY_ARROW_SCHEMA,
    HISTORY_COLUMNS,
    deduplicate_records,
    read_parquet_records,
    utc_now_iso,
    utc_today_str,
    write_csv,
    write_parquet,
)
from .sync_odkn import sync_bundle

logger = logging.getLogger(__name__)

EXTRACTORS: dict[str, Callable[..., list[dict[str, Any]]]] = {
    "c21": c21.extract,
    "alfa": alfa.extract,
    "remax": remax.extract,
    "infocasas": infocasas.extract,
    "bieninmuebles": bieninmuebles.extract,
    "elitegroup": elitegroup.extract,
}


def update_price_history(records: list[dict[str, Any]], history_path: Path) -> int:
    """Agrega observaciones diarias deduplicadas por (snapshot_date, listing_uid)."""
    existing = read_parquet_records(history_path)
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for row in existing:
        by_key[(row["snapshot_date"], row["listing_uid"])] = row
    for rec in records:
        if rec.get("price") is None:
            continue
        snap = {col: rec.get(col) for col in HISTORY_COLUMNS}
        by_key[(snap["snapshot_date"], snap["listing_uid"])] = snap
    merged = sorted(by_key.values(), key=lambda r: (r["snapshot_date"], r["listing_uid"]))
    write_parquet(merged, history_path, schema=HISTORY_ARROW_SCHEMA)
    return len(merged)


def consolidate(repo_root: Path) -> dict[str, Any]:
    """Consolida todos los archivos `data/raw/*.parquet` en la tabla maestra."""
    data_dir = repo_root / "data"
    raw_dir = data_dir / "raw"
    all_records: list[dict[str, Any]] = []

    if raw_dir.exists():
        for pq_file in sorted(raw_dir.glob("*.parquet")):
            recs = read_parquet_records(pq_file)
            logger.info("Cargados %d registros desde %s", len(recs), pq_file.name)
            all_records.extend(recs)

    consolidated = deduplicate_records(all_records)
    write_parquet(consolidated, data_dir / "listings.parquet")
    write_csv(consolidated, data_dir / "listings.csv")
    hist_count = update_price_history(consolidated, data_dir / "price_history.parquet")

    summary = {
        "generated_at": utc_now_iso(),
        "snapshot_date": utc_today_str(),
        "total_listings": len(consolidated),
        "price_history_rows": hist_count,
        "by_source": dict(sorted(Counter(r["source"] for r in consolidated).items())),
        "by_operation": dict(sorted(Counter(r["operation"] for r in consolidated).items())),
        "by_department": dict(sorted(Counter(r["department"] or "Sin especificar" for r in consolidated).items())),
        "by_currency": dict(sorted(Counter(r["currency"] or "Sin precio" for r in consolidated).items())),
        "with_coordinates": sum(1 for r in consolidated if r.get("latitude") is not None),
    }
    (data_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    logger.info("Consolidación completa: %d registros totales", len(consolidated))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extractor inmobiliario Bolivia (ODKN)")
    parser.add_argument(
        "--source",
        default="",
        help=f"Fuentes a extraer separadas por coma o 'all' ({', '.join(EXTRACTORS)})",
    )
    parser.add_argument(
        "--operations",
        default="all",
        help="Operaciones separadas por coma (alquiler,anticretico,venta,alquiler_temporal,preventa) o 'all'",
    )
    parser.add_argument("--max-pages", type=int, default=None, help="Tope de páginas por fuente/operación")
    parser.add_argument("--delay", type=float, default=0.25, help="Pausa cortés entre solicitudes (segundos)")
    parser.add_argument("--consolidate", action="store_true", help="Consolida data/raw/*.parquet en data/listings.*")
    parser.add_argument("--sync-odkn", action="store_true", help="Actualiza hashes y cobertura en odkn/")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--fail-on-error", action="store_true", help="Retorna código != 0 si alguna fuente falla")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    ops: set[str] | None = None
    if args.operations and args.operations.strip().lower() != "all":
        ops = {o.strip().lower() for o in args.operations.split(",") if o.strip()}

    raw_dir = args.repo_root / "data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    sources: list[str] = []
    if args.source:
        if args.source.strip().lower() == "all":
            sources = list(EXTRACTORS.keys())
        else:
            sources = [s.strip().lower() for s in args.source.split(",") if s.strip()]

    errors: list[str] = []
    for src in sources:
        if src not in EXTRACTORS:
            logger.error("Fuente desconocida: %s", src)
            errors.append(src)
            continue
        logger.info("Iniciando extractor '%s' (ops=%s, max_pages=%s)", src, ops or "all", args.max_pages)
        try:
            records = EXTRACTORS[src](operations=ops, max_pages=args.max_pages, delay=args.delay)
            if records:
                write_parquet(records, raw_dir / f"{src}.parquet")
                write_csv(records, raw_dir / f"{src}.csv")
                logger.info("Fuente '%s': guardados %d registros en data/raw/%s.*", src, len(records), src)
            else:
                logger.warning("Fuente '%s' devolvió 0 registros; se preserva snapshot previo si existe.", src)
        except Exception as exc:
            logger.exception("Error ejecutando extractor '%s': %s", src, exc)
            errors.append(src)

    if args.consolidate:
        summary = consolidate(args.repo_root)
        print(json.dumps(summary, indent=2, ensure_ascii=False))

    if args.sync_odkn:
        sync_bundle(args.repo_root)

    if errors and args.fail_on_error:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
