"""Servidor MCP ``stdio`` JSON-RPC 2.0 fail-closed para RENAPSI (``mcp==2.4.1``).

Política de seguridad y privacidad:
- ``stdout`` queda reservado exclusivamente al protocolo JSON-RPC 2.0; todo
  logging va estrictamente a ``sys.stderr``.
- Sin opt-in explícito (``--allow-personal-data`` o
  ``INMOBILIARIA_BO_ALLOW_PERSONAL_DATA`` en ``{"1", "true", "yes"}``):
  - ``tools/list`` expone exactamente 4 herramientas corporativas/agregadas.
  - ``renapsi_consultar_agente_por_ci`` NO aparece y cualquier llamada directa
    a ``tools/call`` se rechaza fail-closed con ``isError: true`` sin hacer
    ninguna petición HTTP.
  - Los registros ``unipersonal: true`` se excluyen en búsquedas y se rechazan
    en consultas de detalle.
- Con opt-in explícito:
  - Expone la 5ta herramienta ``renapsi_consultar_agente_por_ci`` (solo en vivo,
    cero caché en disco, cero logs de ``nro_documento`` y errores sanitizados).
"""

from __future__ import annotations

import collections
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from extractors.renapsi import RouteRateLimiter
from inmobiliaria_bo import __version__
from inmobiliaria_bo.renapsi.client import RenapsiClient
from inmobiliaria_bo.renapsi.coverage import calcular_cobertura
from inmobiliaria_bo.renapsi.models import (
    RenapsiError,
    sanitize_secret,
)
from inmobiliaria_bo.renapsi.offline import (
    buscar_empresas_offline,
    listar_agentes_vinculados_offline,
    obtener_empresa_offline,
)

PERSONAL_DATA_ENV = "INMOBILIARIA_BO_ALLOW_PERSONAL_DATA"

TOOL_BUSCAR_EMPRESAS = "renapsi_buscar_empresas"
TOOL_OBTENER_EMPRESA = "renapsi_obtener_empresa"
TOOL_LISTAR_AGENTES = "renapsi_listar_agentes_vinculados"
TOOL_COBERTURA = "renapsi_cobertura_listings"
TOOL_CONSULTAR_AGENTE_CI = "renapsi_consultar_agente_por_ci"


def is_personal_data_allowed(flag: bool = False) -> bool:
    """Devuelve True solo con flag explícito o variable de entorno opt-in."""
    if flag:
        return True
    raw = os.getenv(PERSONAL_DATA_ENV, "").strip().lower()
    return raw in {"1", "true", "yes"}


def _configure_stderr_logging() -> logging.Logger:
    logger = logging.getLogger("inmobiliaria_bo.mcp")
    if not any(
        isinstance(h, logging.StreamHandler) and getattr(h, "stream", None) is sys.stderr
        for h in logger.handlers
    ):
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
    logger.propagate = False
    if logger.level == logging.NOTSET:
        logger.setLevel(logging.WARNING)
    return logger


def _json_result(payload: Any, *, is_error: bool = False) -> types.CallToolResult:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text)],
        is_error=is_error,
    )


def _error_result(message: str, *, secret: str | None = None) -> types.CallToolResult:
    safe = sanitize_secret(message, secret)
    return _json_result({"error": safe}, is_error=True)


