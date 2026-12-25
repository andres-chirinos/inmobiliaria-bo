"""Pruebas unitarias y de integración local para extractors/renapsi.py (sin red real)."""

from __future__ import annotations

import csv
import datetime as dt
import email.utils
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self
from urllib.parse import parse_qs, urlparse

import pyarrow.parquet as pq
import pytest

from extractors.renapsi import (
    AGENTES_ARROW_SCHEMA,
    AGENTES_COLUMNS,
    EMPRESAS_ARROW_SCHEMA,
    EMPRESAS_COLUMNS,
    RenapsiExtractionError,
    RenapsiExtractor,
    RouteRateLimiter,
    WildcardUnavailableError,
    parse_retry_after,
)

CORP_ID_1 = "11111111-1111-4111-8111-111111111111"
CORP_ID_2 = "22222222-2222-4222-8222-222222222222"
UNI_ID_1 = "33333333-3333-4333-8333-333333333333"
UNI_ID_2 = "44444444-4444-4444-8444-444444444444"
UNI_ID_3 = "55555555-5555-4555-8555-555555555555"
MISSING_UNI_ID = "66666666-6666-4666-8666-666666666666"
FLIP_UNI_ID = "77777777-7777-4777-8777-777777777777"

FAKE_UNI_NAME_1 = "JUAN PEREZ MAMANI QUISPE"
FAKE_UNI_NIT_1 = "7192837"
FAKE_UNI_NAME_2 = "MARIA LOPEZ FLORES CHAVEZ"
FAKE_UNI_NIT_2 = "7654321012"
FAKE_UNI_NAME_3 = "PEDRO ROJAS TORRES VARGAS"
FAKE_UNI_NIT_3 = "7293847"
FAKE_MISSING_UNI_NAME = "CARLOS CONDORI APAZA"
FAKE_MISSING_UNI_NIT = "7394857"
FAKE_FLIP_UNI_NAME = "ANA GOMEZ SILVA RUIZ"
FAKE_FLIP_UNI_NIT = "7495867"


class MockRenapsiServer:
    """Servidor HTTP local en memoria para probar el extractor de extremo a extremo."""

    def __init__(self, handler_fn: Any) -> None:
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._handler_fn = handler_fn

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                with outer._lock:
                    outer.requests.append({"path": parsed.path, "params": params})
                    call_index = len(outer.requests)
                status, headers, body = outer._handler_fn(parsed.path, params, call_index)
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                for hk, hv in (headers or {}).items():
                    self.send_header(hk, str(hv))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/api"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> Self:
        self.thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def test_limite_validation_rejects_buggy_small_limits() -> None:
    for bad in (0, 1, 5, 6, 9, 101, 200):
        with pytest.raises(ValueError, match="limite"):
            RenapsiExtractor(limite=bad)
    ok = RenapsiExtractor(limite=100)
    assert ok.limite == 100
    assert RenapsiExtractor(limite=10).limite == 10


def test_parse_retry_after_formats() -> None:
    assert parse_retry_after("60") == 60.0
    assert parse_retry_after("2.5") == 2.5
    assert parse_retry_after(None, default_seconds=45.0) == 45.0
    assert parse_retry_after("not-a-date", default_seconds=30.0) == 30.0
    future = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=20)
    http_date = email.utils.format_datetime(future, usegmt=True)
    parsed = parse_retry_after(http_date, default_seconds=60.0)
    assert 10.0 <= parsed <= 25.0


def test_rate_limiter_honors_headers_and_isolates_routes() -> None:
    now = [100.0]
    sleeps: list[float] = []

    def clock() -> float:
        return now[0]

    def sleep(secs: float) -> None:
        sleeps.append(secs)
        now[0] += secs

    limiter = RouteRateLimiter(
        default_delay=6.1,
        clock_fn=clock,
        sleep_fn=sleep,
        jitter_fn=lambda _: 0.5,
    )
    limiter.wait("empresas_list")
    assert sleeps == []

    # remaining == 1 aún permite usar el último slot con pacing default_delay.
    limiter.record_response(
        "empresas_list",
        {"X-Ratelimit-Limit": "10", "X-Ratelimit-Remaining": "1", "X-Ratelimit-Reset": "25"},
    )
    limiter.wait("empresas_list")
    assert sleeps == [pytest.approx(6.1)]
    sleeps.clear()

    # remaining <= 0 obliga a esperar reset + jitter antes del siguiente call de esa ruta.
    limiter.record_response(
        "empresas_list",
        {"X-Ratelimit-Limit": "10", "X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": "25"},
    )
    # Otra ruta tiene cubo independiente.
    limiter.wait("empresas_detail")
    assert sleeps == []

    limiter.wait("empresas_list")
    assert sleeps == [25.5]

    # remaining > 0 mantiene pacing conservador de default_delay.
    limiter.record_response(
        "empresas_list",
        {"X-Ratelimit-Limit": "10", "X-Ratelimit-Remaining": "8", "X-Ratelimit-Reset": "20"},
    )
    limiter.wait("empresas_list")
    assert sleeps[-1] == pytest.approx(6.1)


