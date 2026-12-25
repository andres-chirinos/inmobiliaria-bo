"""Pruebas unitarias e integración local para SDK, CLI, DuckDB y servidor MCP RENAPSI.

Todas las pruebas usan un ``http.server`` local con datos sintéticos (cero tráfico
a ``produccion.gob.bo`` y cero números de CI reales).
"""

from __future__ import annotations

import csv
import http.server
import json
import logging
import os
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from inmobiliaria_bo.cli import EXIT_ERROR, EXIT_NOT_FOUND, EXIT_OK, EXIT_USAGE, main
from inmobiliaria_bo.renapsi.client import (
    DEFAULT_BASE_URL,
    RenapsiClient,
    resolve_base_url,
)
from inmobiliaria_bo.renapsi.coverage import calcular_cobertura
from inmobiliaria_bo.renapsi.models import (
    AgenteConsulta,
    AgenteEmpresaVinculo,
    RenapsiApiError,
    RenapsiDataNotFoundError,
    RenapsiNotFoundError,
    RenapsiPrivacyError,
    RenapsiRateLimitError,
    RenapsiValidationError,
    mask_empresa_dict,
)
from inmobiliaria_bo.renapsi.offline import (
    buscar_empresas_offline,
    listar_agentes_vinculados_offline,
    obtener_empresa_offline,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CORP_UUID = "11111111-1111-4111-8111-111111111111"
UNI_UUID = "22222222-2222-4222-8222-222222222222"
MISSING_UUID = "00000000-0000-0000-0000-000000000000"
SYNTH_CI = "9999901"
SYNTH_CI_ECHO = "9999902"
SYNTH_CIE = "E-9999904"
SYNTH_MISSING_CI = "9999888"


class _MockRenapsiState:
    def __init__(self) -> None:
        self.hits: list[tuple[str, str]] = []
        self.agentes_hits = 0
        self.retry_429_remaining = 0
        self.fail_500 = False
        self.malformed_json = False
        self.echo_ci_error = False


def _start_mock_server(state: _MockRenapsiState) -> tuple[http.server.ThreadingHTTPServer, str]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Any, headers: dict[str, str] | None = None) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            state.hits.append((parsed.path, parsed.query))

            if state.malformed_json:
                body = b"{not-json"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if state.fail_500:
                self._send_json(502, {"finalizado": False, "codigo": 502, "mensaje": "Bad Gateway"})
                return

            if state.retry_429_remaining > 0:
                state.retry_429_remaining -= 1
                self._send_json(
                    429,
                    {"finalizado": False, "codigo": 429, "mensaje": "ThrottlerException: Too Many Requests"},
                    headers={"Retry-After": "1"},
                )
                return

            if parsed.path == "/api/publico/renapsi/empresas":
                filtro = (qs.get("filtro") or [""])[0].strip()
                if len(filtro) < 3:
                    self._send_json(
                        400,
                        {
                            "finalizado": False,
                            "codigo": 400,
                            "timestamp": 1798155215,
                            "mensaje": "Ingrese al menos 3 caracteres del NIT o la razón social.",
                        },
                    )
                    return
                rows = [
                    {
                        "id": CORP_UUID,
                        "razonSocial": "ALFA BIENES S.R.L.",
                        "nit": "410864027",
                        "vigente": True,
                        "fechaVigencia": "2027-12-31",
                        "unipersonal": False,
                    },
                    {
                        "id": UNI_UUID,
                        "razonSocial": "PERSONA SINTETICA PRIVADA",
                        "nit": "7654321",
                        "vigente": True,
                        "fechaVigencia": "2027-12-31",
                        "unipersonal": True,
                    },
                ]
                needle = filtro.lower()
                if filtro in ("%%%", "___"):
                    matched = rows
                else:
                    matched = [r for r in rows if needle in r["razonSocial"].lower() or needle in r["nit"]]
                self._send_json(
                    200,
                    {
                        "finalizado": True,
                        "mensaje": "Registros obtenidos con éxito.",
                        "datos": {"total": len(matched), "filas": matched},
                    },
                    headers={"X-Ratelimit-Limit": "10", "X-Ratelimit-Remaining": "9", "X-Ratelimit-Reset": "60"},
                )
                return

            if parsed.path == f"/api/publico/renapsi/empresas/{CORP_UUID}":
                self._send_json(
                    200,
                    {
                        "finalizado": True,
                        "mensaje": "¡Tarea completada con éxito!",
                        "datos": {
                            "razonSocial": "ALFA BIENES S.R.L.",
                            "nit": "410864027",
                            "vigente": True,
                            "fechaVigencia": "2027-12-31",
                            "unipersonal": False,
                            "agentes": [{"nombre": "AGENTE SINTETICO UNO", "desde": "2026-12-10"}],
                        },
                    },
                )
                return

            if parsed.path == f"/api/publico/renapsi/empresas/{UNI_UUID}":
                self._send_json(
                    200,
                    {
                        "finalizado": True,
                        "mensaje": "¡Tarea completada con éxito!",
                        "datos": {
                            "razonSocial": "PERSONA SINTETICA PRIVADA",
                            "nit": "7654321",
                            "vigente": True,
                            "fechaVigencia": "2027-12-31",
                            "unipersonal": True,
                            "agentes": [{"nombre": "AGENTE UNIPERSONAL SINTETICO", "desde": "2026-12-11"}],
                        },
                    },
                )
                return

            if parsed.path.startswith("/api/publico/renapsi/empresas/"):
                self._send_json(
                    404,
                    {"finalizado": False, "codigo": 404, "timestamp": 1798155215, "mensaje": "No se encontró la empresa."},
                )
                return

            if parsed.path == "/api/publico/renapsi/agentes":
                state.agentes_hits += 1
                tipo = (qs.get("tipoDocumento") or [""])[0]
                nro = (qs.get("nroDocumento") or [""])[0]
                if state.echo_ci_error:
                    self._send_json(
                        400,
                        {"finalizado": False, "codigo": 400, "mensaje": f"Documento inválido: {nro}"},
                    )
                    return
                if tipo == "CI" and nro == SYNTH_CI:
                    self._send_json(
                        200,
                        {
                            "finalizado": True,
                            "mensaje": "¡Tarea completada con éxito!",
                            "datos": {
                                "nombre": "AGENTE SINTETICO VERIFICADO",
                                "vigente": True,
                                "fechaVigencia": "2027-12-31",
                                "empresas": [
                                    {"razonSocial": "ALFA BIENES S.R.L.", "nit": "410864027", "desde": "2026-12-10"}
                                ],
                            },
                        },
                    )
                    return
                if tipo == "CIE" and nro == SYNTH_CIE:
                    self._send_json(
                        200,
                        {
                            "finalizado": True,
                            "mensaje": "¡Tarea completada con éxito!",
                            "datos": {
                                "nombre": "AGENTE EXTRANJERO SINTETICO",
                                "vigente": True,
                                "fechaVigencia": "2027-12-31",
                                "empresas": [],
                            },
                        },
                    )
                    return
                self._send_json(
                    404,
                    {
                        "finalizado": False,
                        "codigo": 404,
                        "timestamp": 1798155215,
                        "mensaje": "No se encontró un agente inmobiliario registrado en RENAPSI con ese documento.",
                    },
                )
                return

            self._send_json(404, {"finalizado": False, "codigo": 404, "mensaje": "Not found"})

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}/api"


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _create_offline_csv_fixture(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    _write_csv(
        data_dir / "renapsi_empresas.csv",
        [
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
        ],
        [
            {
                "id": CORP_UUID,
                "nit": "012345678",
                "razon_social": "INMOBILIARIA ALFA S.R.L.",
                "vigente": "true",
                "fecha_vigencia": "2027-12-31",
                "unipersonal": "false",
                "agentes_count": "1",
                "detail_fetched": "true",
                "snapshot_date": "2026-12-24",
                "scraped_at": "2026-12-24T00:00:00Z",
            },
            {
                "id": UNI_UUID,
                "nit": "7654321",
                "razon_social": "PERSONA SINTETICA PRIVADA",
                "vigente": "true",
                "fecha_vigencia": "2027-12-31",
                "unipersonal": "true",
                "agentes_count": "0",
                "detail_fetched": "false",
                "snapshot_date": "2026-12-24",
                "scraped_at": "2026-12-24T00:00:00Z",
            },
        ],
    )
    _write_csv(
        data_dir / "renapsi_agentes_vinculados.csv",
        [
            "empresa_id",
            "empresa_nit",
            "empresa_razon_social",
            "agente_nombre",
            "vinculado_desde",
            "snapshot_date",
            "scraped_at",
        ],
        [
            {
                "empresa_id": CORP_UUID,
                "empresa_nit": "012345678",
                "empresa_razon_social": "INMOBILIARIA ALFA S.R.L.",
                "agente_nombre": "AGENTE SINTETICO UNO",
                "vinculado_desde": "2026-12-10",
                "snapshot_date": "2026-12-24",
                "scraped_at": "2026-12-24T00:00:00Z",
            }
        ],
    )
    return data_dir


def test_models_masking_and_agente_repr_never_exposes_ci() -> None:
    uni = {"id": UNI_UUID, "nit": "7654321", "razonSocial": "PERSONA X", "unipersonal": True, "agentes": [{"nombre": "A"}]}
    assert mask_empresa_dict(uni, include_unipersonal=False, for_detail=False) is None
    masked = mask_empresa_dict(uni, include_unipersonal=False, for_detail=True)
    assert masked is not None
    assert masked["nit"] == "[redacted]"
    assert masked["razon_social"] == "[unipersonal withheld]"
    assert masked["agentes"] == []

    # Fail-closed cuando falta campo unipersonal
    assert mask_empresa_dict({"id": "x", "nit": "1234567"}, include_unipersonal=False) is None

    agente = AgenteConsulta(
        nombre="AGENTE SINTETICO",
        vigente=True,
        fecha_vigencia="2027-12-31",
        tipo_documento="CI",
        empresas=[AgenteEmpresaVinculo(razon_social="ALFA S.R.L.", nit="410864027", desde="2026-12-10")],
    )
    assert not hasattr(agente, "nro_documento")
    assert SYNTH_CI not in repr(agente)
    assert SYNTH_CI not in json.dumps(agente.to_dict())


def test_resolve_base_url_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("RENAPSI_API_BASE_URL", "RENAPSI_BASE_URL", "INMOBILIARIA_BO_RENAPSI_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    assert resolve_base_url() == DEFAULT_BASE_URL
    monkeypatch.setenv("INMOBILIARIA_BO_RENAPSI_BASE_URL", "http://127.0.0.1:3000/api/")
    assert resolve_base_url() == "http://127.0.0.1:3000/api"
    monkeypatch.setenv("RENAPSI_BASE_URL", "http://127.0.0.1:2000/api")
    assert resolve_base_url() == "http://127.0.0.1:2000/api"
    monkeypatch.setenv("RENAPSI_API_BASE_URL", "http://127.0.0.1:1000/api")
    assert resolve_base_url() == "http://127.0.0.1:1000/api"
    assert resolve_base_url("http://127.0.0.1:9000/api/") == "http://127.0.0.1:9000/api"
    with pytest.raises(RenapsiValidationError):
        resolve_base_url("ftp://invalid.example/api")


def test_client_validation_retries_privacy_and_zero_ci_logs(
    caplog: pytest.LogCaptureFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _MockRenapsiState()
    server, base_url = _start_mock_server(state)
    sleeps: list[float] = []
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("TMPDIR", str(tmp_path))

    try:
        with RenapsiClient(
            base_url=base_url,
            max_retries=2,
            sleep_fn=sleeps.append,
            jitter_fn=lambda _: 0.0,
        ) as client:
            # Validaciones previas sin emitir HTTP
            with pytest.raises(RenapsiValidationError):
                client.buscar_empresas("ab")
            with pytest.raises(RenapsiValidationError):
                client.buscar_empresas("alfa", limite=4)
            with pytest.raises(RenapsiValidationError):
                client.buscar_empresas("alfa", limite=101)
            with pytest.raises(RenapsiValidationError):
                client.buscar_empresas("alfa", pagina=0)
            with pytest.raises(RenapsiValidationError):
                client.obtener_empresa("410864027")
            with pytest.raises(RenapsiValidationError):
                client.consultar_agente("PASAPORTE", SYNTH_CI)
            with pytest.raises(RenapsiValidationError) as exc_short:
                client.consultar_agente("CI", "123")
            assert "123" not in str(exc_short.value)
            with pytest.raises(RenapsiValidationError) as exc_long:
                client.consultar_agente("CI", "12345678901")
            assert "12345678901" not in str(exc_long.value)
            assert state.hits == []

            # Búsqueda excluye unipersonal: true por defecto
            res = client.buscar_empresas("%%%")
            assert res.api_total == 2
            assert res.withheld_unipersonal_count == 1
            assert [f.id for f in res.filas] == [CORP_UUID]
            assert "PERSONA SINTETICA" not in json.dumps(res.to_dict())
            assert "7654321" not in json.dumps(res.to_dict())

            # Con include_unipersonal=True devuelve ambos
            res_all = client.buscar_empresas("%%%", include_unipersonal=True)
            assert len(res_all.filas) == 2
            assert res_all.withheld_unipersonal_count == 0

            # Detalle corporativo y rechazo fail-closed / enmascarado de unipersonal
            det = client.obtener_empresa(CORP_UUID)
            assert det.nit == "410864027"
            assert len(det.agentes) == 1
            with pytest.raises(RenapsiPrivacyError):
                client.obtener_empresa(UNI_UUID)
            masked_det = client.obtener_empresa(UNI_UUID, mask_unipersonal=True)
            assert masked_det.nit == "[redacted]"
            assert masked_det.razon_social == "[unipersonal withheld]"
            assert masked_det.agentes == []
            with pytest.raises(RenapsiNotFoundError):
                client.obtener_empresa(MISSING_UUID)

            # Retry-After en 429 (un solo sleep de 1s)
            state.retry_429_remaining = 1
            sleeps.clear()
            res_429 = client.buscar_empresas("alfa")
            assert len(res_429.filas) == 1
            assert len(sleeps) == 1 and sleeps[0] >= 0.0

            # 429 agotado
            state.retry_429_remaining = 5
            with pytest.raises(RenapsiRateLimitError):
                client.buscar_empresas("alfa")
            state.retry_429_remaining = 0

            # 5xx y JSON malformado
            state.fail_500 = True
            with pytest.raises(RenapsiApiError):
                client.buscar_empresas("alfa")
            state.fail_500 = False

            state.malformed_json = True
            with pytest.raises(RenapsiApiError):
                client.buscar_empresas("alfa")
            state.malformed_json = False

            # Consulta agente CI y CIE sin logs ni caché en disco
            with caplog.at_level(logging.DEBUG):
                ag = client.consultar_agente("CI", SYNTH_CI)
                assert ag.tipo_documento == "CI"
                assert ag.nombre == "AGENTE SINTETICO VERIFICADO"
                ag_cie = client.consultar_agente("CIE", SYNTH_CIE)
                assert ag_cie.tipo_documento == "CIE"
                assert ag_cie.empresas == []
                with pytest.raises(RenapsiNotFoundError):
                    client.consultar_agente("CI", SYNTH_MISSING_CI)

                # Backend devuelve error reflejando el CI -> debe sanitizarse
                state.echo_ci_error = True
                with pytest.raises(RenapsiValidationError) as exc_echo:
                    client.consultar_agente("CI", SYNTH_CI_ECHO)
                assert SYNTH_CI_ECHO not in str(exc_echo.value)
                assert "[redacted]" in str(exc_echo.value)
                state.echo_ci_error = False

            assert SYNTH_CI not in caplog.text
            assert SYNTH_CIE not in caplog.text
            assert SYNTH_MISSING_CI not in caplog.text
            assert SYNTH_CI_ECHO not in caplog.text
            assert list(tmp_path.iterdir()) == []
    finally:
        server.shutdown()
        server.server_close()


def test_offline_reader_csv_fallback_strings_and_missing_dir(tmp_path: Path) -> None:
    data_dir = _create_offline_csv_fixture(tmp_path)

    res = buscar_empresas_offline("0123", data_dir=data_dir)
    assert res.total == 1
    assert res.filas[0].nit == "012345678"  # cero inicial preservado como string

    res_priv = buscar_empresas_offline("persona", data_dir=data_dir)
    assert res_priv.total == 0
    assert res_priv.withheld_unipersonal_count == 1

    det = obtener_empresa_offline(CORP_UUID, data_dir=data_dir)
    assert det.nit == "012345678"
    assert len(det.agentes) == 1
    with pytest.raises(RenapsiPrivacyError):
        obtener_empresa_offline(UNI_UUID, data_dir=data_dir)

    ag_list = listar_agentes_vinculados_offline(nit="012345678", data_dir=data_dir)
    assert ag_list["total"] == 1
    assert "ci" not in ag_list["agentes"][0]
    assert "nro_documento" not in ag_list["agentes"][0]

    with pytest.raises(RenapsiDataNotFoundError):
        buscar_empresas_offline("alfa", data_dir=tmp_path / "no_existe")


def test_coverage_duckdb_matches_real_snapshot_and_missing_error(tmp_path: Path) -> None:
    cov = calcular_cobertura(data_dir=REPO_ROOT / "data", odkn_dir=REPO_ROOT / "odkn")
    report = json.loads((REPO_ROOT / "data" / "renapsi_reconciliation_report.json").read_text(encoding="utf-8"))
    cw = report["crosswalk"]
    assert cov["total_listings"] == cw["total_listings"] > 0
    assert cov["matched_listings"] == cw["covered_listings_count"] >= 1
    assert cov["sin_agencia_listings"] == cw["empty_agency_listings"] >= 0
    assert cov["unmatched_listings"] == cw["total_listings"] - cw["covered_listings_count"] - cw["empty_agency_listings"]
    assert cov["covered_listings_pct"] == cw["covered_listings_pct"]
    assert len(cov["by_source"]) == 6

    with pytest.raises(RenapsiDataNotFoundError):
        calcular_cobertura(data_dir=tmp_path / "missing", odkn_dir=REPO_ROOT / "odkn")


def test_cli_subcommands_exit_codes_and_ci_sanitization(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _MockRenapsiState()
    server, base_url = _start_mock_server(state)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    try:
        # empresas live JSON (omite unipersonal)
        rc = main(["renapsi", "empresas", "%%%", "--base-url", base_url, "--json"])
        out, err = capsys.readouterr()
        assert rc == EXIT_OK
        payload = json.loads(out)
        assert payload["withheld_unipersonal_count"] == 1
        assert len(payload["filas"]) == 1

        # empresas offline real snapshot
        rc = main(["renapsi", "empresas", "blurealty", "--offline", "--json"])
        out, err = capsys.readouterr()
        assert rc == EXIT_OK
        assert json.loads(out)["filas"][0]["nit"] == "410648021"

        # validación UUID en empresa
        rc = main(["renapsi", "empresa", "410864027", "--base-url", base_url])
        capsys.readouterr()
        assert rc == EXIT_USAGE

        # empresa unipersonal bloqueada sin --include-unipersonal
        rc = main(["renapsi", "empresa", UNI_UUID, "--base-url", base_url])
        out, err = capsys.readouterr()
        assert rc == EXIT_USAGE
        assert "7654321" not in out + err

        # empresa 404 -> exit 1
        rc = main(["renapsi", "empresa", MISSING_UUID, "--base-url", base_url])
        capsys.readouterr()
        assert rc == EXIT_ERROR

        # agente --offline rechazado con exit 2 sin hit HTTP
        hits_before = state.agentes_hits
        rc = main(["renapsi", "agente", "--tipo", "CI", "--numero", SYNTH_CI, "--offline"])
        out, err = capsys.readouterr()
        assert rc == EXIT_USAGE
        assert state.agentes_hits == hits_before
        assert SYNTH_CI not in out + err

        # agente encontrado -> exit 0 y sin eco de CI
        rc = main(["renapsi", "agente", "--tipo", "CI", "--numero", SYNTH_CI, "--base-url", base_url, "--json"])
        out, err = capsys.readouterr()
        assert rc == EXIT_OK
        assert json.loads(out)["nombre"] == "AGENTE SINTETICO VERIFICADO"
        assert SYNTH_CI not in out + err

        # agente 404 -> exit 3 y sin eco de CI
        rc = main(["renapsi", "agente", "--tipo", "CI", "--numero", SYNTH_MISSING_CI, "--base-url", base_url])
        out, err = capsys.readouterr()
        assert rc == EXIT_NOT_FOUND
        assert SYNTH_MISSING_CI not in out + err

        # agente inválido (reflejo de CI en error 400) -> exit 2 sanitizado
        state.echo_ci_error = True
        rc = main(["renapsi", "agente", "--tipo", "CI", "--numero", SYNTH_CI_ECHO, "--base-url", base_url])
        out, err = capsys.readouterr()
        assert rc == EXIT_USAGE
        assert SYNTH_CI_ECHO not in out + err
        state.echo_ci_error = False

        # agente error 5xx -> exit 1 sanitizado
        state.fail_500 = True
        rc = main(["renapsi", "agente", "--tipo", "CI", "--numero", SYNTH_CI, "--base-url", base_url])
        out, err = capsys.readouterr()
        assert rc == EXIT_ERROR
        assert SYNTH_CI not in out + err
        state.fail_500 = False

        # cobertura --json
        rc = main(["renapsi", "cobertura", "--json"])
        out, err = capsys.readouterr()
        assert rc == EXIT_OK
        cov = json.loads(out)
        report = json.loads((REPO_ROOT / "data" / "renapsi_reconciliation_report.json").read_text(encoding="utf-8"))
        assert cov["total_listings"] == report["crosswalk"]["total_listings"]
        assert cov["matched_listings"] == report["crosswalk"]["covered_listings_count"]
    finally:
        server.shutdown()
        server.server_close()


def _mcp_roundtrip(
    args: list[str],
    requests: list[dict[str, Any]],
    *,
    env_overrides: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], str, int]:
    env = dict(os.environ)
    env.pop("INMOBILIARIA_BO_ALLOW_PERSONAL_DATA", None)
    env["NO_PROXY"] = "127.0.0.1,localhost"
    if env_overrides:
        env.update(env_overrides)

    stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "inmobiliaria_bo.cli", "mcp", *args],
        input=stdin_payload,
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=env,
        timeout=30,
        check=False,
    )
    responses: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        responses.append(json.loads(line))
    return responses, proc.stderr, proc.returncode


def _init_messages() -> list[dict[str, Any]]:
    return [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    ]


def test_mcp_stdio_fail_closed_default_and_env_gating(tmp_path: Path) -> None:
    state = _MockRenapsiState()
    server, base_url = _start_mock_server(state)
    try:
        # 1. Por defecto: 4 herramientas, CI bloqueado sin HTTP hit, unipersonal oculto/bloqueado
        reqs = [
            *_init_messages(),
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "renapsi_consultar_agente_por_ci",
                    "arguments": {"tipo_documento": "CI", "nro_documento": SYNTH_CI},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "renapsi_buscar_empresas", "arguments": {"filtro": "%%%"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "renapsi_obtener_empresa", "arguments": {"empresa_id": UNI_UUID}},
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "renapsi_listar_agentes_vinculados", "arguments": {"limite": 5}},
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "renapsi_cobertura_listings", "arguments": {}},
            },
        ]
        resps, stderr, rc = _mcp_roundtrip(["--base-url", base_url], reqs)
        assert rc == 0
        by_id = {r["id"]: r for r in resps if "id" in r}

        tool_names = [t["name"] for t in by_id[2]["result"]["tools"]]
        assert tool_names == [
            "renapsi_buscar_empresas",
            "renapsi_obtener_empresa",
            "renapsi_listar_agentes_vinculados",
            "renapsi_cobertura_listings",
        ]
        assert "renapsi_consultar_agente_por_ci" not in tool_names

        # Llamada directa rechazada fail-closed sin tocar /agentes
        assert by_id[3]["result"]["isError"] is True
        assert state.agentes_hits == 0
        assert SYNTH_CI not in stderr

        # buscar_empresas excluye unipersonal: true
        busq = json.loads(by_id[4]["result"]["content"][0]["text"])
        assert busq["withheld_unipersonal_count"] == 1
        assert [f["id"] for f in busq["filas"]] == [CORP_UUID]

        # obtener_empresa rechaza unipersonal: true
        assert by_id[5]["result"]["isError"] is True
        assert "7654321" not in by_id[5]["result"]["content"][0]["text"]

        # listar_agentes_vinculados funciona sin CI
        report = json.loads((REPO_ROOT / "data" / "renapsi_reconciliation_report.json").read_text(encoding="utf-8"))
        ags = json.loads(by_id[6]["result"]["content"][0]["text"])
        assert ags["total"] == report["extraction"]["agentes_vinculados_rows"]
        assert len(ags["agentes"]) == 5

        # cobertura funciona vía DuckDB
        cov = json.loads(by_id[7]["result"]["content"][0]["text"])
        assert cov["total_listings"] == report["crosswalk"]["total_listings"]
        assert cov["matched_listings"] == report["crosswalk"]["covered_listings_count"]

        # 2. Valores falsy de INMOBILIARIA_BO_ALLOW_PERSONAL_DATA mantienen 4 herramientas
        for falsy in ("0", "false", ""):
            resps_f, _, rc_f = _mcp_roundtrip(
                ["--offline"],
                [*_init_messages(), {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}],
                env_overrides={"INMOBILIARIA_BO_ALLOW_PERSONAL_DATA": falsy},
            )
            assert rc_f == 0
            names_f = [t["name"] for t in {r["id"]: r for r in resps_f if "id" in r}[2]["result"]["tools"]]
            assert len(names_f) == 4

        # 3. Valores truthy exponen 5 herramientas
        for truthy in ("1", "true", "yes", "TRUE"):
            resps_t, _, rc_t = _mcp_roundtrip(
                ["--offline"],
                [*_init_messages(), {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}],
                env_overrides={"INMOBILIARIA_BO_ALLOW_PERSONAL_DATA": truthy},
            )
            assert rc_t == 0
            names_t = [t["name"] for t in {r["id"]: r for r in resps_t if "id" in r}[2]["result"]["tools"]]
            assert len(names_t) == 5
            assert "renapsi_consultar_agente_por_ci" in names_t

        # 4. Opt-in via --allow-personal-data: consulta CI funciona y no deja rastro en stderr ni TMPDIR
        reqs_optin = [
            *_init_messages(),
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "renapsi_consultar_agente_por_ci",
                    "arguments": {"tipo_documento": "CI", "nro_documento": SYNTH_CI},
                },
            },
        ]
        resps_opt, stderr_opt, rc_opt = _mcp_roundtrip(
            ["--allow-personal-data", "--base-url", base_url],
            reqs_optin,
            env_overrides={"TMPDIR": str(tmp_path)},
        )
        assert rc_opt == 0
        by_id_opt = {r["id"]: r for r in resps_opt if "id" in r}
        assert len(by_id_opt[2]["result"]["tools"]) == 5
        agent_payload = json.loads(by_id_opt[3]["result"]["content"][0]["text"])
        assert agent_payload["nombre"] == "AGENTE SINTETICO VERIFICADO"
        assert SYNTH_CI not in stderr_opt
        assert SYNTH_CI not in json.dumps(agent_payload)
        assert list(tmp_path.iterdir()) == []

        # 5. Opt-in en --offline rechaza consulta por CI sin HTTP hit
        hits_before = state.agentes_hits
        resps_off, stderr_off, rc_off = _mcp_roundtrip(
            ["--allow-personal-data", "--offline", "--base-url", base_url],
            [
                *_init_messages(),
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "renapsi_consultar_agente_por_ci",
                        "arguments": {"tipo_documento": "CI", "nro_documento": SYNTH_CI},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "renapsi_buscar_empresas", "arguments": {"filtro": "blurealty", "offline": False}},
                },
            ],
        )
        assert rc_off == 0
        by_id_off = {r["id"]: r for r in resps_off if "id" in r}
        assert by_id_off[3]["result"]["isError"] is True
        assert state.agentes_hits == hits_before
        assert SYNTH_CI not in stderr_off
        # offline=False en argumentos NO permite escapar de --offline
        assert json.loads(by_id_off[4]["result"]["content"][0]["text"])["mode"] == "offline"
    finally:
        server.shutdown()
        server.server_close()


