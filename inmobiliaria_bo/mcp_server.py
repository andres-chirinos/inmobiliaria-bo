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

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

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
    logger.info(
        "RENAPSI MCP server initialized (tools=%d, allow_personal_data=%s, offline=%s)",
        len(tools),
        effective_personal,
        offline,
    )

    async def on_list_tools(
        ctx: Any, params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(
        ctx: Any, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        name = params.name
        args = dict(params.arguments or {})
        raw_secret = (
            str(args["nro_documento"])
            if name == TOOL_CONSULTAR_AGENTE_CI and "nro_documento" in args and args["nro_documento"] is not None
            else None
        )

        # Defensa fail-closed: nunca permite invocar consulta por CI sin opt-in.
        if name == TOOL_CONSULTAR_AGENTE_CI and not effective_personal:
            logger.warning("Blocked unauthorized call to %s (opt-in disabled)", TOOL_CONSULTAR_AGENTE_CI)
            return _error_result(
                f"Herramienta '{TOOL_CONSULTAR_AGENTE_CI}' deshabilitada por política de privacidad "
                f"(fail-closed). Habilítela con --allow-personal-data o {PERSONAL_DATA_ENV}=1."
            )

        try:
            if name == TOOL_BUSCAR_EMPRESAS:
                filtro = args.get("filtro")
                limite = args.get("limite", 20)
                pagina = args.get("pagina", 1)
                use_offline = offline or bool(args.get("offline", False))
                if use_offline:
                    res = buscar_empresas_offline(
                        filtro,
                        limite=limite,
                        pagina=pagina,
                        data_dir=data_dir,
                        include_unipersonal=effective_personal,
                    )
                else:
                    with RenapsiClient(base_url=base_url) as client:
                        res = client.buscar_empresas(
                            filtro,
                            limite=limite,
                            pagina=pagina,
                            include_unipersonal=effective_personal,
                        )
                return _json_result(res.to_dict())

            if name == TOOL_OBTENER_EMPRESA:
                empresa_id = args.get("empresa_id")
                use_offline = offline or bool(args.get("offline", False))
                if use_offline:
                    detail = obtener_empresa_offline(
                        empresa_id,
                        data_dir=data_dir,
                        include_unipersonal=effective_personal,
                    )
                else:
                    with RenapsiClient(base_url=base_url) as client:
                        detail = client.obtener_empresa(
                            empresa_id,
                            include_unipersonal=effective_personal,
                        )
                return _json_result(detail.to_dict())

            if name == TOOL_LISTAR_AGENTES:
                payload = listar_agentes_vinculados_offline(
                    filtro=args.get("filtro"),
                    empresa_id=args.get("empresa_id"),
                    nit=args.get("nit"),
                    limite=args.get("limite", 50),
                    data_dir=data_dir,
                )
                return _json_result(payload)

            if name == TOOL_COBERTURA:
                payload = calcular_cobertura(data_dir=data_dir, odkn_dir=odkn_dir)
                return _json_result(payload)

            if name == TOOL_CONSULTAR_AGENTE_CI:
                if offline:
                    return _error_result(
                        "La consulta de agentes por CI/CIE requiere modo en vivo (deshabilitada en --offline).",
                        secret=raw_secret,
                    )
                with RenapsiClient(base_url=base_url) as client:
                    agent = client.consultar_agente(
                        args.get("tipo_documento", ""),
                        args.get("nro_documento", ""),
                    )
                return _json_result(agent.to_dict())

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

        pending_ids: set[str | int] = set()
        drained = anyio.Event()
        drained.set()

        async def _pump_read() -> None:
            nonlocal drained
            async with inner_read_w:
                async for item in read_stream:
                    root = getattr(getattr(item, "message", None), "root", None)
                    if isinstance(root, types.JSONRPCRequest):
                        if not pending_ids:
                            drained = anyio.Event()
                        pending_ids.add(root.id)
                    await inner_read_w.send(item)
                if pending_ids:
                    with anyio.move_on_after(60):
                        await drained.wait()

        async def _pump_write() -> None:
            async with write_stream:
                async for item in inner_write_r:
                    await write_stream.send(item)
                    root = getattr(getattr(item, "message", None), "root", None)
                    if isinstance(root, (types.JSONRPCResponse, types.JSONRPCError)):
                        pending_ids.discard(root.id)
                        if not pending_ids:
                            drained.set()

        async with anyio.create_task_group() as tg:
            tg.start_soon(_pump_read)
            tg.start_soon(_pump_write)
            await server.run(inner_read_r, inner_write_w, init_options)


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