def test_full_extraction_privacy_parity_sorting_and_encoding(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    extra_uni_ids = [f"88888888-8888-4888-8888-88888888880{i}" for i in range(7)]
    extra_uni_rows = [
        {
            "id": uid,
            "nit": f"800000{i}",
            "razonSocial": f"PERSONA EXTRA {i} PRUEBA",
            "vigente": True,
            "fechaVigencia": "2027-12-31",
            "unipersonal": True,
        }
        for i, uid in enumerate(extra_uni_ids)
    ]

    all_pages: dict[int, list[dict[str, Any]]] = {
        1: [
            {
                "id": CORP_ID_2,
                "nit": "410864027",
                "razonSocial": 'INMOBILIARIA "PLUSCORP" S.R.L.',
                "vigente": True,
                "fechaVigencia": "2027-12-31",
                "unipersonal": False,
            },
            {
                "id": UNI_ID_1,
                "nit": FAKE_UNI_NIT_1,
                "razonSocial": FAKE_UNI_NAME_1,
                "vigente": True,
                "fechaVigencia": "2027-12-31",
                "unipersonal": True,
            },
            {
                "id": UNI_ID_2,
                "nit": FAKE_UNI_NIT_2,
                "razonSocial": FAKE_UNI_NAME_2,
                "vigente": True,
                "fechaVigencia": "2027-12-31",
                "unipersonal": True,
            },
            *extra_uni_rows,
        ],
        2: [
            # Solapamiento intencional del borde para probar deduplicación por UUID.
            {
                "id": CORP_ID_2,
                "nit": "410864027",
                "razonSocial": 'INMOBILIARIA "PLUSCORP" S.R.L.',
                "vigente": True,
                "fechaVigencia": "2027-12-31",
                "unipersonal": False,
            },
            {
                "id": CORP_ID_1,
                "nit": "012345678",
                "razonSocial": "ALFA SERVICIOS INMOBILIARIOS S.R.L.",
                "vigente": False,
                "fechaVigencia": None,
                "unipersonal": False,
            },
            {
                "id": UNI_ID_3,
                "nit": FAKE_UNI_NIT_3,
                "razonSocial": FAKE_UNI_NAME_3,
                "vigente": True,
                "fechaVigencia": "2027-12-31",
                "unipersonal": True,
            },
            {
                "id": MISSING_UNI_ID,
                "nit": FAKE_MISSING_UNI_NIT,
                "razonSocial": FAKE_MISSING_UNI_NAME,
                "vigente": True,
                "fechaVigencia": "2027-12-31",
                # unipersonal ausente: fail-closed -> retenido como persona natural.
            },
        ],
    }

    details: dict[str, dict[str, Any]] = {
        CORP_ID_1: {
            "razonSocial": "ALFA SERVICIOS INMOBILIARIOS S.R.L.",
            "nit": "012345678",
            "vigente": False,
            "fechaVigencia": "",
            "unipersonal": False,
            "agentes": [],
        },
        CORP_ID_2: {
            "razonSocial": 'INMOBILIARIA "PLUSCORP" S.R.L.',
            "nit": "410864027",
            "vigente": True,
            "fechaVigencia": "2027-12-31",
            "unipersonal": False,
            "agentes": [
                {"nombre": "ZAPATA LUIS", "desde": "2026-12-20"},
                {"nombre": "ALVAREZ SOFIA", "desde": "2026-12-18"},
            ],
        },
    }

    def handler(path: str, params: dict[str, str], _call_idx: int) -> tuple[int, dict[str, str], Any]:
        if path == "/api/publico/renapsi/empresas":
            assert params.get("filtro") == "%%%"
            assert params.get("limite") == "10"
            pag = int(params.get("pagina", "1"))
            rows = all_pages.get(pag, [])
            return (
                200,
                {"X-Ratelimit-Limit": "10", "X-Ratelimit-Remaining": "9", "X-Ratelimit-Reset": "60"},
                {"finalizado": True, "mensaje": "ok", "datos": {"total": 13, "filas": rows}},
            )
        if path.startswith("/api/publico/renapsi/empresas/"):
            uid = path.rsplit("/", 1)[-1]
            if uid in details:
                return 200, {}, {"finalizado": True, "mensaje": "ok", "datos": details[uid]}
            return 404, {}, {"finalizado": False, "codigo": 404, "mensaje": "No encontrada"}
        return 404, {}, {"finalizado": False, "codigo": 404, "mensaje": "Not found"}

    out_dir = tmp_path / "data"
    ckpt_dir = tmp_path / "ckpt"
    with MockRenapsiServer(handler) as srv:
        extractor = RenapsiExtractor(
            base_url=srv.base_url,
            delay=0.0,
            limite=10,
            sleep_fn=lambda _: None,
            jitter_fn=lambda _: 0.0,
        )
        report = extractor.run_extraction(
            output_dir=out_dir,
            checkpoint_dir=ckpt_dir,
            mode="wildcard",
            scraped_at="2026-12-24T23:50:00Z",
            snapshot_date="2026-12-24",
        )
        detail_paths = [r["path"] for r in srv.requests if r["path"].startswith("/api/publico/renapsi/empresas/")]

    # Nunca llamó /empresas/{id} para registros unipersonal ni sin flag booleano false.
    assert sorted(detail_paths) == sorted(
        [f"/api/publico/renapsi/empresas/{CORP_ID_1}", f"/api/publico/renapsi/empresas/{CORP_ID_2}"]
    )

    ext = report["extraction"]
    assert ext["api_total"] == 13
    assert ext["corporate_count"] == 2
    assert ext["unipersonal_excluded_count"] == 11
    assert ext["unipersonal_nit_length_histogram"] == {"7": 10, "10": 1}
    assert ext["unique_ids_match_total"] is True
    assert ext["complete_universe_verified"] is True
    assert ext["method"] == "wildcard"
    assert ext["details_fetched"] == 2
    assert ext["details_failed"] == 0
    assert ext["agentes_vinculados_rows"] == 2
    assert report["privacy"]["unipersonal_records_withheld"] == 11
    assert report["crosswalk"] is None
    assert report["fuzzy_candidates"] == []

    # Cero BOM, cero CRLF en todos los CSV y JSON.
    for name in (
        "renapsi_empresas.csv",
        "renapsi_agentes_vinculados.csv",
        "renapsi_reconciliation_report.json",
    ):
        raw = (out_dir / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM detectado en {name}"
        assert b"\r\n" not in raw, f"CRLF detectado en {name}"

    # Verificar compresión zstd y esquemas Arrow exactos.
    emp_pq_path = out_dir / "renapsi_empresas.parquet"
    ag_pq_path = out_dir / "renapsi_agentes_vinculados.parquet"
    assert pq.read_metadata(emp_pq_path).row_group(0).column(0).compression == "ZSTD"
    assert pq.read_metadata(ag_pq_path).row_group(0).column(0).compression == "ZSTD"
    emp_table = pq.read_table(emp_pq_path)
    ag_table = pq.read_table(ag_pq_path)
    assert emp_table.schema.equals(EMPRESAS_ARROW_SCHEMA)
    assert ag_table.schema.equals(AGENTES_ARROW_SCHEMA)
    assert "ci" not in ag_table.column_names

    # Orden determinístico y paridad CSV <-> Parquet.
    emp_pq_rows = emp_table.to_pylist()
    assert [(r["nit"], r["id"]) for r in emp_pq_rows] == [
        ("012345678", CORP_ID_1),
        ("410864027", CORP_ID_2),
    ]
    assert all(r["unipersonal"] is False for r in emp_pq_rows)
    assert emp_pq_rows[0]["vigente"] is False
    assert emp_pq_rows[0]["fecha_vigencia"] == ""
    assert emp_pq_rows[1]["agentes_count"] == 2

    with (out_dir / "renapsi_empresas.csv").open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == EMPRESAS_COLUMNS
        emp_csv_rows = list(reader)
    assert len(emp_csv_rows) == len(emp_pq_rows)
    assert emp_csv_rows[0]["nit"] == "012345678"  # conserva cero inicial
    assert emp_csv_rows[0]["vigente"] == "false"
    assert emp_csv_rows[1]["razon_social"] == 'INMOBILIARIA "PLUSCORP" S.R.L.'

    ag_pq_rows = ag_table.to_pylist()
    assert [r["agente_nombre"] for r in ag_pq_rows] == ["ALVAREZ SOFIA", "ZAPATA LUIS"]
    with (out_dir / "renapsi_agentes_vinculados.csv").open("r", encoding="utf-8", newline="") as fh:
        ag_reader = csv.DictReader(fh)
        assert ag_reader.fieldnames == AGENTES_COLUMNS
        ag_csv_rows = list(ag_reader)
    assert len(ag_csv_rows) == len(ag_pq_rows)
    assert [r["agente_nombre"] for r in ag_csv_rows] == ["ALVAREZ SOFIA", "ZAPATA LUIS"]

    # Privacidad estricta: cero nombres/NITs/UUIDs unipersonal en salidas, checkpoints o logs.
    sensitive_tokens = [
        FAKE_UNI_NAME_1,
        FAKE_UNI_NIT_1,
        UNI_ID_1,
        FAKE_UNI_NAME_2,
        FAKE_UNI_NIT_2,
        UNI_ID_2,
        FAKE_UNI_NAME_3,
        FAKE_UNI_NIT_3,
        UNI_ID_3,
        FAKE_MISSING_UNI_NAME,
        FAKE_MISSING_UNI_NIT,
        MISSING_UNI_ID,
    ]
    disk_blobs = [p.read_text(encoding="utf-8") for p in out_dir.glob("*.csv")] + [
        (out_dir / "renapsi_reconciliation_report.json").read_text(encoding="utf-8")
    ]
    disk_blobs += [p.read_text(encoding="utf-8") for p in ckpt_dir.rglob("*.json")]
    combined = "\n".join(disk_blobs) + "\n" + caplog.text
    for tok in sensitive_tokens:
        assert tok not in combined, f"Token sensible filtrado: {tok}"


def test_mismatch_total_raises_unless_allow_partial(tmp_path: Path) -> None:
    def handler(path: str, params: dict[str, str], _call_idx: int) -> tuple[int, dict[str, str], Any]:
        return (
            200,
            {},
            {
                "finalizado": True,
                "mensaje": "ok",
                "datos": {
                    "total": 5,
                    "filas": [
                        {
                            "id": CORP_ID_1,
                            "nit": "123456789",
                            "razonSocial": "SOLO UNA S.R.L.",
                            "vigente": True,
                            "fechaVigencia": "2027-12-31",
                            "unipersonal": False,
                        }
                    ],
                },
            },
        )

    with MockRenapsiServer(handler) as srv:
        extractor = RenapsiExtractor(
            base_url=srv.base_url,
            delay=0.0,
            limite=10,
            sleep_fn=lambda _: None,
            jitter_fn=lambda _: 0.0,
        )
        with pytest.raises(RenapsiExtractionError, match="Conteo inconsistente"):
            extractor.enumerate_empresas(mode="wildcard")

        partial = extractor.enumerate_empresas(mode="wildcard", allow_partial=True)
        assert partial["unique_ids_match_total"] is False
        assert partial["complete_universe_verified"] is False
        assert len(partial["corporate_records"]) == 1


def test_429_retry_after_honored() -> None:
    sleeps: list[float] = []
    attempts = [0]

    def handler(path: str, params: dict[str, str], _call_idx: int) -> tuple[int, dict[str, str], Any]:
        attempts[0] += 1
        if attempts[0] == 1:
            return (
                429,
                {"Retry-After": "12"},
                {"finalizado": False, "codigo": 429, "mensaje": "ThrottlerException"},
            )
        return (
            200,
            {"X-Ratelimit-Limit": "10", "X-Ratelimit-Remaining": "9", "X-Ratelimit-Reset": "60"},
            {
                "finalizado": True,
                "mensaje": "ok",
                "datos": {
                    "total": 1,
                    "filas": [
                        {
                            "id": CORP_ID_1,
                            "nit": "410864027",
                            "razonSocial": "RETRY OK S.R.L.",
                            "vigente": True,
                            "fechaVigencia": "2027-12-31",
                            "unipersonal": False,
                        }
                    ],
                },
            },
        )

    with MockRenapsiServer(handler) as srv:
        extractor = RenapsiExtractor(
            base_url=srv.base_url,
            delay=0.0,
            limite=100,
            clock_fn=lambda: 100.0,
            sleep_fn=sleeps.append,
            jitter_fn=lambda _: 0.25,
        )
        result = extractor.enumerate_empresas(mode="wildcard")

    assert attempts[0] == 2
    assert sleeps == [12.25]
    assert len(result["corporate_records"]) == 1


@pytest.mark.parametrize("wildcard_behavior", ["http_400", "total_zero"])
def test_wildcard_fallback_detection(wildcard_behavior: str) -> None:
    seen_filters: list[str] = []

    def handler(path: str, params: dict[str, str], _call_idx: int) -> tuple[int, dict[str, str], Any]:
        filtro = params.get("filtro", "")
        seen_filters.append(filtro)
        if filtro == "%%%":
            if wildcard_behavior == "http_400":
                return 400, {}, {"finalizado": False, "codigo": 400, "mensaje": "bad filter"}
            return 200, {}, {"finalizado": True, "mensaje": "ok", "datos": {"total": 0, "filas": []}}
        if filtro == "inm":
            return (
                200,
                {},
                {
                    "finalizado": True,
                    "mensaje": "ok",
                    "datos": {
                        "total": 1,
                        "filas": [
                            {
                                "id": CORP_ID_1,
                                "nit": "410864027",
                                "razonSocial": "INMOBILIARIA FALLBACK S.R.L.",
                                "vigente": True,
                                "fechaVigencia": "2027-12-31",
                                "unipersonal": False,
                            }
                        ],
                    },
                },
            )
        return 200, {}, {"finalizado": True, "mensaje": "ok", "datos": {"total": 0, "filas": []}}

    with MockRenapsiServer(handler) as srv:
        extractor = RenapsiExtractor(
            base_url=srv.base_url,
            delay=0.0,
            limite=100,
            sleep_fn=lambda _: None,
            jitter_fn=lambda _: 0.0,
        )
        with pytest.raises(WildcardUnavailableError):
            extractor.enumerate_empresas(mode="wildcard")

        result = extractor.enumerate_empresas(mode="auto", keywords=("inm", "srl"))

    assert seen_filters[0] == "%%%"
    assert result["method"] == "fallback_trigram"
    assert result["complete_universe_verified"] is False
    assert result["unique_ids_match_total"] is False
    assert len(result["corporate_records"]) == 1


def test_checkpoint_resume_failed_detail_and_detail_unipersonal_flip(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    detail_calls: dict[str, int] = {}

    def handler(path: str, params: dict[str, str], _call_idx: int) -> tuple[int, dict[str, str], Any]:
        if path == "/api/publico/renapsi/empresas":
            return (
                200,
                {},
                {
                    "finalizado": True,
                    "mensaje": "ok",
                    "datos": {
                        "total": 3,
                        "filas": [
                            {
                                "id": CORP_ID_1,
                                "nit": "111111111",
                                "razonSocial": "UNO S.R.L.",
                                "vigente": True,
                                "fechaVigencia": "2027-12-31",
                                "unipersonal": False,
                            },
                            {
                                "id": CORP_ID_2,
                                "nit": "222222222",
                                "razonSocial": "DOS S.R.L.",
                                "vigente": True,
                                "fechaVigencia": "2027-12-31",
                                "unipersonal": False,
                            },
                            {
                                "id": FLIP_UNI_ID,
                                "nit": "333333333",
                                "razonSocial": "TRES S.R.L.",
                                "vigente": True,
                                "fechaVigencia": "2027-12-31",
                                "unipersonal": False,
                            },
                        ],
                    },
                },
            )
        uid = path.rsplit("/", 1)[-1]
        detail_calls[uid] = detail_calls.get(uid, 0) + 1
        if uid == CORP_ID_1:
            return (
                200,
                {},
                {
                    "finalizado": True,
                    "mensaje": "ok",
                    "datos": {
                        "razonSocial": "UNO S.R.L.",
                        "nit": "111111111",
                        "vigente": True,
                        "fechaVigencia": "2027-12-31",
                        "unipersonal": False,
                        "agentes": [{"nombre": "PEREZ ANA", "desde": "2026-12-01"}],
                    },
                },
            )
        if uid == CORP_ID_2:
            return 404, {}, {"finalizado": False, "codigo": 404, "mensaje": "No encontrada"}
        if uid == FLIP_UNI_ID:
            # Simula respuesta inesperada marcando unipersonal=true en detalle.
            return (
                200,
                {},
                {
                    "finalizado": True,
                    "mensaje": "ok",
                    "datos": {
                        "razonSocial": FAKE_FLIP_UNI_NAME,
                        "nit": FAKE_FLIP_UNI_NIT,
                        "vigente": True,
                        "fechaVigencia": "2027-12-31",
                        "unipersonal": True,
                        "agentes": [{"nombre": "SHOULD NOT APPEAR", "desde": "2026-12-01"}],
                    },
                },
            )
        return 404, {}, {"finalizado": False, "codigo": 404, "mensaje": "No"}

    out_dir = tmp_path / "data"
    ckpt_dir = tmp_path / "ckpt"
    with MockRenapsiServer(handler) as srv:
        extractor = RenapsiExtractor(
            base_url=srv.base_url,
            delay=0.0,
            limite=100,
            max_retries=1,
            sleep_fn=lambda _: None,
            jitter_fn=lambda _: 0.0,
        )
        # Primera corrida: solo 1 detalle nuevo (CORP_ID_1).
        first = extractor.run_extraction(
            output_dir=out_dir,
            checkpoint_dir=ckpt_dir,
            mode="wildcard",
            max_details=1,
            scraped_at="2026-12-24T23:50:00Z",
            snapshot_date="2026-12-24",
        )
        list_calls_first = sum(1 for r in srv.requests if r["path"] == "/api/publico/renapsi/empresas")
        assert list_calls_first == 1
        assert first["extraction"]["details_fetched"] == 1

        # Segunda corrida: reanuda desde checkpoint sin relistar ni re-consultar CORP_ID_1.
        second = extractor.run_extraction(
            output_dir=out_dir,
            checkpoint_dir=ckpt_dir,
            mode="wildcard",
            scraped_at="2026-12-24T23:55:00Z",
            snapshot_date="2026-12-24",
        )
        list_calls_total = sum(1 for r in srv.requests if r["path"] == "/api/publico/renapsi/empresas")

    assert list_calls_total == 1
    assert detail_calls[CORP_ID_1] == 1  # servido desde checkpoint en corrida 2
    assert detail_calls[CORP_ID_2] == 1  # falló con 404 y NO se cacheó
    assert not (ckpt_dir / "details" / f"{CORP_ID_2}.json").exists()
    assert not (ckpt_dir / "details" / f"{FLIP_UNI_ID}.json").exists()

    assert second["extraction"]["corporate_count"] == 2
    assert second["extraction"]["details_fetched"] == 1
    assert second["extraction"]["details_failed"] == 1
    assert second["extraction"]["unipersonal_excluded_count"] == 1
    assert second["extraction"]["unipersonal_nit_length_histogram"] == {"7": 1}

    emp_rows = pq.read_table(out_dir / "renapsi_empresas.parquet").to_pylist()
    by_id = {r["id"]: r for r in emp_rows}
    assert by_id[CORP_ID_1]["detail_fetched"] is True
    assert by_id[CORP_ID_2]["detail_fetched"] is False
    assert by_id[CORP_ID_2]["agentes_count"] == 0
    assert FLIP_UNI_ID not in by_id

    all_text = "\n".join(p.read_text(encoding="utf-8") for p in out_dir.glob("*.csv")) + "\n" + caplog.text
    assert FAKE_FLIP_UNI_NAME not in all_text
    assert FAKE_FLIP_UNI_NIT not in all_text
    assert "SHOULD NOT APPEAR" not in all_text


def test_page_overlap_unipersonal_flip_both_orders() -> None:
    # Caso A: pagina 1 false -> pagina 2 true (eviccion obligatoria)
    # Caso B: pagina 1 true -> pagina 2 false (no reinsertar)
    for flip_order in ("false_to_true", "true_to_false"):
        first_uni = flip_order == "true_to_false"
        second_uni = not first_uni
        extra_corp = [
            {
                "id": f"99999999-9999-4999-8999-99999999990{i}",
                "nit": f"40000000{i}",
                "razonSocial": f"CORP {i} S.R.L.",
                "vigente": True,
                "fechaVigencia": "2027-12-31",
                "unipersonal": False,
            }
            for i in range(9)
        ]
        pages = {
            1: [
                *extra_corp,
                {
                    "id": FLIP_UNI_ID,
                    "nit": FAKE_FLIP_UNI_NIT,
                    "razonSocial": FAKE_FLIP_UNI_NAME,
                    "vigente": True,
                    "fechaVigencia": "2027-12-31",
                    "unipersonal": first_uni,
                },
            ],
            2: [
                {
                    "id": FLIP_UNI_ID,
                    "nit": FAKE_FLIP_UNI_NIT,
                    "razonSocial": FAKE_FLIP_UNI_NAME,
                    "vigente": True,
                    "fechaVigencia": "2027-12-31",
                    "unipersonal": second_uni,
                },
                {
                    "id": CORP_ID_1,
                    "nit": "410864027",
                    "razonSocial": "ULTIMA S.R.L.",
                    "vigente": True,
                    "fechaVigencia": "2027-12-31",
                    "unipersonal": False,
                },
            ],
        }

        def handler(path: str, params: dict[str, str], _call_idx: int, _p: dict = pages) -> tuple[int, dict[str, str], Any]:
            pag = int(params.get("pagina", "1"))
            return 200, {}, {"finalizado": True, "mensaje": "ok", "datos": {"total": 11, "filas": _p.get(pag, [])}}

        with MockRenapsiServer(handler) as srv:
            extractor = RenapsiExtractor(
                base_url=srv.base_url,
                delay=0.0,
                limite=10,
                sleep_fn=lambda _: None,
                jitter_fn=lambda _: 0.0,
            )
            res = extractor.enumerate_empresas(mode="wildcard")

        corp_ids = {r["id"] for r in res["corporate_records"]}
        assert FLIP_UNI_ID not in corp_ids, flip_order
        assert res["unipersonal_excluded_count"] == 1
        assert len(res["corporate_records"]) == 10
        assert len(res["corporate_records"]) + res["unipersonal_excluded_count"] == res["api_total"]


def test_parse_retry_after_and_rate_limiter_bounds() -> None:
    assert parse_retry_after("inf", default_seconds=60.0) == 60.0
    assert parse_retry_after("-inf", default_seconds=60.0) == 60.0
    assert parse_retry_after("nan", default_seconds=60.0) == 60.0
    assert parse_retry_after("-5", default_seconds=60.0) == 0.0
    assert parse_retry_after("1e9", default_seconds=60.0) == 300.0
    assert parse_retry_after("1e308", default_seconds=60.0) == 300.0

    limiter = RouteRateLimiter(default_delay=0.0, clock_fn=lambda: 0.0, sleep_fn=lambda _: None, jitter_fn=lambda _: 10.0)
    assert limiter.record_429("empresas_list", 1e9) == 300.0
    assert limiter.record_429("empresas_list", float("inf")) == 70.0


def test_corrupt_poisoned_checkpoints_hostile_fields_uuid_and_exit_code(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from extractors.renapsi import main as extractor_main

    caplog.set_level(logging.WARNING)
    calls: dict[str, int] = {"list": 0, CORP_ID_1: 0, CORP_ID_2: 0}

    def handler(path: str, params: dict[str, str], _call_idx: int) -> tuple[int, dict[str, str], Any]:
        if path == "/api/publico/renapsi/empresas":
            calls["list"] += 1
            return (
                200,
                {},
                {
                    "finalizado": True,
                    "mensaje": "ok",
                    "datos": {
                        "total": 2,
                        "filas": [
                            {
                                "id": CORP_ID_1,
                                "nit": "111111111",
                                "razonSocial": "=CMD|' /C calc'!A0\u200b\ufeff\u202e<!--x--> \"Q\"",
                                "vigente": "false",
                                "fechaVigencia": "2027-12-31",
                                "unipersonal": False,
                            },
                            {
                                "id": CORP_ID_2,
                                "nit": "222222222",
                                "razonSocial": "DOS S.R.L.",
                                "vigente": True,
                                "fechaVigencia": "2027-12-31",
                                "unipersonal": False,
                            },
                        ],
                    },
                },
            )
        uid = path.rsplit("/", 1)[-1]
        calls[uid] = calls.get(uid, 0) + 1
        if uid == CORP_ID_1:
            return (
                200,
                {},
                {
                    "finalizado": True,
                    "mensaje": "ok",
                    "datos": {
                        "razonSocial": "=CMD|' /C calc'!A0\u200b\ufeff\u202e<!--x--> \"Q\"",
                        "nit": "111111111",
                        "vigente": "false",
                        "fechaVigencia": "",
                        "unipersonal": False,
                        "agentes": [{"nombre": "ANA\u200b\u202e<!--y--> LOPEZ", "desde": "2026-12-01"}],
                    },
                },
            )
        return 404, {}, {"finalizado": False, "codigo": 404, "mensaje": "No encontrada"}

    out_dir = tmp_path / "data"
    ckpt_dir = tmp_path / "ckpt"
    (ckpt_dir / "details").mkdir(parents=True)
    # Sembrar list_meta.json y detail corruptos + detail envenenado con unipersonal=true
    (ckpt_dir / "list_meta.json").write_text("{corrupt", encoding="utf-8")
    (ckpt_dir / "details" / f"{CORP_ID_1}.json").write_text("{bad", encoding="utf-8")

    with MockRenapsiServer(handler) as srv:
        extractor = RenapsiExtractor(
            base_url=srv.base_url,
            delay=0.0,
            limite=100,
            max_retries=0,
            sleep_fn=lambda _: None,
            jitter_fn=lambda _: 0.0,
        )
        # UUID con \n al final debe rechazarse
        with pytest.raises(ValueError, match="UUID"):
            extractor.fetch_empresa_detail(f"{CORP_ID_1}\n")

        # main() debe devolver 1 cuando details_failed > 0 y 0 con --allow-partial
        rc_fail = extractor_main(
            [
                "--output-dir", str(out_dir),
                "--checkpoint-dir", str(ckpt_dir),
                "--mode", "wildcard",
                "--base-url", srv.base_url,
                "--delay", "0",
            ]
        )
        assert rc_fail == 1
        assert calls["list"] == 1
        assert calls[CORP_ID_1] == 1

        emp_rows = list(csv.DictReader((out_dir / "renapsi_empresas.csv").open(encoding="utf-8", newline="")))
        c1 = {r["id"]: r for r in emp_rows}[CORP_ID_1]
        assert c1["vigente"] == "false"
        assert c1["fecha_vigencia"] == ""
        assert "\u200b" not in c1["razon_social"] and "<!--" not in c1["razon_social"]
        assert c1["razon_social"].startswith("=CMD|")

        ag_rows = list(csv.DictReader((out_dir / "renapsi_agentes_vinculados.csv").open(encoding="utf-8", newline="")))
        assert ag_rows[0]["agente_nombre"] == "ANA LOPEZ"

        # --allow-partial devuelve 0 aunque CORP_ID_2 siga fallando
        rc_ok = extractor_main(
            [
                "--output-dir", str(out_dir),
                "--checkpoint-dir", str(ckpt_dir),
                "--mode", "wildcard",
                "--base-url", srv.base_url,
                "--delay", "0",
                "--allow-partial",
            ]
        )
        assert rc_ok == 0

        # Checkpoint envenenado con unipersonal=true debe ser expulsado
        (ckpt_dir / "details" / f"{CORP_ID_1}.json").write_text(
            json.dumps({"unipersonal": True, "nit": "7123456", "agentes": []}),
            encoding="utf-8",
        )
        rep_poison = extractor.run_extraction(
            output_dir=out_dir,
            checkpoint_dir=ckpt_dir,
            mode="wildcard",
            allow_partial=True,
        )
        assert rep_poison["extraction"]["corporate_count"] == 1
        assert rep_poison["extraction"]["details_fetched"] == 0
        emp_ids = {r["id"] for r in csv.DictReader((out_dir / "renapsi_empresas.csv").open(encoding="utf-8", newline=""))}
        assert CORP_ID_1 not in emp_ids
