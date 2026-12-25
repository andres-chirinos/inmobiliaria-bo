"""Cliente HTTP síncrono y seguro en privacidad para la API pública RENAPSI.

Características de contrato y seguridad:
- Respeta precedencia de ``base_url``: parámetro explícito >
  ``RENAPSI_API_BASE_URL`` > ``RENAPSI_BASE_URL`` >
  ``INMOBILIARIA_BO_RENAPSI_BASE_URL`` > URL oficial de producción.
- Valida entradas según el contrato NestJS antes de emitir cualquier petición.
- Honra ``X-Ratelimit-*`` y ``429 Retry-After`` con reintentos acotados
  reutilizando ``RouteRateLimiter`` y ``parse_retry_after`` de
  ``extractors.renapsi``.
- Privacidad estricta en ``consultar_agente``:
  - Cero caché en disco.
  - Filtra registros de ``httpx``/``httpcore`` para evitar que URLs con
    ``nroDocumento`` lleguen a logs en cualquier nivel.
  - Sanitiza mensajes de error y suprime encadenamiento de excepciones
    (``from None``) para que ``nro_documento`` nunca aparezca en salidas ni
    tracebacks.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import random
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Self

import httpx

from extractors.renapsi import (
    MAX_RETRY_WAIT_SECONDS,
    RouteRateLimiter,
    parse_retry_after,
)
from inmobiliaria_bo.renapsi.models import (
    AgenteConsulta,
    AgenteEmpresaVinculo,
    AgenteVinculado,
    EmpresaDetalle,
    EmpresaResumen,
    EmpresasBusquedaResultado,
    RenapsiApiError,
    RenapsiNotFoundError,
    RenapsiPrivacyError,
    RenapsiRateLimitError,
    RenapsiValidationError,
    is_unipersonal,
    mask_empresa_dict,
    normalize_iso_date,
    sanitize_secret,
    validate_agente_params,
    validate_empresa_uuid,
    validate_filtro,
    validate_pagination,
)

DEFAULT_BASE_URL = "https://certificaciones-api.produccion.gob.bo/api"
BASE_URL_ENV_VARS: tuple[str, ...] = (
    "RENAPSI_API_BASE_URL",
    "RENAPSI_BASE_URL",
    "INMOBILIARIA_BO_RENAPSI_BASE_URL",
)
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_MAX_RETRY_WAIT = 120.0
USER_AGENT = "inmobiliaria-bo/0.1 (+https://github.com/andres-chirinos/inmobiliaria-bo)"

_RETRYABLE_5XX = frozenset({500, 502, 503, 504})
_FILTER_LOCK = threading.Lock()
_FILTER_REFCOUNT = 0
_SAVED_LOG_LEVELS: dict[str, int] = {}
_HTTP_LOGGERS = (
    "httpx",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "httpcore.socks",
)


def resolve_base_url(base_url: str | None = None) -> str:
    """Resuelve y valida la URL base (HTTPS obligatorio salvo hosts loopback)."""
    candidate = base_url
    if not candidate:
        for env_name in BASE_URL_ENV_VARS:
            env_val = os.getenv(env_name, "").strip()
            if env_val:
                candidate = env_val
                break
    resolved = (candidate or DEFAULT_BASE_URL).strip().rstrip("/")
    parsed = urllib.parse.urlparse(resolved)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise RenapsiValidationError(
            "La URL base de RENAPSI debe usar esquema https (o http en loopback) y un host válido."
        )
    if parsed.username is not None or parsed.password is not None:
        raise RenapsiValidationError(
            "La URL base de RENAPSI no puede incluir credenciales en la URL (userinfo)."
        )
    if parsed.query or parsed.fragment or "?" in resolved or "#" in resolved:
        raise RenapsiValidationError(
            "La URL base de RENAPSI no puede incluir query strings (?...) ni fragmentos (#...)."
        )
    host = parsed.hostname.lower().rstrip(".")
    if host == "169.254.169.254" or host.startswith("169.254."):
        raise RenapsiValidationError(
            "La URL base de RENAPSI no puede apuntar a direcciones link-local/metadata."
        )
    try:
        ip_addr = ipaddress.ip_address(host)
    except ValueError:
        ip_addr = None
    if ip_addr is not None and ip_addr.is_link_local:
        raise RenapsiValidationError(
            "La URL base de RENAPSI no puede apuntar a direcciones link-local/metadata."
        )
    is_loopback = host == "localhost" or (ip_addr is not None and ip_addr.is_loopback)
    if parsed.scheme == "http" and not is_loopback:
        raise RenapsiValidationError(
            "La URL base de RENAPSI debe usar HTTPS salvo para hosts loopback (127.0.0.1, localhost, ::1)."
        )
    return resolved


@contextmanager
def _suppress_http_url_logs() -> Iterator[None]:
    """Impide temporalmente que ``httpx``/``httpcore`` emitan URLs con query strings."""
    global _FILTER_REFCOUNT
    with _FILTER_LOCK:
        if _FILTER_REFCOUNT == 0:
            for name in _HTTP_LOGGERS:
                lgr = logging.getLogger(name)
                _SAVED_LOG_LEVELS[name] = lgr.level
                lgr.setLevel(logging.CRITICAL + 1)
        _FILTER_REFCOUNT += 1
    try:
        yield
    finally:
        with _FILTER_LOCK:
            _FILTER_REFCOUNT -= 1
            if _FILTER_REFCOUNT == 0:
                for name, prev_level in _SAVED_LOG_LEVELS.items():
                    logging.getLogger(name).setLevel(prev_level)
                _SAVED_LOG_LEVELS.clear()


def _extract_error_message(resp: httpx.Response, fallback: str) -> str:
    try:
        body = resp.json()
    except ValueError:
        return fallback
    if isinstance(body, dict):
        msg = body.get("mensaje") or body.get("message") or body.get("error")
        if msg:
            return str(msg).strip()
    return fallback


def _validate_envelope(payload: Any, route_key: str) -> Any:
    if not isinstance(payload, dict):
        raise RenapsiApiError(
            f"Respuesta JSON malformada en {route_key}: se esperaba un objeto."
        )
    if payload.get("finalizado") is not True:
        msg = str(payload.get("mensaje") or "sin mensaje").strip()
        raise RenapsiApiError(
            f"Respuesta no finalizada en {route_key}: {msg}"
        )
    if "datos" not in payload:
        raise RenapsiApiError(
            f"Respuesta malformada en {route_key}: falta campo 'datos'."
        )
    return payload["datos"]


class RenapsiClient:
    """Cliente síncrono sobre ``httpx.Client`` para consultar RENAPSI."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        delay: float = 0.0,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_retry_wait: float = DEFAULT_MAX_RETRY_WAIT,
        http_client: httpx.Client | None = None,
        limiter: RouteRateLimiter | None = None,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float], float] | None = None,
    ) -> None:
        self.base_url = resolve_base_url(base_url)
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))
        self.max_retry_wait = max(0.0, float(max_retry_wait))
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=self.timeout,
            follow_redirects=False,
            trust_env=True,
            headers={
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        self.limiter = limiter or RouteRateLimiter(
            default_delay=delay,
            clock_fn=clock_fn,
            sleep_fn=sleep_fn,
            jitter_fn=jitter_fn
            or (lambda base: random.uniform(0.05, 0.25) if base >= 1.0 else 0.0),
        )
        self._sleep_fn = sleep_fn
        self._jitter_fn = self.limiter.jitter_fn

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _request_json(
        self,
        route_key: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        secret: str | None = None,
    ) -> tuple[int, Any, httpx.Response]:
        url = f"{self.base_url}{path}"

        for attempt in range(self.max_retries + 1):
            self.limiter.wait(route_key)
            err_name: str | None = None
            try:
                with _suppress_http_url_logs():
                    resp = self._client.get(url, params=params, timeout=self.timeout)
            except httpx.HTTPError as exc:
                err_name = type(exc).__name__

            if err_name is not None:
                if attempt >= self.max_retries:
                    msg = f"Error de red en {route_key} tras {attempt + 1} intentos ({err_name})."
                    raise RenapsiApiError(sanitize_secret(msg, secret))
                backoff = min(self.max_retry_wait, 1.0 * (2.0**attempt)) + self._jitter_fn(
                    float(2.0**attempt)
                )
                self._sleep_fn(backoff)
                continue

            status = int(resp.status_code)
            if status == 429:
                retry_after = parse_retry_after(
                    resp.headers.get("Retry-After"), default_seconds=60.0
                )
                display_wait = round(min(MAX_RETRY_WAIT_SECONDS, max(0.0, retry_after)))
                if attempt >= self.max_retries or retry_after > self.max_retry_wait:
                    raise RenapsiRateLimitError(
                        f"HTTP 429 en {route_key}: límite de tasa excedido "
                        f"(Retry-After={display_wait}s)."
                    )
                self.limiter.record_429(route_key, retry_after)
                continue

            self.limiter.record_response(route_key, resp.headers)

            if status in _RETRYABLE_5XX:
                if attempt >= self.max_retries:
                    raise RenapsiApiError(
                        f"HTTP {status} persistente en {route_key} tras {attempt + 1} intentos."
                    )
                backoff = min(self.max_retry_wait, 1.0 * (2.0**attempt)) + self._jitter_fn(
                    float(2.0**attempt)
                )
                self._sleep_fn(backoff)
                continue

            if status == 404:
                return status, None, resp

            if status == 400:
                raw_msg = _extract_error_message(resp, f"Solicitud inválida (HTTP 400) en {route_key}.")
                raise RenapsiValidationError(sanitize_secret(raw_msg, secret))

            if status < 200 or status >= 300:
                raw_msg = _extract_error_message(resp, f"Respuesta HTTP {status} inesperada en {route_key}.")
                raise RenapsiApiError(sanitize_secret(raw_msg, secret))

            json_failed = False
            payload: Any = None
            try:
                payload = resp.json()
            except ValueError:
                json_failed = True
            if json_failed:
                raise RenapsiApiError(f"Respuesta JSON inválida en {route_key}.")

            return status, payload, resp

        raise RenapsiApiError(f"Error inesperado en {route_key}.")

    def buscar_empresas(
        self,
        filtro: str,
        limite: int = 20,
        pagina: int = 1,
        include_unipersonal: bool = False,
    ) -> EmpresasBusquedaResultado:
        """Busca empresas en vivo en ``GET /publico/renapsi/empresas``."""
        cleaned_filtro = validate_filtro(filtro)
        valid_limite, valid_pagina = validate_pagination(limite, pagina)
        route_key = "/publico/renapsi/empresas"

        _, payload, _ = self._request_json(
            route_key,
            route_key,
            params={
                "filtro": cleaned_filtro,
                "limite": valid_limite,
                "pagina": valid_pagina,
            },
        )
        datos = _validate_envelope(payload, route_key)
        if not isinstance(datos, dict):
            raise RenapsiApiError("Respuesta malformada en /empresas: 'datos' debe ser un objeto.")
        total_raw = datos.get("total")
        filas_raw = datos.get("filas")
        if isinstance(total_raw, bool) or not isinstance(total_raw, int) or total_raw < 0:
            raise RenapsiApiError("Respuesta malformada en /empresas: 'total' inválido.")
        if not isinstance(filas_raw, list):
            raise RenapsiApiError("Respuesta malformada en /empresas: 'filas' debe ser una lista.")

        filas: list[EmpresaResumen] = []
        withheld = 0
        for raw_item in filas_raw:
            if not isinstance(raw_item, dict):
                raise RenapsiApiError("Respuesta malformada en /empresas: fila no es un objeto.")
            masked = mask_empresa_dict(
                raw_item,
                include_unipersonal=include_unipersonal,
                for_detail=False,
                strict_bool=True,
            )
            if masked is None:
                withheld += 1
                continue
            filas.append(
                EmpresaResumen(
                    id=str(masked.get("id") or "").strip(),
                    nit=str(masked.get("nit") or "").strip(),
                    razon_social=str(masked.get("razonSocial") or "").strip(),
                    vigente=bool(masked.get("vigente")),
                    fecha_vigencia=normalize_iso_date(masked.get("fechaVigencia")),
                    unipersonal=bool(masked.get("unipersonal")),
                )
            )

        return EmpresasBusquedaResultado(
            total=total_raw,
            api_total=total_raw,
            pagina=valid_pagina,
            limite=valid_limite,
            filas=filas,
            withheld_unipersonal_count=withheld,
            mode="live",
        )

    def obtener_empresa(
        self,
        empresa_id: str,
        include_unipersonal: bool = False,
        *,
        mask_unipersonal: bool = False,
    ) -> EmpresaDetalle:
        """Obtiene detalle y agentes vinculados desde ``GET /publico/renapsi/empresas/{id}``."""
        valid_id = validate_empresa_uuid(empresa_id)
        route_key = "/publico/renapsi/empresas/{id}"

        status, payload, _ = self._request_json(
            route_key,
            f"/publico/renapsi/empresas/{valid_id}",
        )
        if status == 404:
            raise RenapsiNotFoundError("No se encontró la empresa.")

        datos = _validate_envelope(payload, route_key)
        if not isinstance(datos, dict):
            raise RenapsiApiError("Respuesta malformada en /empresas/{id}: 'datos' debe ser un objeto.")

        uni = is_unipersonal(datos.get("unipersonal", True), strict_bool=True)
        if uni and not include_unipersonal:
            if not mask_unipersonal:
                raise RenapsiPrivacyError(
                    "Registro unipersonal restringido por política de privacidad. "
                    "Use --include-unipersonal para acceso explícito."
                )
            masked = (
                mask_empresa_dict(
                    datos,
                    include_unipersonal=False,
                    for_detail=True,
                    strict_bool=True,
                )
                or {}
            )
            return EmpresaDetalle(
                id=valid_id,
                nit=str(masked.get("nit") or "[redacted]"),
                razon_social=str(masked.get("razon_social") or "[unipersonal withheld]"),
                vigente=bool(masked.get("vigente")),
                fecha_vigencia=normalize_iso_date(masked.get("fechaVigencia")),
                unipersonal=True,
                agentes=[],
            )

        agentes_raw = datos.get("agentes")
        if agentes_raw is None:
            agentes_raw = []
        if not isinstance(agentes_raw, list):
            raise RenapsiApiError("Respuesta malformada en /empresas/{id}: 'agentes' debe ser una lista.")

        agentes: list[AgenteVinculado] = []
        for ag in agentes_raw:
            if not isinstance(ag, dict):
                continue
            agentes.append(
                AgenteVinculado(
                    nombre=str(ag.get("nombre") or "").strip(),
                    desde=normalize_iso_date(ag.get("desde")),
                )
            )

        return EmpresaDetalle(
            id=valid_id,
            nit=str(datos.get("nit") or "").strip(),
            razon_social=str(datos.get("razonSocial") or "").strip(),
            vigente=bool(datos.get("vigente")),
            fecha_vigencia=normalize_iso_date(datos.get("fechaVigencia")),
            unipersonal=uni,
            agentes=agentes,
        )

    def consultar_agente(
        self,
        tipo_documento: str,
        nro_documento: str,
    ) -> AgenteConsulta:
        """Consulta puntual en vivo de agente por documento exacto (CI/CIE).

        Cero caché en disco, cero logs y sanitización estricta de errores sin
        encadenamiento ni ``__context__`` residual.
        """
        tipo_doc, nro_clean = validate_agente_params(tipo_documento, nro_documento)
        route_key = "/publico/renapsi/agentes"

        status, payload, _ = self._request_json(
            route_key,
            route_key,
            params={
                "tipoDocumento": tipo_doc,
                "nroDocumento": nro_clean,
            },
            secret=nro_clean,
        )
        if status == 404:
            raise RenapsiNotFoundError(
                "No se encontró un agente inmobiliario registrado en RENAPSI con ese documento."
            )

        env_error: str | None = None
        datos: Any = None
        try:
            datos = _validate_envelope(payload, route_key)
        except RenapsiApiError as exc:
            env_error = sanitize_secret(str(exc), nro_clean)
        if env_error is not None:
            raise RenapsiApiError(env_error)

        if not isinstance(datos, dict):
            raise RenapsiApiError(
                "Respuesta malformada en /agentes: 'datos' debe ser un objeto."
            )

        empresas_raw = datos.get("empresas")
        if empresas_raw is None:
            empresas_raw = []
        if not isinstance(empresas_raw, list):
            raise RenapsiApiError(
                "Respuesta malformada en /agentes: 'empresas' debe ser una lista."
            )

        empresas: list[AgenteEmpresaVinculo] = []
        for emp in empresas_raw:
            if not isinstance(emp, dict):
                continue
            empresas.append(
                AgenteEmpresaVinculo(
                    razon_social=sanitize_secret(str(emp.get("razonSocial") or "").strip(), nro_clean),
                    nit=sanitize_secret(str(emp.get("nit") or "").strip(), nro_clean),
                    desde=normalize_iso_date(emp.get("desde")),
                )
            )

        return AgenteConsulta(
            nombre=sanitize_secret(str(datos.get("nombre") or "").strip(), nro_clean),
            vigente=bool(datos.get("vigente")),
            fecha_vigencia=normalize_iso_date(datos.get("fechaVigencia")),
            tipo_documento=tipo_doc,
            empresas=empresas,
        )
