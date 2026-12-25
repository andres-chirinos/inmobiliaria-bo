"""Sincronizador determinístico de metadatos ODKN v0.3/v0.4 tras cada extracción.

Recalcula hashes SHA-256, tamaños de distribuciones y cobertura temporal en el
bundle `odkn/` sin alterar el cuerpo narrativo ni escribir `verified[]`.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from pathlib import Path
from typing import Any

import yaml

from .common import read_parquet_records, sha256_file, utc_now_iso

logger = logging.getLogger(__name__)


def _replace_yaml_frontmatter(md_path: Path, updater: Any) -> bool:
    """Lee un concepto .md, aplica `updater(frontmatter)` y reescribe preservando el cuerpo."""
    text = md_path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    if not m:
        raise ValueError(f"Sin frontmatter YAML en {md_path}")
    fm = yaml.safe_load(m.group(1))
    body = m.group(2)
    changed = updater(fm)
    if not changed:
        return False
    dumped = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=100)
    new_text = f"---\n{dumped}---\n{body}"
    md_path.write_text(new_text, encoding="utf-8", newline="\n")
    return True


def _update_contract_hashes(fm: dict[str, Any], bundle_root: Path) -> bool:
    changed = False
    x_odkn = fm.get("x-odkn") or {}
    for section in ("metadata", "contracts", "distributions"):
        entries = x_odkn.get(section) or []
        for entry in entries:
            local_path = entry.get("path")
            if not local_path:
                continue
            target = bundle_root / local_path.lstrip("/")
            if not target.exists():
                continue
            digest = sha256_file(target)
            if entry.get("sha256") != digest:
                entry["sha256"] = digest
                changed = True
            if section == "distributions":
                size = target.stat().st_size
                if entry.get("byte_size") != size:
                    entry["byte_size"] = size
                    changed = True
    return changed


def _update_remote_distributions(
    fm: dict[str, Any],
    dist_local_map: dict[str, Path],
) -> bool:
    changed = False
    x_odkn = fm.setdefault("x-odkn", {})
    for dist in x_odkn.get("distributions") or []:
        ref = str(dist.get("ref") or "")
        for suffix, local_file in dist_local_map.items():
            if ref.endswith(suffix) and local_file.exists():
                digest = sha256_file(local_file)
                size = local_file.stat().st_size
                if dist.get("sha256") != digest:
                    dist["sha256"] = digest
                    changed = True
                if dist.get("byte_size") != size:
                    dist["byte_size"] = size
                    changed = True
    return changed


def _update_access_hints(
    access_file: Path,
    ref_local_map: dict[str, Path],
    *,
    min_bytes: int,
    bundle_root: Path | None = None,
) -> bool:
    if not access_file.exists():
        return False
    access = json.loads(access_file.read_text(encoding="utf-8"))
    changed_acc = False
    for res in access.get("resources") or []:
        ref = str(res.get("distribution_ref") or "")
        if not ref:
            continue
        target: Path | None = None
        for suffix, local_file in ref_local_map.items():
            if ref.endswith(suffix) and local_file.exists():
                target = local_file
                break
        if target is None and bundle_root is not None and not ref.startswith(("http://", "https://")):
            candidate = bundle_root / ref.lstrip("/")
            if candidate.exists():
                target = candidate
        if target is None:
            continue
        hint = max(min_bytes, int(target.stat().st_size * 2))
        if res.get("max_bytes_hint") != hint:
            res["max_bytes_hint"] = hint
            changed_acc = True
    if changed_acc:
        access_file.write_text(
            json.dumps(access, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return changed_acc


def _update_temporal_coverage(fm: dict[str, Any], dates: list[str]) -> bool:
    if not dates:
        return False
    changed = False
    x_odkn = fm.setdefault("x-odkn", {})
    cov = x_odkn.setdefault("coverage", {}).setdefault("temporal", {})
    if cov.get("start") is None or dates[0] < str(cov.get("start")):
        cov["start"] = dates[0]
        changed = True
    if cov.get("end") != dates[-1]:
        cov["end"] = dates[-1]
        changed = True
    return changed


def _snapshot_dates_from_parquet(parquet_path: Path) -> list[str]:
    if not parquet_path.exists():
        return []
    records = read_parquet_records(parquet_path)
    return sorted({str(r["snapshot_date"]) for r in records if r.get("snapshot_date")})


def sync_bundle(repo_root: Path) -> dict[str, Any]:
    """Actualiza hashes, tamaños y cobertura del bundle ODKN en `repo_root/odkn`."""
    bundle_root = repo_root / "odkn"
    data_dir = repo_root / "data"
    listings_pq = data_dir / "listings.parquet"
    listings_csv = data_dir / "listings.csv"
    history_pq = data_dir / "price_history.parquet"

    now_iso = utc_now_iso()
    stats: dict[str, Any] = {"synced_at": now_iso, "updated_files": []}

    # 1. Clasificaciones locales: sincroniza sha256 de CSVs, schemas y datapackage.yaml
    cls_dir = bundle_root / "classifications"
    if cls_dir.exists():
        for md in sorted(cls_dir.glob("*.md")):
            if md.name == "index.md":
                continue

            def _upd_cls(fm: dict[str, Any], _root: Path = bundle_root) -> bool:
                changed = _update_contract_hashes(fm, _root)
                if changed:
                    fm["generated"] = {"by": "inmobiliaria-bo-etl/0.1", "at": now_iso}
                return changed

            if _replace_yaml_frontmatter(md, _upd_cls):
                stats["updated_files"].append(str(md.relative_to(repo_root)))

    # 2. Dataset principal: sincroniza contratos locales + distribuciones remotas (data/listings.*)
    listings_md = bundle_root / "datasets" / "listings.md"
    listings_dist_map: dict[str, Path] = {
        "data/listings.parquet": listings_pq,
        "data/listings.csv": listings_csv,
        "data/price_history.parquet": history_pq,
    }
    if listings_md.exists():
        dates = _snapshot_dates_from_parquet(listings_pq)
        hist_dates = _snapshot_dates_from_parquet(history_pq)
        all_dates = sorted(set(dates) | set(hist_dates))

        def _upd_dataset(fm: dict[str, Any]) -> bool:
            changed = _update_contract_hashes(fm, bundle_root)
            changed |= _update_remote_distributions(fm, listings_dist_map)
            changed |= _update_temporal_coverage(fm, all_dates)
            if changed:
                fm["generated"] = {"by": "inmobiliaria-bo-etl/0.1", "at": now_iso}
            return changed

        if _replace_yaml_frontmatter(listings_md, _upd_dataset):
            stats["updated_files"].append(str(listings_md.relative_to(repo_root)))

    # 3. Actualiza max_bytes_hint en sidecar de acceso si las distribuciones crecieron
    access_file = bundle_root / ".odkn" / "access" / "datasets" / "listings.access.json"
    if _update_access_hints(access_file, listings_dist_map, min_bytes=1048576):
        stats["updated_files"].append(str(access_file.relative_to(repo_root)))

    # 4. Datasets RENAPSI: contratos locales + distribuciones remotas + sidecars de acceso
    renapsi_datasets: dict[str, dict[str, Path]] = {
        "renapsi_empresas.md": {
            "data/renapsi_empresas.parquet": data_dir / "renapsi_empresas.parquet",
            "data/renapsi_empresas.csv": data_dir / "renapsi_empresas.csv",
        },
        "renapsi_agentes_vinculados.md": {
            "data/renapsi_agentes_vinculados.parquet": data_dir / "renapsi_agentes_vinculados.parquet",
            "data/renapsi_agentes_vinculados.csv": data_dir / "renapsi_agentes_vinculados.csv",
        },
    }
    ds_dir = bundle_root / "datasets"
    for md_name, dist_map in renapsi_datasets.items():
        ds_md = ds_dir / md_name
        stem = Path(md_name).stem
        if ds_md.exists():
            pq_path = next((p for k, p in dist_map.items() if k.endswith(".parquet")), None)
            snap_dates = _snapshot_dates_from_parquet(pq_path) if pq_path else []

            def _upd_renapsi_ds(
                fm: dict[str, Any],
                _dist_map: dict[str, Path] = dist_map,
                _dates: list[str] = snap_dates,
            ) -> bool:
                changed = _update_contract_hashes(fm, bundle_root)
                changed |= _update_remote_distributions(fm, _dist_map)
                changed |= _update_temporal_coverage(fm, _dates)
                if changed:
                    fm["generated"] = {"by": "inmobiliaria-bo-etl/0.1", "at": now_iso}
                return changed

            if _replace_yaml_frontmatter(ds_md, _upd_renapsi_ds):
                stats["updated_files"].append(str(ds_md.relative_to(repo_root)))

        ds_access = bundle_root / ".odkn" / "access" / "datasets" / f"{stem}.access.json"
        if _update_access_hints(ds_access, dist_map, min_bytes=1048576):
            stats["updated_files"].append(str(ds_access.relative_to(repo_root)))

    # 5. Sincroniza resto de conceptos en datasets/ si existen
    handled_datasets = {"index.md", "listings.md", *renapsi_datasets.keys()}
    if ds_dir.exists():
        for md in sorted(ds_dir.glob("*.md")):
            if md.name in handled_datasets:
                continue
            if _replace_yaml_frontmatter(md, lambda fm: _update_contract_hashes(fm, bundle_root)):
                stats["updated_files"].append(str(md.relative_to(repo_root)))

    # 6. Servicios (data-service): sincroniza sha256 del contrato OpenAPI local
    svc_dir = bundle_root / "services"
    if svc_dir.exists():
        for md in sorted(svc_dir.glob("*.md")):
            if md.name == "index.md":
                continue

            def _upd_svc(fm: dict[str, Any], _root: Path = bundle_root) -> bool:
                changed = _update_contract_hashes(fm, _root)
                if changed:
                    fm["generated"] = {"by": "inmobiliaria-bo-etl/0.1", "at": now_iso}
                return changed

            if _replace_yaml_frontmatter(md, _upd_svc):
                stats["updated_files"].append(str(md.relative_to(repo_root)))

    # 7. Crosswalks locales: sincroniza hashes/tamaños y max_bytes_hint en .odkn/access/crosswalks/
    cw_dir = bundle_root / "crosswalks"
    if cw_dir.exists():
        for md in sorted(cw_dir.glob("*.md")):
            if md.name == "index.md":
                continue

            def _upd_cw(fm: dict[str, Any], _root: Path = bundle_root) -> bool:
                changed = _update_contract_hashes(fm, _root)
                if changed:
                    fm["generated"] = {"by": "inmobiliaria-bo-etl/0.1", "at": now_iso}
                return changed

            if _replace_yaml_frontmatter(md, _upd_cw):
                stats["updated_files"].append(str(md.relative_to(repo_root)))

            cw_access = bundle_root / ".odkn" / "access" / "crosswalks" / f"{md.stem}.access.json"
            if _update_access_hints(cw_access, {}, min_bytes=65536, bundle_root=bundle_root):
                stats["updated_files"].append(str(cw_access.relative_to(repo_root)))

    logger.info("ODKN sync completo. Archivos actualizados: %s", stats["updated_files"])
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sincroniza hashes SHA-256, tamaños y cobertura temporal del bundle ODKN."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path("."),
        help="Raíz del repositorio inmobiliaria-bo (default: .).",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    sync_bundle(args.repo_root.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