def test_offline_parquet_fixture_and_httpx_direct_transport(tmp_path: Path) -> None:
    data_dir = tmp_path / "pq"
    data_dir.mkdir()
    emp_table = pa.table(
        {
            "id": [CORP_UUID],
            "nit": ["410864027"],
            "razon_social": ["TEST PQ S.R.L."],
            "vigente": [True],
            "fecha_vigencia": ["2027-12-31"],
            "unipersonal": [False],
            "agentes_count": [0],
            "detail_fetched": [True],
            "snapshot_date": ["2026-12-24"],
            "scraped_at": ["2026-12-24T00:00:00Z"],
        }
    )
    ag_table = pa.table(
        {
            "empresa_id": pa.array([], type=pa.string()),
            "empresa_nit": pa.array([], type=pa.string()),
            "empresa_razon_social": pa.array([], type=pa.string()),
            "agente_nombre": pa.array([], type=pa.string()),
            "vinculado_desde": pa.array([], type=pa.string()),
            "snapshot_date": pa.array([], type=pa.string()),
            "scraped_at": pa.array([], type=pa.string()),
        }
    )
    pq.write_table(emp_table, data_dir / "renapsi_empresas.parquet")
    pq.write_table(ag_table, data_dir / "renapsi_agentes_vinculados.parquet")
    res = buscar_empresas_offline("test", data_dir=data_dir)
    assert res.total == 1 and res.filas[0].nit == "410864027"

    # Verifica que httpx client inyectado también funciona con transporte simulado
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"finalizado": False, "mensaje": "rechazado"},
        )

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as hc,
        RenapsiClient(base_url="http://127.0.0.1:9/api", http_client=hc) as client,
        pytest.raises(RenapsiApiError),
    ):
        client.buscar_empresas("test")


