"""Lector offline del snapshot corporativo RENAPSI (Parquet con respaldo CSV)."""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from inmobiliaria_bo.renapsi.models import (
    AgenteVinculado,
    EmpresaDetalle,
    EmpresaResumen,
    EmpresasBusquedaResultado,
    RenapsiDataNotFoundError,
    RenapsiNotFoundError,
    RenapsiPrivacyError,
    RenapsiValidationError,
    is_unipersonal,
    mask_empresa_dict,
    normalize_iso_date,
    validate_empresa_uuid,
    validate_filtro,
    validate_pagination,
)


def _repo_root_fallback() -> Path:
    return Path(__file__).resolve().parents[2]


def resolve_default_data_dir(data_dir: Path | str | None = None) -> Path:
    """Resuelve ``data_dir`` explícito, ``./data`` en cwd o raíz del paquete."""
    if data_dir is not None:
        return Path(data_dir)
    cwd_data = Path.cwd() / "data"
    if cwd_data.is_dir():
        return cwd_data
    return _repo_root_fallback() / "data"


def resolve_default_odkn_dir(odkn_dir: Path | str | None = None) -> Path:
    """Resuelve ``odkn_dir`` explícito, ``./odkn`` en cwd o raíz del paquete."""
    if odkn_dir is not None:
        return Path(odkn_dir)
    cwd_odkn = Path.cwd() / "odkn"
    if cwd_odkn.is_dir():
        return cwd_odkn
    return _repo_root_fallback() / "odkn"


def _parse_bool_cell(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, int):
        return value != 0
    return str(value).strip().lower() in {"true", "1", "yes"}


def _parse_int_cell(value: Any) -> int:
    if isinstance(value, bool) or value is None or value == "":
        return 0
    try:
        return int(str(value).strip())
    except ValueError:
        return 0


def _read_table_rows(data_dir: Path, stem: str) -> list[dict[str, str]]:
    """Lee ``<stem>.parquet`` o ``<stem>.csv`` conservando columnas como texto."""
    pq_path = data_dir / f"{stem}.parquet"
    csv_path = data_dir / f"{stem}.csv"

    if pq_path.exists():
        try:
            table = pq.read_table(pq_path)
            cols = table.column_names
            pydict = table.to_pydict()
            num_rows = table.num_rows
            rows: list[dict[str, str]] = []
            for idx in range(num_rows):
                row: dict[str, str] = {}
                for col in cols:
                    val = pydict[col][idx]
                    if val is None:
                        row[col] = ""
                    elif isinstance(val, bool):
                        row[col] = "true" if val else "false"
                    else:
                        row[col] = str(val)
                rows.append(row)
            return rows
        except (pa.ArrowInvalid, pa.ArrowException, OSError) as exc:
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
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            return [
                {str(k): ("" if v is None else str(v)) for k, v in raw.items() if k is not None}
                for raw in reader
            ]

    raise RenapsiDataNotFoundError(
        f"No se encontró el snapshot '{stem}.parquet' ni '{stem}.csv' en {data_dir}."
    )


def buscar_empresas_offline(
    filtro: str,
    limite: int = 20,
    pagina: int = 1,
    *,
    data_dir: Path | str | None = None,
    include_unipersonal: bool = False,
) -> EmpresasBusquedaResultado:
    """Busca empresas en el snapshot local por subcadena en razón social o NIT."""
    cleaned_filtro = validate_filtro(filtro)
    valid_limite, valid_pagina = validate_pagination(limite, pagina)
    resolved_dir = resolve_default_data_dir(data_dir)
    rows = _read_table_rows(resolved_dir, "renapsi_empresas")

    needle = cleaned_filtro.lower()
    matched: list[EmpresaResumen] = []
    withheld = 0

    for raw in rows:
        razon = raw.get("razon_social", "").strip()
        nit = raw.get("nit", "").strip()
        if needle not in razon.lower() and needle not in nit.lower():
            continue
        masked = mask_empresa_dict(
            raw,
            include_unipersonal=include_unipersonal,
            for_detail=False,
        )
        if masked is None:
            withheld += 1
            continue
        matched.append(
            EmpresaResumen(
                id=raw.get("id", "").strip(),
                nit=str(masked.get("nit") or "").strip(),
                razon_social=str(masked.get("razon_social") or "").strip(),
                vigente=_parse_bool_cell(raw.get("vigente")),
                fecha_vigencia=normalize_iso_date(raw.get("fecha_vigencia")),
                unipersonal=bool(masked.get("unipersonal")),
                agentes_count=_parse_int_cell(raw.get("agentes_count")),
                detail_fetched=_parse_bool_cell(raw.get("detail_fetched")),
                snapshot_date=raw.get("snapshot_date", "").strip() or None,
                scraped_at=raw.get("scraped_at", "").strip() or None,
            )
        )

    matched.sort(key=lambda item: (item.razon_social.lower(), item.nit, item.id))
    start = (valid_pagina - 1) * valid_limite
    page = matched[start : start + valid_limite]

    return EmpresasBusquedaResultado(
        total=len(matched),
        api_total=len(matched) + withheld,
        pagina=valid_pagina,
        limite=valid_limite,
        filas=page,
        withheld_unipersonal_count=withheld,
        mode="offline",
    )