def _build_tools(*, allow_personal_data: bool) -> list[types.Tool]:
    tools = [
        types.Tool(
            name=TOOL_BUSCAR_EMPRESAS,
            description=(
                "Busca empresas registradas en RENAPSI por subcadena de NIT o razón social "
                "(mínimo 3 caracteres). Excluye registros unipersonales salvo opt-in explícito."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "filtro": {
                        "type": "string",
                        "minLength": 3,
                        "description": "Subcadena de búsqueda (NIT o razón social).",
                    },
                    "limite": {
                        "type": "integer",
                        "minimum": 5,
                        "maximum": 100,
                        "default": 20,
                        "description": "Tamaño de página entre 5 y 100.",
                    },
                    "pagina": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": "Número de página (base 1).",
                    },
                    "offline": {
                        "type": "boolean",
                        "description": "Forzar lectura del snapshot local (nunca permite salir de --offline).",
                    },
                },
                "required": ["filtro"],
                "additionalProperties": False,
            },
        ),
        types.Tool(
            name=TOOL_OBTENER_EMPRESA,
            description=(
                "Obtiene el detalle y los agentes vinculados actualmente (sin CI) de una empresa "
                "RENAPSI identificada por UUID. Bloquea registros unipersonales salvo opt-in explícito."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "empresa_id": {
                        "type": "string",
                        "description": "Identificador UUID de la empresa en RENAPSI (no NIT).",
                    },
                    "offline": {
                        "type": "boolean",
                        "description": "Forzar lectura del snapshot local (nunca permite salir de --offline).",
                    },
                },
                "required": ["empresa_id"],
                "additionalProperties": False,
            },
        ),
        types.Tool(
            name=TOOL_LISTAR_AGENTES,
            description=(
                "Busca agentes vinculados a empresas jurídicas (unipersonal=false) en el snapshot "
                "offline de RENAPSI. Nunca expone números de documento (CI/CIE)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "filtro": {
                        "type": "string",
                        "description": "Subcadena opcional (nombre de agente, razón social o NIT).",
                    },
                    "empresa_id": {
                        "type": "string",
                        "description": "Filtro opcional por UUID exacto de empresa.",
                    },
                    "nit": {
                        "type": "string",
                        "description": "Filtro opcional por NIT corporativo exacto.",
                    },
                    "limite": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 500,
                        "default": 50,
                        "description": "Máximo de filas a devolver.",
                    },
                },
                "additionalProperties": False,
            },
        ),
        types.Tool(
            name=TOOL_COBERTURA,
            description=(
                "Ejecuta la consulta DuckDB de cobertura formal RENAPSI sobre listings.parquet, "
                "preservando filas no registradas (1:0) y avisos sin_agencia."
            ),
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        ),
    ]

    if allow_personal_data:
        tools.append(
            types.Tool(
                name=TOOL_CONSULTAR_AGENTE_CI,
                description=(
                    "Consulta puntual en vivo de un agente inmobiliario por documento exacto (CI/CIE). "
                    "Habilitada únicamente mediante opt-in explícito. Sin caché ni logs de CI."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "tipo_documento": {
                            "type": "string",
                            "enum": ["CI", "CIE"],
                            "description": "Tipo de documento exacto: CI o CIE.",
                        },
                        "nro_documento": {
                            "type": "string",
                            "minLength": 4,
                            "maxLength": 10,
                            "description": "Número de documento exacto (nunca se registra ni almacena en caché).",
                        },
                    },
                    "required": ["tipo_documento", "nro_documento"],
                    "additionalProperties": False,
                },
            )
        )

    return tools


_TOOL_ALLOWED_ARGS: dict[str, tuple[set[str], set[str]]] = {
    TOOL_BUSCAR_EMPRESAS: ({"filtro", "limite", "pagina", "offline"}, {"offline"}),
    TOOL_OBTENER_EMPRESA: ({"empresa_id", "offline"}, {"offline"}),
    TOOL_LISTAR_AGENTES: ({"filtro", "empresa_id", "nit", "limite"}, set()),
    TOOL_COBERTURA: (set(), set()),
    TOOL_CONSULTAR_AGENTE_CI: ({"tipo_documento", "nro_documento"}, set()),
}


class _ThreadSafeRateLimiter(RouteRateLimiter):
    """Envoltorio thread-safe de ``RouteRateLimiter`` compartido entre llamadas MCP."""

    def __init__(self, default_delay: float = 0.0) -> None:
        super().__init__(default_delay=default_delay)
        self._lock = threading.Lock()

    def wait(self, route: str) -> None:
        while True:
            with self._lock:
                state = self._state(route)
                now = self.clock_fn()
                remaining_wait = state.next_allowed_at - now
                if remaining_wait <= 0:
                    return
            self.sleep_fn(remaining_wait)

    def record_response(self, route: str, headers: Any) -> None:
        with self._lock:
            super().record_response(route, headers)

    def record_429(self, route: str, retry_after_s: float) -> float:
        with self._lock:
            return super().record_429(route, retry_after_s)


def _validate_tool_args(name: str, raw_args: Any) -> tuple[dict[str, Any], str | None]:
    if raw_args is None:
        return {}, None
    if not isinstance(raw_args, dict):
        return {}, "Los argumentos de la herramienta deben ser un objeto JSON."
    args = dict(raw_args)
    spec = _TOOL_ALLOWED_ARGS.get(name)
    if spec is None:
        return args, None
    allowed_keys, bool_keys = spec
    extra = sorted(set(args) - allowed_keys)
    if extra:
        return args, f"Argumentos no permitidos para '{name}': {', '.join(extra)}."
    for key in bool_keys:
        if key in args and not isinstance(args[key], bool):
            return args, f"El argumento '{key}' debe ser booleano (true/false)."
    return args, None