def test_resolve_base_url_rejects_ssrf_http_query_fragment_and_userinfo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("RENAPSI_API_BASE_URL", "RENAPSI_BASE_URL", "INMOBILIARIA_BO_RENAPSI_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    for bad in (
        "http://example.com/api",
        "http://169.254.169.254/latest/meta-data",
        "https://169.254.169.254/api",
        "https://user:pass@certificaciones-api.produccion.gob.bo/api",
        "https://certificaciones-api.produccion.gob.bo/api?leak=1",
        "https://certificaciones-api.produccion.gob.bo/api#frag",
        "http://127.0.0.1:9/api?",
        "http://[fe80::1]/api",
    ):
        with pytest.raises(RenapsiValidationError):
            resolve_base_url(bad)
    for good in (
        "https://certificaciones-api.produccion.gob.bo/api",
        "http://127.0.0.1:9000/api",
        "http://localhost:8000/api",
        "http://[::1]:8000/api",
    ):
        assert resolve_base_url(good) == good


def test_retry_after_inf_nan_huge_and_exc_context_clean() -> None:
    for raw_ra in ("inf", "nan", "1e308", "-5"):
        def _handler_429(request: httpx.Request, ra: str = raw_ra) -> httpx.Response:
            return httpx.Response(
                429,
                headers={"Retry-After": ra},
                json={"finalizado": False, "codigo": 429, "mensaje": "Too Many Requests"},
            )

        with (
            httpx.Client(transport=httpx.MockTransport(_handler_429)) as hc,
            RenapsiClient(
                base_url="http://127.0.0.1:9/api",
                http_client=hc,
                max_retries=0,
                sleep_fn=lambda _: None,
                jitter_fn=lambda _: 0.0,
            ) as client,
        ):
            with pytest.raises(RenapsiRateLimitError) as exc_info:
                client.consultar_agente("CI", "8877665-1Z")
            assert exc_info.value.__context__ is None
            assert "8877665" not in str(exc_info.value)
            assert "Retry-After=" in str(exc_info.value)
            assert len(str(exc_info.value)) < 160

    # Verificar __context__ is None en ConnectError, envelope false y JSON/UTF-8 inválido
    secret_ci = "8877665-1Z"
    with (
        RenapsiClient(base_url="http://127.0.0.1:1/api", max_retries=0, timeout=0.5) as client,
        pytest.raises(RenapsiApiError) as exc_conn,
    ):
        client.consultar_agente("CI", secret_ci)
    assert exc_conn.value.__context__ is None
    assert secret_ci not in str(exc_conn.value)

    def _handler_env(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"finalizado": False, "mensaje": f"Rejected {secret_ci}"})

    with (
        httpx.Client(transport=httpx.MockTransport(_handler_env)) as hc,
        RenapsiClient(base_url="http://127.0.0.1:9/api", http_client=hc, max_retries=0) as client,
        pytest.raises(RenapsiApiError) as exc_env,
    ):
        client.consultar_agente("CI", secret_ci)
    assert exc_env.value.__context__ is None
    assert secret_ci not in str(exc_env.value)
    assert "8877665" not in str(exc_env.value)

    def _handler_bad_utf8(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"\xff\xfe\x008877665-1Z", headers={"Content-Type": "application/json"})

    with (
        httpx.Client(transport=httpx.MockTransport(_handler_bad_utf8)) as hc,
        RenapsiClient(base_url="http://127.0.0.1:9/api", http_client=hc, max_retries=0) as client,
        pytest.raises(RenapsiApiError) as exc_utf8,
    ):
        client.consultar_agente("CI", secret_ci)
    assert exc_utf8.value.__context__ is None
    assert secret_ci not in str(exc_utf8.value)


