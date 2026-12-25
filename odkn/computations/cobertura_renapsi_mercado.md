---
type: Attested Computation
title: "Cobertura Formal RENAPSI del Mercado Inmobiliario"
description: "Consulta DuckDB reproducible (all_varchar=true) que cruza listings.parquet contra el crosswalk estricto a empresas jurídicas RENAPSI, preservando filas 1:0 y avisos sin_agencia."
tags:
  - renapsi
  - cobertura
  - crosswalk
  - duckdb
  - "TLP:CLEAR"
status: draft
runtime: duckdb
generated:
  by: "agent:inmobiliaria-bo-m2/0.1"
  at: "2026-12-24T23:59:00Z"
sources:
  - id: ds-listings
    resource: "/datasets/listings.md"
    title: "Oferta Inmobiliaria de Bolivia (listings.parquet)"
  - id: ds-renapsi-emp
    resource: "/datasets/renapsi_empresas.md"
    title: "Empresas Jurídicas RENAPSI (renapsi_empresas.parquet)"
  - id: cw-renapsi
    resource: "/crosswalks/agencias_listings_renapsi.md"
    title: "Crosswalk agencias_listings_renapsi.csv"
  - id: rule-reconciliacion
    resource: "/rules/reconciliacion_agencias_renapsi.md"
    title: "Regla de reconciliación conservadora estricta a RENAPSI"
---

# Computation

```sql
WITH listings_base AS (
    SELECT
        source,
        CASE
            WHEN NULLIF(TRIM(COALESCE(agency_name, '')), '') IS NULL THEN NULL
            ELSE 'ag_' || SUBSTR(LOWER(SHA256(TRIM(agency_name))), 1, 12)
        END AS agency_code
    FROM read_parquet('data/listings.parquet')
),
joined AS (
    SELECT
        l.source,
        l.agency_code,
        CASE
            WHEN l.agency_code IS NULL THEN 'sin_agencia'
            WHEN c.cardinality IN ('1:1', 'N:1') AND e.nit IS NOT NULL THEN 'registrada_renapsi'
            ELSE 'no_registrada_1_0'
        END AS match_status
    FROM listings_base l
    LEFT JOIN read_csv('odkn/classifications/agencias_listings.csv', header=true, all_varchar=true) a
        ON l.agency_code = a.code
    LEFT JOIN read_csv('odkn/crosswalks/agencias_listings_renapsi.csv', header=true, all_varchar=true) c
        ON l.agency_code = c.source_code
    LEFT JOIN read_parquet('data/renapsi_empresas.parquet') e
        ON c.target_code = CAST(e.nit AS VARCHAR)
       AND e.unipersonal = false
)
SELECT
    source,
    match_status,
    COUNT(*) AS n_listings,
    COUNT(DISTINCT agency_code) AS n_distinct_agencies,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY source), 4) AS pct_of_source,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 4) AS pct_of_total
FROM joined
GROUP BY source, match_status
ORDER BY source, match_status;
```

Esta consulta ejecuta un `LEFT JOIN` estricto desde [Oferta Inmobiliaria de Bolivia](../datasets/listings.md)[^ds-listings] hacia [Crosswalk Agencias–RENAPSI](../crosswalks/agencias_listings_renapsi.md)[^cw-renapsi] y [Empresas Jurídicas RENAPSI](../datasets/renapsi_empresas.md),[^ds-renapsi-emp] respetando la [Regla de Reconciliación](../rules/reconciliacion_agencias_renapsi.md).[^rule-reconciliacion]

- **Lectura segura de códigos**: los CSV de clasificación y crosswalk se leen con `all_varchar=true` y `e.nit` se convierte explícitamente a `VARCHAR`, evitando pérdida de ceros a la izquierda o errores de inferencia de tipos.
- **Sin descartes silenciosos**: las agencias no vinculadas permanecen como `no_registrada_1_0` y los avisos con `agency_name` vacío como `sin_agencia`.
- **Clave hash sin PII**: el enlace usa `ag_<12hex>` (`SHA-256(TRIM(agency_name))[:12]`), manteniendo concordancia exacta incluso para las filas redactadas por PII en `agencias_listings.csv`.

[^ds-listings]: Dataset principal `datasets/listings.md`.
[^ds-renapsi-emp]: Dataset corporativo `datasets/renapsi_empresas.md`.
[^cw-renapsi]: Crosswalk conservador `crosswalks/agencias_listings_renapsi.md`.
[^rule-reconciliacion]: Regla metodológica `rules/reconciliacion_agencias_renapsi.md`.
