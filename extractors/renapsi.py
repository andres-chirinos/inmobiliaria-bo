"""Extractor paginado y respetuoso del padrón público RENAPSI (DGDDUC).

Consulta únicamente los endpoints públicos de empresas:
  - GET {base_url}/publico/renapsi/empresas?filtro=<q>&limite=100&pagina=<p>
  - GET {base_url}/publico/renapsi/empresas/{uuid}

Reglas críticas de privacidad y estabilidad:
  - Nunca usa ``limite=5`` ni ``limite=6`` (omiten filas con comillas ``"`` y
    duplican bordes de página en el backend en vivo). Por defecto usa ``100``.
  - Respeta el límite ``10 req / 60s`` por ruta y por réplica mediante un
    limitador dinámico que honra ``X-Ratelimit-*`` y ``Retry-After``.
  - Excluye estrictamente registros ``unipersonal: true`` (y cualquier valor no
    booleano ``False``) ANTES de escribir salidas o checkpoints, y NUNCA llama
    ``GET /empresas/{id}`` ni registra nombres/NITs de personas naturales. Solo
    conserva conteo agregado e histograma de longitud de NIT.
  - No realiza consultas al endpoint de agentes por CI exacto.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import email.utils
import json
import logging
import math
import os
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import requests

from extractors.common import (
    build_session,
    clean_str,
    utc_now_iso,
    utc_today_str,
    write_csv,
    write_parquet,
)
from extractors.renapsi_crosswalk import strip_ipi

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://certificaciones-api.produccion.gob.bo/api"
DEFAULT_DELAY = 6.1
DEFAULT_LIMITE = 100
DEFAULT_TIMEOUT = 30
DEFAULT_MAX_RETRIES = 5
WILDCARD_QUERY = "%%%"

EMPRESAS_COLUMNS: list[str] = [
    "id",
    "nit",
    "razon_social",
    "vigente",
    "fecha_vigencia",
    "unipersonal",
    "agentes_count",
    "detail_fetched",
    "snapshot_date",
    "scraped_at",
]

EMPRESAS_ARROW_SCHEMA = pa.schema(
    [
        ("id", pa.string()),
        ("nit", pa.string()),
        ("razon_social", pa.string()),
        ("vigente", pa.bool_()),
        ("fecha_vigencia", pa.string()),
        ("unipersonal", pa.bool_()),
        ("agentes_count", pa.int64()),
        ("detail_fetched", pa.bool_()),
        ("snapshot_date", pa.string()),
        ("scraped_at", pa.string()),
    ]
)

AGENTES_COLUMNS: list[str] = [
    "empresa_id",
    "empresa_nit",
    "empresa_razon_social",
    "agente_nombre",
    "vinculado_desde",
    "snapshot_date",
    "scraped_at",
]

AGENTES_ARROW_SCHEMA = pa.schema(
    [
        ("empresa_id", pa.string()),
        ("empresa_nit", pa.string()),
        ("empresa_razon_social", pa.string()),
        ("agente_nombre", pa.string()),
        ("vinculado_desde", pa.string()),
        ("snapshot_date", pa.string()),
        ("scraped_at", pa.string()),
    ]
)

FALLBACK_KEYWORDS: tuple[str, ...] = (
    "s.r",
    "r.l",
    "srl",
    "ltd",
    "s.a",
    "soc",
    "inm",
    "bie",
    "rai",
    "rea",
    "pro",
    "inv",
    "con",
    "arq",
    "cas",
    "gru",
    "cor",
    "edi",
    "des",
    "ser",
    "com",
    "cap",
    "hom",
    "viv",
    "urb",
    "bol",
    "cru",
    "paz",
    "coc",
    "tar",
    "oru",
    "pot",
    "suc",
    "ben",
    "pan",
    "age",
    "bro",
    "ase",
    "ges",
    "adm",
    "sol",
    "int",
    "emp",
    "neg",
    "fin",
    "est",
    "ter",
    "lot",
    "dep",
    *[f"02{d}" for d in range(10)],
    *[f"03{d}" for d in range(10)],
    *[f"04{d}" for d in range(10)],
)

_ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_WAIT_SECONDS = 300.0


class RenapsiExtractionError(RuntimeError):
    """Error explícito durante la extracción o verificación de RENAPSI."""


class WildcardUnavailableError(RenapsiExtractionError):
    """El backend dejó de aceptar comodines SQL LIKE sin escapar."""


@dataclass
class RouteRateState:
    next_allowed_at: float = 0.0
    last_limit: int | None = None
    last_remaining: int | None = None
    last_reset: float | None = None


def parse_retry_after(header_value: str | None, default_seconds: float = 60.0) -> float:
    """Interpreta ``Retry-After`` en segundos o fecha HTTP, acotado a ``[0, 300]``."""
    safe_default = (
        min(MAX_RETRY_WAIT_SECONDS, max(0.0, default_seconds))
        if math.isfinite(default_seconds)
        else 60.0
    )
    if not header_value:
        return safe_default
    raw = header_value.strip()
    if not raw:
        return safe_default
    try:
        secs = float(raw)
    except ValueError:
        secs = None
    if secs is not None:
        if not math.isfinite(secs):
            return safe_default
        return min(MAX_RETRY_WAIT_SECONDS, max(0.0, secs))
    try:
        target = email.utils.parsedate_to_datetime(raw)
        if target.tzinfo is None:
            target = target.replace(tzinfo=dt.UTC)
        delta = (target - dt.datetime.now(dt.UTC)).total_seconds()
        if not math.isfinite(delta):
            return safe_default
        return min(MAX_RETRY_WAIT_SECONDS, max(0.0, delta))
    except (TypeError, ValueError, OverflowError):
        return safe_default


def _parse_optional_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


def _parse_optional_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        val = float(value.strip())
        return val if math.isfinite(val) and val >= 0 else None
    except ValueError:
        return None


def _clean_text(value: Any) -> str:
    """Elimina comentarios HTML y caracteres invisibles IPI preservando el texto."""
    if value is None:
        return ""
    return clean_str(strip_ipi(str(value))) or ""


def _parse_vigente(value: Any) -> bool:
    """Interpreta booleano ``vigente`` de forma estricta (fail-closed False)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"true", "1"}:
            return True
        if norm in {"false", "0"}:
            return False
    return False