def test_sanitize_secret_variants_http2_socks_suppression_and_strict_bool_live() -> None:
    from inmobiliaria_bo.renapsi.client import _suppress_http_url_logs
    from inmobiliaria_bo.renapsi.models import sanitize_secret

    assert sanitize_secret("err 8877665%2f1z", "8877665/1Z") == "err [redacted]"
    assert sanitize_secret("err 8877665%3a1z", "8877665:1Z") == "err [redacted]"
    assert sanitize_secret("err e%2b8877665", "E+8877665") == "err [redacted]"
    assert sanitize_secret("Error base=8877665", "E-8877665") == "Error base=[redacted]"
    assert sanitize_secret("Error base=8877665", "8877665-1Z") == "Error base=[redacted]"

    for name in ("httpcore.http2", "httpcore.socks"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    with _suppress_http_url_logs():
        for name in ("httpcore.http2", "httpcore.socks"):
            assert not logging.getLogger(name).isEnabledFor(logging.DEBUG)

    # JSON en vivo: "false", 0 y "0" deben tratarse fail-closed como unipersonal
    def _handler_nonbool(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "finalizado": True,
                "mensaje": "ok",
                "datos": {
                    "total": 3,
                    "filas": [
                        {"id": CORP_UUID, "nit": "111111111", "razonSocial": "STR FALSE", "vigente": True, "unipersonal": "false"},
                        {"id": UNI_UUID, "nit": "222222222", "razonSocial": "INT ZERO", "vigente": True, "unipersonal": 0},
                        {"id": MISSING_UUID, "nit": "333333333", "razonSocial": "STR ZERO", "vigente": True, "unipersonal": "0"},
                    ],
                },
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(_handler_nonbool)) as hc,
        RenapsiClient(base_url="http://127.0.0.1:9/api", http_client=hc) as client,
    ):
        res = client.buscar_empresas("%%%")
    assert res.filas == []
    assert res.withheld_unipersonal_count == 3


