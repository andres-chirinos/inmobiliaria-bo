"""Modelos tipados, validadores y utilidades de privacidad para RENAPSI."""

from __future__ import annotations

import re
import urllib.parse
import uuid
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

TipoDocumento = Literal["CI", "CIE"]

_ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_UUID_HYPHEN_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_CTRL_OR_SPACE_RE = re.compile(r"[\s\x00-\x1f\x7f]")

REDACTED_NIT = "[redacted]"
REDACTED_UNIPERSONAL_NAME = "[unipersonal withheld]"


class RenapsiError(RuntimeError):
    """Error base del SDK y CLI RENAPSI."""


class RenapsiValidationError(RenapsiError):
    """Entrada inválida antes o después de llamar a la API."""


class RenapsiPrivacyError(RenapsiError):
    """Operación bloqueada fail-closed por política de protección de datos personales."""


class RenapsiNotFoundError(RenapsiError):
    """Recurso no encontrado (HTTP 404 o ausente en snapshot offline)."""


class RenapsiApiError(RenapsiError):
    """Error de red, HTTP 5xx o envoltorio NestJS malformado."""


class RenapsiRateLimitError(RenapsiApiError):
    """Se agotaron los reintentos por HTTP 429 Too Many Requests."""


class RenapsiDataNotFoundError(RenapsiError):
    """Faltan archivos locales requeridos para modo offline o cobertura DuckDB."""


def normalize_iso_date(value: Any) -> str:
    """Extrae fecha ISO ``YYYY-MM-DD`` o devuelve cadena vacía."""
    if not value:
        return ""
    match = _ISO_DATE_RE.match(str(value).strip())
    return match.group(1) if match else ""


def is_unipersonal(value: Any, *, strict_bool: bool = False) -> bool:
    """Determina fail-closed si un registro corresponde a empresa unipersonal.

    - Con ``strict_bool=True`` (JSON en vivo): solo ``value is False`` se
      considera persona jurídica pública.
    - Por defecto (lectura offline CSV/Parquet): solo ``False`` booleano o
      cadenas explícitas ``"false"``/``"0"``. Valores nulos o inesperados se
      tratan como unipersonales para impedir fugas accidentales de PII.
    """
    if value is False:
        return False
    if strict_bool:
        return True
    if value is True:
        return True
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"false", "0"}:
            return False
        if norm in {"true", "1"}:
            return True
    return True


def mask_empresa_dict(
    row: Mapping[str, Any],
    include_unipersonal: bool = False,
    *,
    for_detail: bool = False,
    strict_bool: bool = False,
) -> dict[str, Any] | None:
    """Aplica la política fail-closed de ocultamiento para registros unipersonales.

    - En listados (``for_detail=False``): devuelve ``None`` para excluir el registro
      cuando ``unipersonal`` es verdadero y ``include_unipersonal`` es falso.
    - En detalle (``for_detail=True``): reemplaza ``nit`` por ``"[redacted]"``,
      ``razon_social`` por ``"[unipersonal withheld]"`` y limpia ``agentes``.
    """
    out = dict(row)
    uni = is_unipersonal(out.get("unipersonal", True), strict_bool=strict_bool)
    if uni and not include_unipersonal:
        if not for_detail:
            return None
        out["nit"] = REDACTED_NIT
        out["razon_social"] = REDACTED_UNIPERSONAL_NAME
        out["unipersonal"] = True
        if "agentes" in out:
            out["agentes"] = []
        if "agentes_count" in out:
            out["agentes_count"] = 0
        return out
    out["unipersonal"] = uni
    return out


