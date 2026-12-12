---
type: Classification
title: Fuentes de Extracción Inmobiliaria
description: Catálogo de los seis portales inmobiliarios bolivianos extraídos automáticamente por GitHub
  Actions.
resource: /classifications/fuentes.csv
tags:
- fuentes
- extractores
- bolivia
- TLP:CLEAR
status: stable
generated:
  by: inmobiliaria-bo-etl/0.1
  at: '2026-12-12T22:20:00Z'
sources:
- id: contrato-cls-dp
  resource: /classifications/datapackage.yaml
  title: Data Package de clasificaciones inmobiliaria-bo
x-odkn:
  metadata:
  - path: /classifications/datapackage.yaml
    sha256: be3e85be0a19c1792c7b9f81266488c5ed40588aefefca40396b39af5ac0822b
    standard: datapackage/2.0
  contracts:
  - path: /classifications/classification.schema.json
    sha256: ddac9112b56659a1e19aa7c91736a05e5f45e76bebaf0eabfd15a59aa48f1000
    standard: tableschema/2.0
  distributions:
  - path: /classifications/fuentes.csv
    sha256: bb1f97215d4922b27641f84e02e36de8b60398be2a39bae8aa8d36109b38958f
    media_type: text/csv
    byte_size: 625
---

# Fuentes de Extracción Inmobiliaria

Registro controlado de los seis portales públicos bolivianos incluidos en el pipeline (`c21`, `alfa`, `remax`, `infocasas`, `bieninmuebles`, `elitegroup`). Todos utilizan extracción ligera HTTP (JSON o HTML SSR) sin navegador headless.[^contrato-cls-dp]

[^contrato-cls-dp]: Paquete Frictionless de clasificaciones controladas.
