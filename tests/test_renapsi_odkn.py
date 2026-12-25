"""Pruebas de conformidad para crosswalk RENAPSI, sync_odkn extendido, DuckDB y bundle ODKN."""

from __future__ import annotations

import csv
import json
import re
import shutil
from pathlib import Path

import duckdb
import yaml

from extractors.common import sha256_file
from extractors.renapsi_crosswalk import (
    agency_code,
    build_crosswalk,
    normalize_legal_name,
    sanitize_csv_cell,
)
from extractors.sync_odkn import sync_bundle

REPO_ROOT = Path(__file__).resolve().parent.parent
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

NEW_M2_CONCEPTS = (
    "odkn/services/renapsi_empresas.md",
    "odkn/services/renapsi_agentes.md",
    "odkn/datasets/renapsi_empresas.md",
    "odkn/datasets/renapsi_agentes_vinculados.md",
    "odkn/classifications/agencias_listings.md",
    "odkn/classifications/renapsi_empresas.md",
    "odkn/rules/reconciliacion_agencias_renapsi.md",
    "odkn/crosswalks/agencias_listings_renapsi.md",
    "odkn/computations/cobertura_renapsi_mercado.md",
)


def _parse_frontmatter(md_path: Path) -> tuple[dict, str]:
    text = md_path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    assert m is not None, f"Falta frontmatter en {md_path}"
    return yaml.safe_load(m.group(1)), m.group(2)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def test_normalize_legal_name_and_sanitize_csv_cell() -> None:
    assert normalize_legal_name('"INMOBILIARIA PLUSCORP " S.R.L.') == "inmobiliaria pluscorp"
    assert normalize_legal_name("ALTO´S KASA REALTY SRL") == "alto s kasa realty"
    assert normalize_legal_name("¨MVK VERUS PRAEDIUM¨ S.R.L.") == "mvk verus praedium"
    assert normalize_legal_name("LUMIERE GROUP Sociedad de Responsabilidad Limitada") == "lumiere group"
    assert normalize_legal_name("TRIÓN INVERSIONES Y BIENES RAÍCES S.R.L.") == "trion inversiones y bienes raices"
    assert normalize_legal_name("Drømmebolig S.R.L.") == "drommebolig"
    assert normalize_legal_name("DELGADILLO GUMUCIO INVERSIONES SA") == "delgadillo gumucio inversiones"
    assert normalize_legal_name("TRADING HERO LTDA.") == "trading hero"
    # El sufijo societario en medio no se recorta agresivamente
    assert normalize_legal_name("FIRMA S.R.L PROPIEDADES") == "firma s r l propiedades"

    assert sanitize_csv_cell("=SUM(A1)") == "'=SUM(A1)"
    assert sanitize_csv_cell("+59170000000") == "'+59170000000"
    assert sanitize_csv_cell("@evil") == "'@evil"
    assert sanitize_csv_cell("- INMO TEST") == "'- INMO TEST"
    assert sanitize_csv_cell("-123.45") == "-123.45"
    assert sanitize_csv_cell("Foo\u200b<!--inj-->\ufeff\u202eBar") == "FooBar"