def sanitize_secret(text: str, secret: str | None) -> str:
    """Reemplaza cualquier aparición literal, numérica o URL-codificada de un documento."""
    cleaned = str(text)
    if not secret:
        return cleaned
    variants: set[str] = set()
    raw = str(secret)
    stripped = raw.strip()
    bases: set[str] = {raw, stripped, stripped.upper(), stripped.lower()}
    digits_only = re.sub(r"\D", "", stripped)
    if len(digits_only) >= 4:
        bases.add(digits_only)
    for run in re.findall(r"\d+", stripped):
        if len(run) >= 4:
            bases.add(run)
    for base in bases:
        if len(base) >= 3:
            variants.add(base)
            quoted = urllib.parse.quote(base, safe="")
            quoted_plus = urllib.parse.quote_plus(base)
            variants.add(quoted)
            variants.add(quoted.lower())
            variants.add(quoted_plus)
            variants.add(quoted_plus.lower())
    for token in sorted(variants, key=len, reverse=True):
        if token in cleaned:
            cleaned = cleaned.replace(token, "[redacted]")
    return cleaned


def validate_filtro(filtro: str) -> str:
    """Valida que ``filtro`` tenga al menos 3 caracteres tras recorte."""
    if not isinstance(filtro, str):
        raise RenapsiValidationError("El filtro de búsqueda debe ser una cadena de texto.")
    cleaned = filtro.strip()
    if len(cleaned) < 3:
        raise RenapsiValidationError(
            "Ingrese al menos 3 caracteres del NIT o la razón social."
        )
    return cleaned


def validate_pagination(limite: int, pagina: int) -> tuple[int, int]:
    """Valida ``5 <= limite <= 100`` y ``pagina >= 1`` según el contrato NestJS."""
    if isinstance(limite, bool) or not isinstance(limite, int):
        raise RenapsiValidationError("El parámetro 'limite' debe ser un número entero.")
    if not (5 <= limite <= 100):
        raise RenapsiValidationError("El parámetro 'limite' debe estar entre 5 y 100.")
    if isinstance(pagina, bool) or not isinstance(pagina, int):
        raise RenapsiValidationError("El parámetro 'pagina' debe ser un número entero.")
    if pagina < 1:
        raise RenapsiValidationError("El parámetro 'pagina' debe ser mayor o igual a 1.")
    return limite, pagina


def validate_empresa_uuid(empresa_id: str) -> str:
    """Valida estrictamente que el identificador sea un UUID con guiones (no NIT)."""
    if not isinstance(empresa_id, str):
        raise RenapsiValidationError("El identificador de empresa debe ser un UUID válido.")
    cleaned = empresa_id.strip()
    if not _UUID_HYPHEN_RE.fullmatch(cleaned):
        raise RenapsiValidationError(
            "El identificador de empresa debe ser un UUID válido (no se acepta NIT)."
        )
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError as exc:
        raise RenapsiValidationError(
            "El identificador de empresa debe ser un UUID válido."
        ) from exc
    return str(parsed)


def validate_agente_params(tipo_documento: str, nro_documento: str) -> tuple[TipoDocumento, str]:
    """Valida ``tipoDocumento`` (``CI``|``CIE``) y longitud ``4..10`` de ``nroDocumento``.

    Nunca incluye el valor de ``nro_documento`` en los mensajes de error.
    """
    tipo_raw = str(tipo_documento or "").strip().upper()
    if tipo_raw not in ("CI", "CIE"):
        raise RenapsiValidationError(
            "El tipo de documento debe ser 'CI' o 'CIE'."
        )
    if not isinstance(nro_documento, str):
        raise RenapsiValidationError("El número de documento debe ser una cadena válida.")
    nro_clean = nro_documento.strip()
    if not (4 <= len(nro_clean) <= 10):
        raise RenapsiValidationError(
            "El número de documento debe tener entre 4 y 10 caracteres tras recorte."
        )
    if _CTRL_OR_SPACE_RE.search(nro_clean):
        raise RenapsiValidationError(
            "El número de documento no puede contener espacios internos ni caracteres de control."
        )
    tipo_doc: TipoDocumento = "CI" if tipo_raw == "CI" else "CIE"
    return tipo_doc, nro_clean