def obtener_empresa_offline(
    empresa_id: str,
    *,
    data_dir: Path | str | None = None,
    include_unipersonal: bool = False,
    mask_unipersonal: bool = False,
) -> EmpresaDetalle:
    """Obtiene una empresa y sus agentes vinculados desde el snapshot local."""
    valid_id = validate_empresa_uuid(empresa_id)
    resolved_dir = resolve_default_data_dir(data_dir)
    empresas_rows = _read_table_rows(resolved_dir, "renapsi_empresas")

    target: dict[str, str] | None = None
    for row in empresas_rows:
        if row.get("id", "").strip().lower() == valid_id.lower():
            target = row
            break
    if target is None:
        raise RenapsiNotFoundError("No se encontró la empresa en el snapshot offline.")

    uni = is_unipersonal(target.get("unipersonal", "true"))
    if uni and not include_unipersonal:
        if not mask_unipersonal:
            raise RenapsiPrivacyError(
                "Registro unipersonal restringido por política de privacidad. "
                "Use --include-unipersonal para acceso explícito."
            )
        masked = mask_empresa_dict(target, include_unipersonal=False, for_detail=True) or {}
        return EmpresaDetalle(
            id=valid_id,
            nit=str(masked.get("nit") or "[redacted]"),
            razon_social=str(masked.get("razon_social") or "[unipersonal withheld]"),
            vigente=_parse_bool_cell(target.get("vigente")),
            fecha_vigencia=normalize_iso_date(target.get("fecha_vigencia")),
            unipersonal=True,
            agentes=[],
            snapshot_date=target.get("snapshot_date", "").strip() or None,
            scraped_at=target.get("scraped_at", "").strip() or None,
        )

    agentes_rows = _read_table_rows(resolved_dir, "renapsi_agentes_vinculados")
    agentes: list[AgenteVinculado] = []
    for ag in agentes_rows:
        if ag.get("empresa_id", "").strip().lower() == valid_id.lower():
            agentes.append(
                AgenteVinculado(
                    nombre=ag.get("agente_nombre", "").strip(),
                    desde=normalize_iso_date(ag.get("vinculado_desde")),
                )
            )
    agentes.sort(key=lambda item: (item.nombre.lower(), item.desde))

    return EmpresaDetalle(
        id=target.get("id", "").strip(),
        nit=target.get("nit", "").strip(),
        razon_social=target.get("razon_social", "").strip(),
        vigente=_parse_bool_cell(target.get("vigente")),
        fecha_vigencia=normalize_iso_date(target.get("fecha_vigencia")),
        unipersonal=uni,
        agentes=agentes,
        snapshot_date=target.get("snapshot_date", "").strip() or None,
        scraped_at=target.get("scraped_at", "").strip() or None,
    )


def listar_agentes_vinculados_offline(
    filtro: str | None = None,
    empresa_id: str | None = None,
    nit: str | None = None,
    limite: int = 50,
    *,
    data_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Lista agentes vinculados a empresas jurídicas desde el snapshot offline (sin CI)."""
    if isinstance(limite, bool) or not isinstance(limite, int) or not (1 <= limite <= 500):
        raise RenapsiValidationError("El parámetro 'limite' debe estar entre 1 y 500.")

    norm_empresa_id: str | None = None
    if empresa_id is not None and str(empresa_id).strip():
        norm_empresa_id = validate_empresa_uuid(str(empresa_id)).lower()

    norm_nit = str(nit).strip() if nit is not None and str(nit).strip() else None
    needle = str(filtro).strip().lower() if filtro is not None and str(filtro).strip() else None

    resolved_dir = resolve_default_data_dir(data_dir)
    corporate_ids: set[str] | None = None
    if (resolved_dir / "renapsi_empresas.parquet").exists() or (
        resolved_dir / "renapsi_empresas.csv"
    ).exists():
        empresas_rows = _read_table_rows(resolved_dir, "renapsi_empresas")
        corporate_ids = {
            r.get("id", "").strip().lower()
            for r in empresas_rows
            if r.get("id", "").strip() and not is_unipersonal(r.get("unipersonal", "true"))
        }

    rows = _read_table_rows(resolved_dir, "renapsi_agentes_vinculados")

    matches: list[dict[str, str]] = []
    for raw in rows:
        emp_id = raw.get("empresa_id", "").strip()
        if corporate_ids is not None and emp_id.lower() not in corporate_ids:
            continue
        emp_nit = raw.get("empresa_nit", "").strip()
        emp_name = raw.get("empresa_razon_social", "").strip()
        agente_nombre = raw.get("agente_nombre", "").strip()
        vinculado_desde = normalize_iso_date(raw.get("vinculado_desde"))

        if norm_empresa_id is not None and emp_id.lower() != norm_empresa_id:
            continue
        if norm_nit is not None and emp_nit != norm_nit:
            continue
        if needle is not None and (
            needle not in agente_nombre.lower()
            and needle not in emp_name.lower()
            and needle not in emp_nit.lower()
        ):
            continue

        matches.append(
            {
                "empresa_id": emp_id,
                "empresa_nit": emp_nit,
                "empresa_razon_social": emp_name,
                "agente_nombre": agente_nombre,
                "vinculado_desde": vinculado_desde,
                "snapshot_date": raw.get("snapshot_date", "").strip(),
                "scraped_at": raw.get("scraped_at", "").strip(),
            }
        )

    matches.sort(
        key=lambda r: (
            r["empresa_nit"],
            r["empresa_id"],
            r["agente_nombre"].lower(),
            r["vinculado_desde"],
        )
    )
    page = matches[:limite]
    return {
        "mode": "offline",
        "total": len(matches),
        "returned_count": len(page),
        "limite": limite,
        "agentes": page,
    }
