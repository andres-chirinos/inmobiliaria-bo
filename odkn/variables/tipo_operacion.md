---
type: Variable
title: "Tipo de Operación"
description: "Modalidad contractual normalizada del aviso inmobiliario vinculada a la clasificación controlada de operaciones."
tags:
  - operaciones
  - alquiler
  - anticretico
  - "TLP:CLEAR"
status: stable
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
sources:
  - id: cls-operaciones
    resource: "/classifications/operaciones.md"
    title: "Clasificación de Tipos de Operación Inmobiliaria"
x-odkn:
  relations:
    - predicate: dct:conformsTo
      path: /classifications/operaciones.md
    - predicate: skos:related
      path: /concepts/anticretico.md
---

# Tipo de Operación

La columna `operation` estandariza las categorías de negocio de cada portal hacia la clasificación controlada [Tipos de Operación Inmobiliaria](../classifications/operaciones.md): `alquiler`, `anticretico`, `venta`, `alquiler_temporal`, `preventa` y `otro`.[^cls-operaciones]

[^cls-operaciones]: Lista controlada `classifications/operaciones.csv`.