def create_mcp_server(
    *,
    allow_personal_data: bool = False,
    offline: bool = False,
    base_url: str | None = None,
    data_dir: Path | str | None = None,
    odkn_dir: Path | str | None = None,
) -> Server:
    """Construye una instancia de ``mcp.server.Server`` configurada fail-closed."""
    logger = _configure_stderr_logging()
    effective_personal = is_personal_data_allowed(allow_personal_data)
    tools = _build_tools(allow_personal_data=effective_personal)
    shared_limiter = _ThreadSafeRateLimiter(default_delay=0.0)
    http_lock = threading.Lock()
    logger.info(
        "RENAPSI MCP server initialized (tools=%d, allow_personal_data=%s, offline=%s)",
        len(tools),
        effective_personal,
        offline,
    )

    def _call_buscar_empresas(filtro: Any, limite: Any, pagina: Any, use_offline: bool) -> dict[str, Any]:
        if use_offline:
            res = buscar_empresas_offline(
                filtro,
                limite=limite,
                pagina=pagina,
                data_dir=data_dir,
                include_unipersonal=effective_personal,
            )
        else:
            with http_lock, RenapsiClient(base_url=base_url, limiter=shared_limiter) as client:
                res = client.buscar_empresas(
                    filtro,
                    limite=limite,
                    pagina=pagina,
                    include_unipersonal=effective_personal,
                )
        return res.to_dict()

    def _call_obtener_empresa(empresa_id: Any, use_offline: bool) -> dict[str, Any]:
        if use_offline:
            detail = obtener_empresa_offline(
                empresa_id,
                data_dir=data_dir,
                include_unipersonal=effective_personal,
            )
        else:
            with http_lock, RenapsiClient(base_url=base_url, limiter=shared_limiter) as client:
                detail = client.obtener_empresa(
                    empresa_id,
                    include_unipersonal=effective_personal,
                )
        return detail.to_dict()

    def _call_consultar_agente(tipo_documento: Any, nro_documento: Any) -> dict[str, Any]:
        with http_lock, RenapsiClient(base_url=base_url, limiter=shared_limiter) as client:
            agent = client.consultar_agente(tipo_documento, nro_documento)
        return agent.to_dict()

    async def on_list_tools(
        ctx: Any, params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(
        ctx: Any, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        name = params.name
        raw_secret = (
            str(params.arguments["nro_documento"])
            if (
                name == TOOL_CONSULTAR_AGENTE_CI
                and isinstance(params.arguments, dict)
                and "nro_documento" in params.arguments
                and params.arguments["nro_documento"] is not None
            )
            else None
        )

        # Defensa fail-closed: nunca permite invocar consulta por CI sin opt-in.
        if name == TOOL_CONSULTAR_AGENTE_CI and not effective_personal:
            logger.warning("Blocked unauthorized call to %s (opt-in disabled)", TOOL_CONSULTAR_AGENTE_CI)
            return _error_result(
                f"Herramienta '{TOOL_CONSULTAR_AGENTE_CI}' deshabilitada por política de privacidad "
                f"(fail-closed). Habilítela con --allow-personal-data o {PERSONAL_DATA_ENV}=1."
            )

        args, arg_error = _validate_tool_args(name, params.arguments)
        if arg_error is not None:
            return _error_result(arg_error, secret=raw_secret)

        try:
            if name == TOOL_BUSCAR_EMPRESAS:
                filtro = args.get("filtro")
                limite = args.get("limite", 20)
                pagina = args.get("pagina", 1)
                use_offline = offline or args.get("offline", False)
                payload = await anyio.to_thread.run_sync(
                    _call_buscar_empresas, filtro, limite, pagina, use_offline
                )
                return _json_result(payload)

            if name == TOOL_OBTENER_EMPRESA:
                empresa_id = args.get("empresa_id")
                use_offline = offline or args.get("offline", False)
                payload = await anyio.to_thread.run_sync(
                    _call_obtener_empresa, empresa_id, use_offline
                )
                return _json_result(payload)

            if name == TOOL_LISTAR_AGENTES:
                payload = await anyio.to_thread.run_sync(
                    lambda: listar_agentes_vinculados_offline(
                        filtro=args.get("filtro"),
                        empresa_id=args.get("empresa_id"),
                        nit=args.get("nit"),
                        limite=args.get("limite", 50),
                        data_dir=data_dir,
                    )
                )
                return _json_result(payload)

            if name == TOOL_COBERTURA:
                payload = await anyio.to_thread.run_sync(
                    lambda: calcular_cobertura(data_dir=data_dir, odkn_dir=odkn_dir)
                )
                return _json_result(payload)

            if name == TOOL_CONSULTAR_AGENTE_CI:
                if offline:
                    return _error_result(
                        "La consulta de agentes por CI/CIE requiere modo en vivo (deshabilitada en --offline).",
                        secret=raw_secret,
                    )
                payload = await anyio.to_thread.run_sync(
                    _call_consultar_agente,
                    args.get("tipo_documento", ""),
                    args.get("nro_documento", ""),
                )
                return _json_result(payload)

            return _error_result(f"Herramienta MCP desconocida: {name}", secret=raw_secret)

        except RenapsiError as exc:
            return _error_result(str(exc), secret=raw_secret)
        except Exception as exc:  # noqa: BLE001 — evita filtrar tracebacks crudos con CI al cliente MCP
            logger.error("Unexpected tool error in %s: %s", name, type(exc).__name__)
            return _error_result(f"Error interno ({type(exc).__name__}).", secret=raw_secret)

    return Server(
        name="inmobiliaria-bo-renapsi",
        version=__version__,
        instructions=(
            "Servidor MCP fail-closed del registro RENAPSI y cobertura del mercado inmobiliario "
            "de Bolivia. La consulta por CI/CIE requiere opt-in explícito."
        ),
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def _serve_stdio(server: Server) -> None:
    """Ejecuta el servidor MCP drenando respuestas pendientes antes de cerrar en EOF.

    En ``mcp==2.4.1``, cuando ``stdin`` se cierra inmediatamente tras enviar
    múltiples mensajes en lote, ``JSONRPCDispatcher`` puede salir antes de
    emitir las respuestas en vuelo. Este adaptador retiene el cierre de
    ``read_stream`` hasta que cada ``JSONRPCRequest`` reciba su respuesta o error.
    """
    init_options = server.create_initialization_options()
    async with stdio_server() as (read_stream, write_stream):
        inner_read_w, inner_read_r = anyio.create_memory_object_stream[Any](64)
        inner_write_w, inner_write_r = anyio.create_memory_object_stream[Any](64)

        pending_ids: collections.Counter[str | int] = collections.Counter()
        drained = anyio.Event()
        drained.set()

        def _unwrap_msg(item: Any) -> Any:
            msg = getattr(item, "message", None)
            return getattr(msg, "root", msg)

        async def _pump_read() -> None:
            nonlocal drained
            async with inner_read_w:
                async for item in read_stream:
                    root = _unwrap_msg(item)
                    if isinstance(root, types.JSONRPCRequest):
                        if not pending_ids:
                            drained = anyio.Event()
                        pending_ids[root.id] += 1
                    await inner_read_w.send(item)
                if pending_ids:
                    with anyio.move_on_after(60):
                        await drained.wait()

        async def _pump_write() -> None:
            async with write_stream:
                async for item in inner_write_r:
                    await write_stream.send(item)
                    root = _unwrap_msg(item)
                    if isinstance(root, (types.JSONRPCResponse, types.JSONRPCError)):
                        if pending_ids.get(root.id, 0) > 0:
                            pending_ids[root.id] -= 1
                            if pending_ids[root.id] == 0:
                                del pending_ids[root.id]
                        if not pending_ids:
                            drained.set()

        async with anyio.create_task_group() as tg:
            tg.start_soon(_pump_read)
            tg.start_soon(_pump_write)
            try:
                await server.run(inner_read_r, inner_write_w, init_options)
            finally:
                await inner_write_w.aclose()


def run_mcp_server(
    *,
    allow_personal_data: bool = False,
    offline: bool = False,
    base_url: str | None = None,
    data_dir: Path | str | None = None,
    odkn_dir: Path | str | None = None,
) -> None:
    """Inicia el servidor MCP ``stdio`` bloqueando hasta EOF."""
    _configure_stderr_logging()
    server = create_mcp_server(
        allow_personal_data=allow_personal_data,
        offline=offline,
        base_url=base_url,
        data_dir=data_dir,
        odkn_dir=odkn_dir,
    )
    anyio.run(_serve_stdio, server)
