---
type: Variable
title: "Departamento"
description: "División político-administrativa departamental de Bolivia codificada según el catálogo DPA del INE."
tags:
  - territorio
  - dpa
  - bolivia
  - "TLP:CLEAR"
status: stable
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
sources:
  - id: cls-departamentos
    resource: "/classifications/departamentos.md"
    title: "Clasificación de Departamentos de Bolivia (INE DPA)"
x-odkn:
  relations:
    - predicate: dct:conformsTo
      path: /classifications/departamentos.md
    - predicate: dct:spatial
      ref: wd:Q750
---

# Departamento

Armoniza las columnas `department_code` (`01` a `09`) y `department` contra la clasificación oficial [Departamentos de Bolivia (INE DPA)](../classifications/departamentos.md), resolviendo además municipios metropolitanos comunes (como El Alto, Quillacollo, Sacaba, Montero o Urubó) hacia su departamento correspondiente.[^cls-departamentos]

[^cls-departamentos]: Lista controlada `classifications/departamentos.csv`.
