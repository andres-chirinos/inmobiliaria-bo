---
type: Dataset
title: "RENAPSI — Agentes Inmobiliarios Vinculados a Empresas Jurídicas (Sin CI)"
description: "Snapshot tabular (Parquet/CSV) de agentes vinculados actualmente a personas jurídicas RENAPSI (unipersonal = false). Omite completamente números de documento CI/CIE."
resource: "https://github.com/andres-chirinos/inmobiliaria-bo"
tags:
  - renapsi
  - agentes
  - datos-personales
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
    title: "Servicio REST público RENAPSI — Detalle de Empresas"
  - id: dp-renapsi
    resource: "/datasets/renapsi_datapackage.yaml"
    title: "Data Package Frictionless v2.0 del snapshot RENAPSI"
x-odkn:
  labels:
    pref_label:
      es: "Agentes Vinculados RENAPSI (Sin CI)"
      en: "RENAPSI Linked Agents (No National ID)"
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
    - path: "/datasets/renapsi_agentes_vinculados.schema.json"
      sha256: "14e38a9ff6593e269f3fe9b9f2bd47f905a044b01f5eb095df060c4b641300ea"
      standard: "tableschema/2.0"
      format: "json"
      title: "Table Schema v2.0 de renapsi_agentes_vinculados (7 columnas, sin CI)"
  distributions:
    - ref: "https://raw.githubusercontent.com/andres-chirinos/inmobiliaria-bo/main/data/renapsi_agentes_vinculados.parquet"
      sha256: "f812a42deb01ce76f514673b34a82262f8053390b0eaaed16d247f21114231d5"
      byte_size: 6068
      media_type: "application/vnd.apache.parquet"
      format: "parquet"
      title: "Agentes vinculados a empresas jurídicas RENAPSI (Parquet ZSTD)"
    - ref: "https://raw.githubusercontent.com/andres-chirinos/inmobiliaria-bo/main/data/renapsi_agentes_vinculados.csv"
      sha256: "ec888f5addd04ecb2b1d1838772423ecb8b243c055cfabb194b87389fb75d63c"
      byte_size: 21911
      media_type: "text/csv"
      format: "csv"
      title: "Agentes vinculados a empresas jurídicas RENAPSI (CSV UTF-8 sin BOM, LF)"
  lineage:
    - relation: "prov:wasDerivedFrom"
      path: "/datasets/renapsi_empresas.md"
      title: "Empresas Jurídicas RENAPSI"
    - relation: "prov:wasDerivedFrom"
      path: "/services/renapsi_empresas.md"
      title: "API Pública RENAPSI — Detalle de Empresas"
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
      path: "/services/renapsi_agentes.md"
---

# RENAPSI — Agentes Inmobiliarios Vinculados a Empresas Jurídicas (Sin CI)

Relación de agentes inmobiliarios actualmente vinculados a las **96 personas jurídicas** (`unipersonal: false`) obtenidas desde `GET /publico/renapsi/empresas/{id}`.[^svc-renapsi-emp] El esquema de 7 columnas se especifica en [`renapsi_datapackage.yaml`](renapsi_datapackage.yaml) y [`renapsi_agentes_vinculados.schema.json`](renapsi_agentes_vinculados.schema.json).[^dp-renapsi]

## Privacidad y Guardrails

- **Sin número de documento (`CI`/`CIE`)**: el endpoint de detalle empresarial no expone documentos de identidad ni UUID de agentes, y este dataset carece de cualquier columna `ci`.
- **Contiene nombres completos públicos**: la política `.odkn/policy/datasets/renapsi_agentes_vinculados.policy.json` declara `has_personal_data: true` y `allow_external_llm_context: true`. En `odkn catalog export`, el indicador `has_personal_data: true` suprime automáticamente las vistas previas estáticas de CSV (en distribuciones remotas con `ref:`, `odkn catalog export` reporta `previews_omitted_personal_data: 0` porque no se emite ninguna fila de vista previa).
- En el corte inicial del `2026-12-24` se registraron **`148` filas** de vinculación distribuidas en `20` de las `96` empresas jurídicas (`vinculado_desde` entre `2026-12-08` y `2026-12-24`).

Para verificar un agente por número de documento exacto (`CI`/`CIE`), utilice únicamente el servicio separado [Consulta de Agente por Documento](../services/renapsi_agentes.md).

[^svc-renapsi-emp]: Concepto de servicio `services/renapsi_empresas.md`.
[^dp-renapsi]: Descriptor Frictionless `datasets/renapsi_datapackage.yaml`.
