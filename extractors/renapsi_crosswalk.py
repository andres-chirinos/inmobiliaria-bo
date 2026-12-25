"""Constructor determinístico de clasificaciones, crosswalk estricto y reporte RENAPSI.

Cruza `data/listings.{csv,parquet}` (`agency_name`) contra el snapshot corporativo
`data/renapsi_empresas.{parquet,csv}` (`unipersonal == false` únicamente), aplica
redacción preventiva de correos/teléfonos y neutralización de fórmulas/IPI, y genera:
  - `odkn/classifications/agencias_listings.csv`
  - `odkn/classifications/renapsi_empresas.csv`
  - `odkn/crosswalks/agencias_listings_renapsi.csv`
  - actualización de `data/renapsi_reconciliation_report.json`
"""

from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import json
import logging
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .common import read_parquet_records, utc_now_iso, utc_today_str

logger = logging.getLogger(__name__)

CLASSIFICATION_COLUMNS = ("code", "label", "parent_code", "valid_from", "valid_to", "notes")
CROSSWALK_COLUMNS = ("source_code", "target_code", "valid_from", "valid_to", "cardinality", "rule_ref")
RULE_REF_PATH = "/rules/reconciliacion_agencias_renapsi.md"

_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"|[^\s@]+@[^\s@]+\.[^\s@]+"
    r"|\b[A-Za-z0-9._%+-]+@localhost\b",
    re.IGNORECASE,
)
_MESSAGING_LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:wa\.me|api\.whatsapp\.com|t\.me)/\S+",
    re.IGNORECASE,
)
_EMBEDDED_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:\+?591[\s.\-()]*)?(?:\(?[234]\)?[\s.\-]*)?[23467](?:[\s.\-]*\d){6,7}(?![A-Za-z0-9])"
)
_PHONE_ONLY_RE = re.compile(r"^[+\d\s().\-/]+$")
_ASCII_DIGITS_RE = re.compile(r"^[0-9]+$")
_PURE_NEGATIVE_NUMBER_RE = re.compile(r"^-[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$")
_FORMULA_PREFIXES = ("=", "+", "@", "\t", "\r")
_INVISIBLE_IPI_RE = re.compile(
    r"[\u200b\u200c\u200d\ufeff\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]"
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

_LEGAL_SUFFIX_PATTERNS = (
    re.compile(r"\bsociedad de responsabilidad limitada\b$"),
    re.compile(r"\bsociedad anonima\b$"),
    re.compile(r"\bempresa unipersonal\b$"),
    re.compile(r"\bs r l\b$"),
    re.compile(r"\bsrl\b$"),
    re.compile(r"\bs a\b$"),
    re.compile(r"\bsa\b$"),
    re.compile(r"\be u\b$"),
    re.compile(r"\beu\b$"),
    re.compile(r"\bltda\b$"),
    re.compile(r"\blimitada\b$"),
)

_QUOTE_CHARS = ("\u00b4", "\u2019", "\u2018", "\u02bc", "`", "\u00a8", "\u201c", "\u201d", '"', "'")

GENERIC_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "inmobiliaria",
        "inmobiliarias",
        "bienes raices",
        "bienes y raices",
        "propiedades",
        "inversiones",
        "inversiones inmobiliarias",
        "asesor inmobiliario",
        "asesora inmobiliaria",
        "agente inmobiliario",
        "sin agencia",
        "corporacion",
        "grupo inmobiliario",
        "inmuebles",
        "realty",
        "broker",
        "particular",
        "independiente",
        "n a",
        "na",
        "ninguno",
        "otro",
    }
)