def _normalize_iso_date(value: Any) -> str:
    if not value:
        return ""
    match = _ISO_DATE_RE.match(str(value).strip())
    return match.group(1) if match else ""


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp_path, path)


def _validate_envelope(payload: Any, context: str) -> Any:
    if not isinstance(payload, dict):
        raise RenapsiExtractionError(f"Respuesta JSON inválida en {context}: no es un objeto")
    if payload.get("finalizado") is not True:
        msg = clean_str(payload.get("mensaje")) or "sin mensaje"
        raise RenapsiExtractionError(f"Respuesta no finalizada en {context}: {msg}")
    if "datos" not in payload:
        raise RenapsiExtractionError(f"Respuesta sin campo 'datos' en {context}")
    return payload["datos"]


def _nit_length_bucket(nit_value: Any) -> str:
    digits = re.sub(r"\D", "", str(nit_value or ""))
    return str(len(digits))


class RouteRateLimiter:
    """Limitador dinámico por ruta que honra ``X-Ratelimit-*`` y ``delay``."""

    def __init__(
        self,
        default_delay: float = DEFAULT_DELAY,
        *,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float], float] | None = None,
    ) -> None:
        self.default_delay = max(0.0, float(default_delay))
        self.clock_fn = clock_fn
        self.sleep_fn = sleep_fn
        self.jitter_fn = jitter_fn or (lambda base: random.uniform(0.15, 0.65) if base >= 1.0 else 0.0)
        self._routes: dict[str, RouteRateState] = {}

    def _state(self, route: str) -> RouteRateState:
        state = self._routes.get(route)
        if state is None:
            state = RouteRateState()
            self._routes[route] = state
        return state

    def wait(self, route: str) -> None:
        state = self._state(route)
        now = self.clock_fn()
        remaining_wait = state.next_allowed_at - now
        if remaining_wait > 0:
            logger.debug("Rate limit wait on route=%s: %.2fs", route, remaining_wait)
            self.sleep_fn(remaining_wait)

    def record_response(self, route: str, headers: Any) -> None:
        state = self._state(route)
        now = self.clock_fn()
        lower = {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}
        limit = _parse_optional_int(lower.get("x-ratelimit-limit"))
        remaining = _parse_optional_int(lower.get("x-ratelimit-remaining"))
        reset = _parse_optional_float(lower.get("x-ratelimit-reset"))

        state.last_limit = limit
        state.last_remaining = remaining
        state.last_reset = reset

        wait_s = self.default_delay
        if remaining is not None and remaining <= 0:
            if reset is not None:
                bounded_reset = min(max(reset, 0.0), 120.0)
                wait_s = max(wait_s, bounded_reset + self.jitter_fn(bounded_reset))
            else:
                wait_s = max(wait_s, 60.0 + self.jitter_fn(60.0))
        state.next_allowed_at = now + wait_s

    def record_429(self, route: str, retry_after_s: float) -> float:
        bounded = (
            min(MAX_RETRY_WAIT_SECONDS, max(0.0, retry_after_s))
            if math.isfinite(retry_after_s)
            else 60.0
        )
        jitter = self.jitter_fn(bounded)
        wait_s = min(MAX_RETRY_WAIT_SECONDS, max(0.0, bounded + jitter))
        state = self._state(route)
        state.next_allowed_at = self.clock_fn() + wait_s
        return wait_s


