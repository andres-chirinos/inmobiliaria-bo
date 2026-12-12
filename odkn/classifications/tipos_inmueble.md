---
type: Classification
title: Tipos de Inmueble
description: Categorías canónicas de inmuebles (departamento, casa, terreno, oficina, local comercial,
  galpón, edificio, quinta, habitación, parqueo).
resource: /classifications/tipos_inmueble.csv
tags:
- inmuebles
- clasificacion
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
  - path: /classifications/tipos_inmueble.csv
    sha256: 0ecd8703c31e91b9ec7b7600541ca40efafe91c761e4ab7243a884ec8e3afd0c
    media_type: text/csv
    byte_size: 941
---

# Tipos de Inmueble

Lista controlada que armoniza subtipos propios de cada portal (como `Garzonier`, `Monoambiente`, `Penthouse`, `Casa en Condominio`, `Lote/Terreno`) preservando el valor original en `property_subtype_raw`.[^contrato-cls-dp]

[^contrato-cls-dp]: Paquete Frictionless de clasificaciones controladas.