# Palabras frecuentes sin poder discriminante para candidatos difusos (curación humana)
_FUZZY_STOPWORDS: frozenset[str] = frozenset(
    {
        "inmobiliaria",
        "inmobiliarias",
        "inmobiliario",
        "inmuebles",
        "bienes",
        "raices",
        "inversiones",
        "bolivia",
        "grupo",
        "group",
        "sociedad",
        "corp",
        "corporacion",
        "propiedades",
        "properties",
        "realty",
        "homes",
        "home",
        "house",
        "casa",
        "tierra",
        "negocios",
        "asociados",
        "comercializadora",
        "integral",
        "soluciones",
        "consulting",
        "business",
        "century",
        "century21",
        "remax",
        "alfa",
        "elite",
        "agente",
        "asesor",
        "asesora",
        "para",
        "este",
        "esta",
        "zona",
        "norte",
        "sur",
        "centro",
        "santa",
        "cruz",
        "paz",
        "cochabamba",
    }
)


def strip_ipi(text: str) -> str:
    """Elimina caracteres invisibles/BiDi/BOM y comentarios HTML que disparan ODKN-E014."""
    cleaned = _HTML_COMMENT_RE.sub("", text)
    cleaned = _INVISIBLE_IPI_RE.sub("", cleaned)
    return cleaned


