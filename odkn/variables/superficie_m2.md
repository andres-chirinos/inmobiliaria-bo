---
type: Variable
title: "Superficie en Metros Cuadrados"
description: "Semántica de `area_built_m2`, `area_land_m2`, `area_m2` y `price_per_m2`."
tags:
  - superficie
  - vivienda
  - "TLP:CLEAR"
status: stable
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
sources:
  - id: schema-listings
    resource: "/datasets/listings.schema.json"
    title: "Table Schema v2.0 de listings"
---

# Superficie en Metros Cuadrados

El esquema distingue superficie construida (`area_built_m2`) y superficie de terreno (`area_land_m2`), derivando `area_m2` de manera determinística:[^schema-listings]

- Para `terreno` y `quinta`: prioriza `area_land_m2` y recurre a `area_built_m2` si falta.
- Para el resto de inmuebles (`departamento`, `casa`, `oficina`, `local_comercial`, etc.): prioriza `area_built_m2` y recurre a `area_land_m2` cuando el portal publica una única superficie agregada.
- `price_per_m2` se calcula únicamente cuando `price > 0` y `area_m2 >= 5`.

[^schema-listings]: Contrato físico `datasets/listings.schema.json`.