class RenapsiExtractor:
    """Cliente de extracción paginada y con filtro de privacidad para RENAPSI."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        delay: float = DEFAULT_DELAY,
        limite: int = DEFAULT_LIMITE,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        session: requests.Session | None = None,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float], float] | None = None,
    ) -> None:
        if not (10 <= limite <= 100):
            raise ValueError(
                f"limite={limite} inválido: debe estar entre 10 y 100 "
                "(limite=5 y limite=6 tienen un bug de omisión/solapamiento en el backend)."
            )
        self.base_url = base_url.rstrip("/")
        self.limite = limite
        self.timeout = timeout
        self.max_retries = max_retries
        # Se usa retries=0 en HTTPAdapter para que este extractor controle
        # explícitamente 429/Retry-After y el limitador por ruta.
        self.session = session or build_session(timeout=timeout, retries=0)
        self.limiter = RouteRateLimiter(
            default_delay=delay,
            clock_fn=clock_fn,
            sleep_fn=sleep_fn,
            jitter_fn=jitter_fn,
        )
        self.sleep_fn = sleep_fn
        self.jitter_fn = self.limiter.jitter_fn

    def _get_json(
        self,
        route_key: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        allow_400: bool = False,
    ) -> tuple[int, Any]:
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            self.limiter.wait(route_key)
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    raise RenapsiExtractionError(
                        f"Error de red en {route_key} tras {attempt + 1} intentos: {type(exc).__name__}"
                    ) from exc
                backoff = min(60.0, (2.0**attempt)) + self.jitter_fn(2.0**attempt)
                logger.warning(
                    "Transient network error on %s (%s); retry %d/%d in %.2fs",
                    route_key,
                    type(exc).__name__,
                    attempt + 1,
                    self.max_retries,
                    backoff,
                )
                self.sleep_fn(backoff)
                continue

            status = int(resp.status_code)
            if status == 429:
                retry_after = parse_retry_after(resp.headers.get("Retry-After"), default_seconds=60.0)
                wait_s = self.limiter.record_429(route_key, retry_after)
                if attempt >= self.max_retries:
                    raise RenapsiExtractionError(
                        f"HTTP 429 persistente en {route_key} tras {attempt + 1} intentos"
                    )
                logger.warning(
                    "HTTP 429 on %s; honoring Retry-After=%.2fs (wait=%.2fs, retry %d/%d)",
                    route_key,
                    retry_after,
                    wait_s,
                    attempt + 1,
                    self.max_retries,
                )
                continue

            self.limiter.record_response(route_key, resp.headers)

            if status in (500, 502, 503, 504):
                if attempt >= self.max_retries:
                    raise RenapsiExtractionError(
                        f"HTTP {status} persistente en {route_key} tras {attempt + 1} intentos"
                    )
                backoff = min(60.0, 2.0**attempt) + self.jitter_fn(2.0**attempt)
                logger.warning(
                    "HTTP %d on %s; retry %d/%d in %.2fs",
                    status,
                    route_key,
                    attempt + 1,
                    self.max_retries,
                    backoff,
                )
                self.sleep_fn(backoff)
                continue

            if status == 400 and allow_400:
                return status, None

            if status != 200:
                raise RenapsiExtractionError(f"HTTP {status} inesperado en {route_key}")

            try:
                payload = resp.json()
            except ValueError as exc:
                raise RenapsiExtractionError(f"JSON inválido en {route_key}") from exc
            return status, payload

        raise RenapsiExtractionError(f"Fallo inesperado en {route_key}: {last_exc}")

    def _consume_list_query(
        self,
        filtro: str,
        *,
        corporate_by_id: dict[str, dict[str, Any]],
        seen_unipersonal_ids: set[str],
        nit_len_histogram: collections.Counter[str],
        allow_400_for_wildcard: bool = False,
        allow_partial: bool = False,
    ) -> tuple[int, bool]:
        """Pagina un término de búsqueda y acumula solo registros corporativos.

        Devuelve ``(total_reportado, completo)``.
        """
        query_seen_ids: set[str] = set()
        expected_total: int | None = None
        pagina = 1

        while True:
            status, payload = self._get_json(
                "empresas_list",
                "/publico/renapsi/empresas",
                params={"filtro": filtro, "limite": self.limite, "pagina": pagina},
                allow_400=allow_400_for_wildcard and pagina == 1,
            )
            if status == 400:
                raise WildcardUnavailableError("La API rechazó filtro='%%%' con HTTP 400.")

            datos = _validate_envelope(payload, f"empresas_list(pagina={pagina})")
            if not isinstance(datos, dict):
                raise RenapsiExtractionError(
                    f"Respuesta inválida en empresas_list(pagina={pagina}): 'datos' no es objeto"
                )
            total = datos.get("total")
            filas = datos.get("filas")
            if not isinstance(total, int) or isinstance(total, bool) or total < 0:
                raise RenapsiExtractionError(
                    f"Respuesta inválida en empresas_list(pagina={pagina}): 'total' inválido"
                )
            if not isinstance(filas, list):
                raise RenapsiExtractionError(
                    f"Respuesta inválida en empresas_list(pagina={pagina}): 'filas' no es lista"
                )

            if pagina == 1 and total == 0 and allow_400_for_wildcard:
                raise WildcardUnavailableError("La API devolvió total=0 para filtro='%%%'.")

            expected_total = total if expected_total is None else max(expected_total, total)
            new_in_page = 0

            for item in filas:
                if not isinstance(item, dict):
                    raise RenapsiExtractionError(
                        f"Fila inválida en empresas_list(pagina={pagina}): no es objeto"
                    )
                row_id = str(item.get("id") or "").strip()
                if not row_id:
                    raise RenapsiExtractionError(
                        f"Fila sin 'id' en empresas_list(pagina={pagina})"
                    )
                if row_id not in query_seen_ids:
                    query_seen_ids.add(row_id)
                    new_in_page += 1

                # Filtro estricto de privacidad: fail-closed ante cualquier valor != False.
                if item.get("unipersonal") is not False:
                    corporate_by_id.pop(row_id, None)
                    if row_id not in seen_unipersonal_ids:
                        seen_unipersonal_ids.add(row_id)
                        nit_len_histogram[_nit_length_bucket(item.get("nit"))] += 1
                    continue

                if row_id in seen_unipersonal_ids:
                    continue

                if row_id not in corporate_by_id:
                    corporate_by_id[row_id] = {
                        "id": row_id,
                        "nit": _clean_text(item.get("nit")),
                        "razon_social": _clean_text(item.get("razonSocial")),
                        "vigente": _parse_vigente(item.get("vigente")),
                        "fecha_vigencia": _normalize_iso_date(item.get("fechaVigencia")),
                        "unipersonal": False,
                    }

            logger.info(
                "List query=%r pagina=%d rows=%d total=%d unique_for_query=%d corporate=%d unipersonal_withheld=%d",
                filtro,
                pagina,
                len(filas),
                total,
                len(query_seen_ids),
                len(corporate_by_id),
                len(seen_unipersonal_ids),
            )

            if total == 0 or not filas:
                break
            if pagina > 1 and new_in_page == 0:
                break
            if len(filas) < self.limite or pagina * self.limite >= total:
                break
            pagina += 1

        final_total = expected_total or 0
        matched = len(query_seen_ids) == final_total
        if not matched:
            msg = (
                f"Conteo inconsistente para filtro={filtro!r}: "
                f"unique_ids={len(query_seen_ids)} != total={final_total}"
            )
            if not allow_partial:
                raise RenapsiExtractionError(msg)
            logger.warning("%s (continuando por --allow-partial)", msg)
        return final_total, matched

    def enumerate_empresas(
        self,
        *,
        mode: str = "auto",
        allow_partial: bool = False,
        keywords: tuple[str, ...] = FALLBACK_KEYWORDS,
    ) -> dict[str, Any]:
        """Enumera empresas RENAPSI filtrando ``unipersonal: true`` en memoria."""
        if mode not in ("wildcard", "auto", "fallback"):
            raise ValueError(f"Modo inválido: {mode}")

        corporate_by_id: dict[str, dict[str, Any]] = {}
        seen_unipersonal_ids: set[str] = set()
        nit_len_histogram: collections.Counter[str] = collections.Counter()

        method = "wildcard"
        api_total = 0
        unique_ids_match_total = False
        complete_universe_verified = False

        if mode in ("wildcard", "auto"):
            try:
                api_total, unique_ids_match_total = self._consume_list_query(
                    WILDCARD_QUERY,
                    corporate_by_id=corporate_by_id,
                    seen_unipersonal_ids=seen_unipersonal_ids,
                    nit_len_histogram=nit_len_histogram,
                    allow_400_for_wildcard=True,
                    allow_partial=allow_partial,
                )
                complete_universe_verified = unique_ids_match_total
            except WildcardUnavailableError as exc:
                if mode == "wildcard":
                    raise
                logger.warning(
                    "Wildcard enumeration unavailable (%s); switching to deterministic fallback trigram sweep. "
                    "Universe completeness cannot be verified.",
                    exc,
                )
                mode = "fallback"

        if mode == "fallback":
            method = "fallback_trigram"
            seen_kw: set[str] = set()
            for kw in keywords:
                if kw in seen_kw or len(kw.strip()) < 3:
                    continue
                seen_kw.add(kw)
                self._consume_list_query(
                    kw,
                    corporate_by_id=corporate_by_id,
                    seen_unipersonal_ids=seen_unipersonal_ids,
                    nit_len_histogram=nit_len_histogram,
                    allow_400_for_wildcard=False,
                    allow_partial=allow_partial,
                )
            api_total = len(corporate_by_id) + len(seen_unipersonal_ids)
            unique_ids_match_total = False
            complete_universe_verified = False

        sorted_hist = {
            k: int(nit_len_histogram[k])
            for k in sorted(nit_len_histogram, key=lambda key: int(key))
        }
        return {
            "method": method,
            "api_total": int(api_total),
            "unique_ids_match_total": bool(unique_ids_match_total),
            "complete_universe_verified": bool(complete_universe_verified),
            "corporate_records": sorted(
                corporate_by_id.values(), key=lambda r: (r["nit"], r["id"])
            ),
            "unipersonal_excluded_count": len(seen_unipersonal_ids),
            "unipersonal_nit_length_histogram": sorted_hist,
        }

    def fetch_empresa_detail(self, empresa_id: str) -> dict[str, Any]:
        """Obtiene detalle de una empresa corporativa por UUID."""
        if not isinstance(empresa_id, str) or not _UUID_RE.fullmatch(empresa_id):
            raise ValueError("empresa_id debe ser un UUID válido")
        _, payload = self._get_json(
            "empresas_detail",
            f"/publico/renapsi/empresas/{empresa_id}",
        )
        datos = _validate_envelope(payload, f"empresas_detail({empresa_id})")
        if not isinstance(datos, dict):
            raise RenapsiExtractionError(
                f"Respuesta inválida en empresas_detail({empresa_id}): 'datos' no es objeto"
            )
        if datos.get("unipersonal") is not False:
            return {
                "unipersonal": True,
                "nit_length": _nit_length_bucket(datos.get("nit")),
                "agentes": [],
            }
        raw_agentes = datos.get("agentes")
        if raw_agentes is None:
            raw_agentes = []
        if not isinstance(raw_agentes, list):
            raise RenapsiExtractionError(
                f"Respuesta inválida en empresas_detail({empresa_id}): 'agentes' no es lista"
            )
        agentes: list[dict[str, str]] = []
        for ag in raw_agentes:
            if not isinstance(ag, dict):
                continue
            nombre = _clean_text(ag.get("nombre"))
            if not nombre:
                continue
            agentes.append(
                {
                    "nombre": nombre,
                    "desde": _normalize_iso_date(ag.get("desde")),
                }
            )
        return {
            "unipersonal": False,
            "nit": _clean_text(datos.get("nit")),
            "razon_social": _clean_text(datos.get("razonSocial")),
            "vigente": _parse_vigente(datos.get("vigente")),
            "fecha_vigencia": _normalize_iso_date(datos.get("fechaVigencia")),
            "agentes": agentes,
        }

    def run_extraction(
        self,
        *,
        output_dir: Path,
        checkpoint_dir: Path | None = None,
        mode: str = "auto",
        skip_details: bool = False,
        max_details: int | None = None,
        allow_partial: bool = False,
        refresh_list: bool = False,
        scraped_at: str | None = None,
        snapshot_date: str | None = None,
    ) -> dict[str, Any]:
        """Ejecuta extracción completa, guarda CSV/Parquet y reporte de reconciliación."""
        scraped_at = scraped_at or utc_now_iso()
        snapshot_date = snapshot_date or utc_today_str()

        list_meta_path = checkpoint_dir / "list_meta.json" if checkpoint_dir else None
        details_ckpt_dir = checkpoint_dir / "details" if checkpoint_dir else None

        list_result: dict[str, Any] | None = None
        if list_meta_path and list_meta_path.exists() and not refresh_list:
            logger.info("Resuming corporate list from checkpoint: %s", list_meta_path)
            try:
                loaded_list = json.loads(list_meta_path.read_text(encoding="utf-8"))
                if not isinstance(loaded_list, dict) or not isinstance(
                    loaded_list.get("corporate_records"), list
                ):
                    raise TypeError("list_meta.json inválido")
                list_result = loaded_list
            except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
                logger.warning(
                    "Corrupt list checkpoint %s (%s); re-fetching list.",
                    list_meta_path,
                    exc,
                )
                list_result = None

        if list_result is None:
            list_result = self.enumerate_empresas(mode=mode, allow_partial=allow_partial)
            # Reafirma exclusión de unipersonal antes de escribir cualquier checkpoint.
            corp_only = [
                r
                for r in list_result["corporate_records"]
                if isinstance(r, dict) and r.get("unipersonal") is False
            ]
            list_result["corporate_records"] = corp_only
            if list_meta_path:
                _write_json_atomic(list_meta_path, list_result)

        corporate_records: list[dict[str, Any]] = [
            dict(r)
            for r in list_result["corporate_records"]
            if isinstance(r, dict) and r.get("unipersonal") is False and r.get("id")
        ]
        nit_hist = collections.Counter(
            {str(k): int(v) for k, v in list_result.get("unipersonal_nit_length_histogram", {}).items()}
        )
        unipersonal_excluded_count = int(list_result.get("unipersonal_excluded_count", 0))

        final_empresas: list[dict[str, Any]] = []
        agentes_rows: list[dict[str, Any]] = []
        details_fetched = 0
        details_failed = 0
        fetched_attempts = 0
        seen_agent_keys: set[tuple[str, str, str]] = set()

        total_corp = len(corporate_records)
        for idx, rec in enumerate(corporate_records, start=1):
            empresa_id = rec["id"]
            if rec.get("unipersonal") is not False:
                # Defensa adicional en profundidad.
                unipersonal_excluded_count += 1
                nit_hist[_nit_length_bucket(rec.get("nit"))] += 1
                continue

            detail: dict[str, Any] | None = None
            detail_fetched = False

            ckpt_file = details_ckpt_dir / f"{empresa_id}.json" if details_ckpt_dir else None
            if not skip_details:
                if ckpt_file and ckpt_file.exists():
                    try:
                        loaded_detail = json.loads(ckpt_file.read_text(encoding="utf-8"))
                        if not isinstance(loaded_detail, dict):
                            raise TypeError("detail checkpoint no es un objeto")
                        if loaded_detail.get("unipersonal") is not False:
                            logger.warning(
                                "Cached detail %d/%d flagged unipersonal/invalid; record withheld.",
                                idx,
                                total_corp,
                            )
                            unipersonal_excluded_count += 1
                            nit_hist[
                                str(
                                    loaded_detail.get("nit_length")
                                    or _nit_length_bucket(loaded_detail.get("nit"))
                                )
                            ] += 1
                            continue
                        detail = loaded_detail
                        detail_fetched = True
                    except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
                        logger.warning(
                            "Corrupt detail checkpoint %s (%s); re-fetching.",
                            ckpt_file,
                            exc,
                        )
                        detail = None
                        detail_fetched = False
                if not detail_fetched and (max_details is None or fetched_attempts < max_details):
                    fetched_attempts += 1
                    try:
                        detail = self.fetch_empresa_detail(empresa_id)
                        if detail.get("unipersonal") is not False:
                            logger.warning(
                                "Detail response %d/%d flagged unipersonal; record withheld.",
                                idx,
                                total_corp,
                            )
                            unipersonal_excluded_count += 1
                            nit_hist[str(detail.get("nit_length", "0"))] += 1
                            continue
                        detail_fetched = True
                        if ckpt_file:
                            _write_json_atomic(ckpt_file, detail)
                    except (RenapsiExtractionError, ValueError) as exc:
                        details_failed += 1
                        logger.warning(
                            "Failed detail fetch %d/%d (id=%s): %s",
                            idx,
                            total_corp,
                            empresa_id,
                            exc,
                        )
                if detail_fetched:
                    details_fetched += 1
                    if idx % 10 == 0 or idx == total_corp:
                        logger.info(
                            "Detail progress: %d/%d (fetched=%d, failed=%d)",
                            idx,
                            total_corp,
                            details_fetched,
                            details_failed,
                        )

            agentes_list: list[dict[str, str]] = []
            if detail and detail.get("unipersonal") is False:
                if detail.get("nit"):
                    rec["nit"] = _clean_text(detail["nit"])
                if detail.get("razon_social"):
                    rec["razon_social"] = _clean_text(detail["razon_social"])
                if "vigente" in detail:
                    rec["vigente"] = _parse_vigente(detail["vigente"])
                if "fecha_vigencia" in detail:
                    rec["fecha_vigencia"] = _normalize_iso_date(detail.get("fecha_vigencia"))
                agentes_list = list(detail.get("agentes") or [])

            clean_nit = _clean_text(rec.get("nit"))
            clean_razon = _clean_text(rec.get("razon_social"))
            final_empresas.append(
                {
                    "id": empresa_id,
                    "nit": clean_nit,
                    "razon_social": clean_razon,
                    "vigente": _parse_vigente(rec.get("vigente")),
                    "fecha_vigencia": _normalize_iso_date(rec.get("fecha_vigencia")),
                    "unipersonal": False,
                    "agentes_count": len(agentes_list),
                    "detail_fetched": detail_fetched,
                    "snapshot_date": snapshot_date,
                    "scraped_at": scraped_at,
                }
            )

            for ag in agentes_list:
                nombre = _clean_text(ag.get("nombre"))
                if not nombre:
                    continue
                desde = _normalize_iso_date(ag.get("desde"))
                dedup_key = (empresa_id, nombre, desde)
                if dedup_key in seen_agent_keys:
                    continue
                seen_agent_keys.add(dedup_key)
                agentes_rows.append(
                    {
                        "empresa_id": empresa_id,
                        "empresa_nit": clean_nit,
                        "empresa_razon_social": clean_razon,
                        "agente_nombre": nombre,
                        "vinculado_desde": desde,
                        "snapshot_date": snapshot_date,
                        "scraped_at": scraped_at,
                    }
                )

        final_empresas.sort(key=lambda r: (r["nit"], r["id"]))
        agentes_rows.sort(
            key=lambda r: (
                r["empresa_nit"],
                r["empresa_id"],
                r["agente_nombre"],
                r["vinculado_desde"],
            )
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        write_csv(final_empresas, output_dir / "renapsi_empresas.csv", EMPRESAS_COLUMNS)
        write_parquet(final_empresas, output_dir / "renapsi_empresas.parquet", EMPRESAS_ARROW_SCHEMA)
        write_csv(agentes_rows, output_dir / "renapsi_agentes_vinculados.csv", AGENTES_COLUMNS)
        write_parquet(
            agentes_rows,
            output_dir / "renapsi_agentes_vinculados.parquet",
            AGENTES_ARROW_SCHEMA,
        )

        sorted_hist = {
            k: int(nit_hist[k]) for k in sorted(nit_hist, key=lambda key: int(key))
        }
        report = {
            "generated_at": scraped_at,
            "snapshot_date": snapshot_date,
            "extraction": {
                "api_total": int(list_result["api_total"]),
                "corporate_count": len(final_empresas),
                "unipersonal_excluded_count": unipersonal_excluded_count,
                "unipersonal_nit_length_histogram": sorted_hist,
                "unique_ids_match_total": bool(list_result["unique_ids_match_total"]),
                "complete_universe_verified": bool(list_result["complete_universe_verified"]),
                "method": list_result["method"],
                "details_fetched": details_fetched,
                "details_failed": details_failed,
                "agentes_vinculados_rows": len(agentes_rows),
            },
            "privacy": {
                "unipersonal_records_withheld": unipersonal_excluded_count,
                "pii_redacted_agency_emails": 0,
                "pii_redacted_agency_phones": 0,
            },
            "crosswalk": None,
            "fuzzy_candidates": [],
        }
        _write_json_atomic(output_dir / "renapsi_reconciliation_report.json", report)
        return report


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extrae el padrón corporativo RENAPSI (sin personas naturales unipersonales)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data"),
        help="Directorio de salida para CSV/Parquet/JSON (default: data).",
    )
    parser.add_argument(
        "--checkpoint-dir",
        type=Path,
        default=None,
        help="Directorio temporal para reanudar descargas de detalle corporativas.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help=f"Espera mínima entre solicitudes por ruta en segundos (default: {DEFAULT_DELAY}).",
    )
    parser.add_argument(
        "--limite",
        type=int,
        default=DEFAULT_LIMITE,
        help=f"Tamaño de página entre 10 y 100 (default: {DEFAULT_LIMITE}).",
    )
    parser.add_argument(
        "--max-details",
        type=int,
        default=None,
        help="Límite máximo de detalles nuevos a consultar en esta ejecución.",
    )
    parser.add_argument(
        "--skip-details",
        action="store_true",
        help="Solo descarga el listado corporativo sin consultar /empresas/{id}.",
    )
    parser.add_argument(
        "--mode",
        choices=("wildcard", "auto", "fallback"),
        default="auto",
        help="Estrategia de enumeración del listado (default: auto).",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Permite continuar si len(unique_ids) != datos.total o si hay detalles fallidos.",
    )
    parser.add_argument(
        "--refresh-list",
        action="store_true",
        help="Ignora list_meta.json previo en --checkpoint-dir y vuelve a paginar.",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"URL base del API (default: {DEFAULT_BASE_URL}).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Activa logs detallados.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    extractor = RenapsiExtractor(
        base_url=args.base_url,
        delay=args.delay,
        limite=args.limite,
    )
    report = extractor.run_extraction(
        output_dir=args.output_dir,
        checkpoint_dir=args.checkpoint_dir,
        mode=args.mode,
        skip_details=args.skip_details,
        max_details=args.max_details,
        allow_partial=args.allow_partial,
        refresh_list=args.refresh_list,
    )
    ext = report["extraction"]
    logger.info(
        "RENAPSI extraction complete: method=%s api_total=%d corporate=%d "
        "unipersonal_withheld=%d details_fetched=%d details_failed=%d agentes_rows=%d",
        ext["method"],
        ext["api_total"],
        ext["corporate_count"],
        ext["unipersonal_excluded_count"],
        ext["details_fetched"],
        ext["details_failed"],
        ext["agentes_vinculados_rows"],
    )
    if ext["details_failed"] > 0 and not args.allow_partial:
        logger.error(
            "RENAPSI extraction finished with details_failed=%d (use --allow-partial to override exit code).",
            ext["details_failed"],
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
