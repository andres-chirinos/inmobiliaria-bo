---
type: Classification
title: Tipos de Operación Inmobiliaria
description: 'Vocabulario controlado de modalidades de transacción inmobiliaria en Bolivia: alquiler,
  anticrético, venta, alquiler temporal y preventa.'
resource: /classifications/operaciones.csv
tags:
- operaciones
- alquiler
- anticretico
- venta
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
  - path: /classifications/operaciones.csv
    sha256: 2a578220da4b51d2c771bcf14a5833b6cc96a64861d3a628ca4082bed3cd4ab5
    media_type: text/csv
    byte_size: 537
---

# Tipos de Operación Inmobiliaria

Vocabulario controlado que unifica las etiquetas heterogéneas de los portales bolivianos (`renta`, `alquilar`, `arriendo`, `anticrético`, `pre-venta`, `venta`) hacia códigos canónicos consumidos por [Tipo de Operación](../variables/tipo_operacion.md).[^contrato-cls-dp]

[^contrato-cls-dp]: Paquete Frictionless de clasificaciones controladas.
