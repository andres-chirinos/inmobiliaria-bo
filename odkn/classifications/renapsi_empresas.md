---
type: Classification
title: "Empresas Jurídicas RENAPSI (NIT Corporativo)"
description: "Clasificación controlada de personas jurídicas (unipersonal = false) registradas en RENAPSI, indexadas por NIT numérico de 9 dígitos."
resource: "/classifications/renapsi_empresas.csv"
tags:
  - renapsi
  - seprec
  - empresas
  - clasificacion
  - "TLP:CLEAR"
status: draft
generated:
  by: "agent:inmobiliaria-bo-m2/0.1"
  at: "2026-12-24T23:59:00Z"
sources:
  - id: cls-renapsi-dp
    resource: "/classifications/renapsi_datapackage.yaml"
    title: "Data Package de clasificaciones de reconciliación RENAPSI"
  - id: ds-renapsi-emp
    resource: "/datasets/renapsi_empresas.md"
    title: "Snapshot corporativo RENAPSI (unipersonal = false)"
x-odkn:
  metadata:
    - path: "/classifications/renapsi_datapackage.yaml"
      sha256: "5db43cd5239a6643b845468e42896c1d32fe0300a8fa2d686cfc2445fba34dfa"
      standard: "datapackage/2.0"
  contracts:
    - path: "/classifications/classification.schema.json"
      sha256: "ddac9112b56659a1e19aa7c91736a05e5f45e76bebaf0eabfd15a59aa48f1000"
      standard: "tableschema/2.0"
  distributions:
    - path: "/classifications/renapsi_empresas.csv"
      sha256: "fec0b1a1c8137e2dfb7675db3d26c77157e15ca01ca3a797a19b7c0c5780b4a2"
      media_type: "text/csv"
      byte_size: 5436
  lineage:
    - relation: "prov:wasDerivedFrom"
      path: "/datasets/renapsi_empresas.md"
      title: "Empresas Jurídicas RENAPSI"
  relations:
    - predicate: "dct:spatial"
      ref: "wd:Q750"
    - predicate: "skos:related"
      path: "/crosswalks/agencias_listings_renapsi.md"
---

# Empresas Jurídicas RENAPSI (NIT Corporativo)

Vocabulario controlado de empresas inmobiliarias con personería jurídica (`unipersonal = false`) extraídas del [snapshot corporativo RENAPSI](../datasets/renapsi_empresas.md)[^ds-renapsi-emp] y validadas con [`renapsi_datapackage.yaml`](renapsi_datapackage.yaml).[^cls-renapsi-dp]

## Alcance

- **Código (`code`)**: NIT numérico de persona jurídica (9 dígitos en las `96` filas del corte `2026-12-24`).
- **Etiqueta (`label`)**: `razon_social` saneada contra caracteres invisibles/BiDi/BOM y prefijos de fórmula.
- **Notas (`notes`)**: estado de vigencia (`vigente` o `vencido`).
- **Exclusión por privacidad**: los `871` registros `unipersonal: true` del padrón en vivo no forman parte de esta clasificación `TLP:CLEAR`.

[^cls-renapsi-dp]: Descriptor Frictionless `classifications/renapsi_datapackage.yaml`.
[^ds-renapsi-emp]: Dataset fuente `datasets/renapsi_empresas.md`.