def test_corrupt_parquet_falls_back_to_csv_and_cross_filters_agents(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = _create_offline_csv_fixture(tmp_path)
    odkn_dir = tmp_path / "odkn"
    (odkn_dir / "crosswalks").mkdir(parents=True)

    # Añadir un agente vinculado perteneciente a UNI_UUID (debe filtrarse!)
    with (data_dir / "renapsi_agentes_vinculados.csv").open("a", encoding="utf-8", newline="") as fh:
        fh.write(f"{UNI_UUID},7654321,PERSONA SINTETICA PRIVADA,AGENTE PRIVADO,2026-12-10,2026-12-24,2026-12-24T00:00:00Z\n")

    # Escribir Parquet corrupto junto al CSV válido
    (data_dir / "renapsi_empresas.parquet").write_bytes(b"NOT_A_PARQUET_FILE")
    (data_dir / "renapsi_agentes_vinculados.parquet").write_bytes(b"CORRUPT")

    res = buscar_empresas_offline("alfa", data_dir=data_dir)
    assert res.total == 1 and res.filas[0].nit == "012345678"
    err = capsys.readouterr().err
    assert "respaldo" in err.lower()

    ags = listar_agentes_vinculados_offline(data_dir=data_dir)
    assert ags["total"] == 1
    assert ags["agentes"][0]["empresa_id"] == CORP_UUID

    # Cobertura DuckDB también hace fallback de renapsi_empresas.parquet corrupto -> CSV
    _write_csv(
        data_dir / "listings.csv",
        ["source", "department", "agency_name"],
        [{"source": "infocasas", "department": "Santa Cruz", "agency_name": "Alfa"}],
    )
    pq.write_table(
        pa.table({"source": ["infocasas"], "department": ["Santa Cruz"], "agency_name": ["Alfa"]}),
        data_dir / "listings.parquet",
    )
    _write_csv(
        odkn_dir / "crosswalks" / "agencias_listings_renapsi.csv",
        ["source_code", "target_code", "valid_from", "valid_to", "cardinality", "rule_ref"],
        [],
    )
    cov = calcular_cobertura(data_dir=data_dir, odkn_dir=odkn_dir)
    assert cov["total_listings"] == 1
    assert "respaldo" in capsys.readouterr().err.lower()


def test_mcp_shared_rate_limiter_nonblocking_and_strict_args() -> None:
    hits: list[float] = []
    lock = threading.Lock()

    class PacingHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            import time as _time

            with lock:
                hits.append(_time.monotonic())
                idx = len(hits)
            body = json.dumps(
                {
                    "finalizado": True,
                    "mensaje": "ok",
                    "datos": {
                        "total": 1,
                        "filas": [
                            {
                                "id": CORP_UUID,
                                "nit": "410864027",
                                "razonSocial": "ALFA BIENES S.R.L.",
                                "vigente": True,
                                "unipersonal": False,
                            }
                        ],
                    },
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if idx == 1:
                self.send_header("X-Ratelimit-Limit", "10")
                self.send_header("X-Ratelimit-Remaining", "0")
                self.send_header("X-Ratelimit-Reset", "1")
            else:
                self.send_header("X-Ratelimit-Limit", "10")
                self.send_header("X-Ratelimit-Remaining", "9")
                self.send_header("X-Ratelimit-Reset", "60")
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PacingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base_url = f"http://{host}:{port}/api"
    try:
        reqs = [
            *_init_messages(),
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "renapsi_buscar_empresas", "arguments": {"filtro": "alfa"}}},
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "renapsi_buscar_empresas", "arguments": {"filtro": "alfa"}}},
            {"jsonrpc": "2.0", "id": 12, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "renapsi_cobertura_listings", "arguments": {"extra_key": 123}}},
            {"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "renapsi_buscar_empresas", "arguments": {"filtro": "alfa", "offline": "false"}}},
            {"jsonrpc": "2.0", "id": 15, "method": "tools/list", "params": {}},
        ]
        # Duplicate id=12 to verify Counter pending_ids handles duplicates cleanly
        reqs.append({"jsonrpc": "2.0", "id": 12, "method": "tools/list", "params": {}})
        resps, _, rc = _mcp_roundtrip(["--base-url", base_url], reqs)
        assert rc == 0
        assert len(hits) == 2
        assert (hits[1] - hits[0]) >= 0.85, f"Rate limiter not shared across MCP calls: delta={hits[1] - hits[0]:.3f}s"

        by_id = {r["id"]: r for r in resps if "id" in r}
        assert by_id[13]["result"]["isError"] is True
        assert by_id[14]["result"]["isError"] is True
        order = [r["id"] for r in resps if "id" in r]
        assert order.index(12) < order.index(11), f"tools/list blocked behind rate-limit wait: order={order}"
    finally:
        server.shutdown()
        server.server_close()