def test_build_crosswalk_cardinalities_redaction_and_idempotency(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    odkn_dir = tmp_path / "odkn"
    data_dir.mkdir(parents=True)
    odkn_dir.mkdir(parents=True)

    # Reporte base simulado de M1 que debe preservarse
    base_report = {
        "generated_at": "2026-12-24T23:54:10Z",
        "snapshot_date": "2026-12-24",
        "extraction": {"api_total": 5, "corporate_count": 4, "unipersonal_excluded_count": 1},
        "privacy": {"unipersonal_records_withheld": 1, "pii_redacted_agency_emails": 0, "pii_redacted_agency_phones": 0},
        "crosswalk": None,
        "fuzzy_candidates": [],
    }
    (data_dir / "renapsi_reconciliation_report.json").write_text(
        json.dumps(base_report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    _write_csv(
        data_dir / "renapsi_empresas.csv",
        ["id", "nit", "razon_social", "vigente", "fecha_vigencia", "unipersonal", "agentes_count", "detail_fetched", "snapshot_date", "scraped_at"],
        [
            {"id": "1", "nit": "100000001", "razon_social": "UNICA REALTY S.R.L.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "true", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"},
            {"id": "2", "nit": "100000002", "razon_social": "DOBLE ALFA S.R.L.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "1", "detail_fetched": "true", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"},
            {"id": "3", "nit": "100000003", "razon_social": "COLISION CORP S.R.L.", "vigente": "false", "fecha_vigencia": "2026-01-01", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "true", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"},
            {"id": "4", "nit": "100000004", "razon_social": "Colisión Corp S.A.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "true", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"},
            # Registro unipersonal que debe ser filtrado defensivamente
            {"id": "5", "nit": "7654321", "razon_social": "PERSONA NATURAL PRIVADA", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "true", "agentes_count": "0", "detail_fetched": "false", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"},
        ],
    )

    _write_csv(
        data_dir / "listings.csv",
        ["listing_uid", "source", "agency_name", "snapshot_date"],
        [
            {"listing_uid": "s:1", "source": "infocasas", "agency_name": "Unica Realty", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:2", "source": "c21", "agency_name": "Doble Alfa", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:3", "source": "infocasas", "agency_name": "doble álfa srl", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:4", "source": "infocasas", "agency_name": "Colision Corp", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:5", "source": "infocasas", "agency_name": "Inmobiliaria", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:6", "source": "infocasas", "agency_name": "persona@example.com", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:7", "source": "infocasas", "agency_name": "+591 700-12345", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:8", "source": "infocasas", "agency_name": "=HYPERLINK(\"x\")\u200b", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:9", "source": "infocasas", "agency_name": "", "snapshot_date": "2026-12-24"},
            {"listing_uid": "s:10", "source": "infocasas", "agency_name": "Asesora Unica Realty Plus", "snapshot_date": "2026-12-24"},
        ],
    )

    rep1 = build_crosswalk(tmp_path, empresas_path=data_dir / "renapsi_empresas.csv")
    ag_csv = odkn_dir / "classifications" / "agencias_listings.csv"
    emp_csv = odkn_dir / "classifications" / "renapsi_empresas.csv"
    cw_csv = odkn_dir / "crosswalks" / "agencias_listings_renapsi.csv"
    rep_path = data_dir / "renapsi_reconciliation_report.json"

    snapshot1 = {p.name: p.read_bytes() for p in (ag_csv, emp_csv, cw_csv, rep_path)}

    # Segunda corrida debe ser byte-idéntica
    build_crosswalk(tmp_path, empresas_path=data_dir / "renapsi_empresas.csv")
    snapshot2 = {p.name: p.read_bytes() for p in (ag_csv, emp_csv, cw_csv, rep_path)}
    assert snapshot1 == snapshot2

    # Verificar preservación de M1 y métricas exactas
    assert rep1["extraction"] == base_report["extraction"]
    assert rep1["privacy"] == {
        "unipersonal_records_withheld": 1,
        "pii_redacted_agency_emails": 1,
        "pii_redacted_agency_phones": 1,
    }
    assert rep1["crosswalk"] == {
        "total_listings": 10,
        "empty_agency_listings": 1,
        "total_distinct_agencies": 9,
        "matched_1_to_1": 1,
        "matched_n_to_1": 2,
        "unmatched_1_to_0": 6,
        "ambiguous_collisions": 1,
        "covered_listings_count": 3,
        "covered_listings_pct": 30.0,
    }

    # Verificar cero PII cruda ni unipersonal en salidas
    for name, raw in snapshot1.items():
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM en {name}"
        assert b"\r\n" not in raw, f"CRLF en {name}"
        text = raw.decode("utf-8")
        assert "persona@example.com" not in text
        assert "700-12345" not in text
        assert "7654321" not in text
        assert "PERSONA NATURAL PRIVADA" not in text

    with ag_csv.open(encoding="utf-8", newline="") as fh:
        ag_rows = {r["code"]: r for r in csv.DictReader(fh)}
    assert ag_rows[agency_code("persona@example.com")]["label"] == "[redacted email]"
    assert ag_rows[agency_code("persona@example.com")]["notes"] == "pii_redacted"
    assert ag_rows[agency_code("+591 700-12345")]["label"] == "[redacted phone]"
    assert ag_rows[agency_code("+591 700-12345")]["notes"] == "pii_redacted"
    assert ag_rows[agency_code("=HYPERLINK(\"x\")")]["label"].startswith("'=")

    with cw_csv.open(encoding="utf-8", newline="") as fh:
        cw_rows = {r["source_code"]: r for r in csv.DictReader(fh)}
    assert cw_rows[agency_code("Unica Realty")]["cardinality"] == "1:1"
    assert cw_rows[agency_code("Unica Realty")]["target_code"] == "100000001"
    assert cw_rows[agency_code("Doble Alfa")]["cardinality"] == "N:1"
    assert cw_rows[agency_code("doble álfa srl")]["cardinality"] == "N:1"
    assert cw_rows[agency_code("Colision Corp")]["cardinality"] == "1:0"
    assert cw_rows[agency_code("Colision Corp")]["target_code"] == ""
    assert cw_rows[agency_code("Inmobiliaria")]["cardinality"] == "1:0"
    assert cw_rows[agency_code("persona@example.com")]["cardinality"] == "1:0"
    assert cw_rows[agency_code("+591 700-12345")]["cardinality"] == "1:0"

    # Fuzzy candidates debe incluir "Asesora Unica Realty Plus" -> UNICA REALTY S.R.L. y excluir PII
    fuzzy_labels = {item["agency_label_redacted"] for item in rep1["fuzzy_candidates"]}
    assert "Asesora Unica Realty Plus" in fuzzy_labels
    assert "[redacted email]" not in fuzzy_labels
    assert "[redacted phone]" not in fuzzy_labels
    assert "Inmobiliaria" not in fuzzy_labels


def test_sync_odkn_updates_renapsi_artifacts_idempotently(tmp_path: Path) -> None:
    copy_root = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "odkn", copy_root / "odkn")
    (copy_root / "data").mkdir()
    for fname in (
        "listings.parquet",
        "listings.csv",
        "price_history.parquet",
        "renapsi_empresas.parquet",
        "renapsi_empresas.csv",
        "renapsi_agentes_vinculados.parquet",
        "renapsi_agentes_vinculados.csv",
    ):
        shutil.copy2(REPO_ROOT / "data" / fname, copy_root / "data" / fname)

    # Sin cambios en copia limpia -> 0 actualizaciones
    clean = sync_bundle(copy_root)
    assert clean["updated_files"] == []

    # Modifica contrato OpenAPI, CSV de crosswalk y dataset remoto de empresas
    openapi = copy_root / "odkn" / "services" / "renapsi.openapi.yaml"
    openapi.write_text(openapi.read_text(encoding="utf-8") + "\n# test bump\n", encoding="utf-8", newline="\n")

    cw_csv = copy_root / "odkn" / "crosswalks" / "agencias_listings_renapsi.csv"
    cw_csv.write_bytes(cw_csv.read_bytes() + b"ag_000000000000,,2026-12-24,,1:0,/rules/reconciliacion_agencias_renapsi.md\n")

    emp_csv = copy_root / "data" / "renapsi_empresas.csv"
    emp_csv.write_text(emp_csv.read_text(encoding="utf-8") + " " * 2048, encoding="utf-8", newline="\n")

    first = sync_bundle(copy_root)
    updated = set(first["updated_files"])
    assert "odkn/services/renapsi_empresas.md" in updated
    assert "odkn/services/renapsi_agentes.md" in updated
    assert "odkn/crosswalks/agencias_listings_renapsi.md" in updated
    assert "odkn/.odkn/access/crosswalks/agencias_listings_renapsi.access.json" in updated
    assert "odkn/datasets/renapsi_empresas.md" in updated

    # Verifica digest actualizado y ausencia de verified[]
    svc_fm, _ = _parse_frontmatter(copy_root / "odkn" / "services" / "renapsi_empresas.md")
    assert svc_fm["x-odkn"]["contracts"][0]["sha256"] == sha256_file(openapi)
    assert "verified" not in svc_fm

    cw_fm, _ = _parse_frontmatter(copy_root / "odkn" / "crosswalks" / "agencias_listings_renapsi.md")
    assert cw_fm["x-odkn"]["distributions"][0]["sha256"] == sha256_file(cw_csv)
    assert cw_fm["x-odkn"]["distributions"][0]["byte_size"] == cw_csv.stat().st_size
    assert "verified" not in cw_fm

    cw_acc = json.loads(
        (copy_root / "odkn" / ".odkn" / "access" / "crosswalks" / "agencias_listings_renapsi.access.json").read_text(encoding="utf-8")
    )
    assert cw_acc["resources"][0]["max_bytes_hint"] == max(65536, cw_csv.stat().st_size * 2)

    # Segunda corrida debe ser estrictamente idempotente
    second = sync_bundle(copy_root)
    assert second["updated_files"] == []


def test_duckdb_computation_sql_matches_reconciliation_report() -> None:
    md = REPO_ROOT / "odkn" / "computations" / "cobertura_renapsi_mercado.md"
    fm, body = _parse_frontmatter(md)
    assert fm["type"] == "Attested Computation"
    assert fm["runtime"] == "duckdb"
    sql_blocks = re.findall(r"```sql\n(.*?)```", body, re.DOTALL)
    assert len(sql_blocks) == 1
    sql = sql_blocks[0]
    assert "all_varchar=true" in sql
    assert "LEFT JOIN" in sql
    assert "sin_agencia" in sql

    con = duckdb.connect()
    try:
        rows = con.execute(sql).fetchall()
    finally:
        con.close()
    assert rows

    report = json.loads((REPO_ROOT / "data" / "renapsi_reconciliation_report.json").read_text(encoding="utf-8"))
    cw = report["crosswalk"]

    total = sum(r[2] for r in rows)
    matched = sum(r[2] for r in rows if r[1] == "registrada_renapsi")
    sin_ag = sum(r[2] for r in rows if r[1] == "sin_agencia")
    unmatched = sum(r[2] for r in rows if r[1] == "no_registrada_1_0")
    assert total == cw["total_listings"]
    assert matched == cw["covered_listings_count"]
    assert sin_ag == cw["empty_agency_listings"]
    assert matched + sin_ag + unmatched == total


def test_odkn_bundle_conformance_privacy_and_sidecars() -> None:
    odkn_dir = REPO_ROOT / "odkn"
    # Sin BOM, sin CRLF, sin emails crudos ni teléfono conocido en odkn/
    for path in sorted(odkn_dir.rglob("*")):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM en {path}"
        assert b"\r\n" not in raw, f"CRLF en {path}"
        if path.suffix in {".md", ".csv", ".json", ".yaml", ".yml"}:
            txt = raw.decode("utf-8")
            assert "\ufeff" not in txt, f"U+FEFF en {path}"
            if path.name != "renapsi.openapi.yaml":
                assert not EMAIL_RE.search(txt), f"Email detectado en {path}"
            assert "69173411" not in txt, f"Teléfono detectado en {path}"

    # OpenAPI solo puede contener el correo institucional público de contacto UTISD
    openapi_txt = (odkn_dir / "services" / "renapsi.openapi.yaml").read_text(encoding="utf-8")
    assert set(EMAIL_RE.findall(openapi_txt)) <= {"contacto@produccion.gob.bo"}

    # Conceptos nuevos M2: status=draft, TLP:CLEAR, generated, SIN verified[]
    for rel in NEW_M2_CONCEPTS:
        fm, _ = _parse_frontmatter(REPO_ROOT / rel)
        assert fm["status"] == "draft", rel
        assert "TLP:CLEAR" in fm.get("tags", []), rel
        assert "generated" in fm and fm["generated"].get("by") and fm["generated"].get("at"), rel
        assert "verified" not in fm, f"No debe existir verified[] en {rel}"

    # Sidecars Layer 2 (services data-service v0.4)
    for svc, max_feat in (("renapsi_empresas", 100), ("renapsi_agentes", 1)):
        acc = json.loads((odkn_dir / ".odkn" / "access" / "services" / f"{svc}.access.json").read_text(encoding="utf-8"))
        assert acc["schema_version"] == "0.4"
        assert acc["concept_id"] == f"services/{svc}"
        res = acc["resources"][0]
        assert res["access_kind"] == "data-service"
        assert res["conforms_to"] == "openapi:3.1"
        assert res["read_only"] is True
        assert res["max_features_hint"] == max_feat
        assert not res["contract_ref"].startswith("/")
        assert "auth" not in res and "rate_limit" not in res

    # Sidecars Layer 3 (policy v0.3 sin tlp)
    expected_policies = {
        "services/renapsi_empresas": (False, True),
        "datasets/renapsi_empresas": (False, True),
        "datasets/renapsi_agentes_vinculados": (True, True),
        "services/renapsi_agentes": (True, False),
        "classifications/agencias_listings": (True, True),
    }
    for cid, (has_pii, allow_llm) in expected_policies.items():
        pol = json.loads((odkn_dir / ".odkn" / "policy" / f"{cid}.policy.json").read_text(encoding="utf-8"))
        assert pol["schema_version"] == "0.3"
        assert pol["concept_id"] == cid
        assert pol["authoritative"] is False
        assert pol["access_tier_hint"] == "L0"
        assert "tlp" not in pol
        assert pol["client_guardrails"] == {
            "allow_external_llm_context": allow_llm,
            "has_personal_data": has_pii,
        }

    # Integridad referencial y ordenamiento del crosswalk real
    with (odkn_dir / "classifications" / "agencias_listings.csv").open(encoding="utf-8", newline="") as fh:
        ag_codes = {r["code"] for r in csv.DictReader(fh)}
    with (odkn_dir / "classifications" / "renapsi_empresas.csv").open(encoding="utf-8", newline="") as fh:
        emp_rows = list(csv.DictReader(fh))
    emp_codes = {r["code"] for r in emp_rows}
    assert all(len(c) == 9 and c.isdigit() for c in emp_codes)

    with (odkn_dir / "crosswalks" / "agencias_listings_renapsi.csv").open(encoding="utf-8", newline="") as fh:
        cw_rows = list(csv.DictReader(fh))
    assert cw_rows == sorted(cw_rows, key=lambda r: (r["source_code"], r["target_code"]))
    for r in cw_rows:
        assert r["source_code"] in ag_codes
        assert r["rule_ref"] == "/rules/reconciliacion_agencias_renapsi.md"
        if r["cardinality"] == "1:0":
            assert r["target_code"] == ""
        else:
            assert r["cardinality"] in {"1:1", "N:1"}
            assert r["target_code"] in emp_codes


def test_duckdb_python_hash_parity_and_no_dup_fanout(tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    from extractors.renapsi_crosswalk import normalize_agency_key
    from inmobiliaria_bo.renapsi.coverage import calcular_cobertura

    data_dir = tmp_path / "data"
    odkn_dir = tmp_path / "odkn"
    data_dir.mkdir()
    odkn_dir.mkdir()

    raw_names = [
        "\tAlfaZero\t",
        "\nAlfaZero\n",
        "\rAlfaZero\r",
        "Beta\u200b Invisible",
        "\ufeffBeta Invisible",
        "\u202eGamma\u2066\u2069",
        "<!--x-->Delta<!--y-->",
        "Tag\U000e0041Char",
        "\u200b\ufeff \t\r\n",
        "<!--only-->",
    ]
    _write_csv(
        data_dir / "renapsi_empresas.csv",
        ["id", "nit", "razon_social", "vigente", "fecha_vigencia", "unipersonal", "agentes_count", "detail_fetched", "snapshot_date", "scraped_at"],
        [
            {"id": "1", "nit": "001234567", "razon_social": "ALFAZERO S.R.L.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "true", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"},
            {"id": "2", "nit": "002345678", "razon_social": "BETA INVISIBLE S.R.L.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "true", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"},
        ],
    )
    pq.write_table(
        pa.table(
            {
                "listing_uid": [f"s:{i}" for i in range(len(raw_names))],
                "source": ["infocasas"] * len(raw_names),
                "department": ["Santa Cruz"] * len(raw_names),
                "agency_name": raw_names,
                "snapshot_date": ["2026-12-24"] * len(raw_names),
            }
        ),
        data_dir / "listings.parquet",
    )

    rep = build_crosswalk(
        tmp_path,
        listings_path=data_dir / "listings.parquet",
        empresas_path=data_dir / "renapsi_empresas.csv",
    )
    assert rep["extraction"] == {}
    assert normalize_agency_key("\u200b\ufeff \t\r\n") == ""
    assert rep["crosswalk"]["empty_agency_listings"] == 2
    assert rep["crosswalk"]["covered_listings_count"] == 5

    # Duplicar una fila en agencias_listings.csv NO debe producir fan-out en DuckDB
    ag_csv = odkn_dir / "classifications" / "agencias_listings.csv"
    lines = ag_csv.read_text(encoding="utf-8").splitlines()
    ag_csv.write_text("\n".join([*lines, lines[1]]) + "\n", encoding="utf-8", newline="\n")

    cov = calcular_cobertura(data_dir=data_dir, odkn_dir=odkn_dir)
    assert cov["total_listings"] == len(raw_names)
    assert cov["matched_listings"] == 5
    assert cov["sin_agencia_listings"] == 2
    assert cov["unmatched_listings"] == 3

    # Verificar el SQL verbatim de cobertura_renapsi_mercado.md apuntando al temp dir
    md = REPO_ROOT / "odkn" / "computations" / "cobertura_renapsi_mercado.md"
    _, body = _parse_frontmatter(md)
    sql = re.findall(r"```sql\n(.*?)```", body, re.DOTALL)[0]
    sql_tmp = (
        sql.replace("read_parquet('data/listings.parquet')", f"read_parquet('{data_dir / 'listings.parquet'}')")
        .replace(
            "read_csv('odkn/crosswalks/agencias_listings_renapsi.csv'",
            f"read_csv('{odkn_dir / 'crosswalks' / 'agencias_listings_renapsi.csv'}'",
        )
        .replace(
            "read_parquet('data/renapsi_empresas.parquet')",
            f"read_csv('{data_dir / 'renapsi_empresas.csv'}', header=true, all_varchar=true)",
        )
        .replace("AND e.unipersonal = false", "AND LOWER(TRIM(COALESCE(e.unipersonal, 'true'))) IN ('false', '0')")
    )
    con = duckdb.connect()
    try:
        rows = con.execute(sql_tmp).fetchall()
    finally:
        con.close()
    assert sum(r[2] for r in rows) == len(raw_names)
    assert sum(r[2] for r in rows if r[1] == "registrada_renapsi") == 5
    assert sum(r[2] for r in rows if r[1] == "sin_agencia") == 2


def test_crosswalk_embedded_pii_fail_closed_ascii_nit_bom_and_norm(tmp_path: Path) -> None:
    from extractors.renapsi_crosswalk import classify_pii

    for pii_val in (
        "Cel: +591 700-12345",
        "WhatsApp 70012345",
        "Tel. (2) 2123456",
        "Agencia Perez 71234567",
        "INMO 700-12345",
        "wa.me/59170012345",
        "t.me/miagencia",
    ):
        assert classify_pii(pii_val) == "phone", pii_val
    assert classify_pii("user@localhost") == "email"
    for benign in ("CENTURY 21", "RE/MAX", "Grupo 2026", "Inmobiliaria NIT 410648021"):
        assert classify_pii(benign) is None, benign

    assert normalize_legal_name("ACME E.U.") == "acme"
    assert normalize_legal_name("ALTO\u02bcS S.R.L.") == "alto s"
    assert normalize_legal_name("ALTO`S S.R.L.") == "alto s"

    data_dir = tmp_path / "data"
    odkn_dir = tmp_path / "odkn"
    data_dir.mkdir()
    odkn_dir.mkdir()

    # Escribir CSVs con BOM UTF-8 en la entrada
    emp_csv = data_dir / "renapsi_empresas.csv"
    with emp_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["id", "nit", "razon_social", "vigente", "fecha_vigencia", "unipersonal", "agentes_count", "detail_fetched", "snapshot_date", "scraped_at"],
            lineterminator="\n",
        )
        w.writeheader()
        w.writerow({"id": "1", "nit": "100000001", "razon_social": "ACME E.U.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "true", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"})
        w.writerow({"id": "2", "nit": "7000002", "razon_social": "AMBIGUO S.R.L.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "maybe", "agentes_count": "0", "detail_fetched": "false", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"})
        w.writerow({"id": "3", "nit": "12345678\u00b2", "razon_social": "SUPER NIT S.R.L.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "false", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"})
        w.writerow({"id": "4", "nit": "\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "razon_social": "ARABIC NIT S.R.L.", "vigente": "true", "fecha_vigencia": "2027-12-31", "unipersonal": "false", "agentes_count": "0", "detail_fetched": "false", "snapshot_date": "2026-12-24", "scraped_at": "2026-12-24T00:00:00Z"})

    lst_csv = data_dir / "listings.csv"
    with lst_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["agency_name", "source", "snapshot_date"], lineterminator="\n")
        w.writeheader()
        w.writerow({"agency_name": "Acme", "source": "infocasas", "snapshot_date": "2026-12-24"})
        w.writerow({"agency_name": "Cel: +591 700-12345", "source": "infocasas", "snapshot_date": "2026-12-24"})

    rep = build_crosswalk(tmp_path, listings_path=lst_csv, empresas_path=emp_csv)
    assert rep["crosswalk"]["total_listings"] == 2
    assert rep["crosswalk"]["empty_agency_listings"] == 0
    assert rep["crosswalk"]["matched_1_to_1"] == 1
    assert rep["privacy"]["pii_redacted_agency_phones"] == 1
    assert rep["extraction"] == {}

    out_emp = odkn_dir / "classifications" / "renapsi_empresas.csv"
    out_ag = odkn_dir / "classifications" / "agencias_listings.csv"
    for p in (out_emp, out_ag, odkn_dir / "crosswalks" / "agencias_listings_renapsi.csv"):
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")
        assert b"\r\n" not in raw

    emp_codes = [r["code"] for r in csv.DictReader(out_emp.open(encoding="utf-8", newline=""))]
    assert emp_codes == ["100000001"]
    assert "700-12345" not in out_ag.read_text(encoding="utf-8")


def test_sync_odkn_cli_and_classifications_generated_at(tmp_path: Path) -> None:
    import subprocess
    import sys

    help_proc = subprocess.run(
        [sys.executable, "-m", "extractors.sync_odkn", "--help"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        check=False,
    )
    assert help_proc.returncode == 0
    assert "usage:" in help_proc.stdout.lower()
    assert "--repo-root" in help_proc.stdout

    copy_root = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "odkn", copy_root / "odkn")
    (copy_root / "data").mkdir()
    for fname in (
        "listings.parquet",
        "listings.csv",
        "price_history.parquet",
        "renapsi_empresas.parquet",
        "renapsi_empresas.csv",
        "renapsi_agentes_vinculados.parquet",
        "renapsi_agentes_vinculados.csv",
    ):
        shutil.copy2(REPO_ROOT / "data" / fname, copy_root / "data" / fname)

    cls_csv = copy_root / "odkn" / "classifications" / "renapsi_empresas.csv"
    cls_md = copy_root / "odkn" / "classifications" / "renapsi_empresas.md"
    before_fm, _ = _parse_frontmatter(cls_md)
    cls_csv.write_text(cls_csv.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")

    run_proc = subprocess.run(
        [sys.executable, "-m", "extractors.sync_odkn", "--repo-root", str(copy_root)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        check=False,
    )
    assert run_proc.returncode == 0
    after_fm, _ = _parse_frontmatter(cls_md)
    assert after_fm["x-odkn"]["distributions"][0]["sha256"] == sha256_file(cls_csv)
    assert after_fm["generated"]["at"] != before_fm["generated"]["at"]
    assert "verified" not in after_fm

    # Segunda ejecución idempotente
    assert sync_bundle(copy_root)["updated_files"] == []


def test_real_snapshot_csvs_match_frictionless_schemas() -> None:
    import datetime as dt

    pairs = (
        ("data/renapsi_empresas.csv", "odkn/datasets/renapsi_empresas.schema.json"),
        ("data/renapsi_agentes_vinculados.csv", "odkn/datasets/renapsi_agentes_vinculados.schema.json"),
    )
    for csv_rel, schema_rel in pairs:
        schema = json.loads((REPO_ROOT / schema_rel).read_text(encoding="utf-8"))
        fields = schema["fields"]
        field_names = [f["name"] for f in fields]
        pk = schema.get("primaryKey")
        seen_pk: set[str] = set()

        with (REPO_ROOT / csv_rel).open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            assert reader.fieldnames == field_names
            rows = list(reader)
        assert rows

        for row in rows:
            for field in fields:
                name = field["name"]
                ftype = field["type"]
                constraints = field.get("constraints") or {}
                val = row[name]
                if constraints.get("required"):
                    assert val != "", f"{csv_rel}: required field {name} empty"
                if val == "":
                    continue
                if "pattern" in constraints:
                    assert re.fullmatch(constraints["pattern"], val), f"{csv_rel}: {name}={val!r}"
                if ftype == "boolean":
                    assert val in {"true", "false"}, f"{csv_rel}: {name}={val!r}"
                elif ftype == "integer":
                    ival = int(val)
                    if "minimum" in constraints:
                        assert ival >= constraints["minimum"]
                elif ftype == "date":
                    dt.date.fromisoformat(val)
                elif ftype == "datetime":
                    dt.datetime.fromisoformat(val)
            if pk:
                assert row[pk] not in seen_pk, f"{csv_rel}: duplicate pk {row[pk]}"
                seen_pk.add(row[pk])
            if "unipersonal" in row:
                assert row["unipersonal"] == "false"