def sanitize_csv_cell(value: str) -> str:
    """Limpia marcadores IPI, compacta saltos de línea y neutraliza prefijos de fórmula."""
    text = strip_ipi(value or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return ""
    if text.startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    if text.startswith("-") and _PURE_NEGATIVE_NUMBER_RE.match(text) is None:
        return f"'{text}"
    return text


def normalize_agency_key(value: Any) -> str:
    """Normaliza agency_name de forma idéntica al SQL DuckDB antes de SHA-256."""
    cleaned = strip_ipi(str(value or ""))
    return cleaned.strip(" \t\n\r")


def agency_code(exact_name: str) -> str:
    """Genera un código determinístico ASCII seguro `ag_<12hex>` sin PII."""
    digest = hashlib.sha256(exact_name.encode("utf-8")).hexdigest()[:12]
    return f"ag_{digest}"


def classify_pii(value: str) -> str | None:
    """Detecta correos electrónicos, enlaces de mensajería y teléfonos bolivianos."""
    cleaned = strip_ipi(value or "").strip()
    if not cleaned:
        return None
    if _EMAIL_RE.search(cleaned):
        return "email"
    digits = sum(ch.isdigit() for ch in cleaned)
    if digits >= 7 and _PHONE_ONLY_RE.match(cleaned):
        return "phone"
    if _MESSAGING_LINK_RE.search(cleaned):
        return "phone"
    if _EMBEDDED_PHONE_RE.search(cleaned):
        return "phone"
    return None


def redact_agency_label(exact_name: str) -> tuple[str, str | None]:
    """Devuelve `(label_seguro, pii_kind)` redactando correos y teléfonos."""
    pii_kind = classify_pii(exact_name)
    if pii_kind == "email":
        return "[redacted email]", "email"
    if pii_kind == "phone":
        return "[redacted phone]", "phone"
    return sanitize_csv_cell(exact_name), None


def normalize_legal_name(value: str) -> str:
    """Normaliza una razón social o nombre comercial solo para comparación estricta.

    Aplica NFKD sin acentos, minúsculas, normalización de comillas/apóstrofos (`´`, `¨`,
    `’`, `"`, `'`), colapso de puntuación y retiro iterativo de sufijos societarios al final.
    """
    text = strip_ipi(value or "")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("\u00f8", "o")
    for ch in _QUOTE_CHARS:
        text = text.replace(ch, " ")
    text = re.sub(r"[.,;:()/\-&]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    for _ in range(3):
        prev = text
        for pattern in _LEGAL_SUFFIX_PATTERNS:
            text = pattern.sub("", text).strip()
        text = re.sub(r"\s+", " ", text).strip()
        if text == prev:
            break
    return text


def _distinctive_tokens(norm_key: str) -> set[str]:
    return {
        tok
        for tok in norm_key.split()
        if len(tok) >= 4 and not tok.isdigit() and tok not in _FUZZY_STOPWORDS
    }


def _is_unipersonal_cell(value: Any) -> bool:
    """Fail-closed: solo False / 'false' / '0' se considera persona jurídica."""
    if value is False:
        return False
    if value is True:
        return True
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in ("false", "0"):
            return False
        if norm in ("true", "1"):
            return True
    return True


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in ("true", "1", "yes"):
        return True
    if text in ("false", "0", "no", ""):
        return False
    return False


def _write_csv_lf(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in columns})


def _load_listings(listings_path: Path) -> list[dict[str, Any]]:
    if listings_path.suffix.lower() == ".parquet":
        return read_parquet_records(listings_path)
    with listings_path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _load_empresas(empresas_path: Path) -> list[dict[str, Any]]:
    if empresas_path.suffix.lower() == ".parquet":
        return read_parquet_records(empresas_path)
    with empresas_path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _resolve_input(explicit: Path | None, primary: Path, fallback: Path) -> Path:
    if explicit is not None:
        return explicit
    if primary.exists():
        return primary
    return fallback


def _build_fuzzy_candidates(
    unmatched_agencies: list[dict[str, Any]],
    empresas_index: list[dict[str, Any]],
    *,
    max_agencies: int = 50,
    max_per_agency: int = 3,
) -> list[dict[str, Any]]:
    """Genera candidatos difusos/de mención de marca para curación humana (sin PII)."""
    results: list[dict[str, Any]] = []

    for ag in unmatched_agencies:
        nk = ag["norm_key"]
        if not nk or len(nk) < 4:
            continue
        ag_tokens = _distinctive_tokens(nk)
        ag_nospace = nk.replace(" ", "")
        scored: list[tuple[float, str, str, str]] = []

        for emp in empresas_index:
            ek = emp["norm_key"]
            if not ek:
                continue
            emp_tokens = emp["tokens"]
            shared = ag_tokens & emp_tokens
            ek_nospace = emp["norm_nospace"]
            seq_ratio = max(
                difflib.SequenceMatcher(None, nk, ek).ratio(),
                difflib.SequenceMatcher(None, ag_nospace, ek_nospace).ratio(),
            )
            reason = ""
            score = 0.0
            if shared:
                overlap_frac = len(shared) / max(1, len(emp_tokens))
                bonus = 0.12 if len(shared) >= 2 else 0.0
                score = min(0.99, round(max(seq_ratio, 0.55 + 0.30 * overlap_frac + bonus), 4))
                reason = "distinctive_token_overlap"
            elif any(len(tok) >= 6 and tok in ag_nospace for tok in emp_tokens):
                score = round(max(seq_ratio, 0.72), 4)
                reason = "substring_match"
            elif seq_ratio >= 0.90:
                score = round(seq_ratio, 4)
                reason = "fuzzy_similarity"

            if reason:
                scored.append((score, emp["nit"], emp["label"], reason))

        if not scored:
            continue
        scored.sort(key=lambda item: (-item[0], item[1]))
        results.append(
            {
                "agency_code": ag["code"],
                "agency_label_redacted": ag["label"],
                "listing_count": ag["listing_count"],
                "source": ag["source"],
                "candidates": [
                    {"nit": nit, "razon_social": label, "score": sc, "reason": rsn}
                    for sc, nit, label, rsn in scored[:max_per_agency]
                ],
            }
        )

    results.sort(key=lambda item: (-item["listing_count"], -item["candidates"][0]["score"], item["agency_code"]))
    return results[:max_agencies]


def build_crosswalk(
    repo_root: Path,
    *,
    listings_path: Path | None = None,
    empresas_path: Path | None = None,
    report_path: Path | None = None,
    odkn_dir: Path | None = None,
    max_fuzzy: int = 50,
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Construye clasificaciones, crosswalk conservador y actualiza el reporte JSON."""
    data_dir = repo_root / "data"
    bundle_dir = odkn_dir if odkn_dir is not None else repo_root / "odkn"
    resolved_listings = _resolve_input(listings_path, data_dir / "listings.csv", data_dir / "listings.parquet")
    resolved_empresas = _resolve_input(
        empresas_path, data_dir / "renapsi_empresas.parquet", data_dir / "renapsi_empresas.csv"
    )
    resolved_report = report_path if report_path is not None else data_dir / "renapsi_reconciliation_report.json"

    existing_report: dict[str, Any] = {}
    if resolved_report.exists():
        existing_report = json.loads(resolved_report.read_text(encoding="utf-8"))

    raw_listings = _load_listings(resolved_listings)
    raw_empresas = _load_empresas(resolved_empresas)

    # Snapshot date estable (prioriza reporte M1 para idempotencia)
    snapshot_date = str(existing_report.get("snapshot_date") or "").strip()
    if not snapshot_date:
        emp_dates = sorted({str(r.get("snapshot_date") or "").strip() for r in raw_empresas if r.get("snapshot_date")})
        lst_dates = sorted({str(r.get("snapshot_date") or "").strip() for r in raw_listings if r.get("snapshot_date")})
        snapshot_date = (emp_dates or lst_dates or [utc_today_str()])[-1]

    # 1. Clasificación destino: empresas corporativas RENAPSI (unipersonal == false únicamente)
    corporate_rows: dict[str, dict[str, str]] = {}
    unipersonal_skipped = 0
    for rec in raw_empresas:
        if _is_unipersonal_cell(rec.get("unipersonal")):
            unipersonal_skipped += 1
            continue
        nit = strip_ipi(str(rec.get("nit") or "")).strip()
        if not nit or not _ASCII_DIGITS_RE.fullmatch(nit):
            continue
        label = sanitize_csv_cell(str(rec.get("razon_social") or ""))
        if not label:
            continue
        note = "vigente" if _parse_bool(rec.get("vigente")) else "vencido"
        corporate_rows[nit] = {
            "code": nit,
            "label": label,
            "parent_code": "",
            "valid_from": snapshot_date,
            "valid_to": "",
            "notes": note,
        }

    if unipersonal_skipped:
        logger.warning("Se omitieron %d registros unipersonal=true al construir clasificación pública.", unipersonal_skipped)

    empresas_cls_rows = [corporate_rows[k] for k in sorted(corporate_rows)]
    renapsi_by_norm: dict[str, list[str]] = defaultdict(list)
    empresas_index: list[dict[str, Any]] = []
    for row in empresas_cls_rows:
        nk = normalize_legal_name(row["label"])
        if nk:
            renapsi_by_norm[nk].append(row["code"])
        empresas_index.append(
            {
                "nit": row["code"],
                "label": row["label"],
                "norm_key": nk,
                "norm_nospace": nk.replace(" ", ""),
                "tokens": _distinctive_tokens(nk),
            }
        )
    for nk, nits in renapsi_by_norm.items():
        renapsi_by_norm[nk] = sorted(set(nits))

    # 2. Clasificación origen: agencias distintas en listings (con redacción PII y códigos hash)
    agency_counts: Counter[str] = Counter()
    agency_sources: dict[str, set[str]] = defaultdict(set)
    empty_agency_listings = 0
    for rec in raw_listings:
        raw_name = normalize_agency_key(rec.get("agency_name"))
        if not raw_name:
            empty_agency_listings += 1
            continue
        agency_counts[raw_name] += 1
        src = strip_ipi(str(rec.get("source") or "")).strip()
        if src:
            agency_sources[raw_name].add(src)

    agencies_cls_rows: list[dict[str, str]] = []
    agency_meta_by_code: dict[str, dict[str, Any]] = {}
    code_to_exact: dict[str, str] = {}
    redacted_emails = 0
    redacted_phones = 0

    for exact_name in sorted(agency_counts):
        code = agency_code(exact_name)
        if code in code_to_exact and code_to_exact[code] != exact_name:
            raise ValueError(f"Colisión SHA-256 en código de agencia: {code}")
        code_to_exact[code] = exact_name
        label, pii_kind = redact_agency_label(exact_name)
        if pii_kind == "email":
            redacted_emails += 1
        elif pii_kind == "phone":
            redacted_phones += 1
        notes = "pii_redacted" if pii_kind else ""
        agencies_cls_rows.append(
            {
                "code": code,
                "label": label,
                "parent_code": "",
                "valid_from": snapshot_date,
                "valid_to": "",
                "notes": notes,
            }
        )
        agency_meta_by_code[code] = {
            "code": code,
            "label": label,
            "pii_kind": pii_kind,
            "norm_key": "" if pii_kind else normalize_legal_name(exact_name),
            "listing_count": agency_counts[exact_name],
            "source": ",".join(sorted(agency_sources[exact_name])),
        }

    agencies_cls_rows.sort(key=lambda r: r["code"])

    # 3. Crosswalk conservador estricto: solo coincidencia normalizada unívoca a 1 NIT corporativo
    provisional_target: dict[str, str | None] = {}
    target_sources: dict[str, list[str]] = defaultdict(list)
    ambiguous_collisions = 0

    for row in agencies_cls_rows:
        code = row["code"]
        meta = agency_meta_by_code[code]
        nk = meta["norm_key"]
        if meta["pii_kind"] or not nk or nk in GENERIC_PLACEHOLDERS:
            provisional_target[code] = None
            continue
        candidates = renapsi_by_norm.get(nk, [])
        if len(candidates) == 1:
            nit = candidates[0]
            provisional_target[code] = nit
            target_sources[nit].append(code)
        elif len(candidates) > 1:
            ambiguous_collisions += 1
            provisional_target[code] = None
        else:
            provisional_target[code] = None

    crosswalk_rows: list[dict[str, str]] = []
    matched_1_to_1 = 0
    matched_n_to_1 = 0
    unmatched_1_to_0 = 0
    covered_listings_count = 0
    unmatched_for_fuzzy: list[dict[str, Any]] = []

    for row in agencies_cls_rows:
        code = row["code"]
        meta = agency_meta_by_code[code]
        target_nit = provisional_target[code]
        if target_nit is not None:
            cardinality = "1:1" if len(target_sources[target_nit]) == 1 else "N:1"
            if cardinality == "1:1":
                matched_1_to_1 += 1
            else:
                matched_n_to_1 += 1
            covered_listings_count += meta["listing_count"]
            crosswalk_rows.append(
                {
                    "source_code": code,
                    "target_code": target_nit,
                    "valid_from": snapshot_date,
                    "valid_to": "",
                    "cardinality": cardinality,
                    "rule_ref": RULE_REF_PATH,
                }
            )
        else:
            unmatched_1_to_0 += 1
            crosswalk_rows.append(
                {
                    "source_code": code,
                    "target_code": "",
                    "valid_from": snapshot_date,
                    "valid_to": "",
                    "cardinality": "1:0",
                    "rule_ref": RULE_REF_PATH,
                }
            )
            if not meta["pii_kind"] and meta["norm_key"] not in GENERIC_PLACEHOLDERS:
                unmatched_for_fuzzy.append(meta)

    crosswalk_rows.sort(key=lambda r: (r["source_code"], r["target_code"]))

    # 4. Candidatos difusos para curación humana (sin emails/teléfonos/unipersonal PII)
    fuzzy_candidates = _build_fuzzy_candidates(unmatched_for_fuzzy, empresas_index, max_agencies=max_fuzzy)

    # 5. Escritura de CSVs UTF-8 sin BOM y con terminación LF dentro de odkn/
    ag_csv = bundle_dir / "classifications" / "agencias_listings.csv"
    emp_csv = bundle_dir / "classifications" / "renapsi_empresas.csv"
    cw_csv = bundle_dir / "crosswalks" / "agencias_listings_renapsi.csv"
    _write_csv_lf(ag_csv, CLASSIFICATION_COLUMNS, agencies_cls_rows)
    _write_csv_lf(emp_csv, CLASSIFICATION_COLUMNS, empresas_cls_rows)
    _write_csv_lf(cw_csv, CROSSWALK_COLUMNS, crosswalk_rows)

    total_listings = len(raw_listings)
    covered_pct = round(100.0 * covered_listings_count / total_listings, 4) if total_listings else 0.0

    # 6. Actualizar reporte preservando campos M1 (extraction, privacy.unipersonal_records_withheld)
    existing_privacy = dict(existing_report.get("privacy") or {})
    existing_privacy["unipersonal_records_withheld"] = int(
        existing_privacy.get("unipersonal_records_withheld", unipersonal_skipped)
    )
    existing_privacy["pii_redacted_agency_emails"] = redacted_emails
    existing_privacy["pii_redacted_agency_phones"] = redacted_phones

    report: dict[str, Any] = {
        "generated_at": now_iso or str(existing_report.get("generated_at") or utc_now_iso()),
        "snapshot_date": snapshot_date,
        "extraction": existing_report.get("extraction") or {},
        "privacy": existing_privacy,
        "crosswalk": {
            "total_listings": total_listings,
            "empty_agency_listings": empty_agency_listings,
            "total_distinct_agencies": len(agencies_cls_rows),
            "matched_1_to_1": matched_1_to_1,
            "matched_n_to_1": matched_n_to_1,
            "unmatched_1_to_0": unmatched_1_to_0,
            "ambiguous_collisions": ambiguous_collisions,
            "covered_listings_count": covered_listings_count,
            "covered_listings_pct": covered_pct,
        },
        "fuzzy_candidates": fuzzy_candidates,
    }

    resolved_report.parent.mkdir(parents=True, exist_ok=True)
    resolved_report.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    logger.info(
        "Crosswalk RENAPSI generado: agencies=%d corporate=%d 1:1=%d N:1=%d 1:0=%d "
        "ambiguous=%d covered=%d/%d (%.4f%%) redacted_emails=%d redacted_phones=%d",
        len(agencies_cls_rows),
        len(empresas_cls_rows),
        matched_1_to_1,
        matched_n_to_1,
        unmatched_1_to_0,
        ambiguous_collisions,
        covered_listings_count,
        total_listings,
        covered_pct,
        redacted_emails,
        redacted_phones,
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Construye clasificaciones ODKN y crosswalk estricto listings ↔ RENAPSI."
    )
    parser.add_argument("--repo-root", type=Path, default=Path("."), help="Raíz del repositorio inmobiliaria-bo")
    parser.add_argument("--listings", type=Path, default=None, help="Ruta opcional a listings.{csv,parquet}")
    parser.add_argument(
        "--empresas", type=Path, default=None, help="Ruta opcional a renapsi_empresas.{parquet,csv}"
    )
    parser.add_argument(
        "--report", type=Path, default=None, help="Ruta opcional a renapsi_reconciliation_report.json"
    )
    parser.add_argument("--odkn-dir", type=Path, default=None, help="Ruta opcional al directorio odkn/")
    parser.add_argument("--max-fuzzy", type=int, default=50, help="Máximo de agencias en fuzzy_candidates")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    build_crosswalk(
        args.repo_root.resolve(),
        listings_path=args.listings.resolve() if args.listings else None,
        empresas_path=args.empresas.resolve() if args.empresas else None,
        report_path=args.report.resolve() if args.report else None,
        odkn_dir=args.odkn_dir.resolve() if args.odkn_dir else None,
        max_fuzzy=args.max_fuzzy,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
