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
