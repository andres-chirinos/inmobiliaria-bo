---
type: Attested Computation
title: "Alquiler Mediano por Departamento y Tipo de Inmueble"
description: "Calcula la mediana, cuartiles (P25, P75) y precio mediano por m² de alquileres vigentes en Bolivia separados por moneda original (BOB y USD)."
tags:
  - alquiler
  - mediana
  - duckdb
  - "TLP:CLEAR"
status: stable
runtime: duckdb
parameters:
  - name: operation
    type: string
    required: false
  - name: currency
    type: string
    required: false
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
sources:
  - id: ds-listings
    resource: "/datasets/listings.md"
    title: "Oferta Inmobiliaria de Bolivia (listings.parquet)"
  - id: rule-fx
    resource: "/rules/moneda_tipo_cambio.md"
    title: "Regla de Moneda y Tipo de Cambio (BOB / USD)"
---

# Computation

```sql
SELECT
    department_code,
    department,
    property_type,
    currency,
    COUNT(*) AS n_listings,
    ROUND(PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY price), 2) AS p25_price,
    ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY price), 2) AS median_price,
    ROUND(PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY price), 2) AS p75_price,
    ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY price_per_m2), 2) AS median_price_per_m2
FROM read_parquet('data/listings.parquet')
WHERE operation = 'alquiler'
  AND price IS NOT NULL
  AND price > 0
  AND department IS NOT NULL
  AND currency IN ('BOB', 'USD')
GROUP BY department_code, department, property_type, currency
HAVING COUNT(*) >= 3
ORDER BY department_code, property_type, currency;
```

Esta consulta respeta la [Regla de Moneda y Tipo de Cambio](../rules/moneda_tipo_cambio.md)[^rule-fx] separando `BOB` y `USD` sobre el catálogo [Oferta Inmobiliaria de Bolivia](../datasets/listings.md).[^ds-listings]

[^ds-listings]: Dataset principal `datasets/listings.md`.
[^rule-fx]: Regla metodológica `rules/moneda_tipo_cambio.md`.
