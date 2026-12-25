---
type: Dataset
title: "RENAPSI — Empresas Jurídicas Registradas (Snapshot Corporativo)"
description: "Snapshot tabular materializado (Parquet/CSV) de personas jurídicas (unipersonal = false) registradas en el Padrón Público RENAPSI, excluyendo registros unipersonales por privacidad."
resource: "https://github.com/andres-chirinos/inmobiliaria-bo"
tags:
  - renapsi
  - empresas
  - seprec
  - inmobiliaria
  - snapshot
  - "TLP:CLEAR"
status: draft
generated:
  by: "agent:inmobiliaria-bo-m2/0.1"
  at: "2026-12-24T23:59:00Z"
sources:
  - id: svc-renapsi-emp
    resource: "/services/renapsi_empresas.md"
    title: "Servicio REST público RENAPSI — Empresas"
  - id: dp-renapsi
    resource: "/datasets/renapsi_datapackage.yaml"
    title: "Data Package Frictionless v2.0 del snapshot RENAPSI"
x-odkn:
  labels:
    pref_label:
      es: "Empresas Jurídicas RENAPSI (Snapshot)"
      en: "RENAPSI Corporate Entities (Snapshot)"
  coverage:
    temporal:
      start: "2026-12-24"
      end: "2026-12-24"
      accrual_periodicity: "P7D"
    spatial_bbox:
      - -69.64
      - -22.9
      - -57.45
      - -9.67
  metadata:
    - path: "/datasets/renapsi_datapackage.yaml"
      sha256: "132fb2182191117f29c611101f043fc801a96f332249f3574de1e00884ff8aa8"
      standard: "datapackage/2.0"
      format: "yaml"
      license: "CC-BY-4.0"
  contracts:
    - path: "/datasets/renapsi_empresas.schema.json"
      sha256: "19e7d8b2bcdeaac186199a518cd409b8300710824dbaaf35e567bb090f5eb21d"
      standard: "tableschema/2.0"
      format: "json"
      title: "Table Schema v2.0 de renapsi_empresas (10 columnas)"
  distributions:
    - ref: "https://raw.githubusercontent.com/andres-chirinos/inmobiliaria-bo/main/data/renapsi_empresas.parquet"
      sha256: "b1e212f5ec7c7d108a20c50c8e7ba795b48486b7f05b8afa8878b05836daa9e8"
      byte_size: 7035
      media_type: "application/vnd.apache.parquet"
      format: "parquet"
      title: "Snapshot corporativo RENAPSI (Parquet ZSTD)"
    - ref: "https://raw.githubusercontent.com/andres-chirinos/inmobiliaria-bo/main/data/renapsi_empresas.csv"
      sha256: "631941e6e5abdb7dd4c1dd72c478152a01e6cef86927684488144d49c7e5ee14"
      byte_size: 12892
      media_type: "text/csv"
      format: "csv"
      title: "Snapshot corporativo RENAPSI (CSV UTF-8 sin BOM, LF)"
  lineage:
    - relation: "prov:wasDerivedFrom"
      path: "/services/renapsi_empresas.md"
      title: "API Pública RENAPSI — Empresas"
    - relation: "prov:wasGeneratedBy"
      ref: "https://github.com/andres-chirinos/inmobiliaria-bo"
      engine: "python"
      job: "extractors.renapsi --mode wildcard"
      repository: "https://github.com/andres-chirinos/inmobiliaria-bo"
      title: "Extractor paginado cortés RENAPSI (extractors/renapsi.py)"
  relations:
    - predicate: "dct:spatial"
      ref: "wd:Q750"
    - predicate: "skos:related"
      path: "/classifications/renapsi_empresas.md"
    - predicate: "skos:related"
      path: "/crosswalks/agencias_listings_renapsi.md"
---

# RENAPSI — Empresas Jurídicas Registradas (Snapshot Corporativo)

Instantánea tabular materializada a partir del servicio en vivo [RENAPSI — Padrón de Empresas](../services/renapsi_empresas.md),[^svc-renapsi-emp] descrita bajo contrato Frictionless v2.0 en [`renapsi_datapackage.yaml`](renapsi_datapackage.yaml) y [`renapsi_empresas.schema.json`](renapsi_empresas.schema.json).[^dp-renapsi]

## Alcance y Protección de Privacidad (`unipersonal: false`)

- En el corte inicial del `2026-12-24`, el endpoint `/publico/renapsi/empresas` reportó **`967` registros totales** (universo verificado con `unique_ids_match_total: true`).
- Este snapshot público conserva **únicamente las `96` personas jurídicas (`unipersonal: false`)**, todas con NIT numérico de **9 dígitos**, estado `vigente: true` y `fecha_vigencia: 2027-12-31`, y `details_fetched: 96` (`details_failed: 0`).
- Los **`871` registros `unipersonal: true`** fueron **excluidos en memoria antes de persistir o consultar detalle**, porque exponen nombres de personas naturales y NITs de longitud de cédula de identidad (histograma agregado de longitudes: `6:1, 7:704, 8:81, 9:5, 10:75, 11:5`).
- Gracias a esta exclusión, este dataset mantiene `has_personal_data: false` y `allow_external_llm_context: true` bajo `TLP:CLEAR`.

## Distribuciones

Las distribuciones Parquet/CSV residen en `data/` de este repositorio y se referencian por URL remota (`raw.githubusercontent.com`) con `sha256` y `byte_size` verificados para compatibilidad con el `sparse-checkout` de `subpath: odkn` en `datos-bo`.

[^svc-renapsi-emp]: Concepto de servicio `services/renapsi_empresas.md`.
[^dp-renapsi]: Descriptor Frictionless `datasets/renapsi_datapackage.yaml`.
