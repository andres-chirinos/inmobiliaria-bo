"""Sincronizador determinístico de metadatos ODKN v0.3/v0.4 tras cada extracción.

Recalcula hashes SHA-256, tamaños de distribuciones y cobertura temporal en el
bundle `odkn/` sin alterar el cuerpo narrativo ni escribir `verified[]`.
"""

from __future__ import annotations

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
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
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
                return _update_contract_hashes(fm, _root)

            if _replace_yaml_frontmatter(md, _upd_cls):
                stats["updated_files"].append(str(md.relative_to(repo_root)))

    # 2. Dataset principal: sincroniza contratos locales + distribuciones remotas (data/listings.*)
    listings_md = bundle_root / "datasets" / "listings.md"
    if listings_md.exists():
        records = read_parquet_records(listings_pq) if listings_pq.exists() else []
        dates = sorted({r["snapshot_date"] for r in records if r.get("snapshot_date")})
        history_records = read_parquet_records(history_pq) if history_pq.exists() else []
        hist_dates = sorted({r["snapshot_date"] for r in history_records if r.get("snapshot_date")})
        all_dates = sorted(set(dates) | set(hist_dates))

        dist_local_map: dict[str, Path] = {
            "data/listings.parquet": listings_pq,
            "data/listings.csv": listings_csv,
            "data/price_history.parquet": history_pq,
        }

        def _upd_dataset(fm: dict[str, Any]) -> bool:
            changed = _update_contract_hashes(fm, bundle_root)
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
            if all_dates:
                cov = x_odkn.setdefault("coverage", {}).setdefault("temporal", {})
                if cov.get("start") is None or all_dates[0] < str(cov.get("start")):
                    cov["start"] = all_dates[0]
                    changed = True
                if cov.get("end") != all_dates[-1]:
                    cov["end"] = all_dates[-1]
                    changed = True
            if changed:
                fm["generated"] = {"by": "inmobiliaria-bo-etl/0.1", "at": now_iso}
            return changed

        if _replace_yaml_frontmatter(listings_md, _upd_dataset):
            stats["updated_files"].append(str(listings_md.relative_to(repo_root)))

    # 3. Actualiza max_bytes_hint en sidecar de acceso si las distribuciones crecieron
    access_file = bundle_root / ".odkn" / "access" / "datasets" / "listings.access.json"
    if access_file.exists():
        access = json.loads(access_file.read_text(encoding="utf-8"))
        changed_acc = False
        for res in access.get("resources") or []:
            ref = str(res.get("distribution_ref") or "")
            for suffix, local_file in (
                ("data/listings.parquet", listings_pq),
                ("data/listings.csv", listings_csv),
                ("data/price_history.parquet", history_pq),
            ):
                if ref.endswith(suffix) and local_file.exists():
                    hint = max(1048576, int(local_file.stat().st_size * 2))
                    if res.get("max_bytes_hint") != hint:
                        res["max_bytes_hint"] = hint
                        changed_acc = True
        if changed_acc:
            access_file.write_text(json.dumps(access, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            stats["updated_files"].append(str(access_file.relative_to(repo_root)))

    # 4. Sincroniza resto de conceptos en datasets/ si existen
    ds_dir = bundle_root / "datasets"
    for md in sorted(ds_dir.glob("*.md")):
        if md.name in ("index.md", "listings.md"):
            continue
        if _replace_yaml_frontmatter(md, lambda fm: _update_contract_hashes(fm, bundle_root)):
            stats["updated_files"].append(str(md.relative_to(repo_root)))

    logger.info("ODKN sync completo. Archivos actualizados: %s", stats["updated_files"])
    return stats