@dataclass(frozen=True)
class EmpresaResumen:
    """Resumen de empresa devuelto por búsqueda en vivo u offline."""

    id: str
    nit: str
    razon_social: str
    vigente: bool
    fecha_vigencia: str
    unipersonal: bool
    agentes_count: int | None = None
    detail_fetched: bool | None = None
    snapshot_date: str | None = None
    scraped_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "nit": self.nit,
            "razon_social": self.razon_social,
            "vigente": self.vigente,
            "fecha_vigencia": self.fecha_vigencia,
            "unipersonal": self.unipersonal,
        }
        if self.agentes_count is not None:
            payload["agentes_count"] = self.agentes_count
        if self.detail_fetched is not None:
            payload["detail_fetched"] = self.detail_fetched
        if self.snapshot_date is not None:
            payload["snapshot_date"] = self.snapshot_date
        if self.scraped_at is not None:
            payload["scraped_at"] = self.scraped_at
        return payload


@dataclass(frozen=True)
class AgenteVinculado:
    """Agente vinculado actualmente a una empresa RENAPSI (sin CI)."""

    nombre: str
    desde: str

    def to_dict(self) -> dict[str, str]:
        return {"nombre": self.nombre, "desde": self.desde}


@dataclass(frozen=True)
class EmpresaDetalle:
    """Detalle completo de una empresa RENAPSI y sus agentes vinculados."""

    id: str
    nit: str
    razon_social: str
    vigente: bool
    fecha_vigencia: str
    unipersonal: bool
    agentes: list[AgenteVinculado] = field(default_factory=list)
    snapshot_date: str | None = None
    scraped_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "nit": self.nit,
            "razon_social": self.razon_social,
            "vigente": self.vigente,
            "fecha_vigencia": self.fecha_vigencia,
            "unipersonal": self.unipersonal,
            "agentes_count": len(self.agentes),
            "agentes": [a.to_dict() for a in self.agentes],
        }
        if self.snapshot_date is not None:
            payload["snapshot_date"] = self.snapshot_date
        if self.scraped_at is not None:
            payload["scraped_at"] = self.scraped_at
        return payload


@dataclass(frozen=True)
class AgenteEmpresaVinculo:
    """Vínculo empresa devuelto al consultar un agente por documento exacto."""

    razon_social: str
    nit: str
    desde: str

    def to_dict(self) -> dict[str, str]:
        return {
            "razon_social": self.razon_social,
            "nit": self.nit,
            "desde": self.desde,
        }


@dataclass(frozen=True)
class AgenteConsulta:
    """Resultado de consulta puntual de agente.

    Por protección de datos personales, este modelo NUNCA almacena ni imprime
    el número de documento consultado (``nro_documento``).
    """

    nombre: str
    vigente: bool
    fecha_vigencia: str
    tipo_documento: TipoDocumento
    empresas: list[AgenteEmpresaVinculo] = field(default_factory=list)

    def __repr__(self) -> str:
        return (
            f"AgenteConsulta(tipo_documento={self.tipo_documento!r}, "
            f"vigente={self.vigente!r}, fecha_vigencia={self.fecha_vigencia!r}, "
            f"empresas_count={len(self.empresas)})"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "tipo_documento": self.tipo_documento,
            "nombre": self.nombre,
            "vigente": self.vigente,
            "fecha_vigencia": self.fecha_vigencia,
            "empresas": [e.to_dict() for e in self.empresas],
        }


@dataclass(frozen=True)
class EmpresasBusquedaResultado:
    """Resultado paginado de búsqueda de empresas RENAPSI."""

    total: int
    api_total: int
    pagina: int
    limite: int
    filas: list[EmpresaResumen]
    withheld_unipersonal_count: int = 0
    mode: str = "live"

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "total": self.total,
            "api_total": self.api_total,
            "returned_count": len(self.filas),
            "pagina": self.pagina,
            "limite": self.limite,
            "withheld_unipersonal_count": self.withheld_unipersonal_count,
            "filas": [item.to_dict() for item in self.filas],
        }


@dataclass(frozen=True)
class CoberturaResumen:
    """Resumen de cobertura formal del mercado calculado con DuckDB."""

    total_listings: int
    matched_listings: int
    unmatched_listings: int
    sin_agencia_listings: int
    covered_listings_pct: float
    by_source: list[dict[str, Any]]
    by_source_status: list[dict[str, Any]]
    by_department: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
