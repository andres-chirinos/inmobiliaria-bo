"""CLI oficial ``inmobiliaria-bo`` para consultas RENAPSI y servidor MCP local."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar, NoReturn

from inmobiliaria_bo.mcp_server import run_mcp_server
from inmobiliaria_bo.renapsi.client import RenapsiClient
from inmobiliaria_bo.renapsi.coverage import calcular_cobertura
from inmobiliaria_bo.renapsi.models import (
    RenapsiDataNotFoundError,
    RenapsiError,
    RenapsiNotFoundError,
    RenapsiPrivacyError,
    RenapsiValidationError,
    sanitize_secret,
)
from inmobiliaria_bo.renapsi.offline import (
    buscar_empresas_offline,
    obtener_empresa_offline,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3


def _extract_numero_from_argv(argv: Sequence[str]) -> str | None:
    for idx, token in enumerate(argv):
        if token == "--numero" and idx + 1 < len(argv):
            return argv[idx + 1]
        if token.startswith("--numero="):
            return token.split("=", 1)[1]
    return None


class _SanitizingArgumentParser(argparse.ArgumentParser):
    """Subclase de ArgumentParser que impide filtrar ``--numero`` en errores de uso."""

    secret_box: ClassVar[list[str | None]] = [None]

    def error(self, message: str) -> NoReturn:
        secret = self.secret_box[0] if self.secret_box else None
        safe = sanitize_secret(message, secret)
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {safe}\n")


def _print_json(payload: Any) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _print_stderr(message: str, secret: str | None = None) -> None:
    sys.stderr.write(sanitize_secret(message, secret).rstrip() + "\n")


def _format_empresas_table(data: dict[str, Any]) -> str:
    lines = [
        (
            f"Modo: {data['mode']} | Total: {data['total']} | Página: {data['pagina']} | "
            f"Devueltos: {data['returned_count']}"
        )
    ]
    withheld = int(data.get("withheld_unipersonal_count", 0))
    if withheld:
        lines.append(f"Omitidos por privacidad (unipersonal: true): {withheld}")
    filas = data.get("filas") or []
    if not filas:
        lines.append("Sin resultados.")
        return "\n".join(lines)
    for row in filas:
        estado = "VIGENTE" if row.get("vigente") else "VENCIDO"
        vig = row.get("fecha_vigencia") or "-"
        lines.append(
            f"- {row.get('razon_social')} | NIT: {row.get('nit')} | "
            f"{estado} (hasta {vig}) | ID: {row.get('id')}"
        )
    return "\n".join(lines)


def _format_empresa_detail(data: dict[str, Any]) -> str:
    estado = "VIGENTE" if data.get("vigente") else "VENCIDO"
    vig = data.get("fecha_vigencia") or "-"
    lines = [
        f"Empresa: {data.get('razon_social')}",
        f"ID: {data.get('id')}",
        f"NIT: {data.get('nit')}",
        f"Estado: {estado} (vigencia: {vig})",
        f"Unipersonal: {data.get('unipersonal')}",
        f"Agentes vinculados ({data.get('agentes_count', 0)}):",
    ]
    agentes = data.get("agentes") or []
    if not agentes:
        lines.append("  (ninguno)")
    else:
        for ag in agentes:
            lines.append(f"  - {ag.get('nombre')} (desde {ag.get('desde') or '-'})")
    return "\n".join(lines)


def _format_agente_detail(data: dict[str, Any]) -> str:
    estado = "VIGENTE" if data.get("vigente") else "VENCIDO"
    vig = data.get("fecha_vigencia") or "-"
    lines = [
        f"Agente: {data.get('nombre')}",
        f"Tipo documento: {data.get('tipo_documento')}",
        f"Estado: {estado} (vigencia: {vig})",
    ]
    empresas = data.get("empresas") or []
    if not empresas:
        lines.append("Empresas vinculadas: independiente (ninguna)")
    else:
        lines.append(f"Empresas vinculadas ({len(empresas)}):")
        for emp in empresas:
            lines.append(
                f"  - {emp.get('razon_social')} | NIT: {emp.get('nit')} "
                f"(desde {emp.get('desde') or '-'})"
            )
    return "\n".join(lines)


def _format_cobertura(data: dict[str, Any]) -> str:
    lines = [
        f"Total listings: {data['total_listings']}",
        f"Registradas en RENAPSI (1:1/N:1): {data['matched_listings']} ({data['covered_listings_pct']:.4f}%)",
        f"No registradas (1:0): {data['unmatched_listings']}",
        f"Sin agencia: {data['sin_agencia_listings']}",
        "Desglose por fuente:",
    ]
    for src in data.get("by_source") or []:
        lines.append(
            f"  - {src['source']}: total={src['total_listings']} "
            f"matched={src['matched_listings']} ({src['covered_listings_pct']:.4f}%) "
            f"unmatched={src['unmatched_listings']} sin_agencia={src['sin_agencia_listings']}"
        )
    return "\n".join(lines)


def build_parser() -> _SanitizingArgumentParser:
    parser = _SanitizingArgumentParser(
        prog="inmobiliaria-bo",
        description="CLI de consultas RENAPSI (en vivo y --offline) y servidor MCP local fail-closed.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # Grupo: renapsi
    p_renapsi = sub.add_parser(
        "renapsi",
        help="Consultar el Padrón RENAPSI (empresas, agentes y cobertura DuckDB).",
    )
    ren_sub = p_renapsi.add_subparsers(dest="renapsi_command", required=True)

    # renapsi empresas
    p_emps = ren_sub.add_parser(
        "empresas",
        help="Buscar empresas RENAPSI por NIT o razón social (mínimo 3 caracteres).",
    )
    p_emps.add_argument("filtro", help="Subcadena de búsqueda (NIT o razón social).")
    p_emps.add_argument(
        "--offline",
        action="store_true",
        help="Consultar el snapshot local Parquet/CSV en lugar de la API en vivo.",
    )
    p_emps.add_argument("--limite", type=int, default=20, help="Resultados por página (5..100).")
    p_emps.add_argument("--pagina", type=int, default=1, help="Número de página (base 1).")
    p_emps.add_argument(
        "--include-unipersonal",
        action="store_true",
        help="Incluir registros unipersonales (omitidos por defecto por privacidad).",
    )
    p_emps.add_argument(
        "--base-url",
        default=None,
        help="URL base alternativa de la API RENAPSI (sobrescribe variables de entorno).",
    )
    p_emps.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directorio de datos locales para --offline.",
    )
    p_emps.add_argument("--json", action="store_true", help="Emitir salida JSON estructurada.")

    # renapsi empresa
    p_emp = ren_sub.add_parser(
        "empresa",
        help="Obtener detalle y agentes vinculados de una empresa por UUID.",
    )
    p_emp.add_argument("empresa_id", metavar="uuid", help="Identificador UUID de la empresa.")
    p_emp.add_argument(
        "--offline",
        action="store_true",
        help="Consultar el snapshot local Parquet/CSV en lugar de la API en vivo.",
    )
    p_emp.add_argument(
        "--include-unipersonal",
        action="store_true",
        help="Permitir visualizar un registro unipersonal (bloqueado por defecto).",
    )
    p_emp.add_argument(
        "--base-url",
        default=None,
        help="URL base alternativa de la API RENAPSI (sobrescribe variables de entorno).",
    )
    p_emp.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directorio de datos locales para --offline.",
    )
    p_emp.add_argument("--json", action="store_true", help="Emitir salida JSON estructurada.")

    # renapsi agente (solo en vivo)
    p_ag = ren_sub.add_parser(
        "agente",
        help="Consultar agente inmobiliario en vivo por documento exacto (CI/CIE).",
    )
    p_ag.add_argument(
        "--tipo",
        required=True,
        help="Tipo de documento exacto: CI o CIE.",
    )
    p_ag.add_argument(
        "--numero",
        required=True,
        help="Número de documento exacto (4..10 caracteres; sin caché ni logs).",
    )
    p_ag.add_argument(
        "--offline",
        action="store_true",
        help="No soportado para agentes por protección de datos (devuelve código 2).",
    )
    p_ag.add_argument(
        "--base-url",
        default=None,
        help="URL base alternativa de la API RENAPSI (sobrescribe variables de entorno).",
    )
    p_ag.add_argument("--json", action="store_true", help="Emitir salida JSON estructurada.")

    # renapsi cobertura
    p_cov = ren_sub.add_parser(
        "cobertura",
        help="Calcular cobertura formal RENAPSI del mercado inmobiliario con DuckDB.",
    )
    p_cov.add_argument("--data-dir", type=Path, default=None, help="Directorio data/ local.")
    p_cov.add_argument("--odkn-dir", type=Path, default=None, help="Directorio odkn/ local.")
    p_cov.add_argument("--json", action="store_true", help="Emitir salida JSON estructurada.")

    # Grupo: mcp
    p_mcp = sub.add_parser(
        "mcp",
        help="Iniciar servidor MCP stdio JSON-RPC 2.0 fail-closed.",
    )
    p_mcp.add_argument(
        "--allow-personal-data",
        action="store_true",
        help="Habilitar explícitamente consulta puntual por CI/CIE y datos unipersonales.",
    )
    p_mcp.add_argument(
        "--offline",
        action="store_true",
        help="Operar únicamente sobre snapshots locales Parquet/CSV.",
    )
    p_mcp.add_argument(
        "--base-url",
        default=None,
        help="URL base alternativa de la API RENAPSI (sobrescribe variables de entorno).",
    )
    p_mcp.add_argument("--data-dir", type=Path, default=None, help="Directorio data/ local.")
    p_mcp.add_argument("--odkn-dir", type=Path, default=None, help="Directorio odkn/ local.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    secret = _extract_numero_from_argv(raw_argv)
    parser = build_parser()
    parser.secret_box[0] = secret

    # Evita que argparse muestre el valor de --numero en mensajes de error de subparsers.
    try:
        args = parser.parse_args(raw_argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return EXIT_OK
        return int(code) if isinstance(code, int) else EXIT_USAGE
    finally:
        parser.secret_box[0] = None

    try:
        if args.command == "mcp":
            run_mcp_server(
                allow_personal_data=bool(args.allow_personal_data),
                offline=bool(args.offline),
                base_url=args.base_url,
                data_dir=args.data_dir,
                odkn_dir=args.odkn_dir,
            )
            return EXIT_OK

        if args.command == "renapsi":
            subcmd = args.renapsi_command

            if subcmd == "empresas":
                if args.offline:
                    res = buscar_empresas_offline(
                        args.filtro,
                        limite=args.limite,
                        pagina=args.pagina,
                        data_dir=args.data_dir,
                        include_unipersonal=bool(args.include_unipersonal),
                    )
                else:
                    with RenapsiClient(base_url=args.base_url) as client:
                        res = client.buscar_empresas(
                            args.filtro,
                            limite=args.limite,
                            pagina=args.pagina,
                            include_unipersonal=bool(args.include_unipersonal),
                        )
                payload = res.to_dict()
                if args.json:
                    _print_json(payload)
                else:
                    sys.stdout.write(_format_empresas_table(payload) + "\n")
                return EXIT_OK

            if subcmd == "empresa":
                if args.offline:
                    detail = obtener_empresa_offline(
                        args.empresa_id,
                        data_dir=args.data_dir,
                        include_unipersonal=bool(args.include_unipersonal),
                    )
                else:
                    with RenapsiClient(base_url=args.base_url) as client:
                        detail = client.obtener_empresa(
                            args.empresa_id,
                            include_unipersonal=bool(args.include_unipersonal),
                        )
                payload = detail.to_dict()
                if args.json:
                    _print_json(payload)
                else:
                    sys.stdout.write(_format_empresa_detail(payload) + "\n")
                return EXIT_OK

            if subcmd == "agente":
                if args.offline:
                    raise RenapsiValidationError(
                        "La consulta de agentes por CI/CIE es exclusivamente en vivo "
                        "(no se admite --offline)."
                    )
                with RenapsiClient(base_url=args.base_url) as client:
                    agent = client.consultar_agente(args.tipo, args.numero)
                payload = agent.to_dict()
                if args.json:
                    _print_json(payload)
                else:
                    sys.stdout.write(_format_agente_detail(payload) + "\n")
                return EXIT_OK

            if subcmd == "cobertura":
                cov = calcular_cobertura(data_dir=args.data_dir, odkn_dir=args.odkn_dir)
                if args.json:
                    _print_json(cov)
                else:
                    sys.stdout.write(_format_cobertura(cov) + "\n")
                return EXIT_OK

        _print_stderr("Subcomando no reconocido.", secret)
        return EXIT_USAGE

    except (RenapsiValidationError, RenapsiPrivacyError) as exc:
        _print_stderr(f"Error: {exc}", secret)
        return EXIT_USAGE
    except RenapsiNotFoundError as exc:
        _print_stderr(f"Error: {exc}", secret)
        if getattr(args, "renapsi_command", None) == "agente":
            return EXIT_NOT_FOUND
        return EXIT_ERROR
    except RenapsiDataNotFoundError as exc:
        _print_stderr(f"Error: {exc}", secret)
        return EXIT_ERROR
    except RenapsiError as exc:
        _print_stderr(f"Error: {exc}", secret)
        return EXIT_ERROR
    except KeyboardInterrupt:
        _print_stderr("Operación cancelada.", secret)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 — evita filtrar tracebacks crudos con CI en stderr
        _print_stderr(f"Error inesperado ({type(exc).__name__}).", secret)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
