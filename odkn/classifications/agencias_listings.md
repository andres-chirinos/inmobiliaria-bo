---
type: Classification
title: Agencias y Publicadores en Listings Inmobiliarios
description: Clasificación controlada de los nombres distintos de agencia (agency_name) observados en
  data/listings.csv, con códigos hash determinísticos ag_<12hex> y redacción de correos/teléfonos.
resource: /classifications/agencias_listings.csv
tags:
- inmobiliaria
- agencias
- clasificacion
- privacidad
- TLP:CLEAR
status: draft
generated:
  by: inmobiliaria-bo-etl/0.1
  at: '2026-12-27T10:10:00Z'
sources:
- id: cls-renapsi-dp
  resource: /classifications/renapsi_datapackage.yaml
  title: Data Package de clasificaciones de reconciliación RENAPSI
- id: ds-listings
  resource: /datasets/listings.md
  title: Oferta Inmobiliaria de Bolivia (listings)
x-odkn:
  metadata:
  - path: /classifications/renapsi_datapackage.yaml
    sha256: 5db43cd5239a6643b845468e42896c1d32fe0300a8fa2d686cfc2445fba34dfa
    standard: datapackage/2.0
  contracts:
  - path: /classifications/classification.schema.json
    sha256: ddac9112b56659a1e19aa7c91736a05e5f45e76bebaf0eabfd15a59aa48f1000
    standard: tableschema/2.0
  distributions:
  - path: /classifications/agencias_listings.csv
    sha256: d4b8917e56021009745a32eeb2a88c81e027006a57c202fc455f2622113c6af8
    media_type: text/csv
    byte_size: 52345
  lineage:
  - relation: prov:wasDerivedFrom
    path: /datasets/listings.md
    title: Oferta Inmobiliaria de Bolivia (listings.csv)
  relations:
  - predicate: dct:spatial
    ref: wd:Q750
  - predicate: skos:related
    path: /crosswalks/agencias_listings_renapsi.md
---

# Agencias y Publicadores en Listings Inmobiliarios

Lista controlada derivada de los valores distintos no vacíos de `agency_name` en [Oferta Inmobiliaria de Bolivia](../datasets/listings.md),[^ds-listings] empaquetada según [`renapsi_datapackage.yaml`](renapsi_datapackage.yaml).[^cls-renapsi-dp]

## Construcción Determinística y Redacción de PII

- **Código (`code`)**: `ag_<12hex>` calculado como los primeros 12 caracteres hexadecimales en minúscula de `SHA-256(trim(agency_name))`. Es ASCII, único, estable y libre de prefijos de fórmula o PII.
- **Redacción preventiva (`notes = "pii_redacted"`)**: en `infocasas`, el campo `owner.name` (cuando `owner.type == "inmobiliaria"`) filtró **2 correos electrónicos** y **1 teléfono**. Sus etiquetas se reemplazaron por `[redacted email]` y `[redacted phone]`, y el crosswalk los mantiene estrictamente en `1:0`.
- **Advertencia sobre nombres de agentes individuales**: `infocasas` también incluye nombres de asesores individuales y concatenaciones agente–franquicia (p. ej. `Nombre - Century21 Oficina`). Estas entradas se documentan en [Regla de Reconciliación](../rules/reconciliacion_agencias_renapsi.md) y no se fuerzan a un NIT corporativo.
- **Neutralización de seguridad**: se eliminan caracteres invisibles/BiDi/BOM y comentarios HTML, y se neutralizan celdas con prefijo de fórmula (`=`, `+`, `@`, `\t`, `\r`, `-` no numérico).
- Corte `2026-12-24`: **`1,021` agencias distintas** (`779` avisos de `infocasas` tienen `agency_name` vacío y se tratan como `sin_agencia` en el cómputo DuckDB).

[^cls-renapsi-dp]: Descriptor Frictionless `classifications/renapsi_datapackage.yaml`.
[^ds-listings]: Dataset fuente `datasets/listings.md`.
