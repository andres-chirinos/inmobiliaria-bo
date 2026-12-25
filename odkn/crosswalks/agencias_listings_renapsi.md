---
type: Crosswalk
title: "Crosswalk: Agencias de Listings a Empresas Jurídicas RENAPSI"
description: "Correspondencia conservadora estricta (1:1, N:1 y 1:0) entre agencias publicadas en portales inmobiliarios y empresas jurídicas (unipersonal = false) registradas en RENAPSI."
resource: "/crosswalks/agencias_listings_renapsi.csv"
tags:
  - crosswalk
  - xkos
  - renapsi
  - inmobiliaria
  - "TLP:CLEAR"
status: draft
generated:
  by: "agent:inmobiliaria-bo-m2/0.1"
  at: "2026-12-24T23:59:00Z"
sources:
  - id: dp-crosswalk
    resource: "/crosswalks/datapackage.yaml"
    title: "Data Package del crosswalk agencias_listings_renapsi"
  - id: rule-reconciliacion
    resource: "/rules/reconciliacion_agencias_renapsi.md"
    title: "Regla de reconciliación conservadora estricta a RENAPSI"
  - id: cls-agencias
    resource: "/classifications/agencias_listings.md"
    title: "Clasificación de agencias en listings (ag_<12hex>)"
  - id: cls-renapsi
    resource: "/classifications/renapsi_empresas.md"
    title: "Clasificación de empresas jurídicas RENAPSI (NIT)"
x-odkn:
  metadata:
    - path: "/crosswalks/datapackage.yaml"
      sha256: "da1aa05d297ad229d187d1623c64925d6934c6ea03301ce39c3c288e86c0e7c5"
      standard: "datapackage/2.0"
  contracts:
    - path: "/crosswalks/agencias_listings_renapsi.schema.json"
      sha256: "19079f28f71d331c8ce132f5212a64cada5f3653f9f4fa313395fe128a90c96d"
      standard: "tableschema/2.0"
  distributions:
    - path: "/crosswalks/agencias_listings_renapsi.csv"
      sha256: "bfee15fe0c6ae98d7cca504f596d012cebd84f2112c2a75a7a64a920a166a472"
      media_type: "text/csv"
      byte_size: 76649
  lineage:
    - relation: "prov:used"
      path: "/classifications/agencias_listings.md"
      title: "Clasificación origen: agencias en listings"
    - relation: "prov:used"
      path: "/classifications/renapsi_empresas.md"
      title: "Clasificación destino: empresas jurídicas RENAPSI"
    - relation: "prov:wasGeneratedBy"
      ref: "https://github.com/andres-chirinos/inmobiliaria-bo"
      engine: "python"
      job: "extractors.renapsi_crosswalk --repo-root ."
      repository: "https://github.com/andres-chirinos/inmobiliaria-bo"
      title: "Constructor determinístico de crosswalk RENAPSI"
  relations:
    - predicate: "skos:relatedMatch"
      path: "/classifications/renapsi_empresas.md"
    - predicate: "skos:related"
      path: "/rules/reconciliacion_agencias_renapsi.md"
    - predicate: "skos:related"
      path: "/computations/cobertura_renapsi_mercado.md"
---

# Crosswalk: Agencias de Listings a Empresas Jurídicas RENAPSI

Correspondencia direccional entre la clasificación origen [Agencias en Listings](../classifications/agencias_listings.md)[^cls-agencias] (`code = ag_<12hex>`) y la clasificación destino [Empresas Jurídicas RENAPSI](../classifications/renapsi_empresas.md)[^cls-renapsi] (`code = nit` de 9 dígitos), descrita en [`datapackage.yaml`](datapackage.yaml).[^dp-crosswalk]

## Resultados del Corte Inicial (`2026-12-24`)

Bajo el criterio conservador estricto de [Regla de Reconciliación](../rules/reconciliacion_agencias_renapsi.md):[^rule-reconciliacion]

- **Total de agencias distintas (`agency_name` no vacío)**: `1,021` (`2` correos y `1` teléfono redactados, forzados a `1:0`).
- **Vínculos `1:1`**: **`1`** (`BluRealty Bolivia` → NIT `410648021`, `BLUREALTY BOLIVIA S.R.L.`, `11` avisos).
- **Vínculos `N:1`**: `0`.
- **Sin vínculo `1:0` (`target_code` vacío)**: **`1,020`** (`0` colisiones ambiguas).
- **Cobertura sobre `26,767` avisos totales**: **`11` avisos (`0.0411%`)**, preservando `25,977` avisos en `1:0` y `779` avisos `sin_agencia`.

La baja tasa de coincidencia exacta refleja la realidad estructural del mercado: los portales publican nombres de fantasía o franquicias (y 4 portales usan una única marca fija para `6,758` avisos), mientras que RENAPSI registra razones sociales legales (`S.R.L.`) y `871` de sus `967` inscripciones son `unipersonal: true` (excluidas por privacidad). Los candidatos difusos para curación humana (p. ej. `CENTURY 21 Rita Quiroga`, `CENTURY 21 Forza`, `FIRMA PROPIEDADES`) se conservan en `data/renapsi_reconciliation_report.json`.

[^dp-crosswalk]: Descriptor Frictionless `crosswalks/datapackage.yaml`.
[^rule-reconciliacion]: Regla metodológica `rules/reconciliacion_agencias_renapsi.md`.
[^cls-agencias]: Clasificación origen `classifications/agencias_listings.md`.
[^cls-renapsi]: Clasificación destino `classifications/renapsi_empresas.md`.
