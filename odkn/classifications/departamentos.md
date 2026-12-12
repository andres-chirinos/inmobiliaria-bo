---
type: Classification
title: Departamentos de Bolivia (INE DPA)
description: Clasificación territorial controlada de los 9 departamentos de Bolivia con código DPA de
  dos dígitos.
resource: /classifications/departamentos.csv
tags:
- bolivia
- dpa
- territorio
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
  - path: /classifications/departamentos.csv
    sha256: 6c6b39987e85fbe782d588ad631f8ab7fa1f27b56f83f72f405f10529607dde5
    media_type: text/csv
    byte_size: 602
  relations:
  - predicate: dct:spatial
    ref: wd:Q750
---

# Departamentos de Bolivia (INE DPA)

Lista controlada de códigos departamentales (`01` a `09`) del Instituto Nacional de Estadística (INE) utilizada por el campo `department_code` en [Oferta Inmobiliaria de Bolivia](../datasets/listings.md).[^contrato-cls-dp]

[^contrato-cls-dp]: Paquete Frictionless de clasificaciones controladas.
