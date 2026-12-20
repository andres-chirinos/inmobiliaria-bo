---
type: Dataset
title: Oferta Inmobiliaria de Bolivia (Alquiler, Anticrético y Venta)
description: Base de datos abierta y armonizada de oferta inmobiliaria en Bolivia extraída periódicamente
  vía GitHub Actions desde Century 21, ALFA Inmobiliaria, RE/MAX, InfoCasas, Bien Inmuebles y Elite Group.
resource: https://github.com/andres-chirinos/inmobiliaria-bo
tags:
- inmobiliaria
- alquiler
- anticretico
- vivienda
- precios
- bolivia
- TLP:CLEAR
status: stable
generated:
  by: inmobiliaria-bo-etl/0.1
  at: '2026-12-20T11:32:57Z'
sources:
- id: c21-bo
  resource: https://c21.com.bo/
  title: Century 21 Bolivia — Catálogo público JSON
- id: alfa-bo
  resource: https://alfa.bo/propiedades
  title: ALFA Inmobiliaria Bolivia — Catálogo de propiedades
- id: remax-bo
  resource: https://remax.bo/search
  title: RE/MAX Bolivia — Buscador de propiedades
- id: infocasas-bo
  resource: https://www.infocasas.com.bo/
  title: InfoCasas Bolivia — Portal inmobiliario
- id: bieninmuebles-bo
  resource: https://www.bieninmuebles.com.bo/busqueda-mapa
  title: Bien Inmuebles Bolivia — Mapa de propiedades
- id: elitegroup-bo
  resource: https://elitegroup.com.bo/
  title: Elite Group Bolivia — Red inmobiliaria
- id: contrato-dp
  resource: /datasets/datapackage.yaml
  title: Data Package Frictionless v2.0 de listings y price_history
x-odkn:
  labels:
    pref_label:
      es: Oferta Inmobiliaria de Bolivia (Alquiler, Anticrético y Venta)
      en: Bolivia Real Estate Listings (Rent, Anticrético, and Sale)
    alt_label:
      es:
      - Base de datos de alquileres en Bolivia
      - Precios inmobiliarios Bolivia
      en:
      - Bolivia Housing & Rental Market Dataset
  coverage:
    temporal:
      start: '2026-12-12'
      end: '2026-12-20'
      accrual_periodicity: P1D
    spatial_bbox:
    - -69.64
    - -22.9
    - -57.45
    - -9.67
  metadata:
  - path: /datasets/datapackage.yaml
    sha256: e55a4559a68ee9004fe4a5c804d0bc048db7097c0c19675df6618d157362e544
    standard: datapackage/2.0
    format: yaml
    license: CC-BY-4.0
  contracts:
  - path: /datasets/listings.schema.json
    sha256: 4c0fb36f4f9bc4caf95883e3b0bb368478ebbf24bf841ae256f85d98ecfc398c
    standard: tableschema/2.0
    format: json
    title: Table Schema v2.0 de listings (35 columnas)
  - path: /datasets/price_history.schema.json
    sha256: 79ec35fa8b6e549dd95bcd18ef2393aa586813ff4f76d2888d03e14bb7a1dc9a
    standard: tableschema/2.0
    format: json
    title: Table Schema v2.0 de price_history (12 columnas)
  distributions:
  - ref: https://raw.githubusercontent.com/andres-chirinos/inmobiliaria-bo/main/data/listings.parquet
    sha256: 211566b1c760697ba6b1a1c30c103472ebe611346a03b4e153dbbabdf31bf333
    byte_size: 2176394
    media_type: application/vnd.apache.parquet
    format: parquet
    title: Catálogo consolidado más reciente (Parquet)
  - ref: https://raw.githubusercontent.com/andres-chirinos/inmobiliaria-bo/main/data/listings.csv
    sha256: 50b8a72f6a72d626e3553467bf969220e8b69a7958267fb56a8f742289fa7b9d
    byte_size: 10525699
    media_type: text/csv
    format: csv
    title: Catálogo consolidado más reciente (CSV)
  - ref: https://raw.githubusercontent.com/andres-chirinos/inmobiliaria-bo/main/data/price_history.parquet
    sha256: e65f1c5d8d5e08a4e694eec2c1e25f55c9327bbf860ac0d590c264502390b4af
    byte_size: 1676563
    media_type: application/vnd.apache.parquet
    format: parquet
    title: Serie histórica diaria de precios por inmueble (Parquet)
  lineage:
  - relation: prov:wasDerivedFrom
    ref: https://c21.com.bo/
    title: Century 21 Bolivia
  - relation: prov:wasDerivedFrom
    ref: https://alfa.bo/propiedades
    title: ALFA Inmobiliaria Bolivia
  - relation: prov:wasDerivedFrom
    ref: https://remax.bo/search
    title: RE/MAX Bolivia
  - relation: prov:wasDerivedFrom
    ref: https://www.infocasas.com.bo/
    title: InfoCasas Bolivia
  - relation: prov:wasDerivedFrom
    ref: https://www.bieninmuebles.com.bo/busqueda-mapa
    title: Bien Inmuebles Bolivia
  - relation: prov:wasDerivedFrom
    ref: https://elitegroup.com.bo/
    title: Elite Group Bolivia
  - relation: prov:wasGeneratedBy
    ref: https://github.com/andres-chirinos/inmobiliaria-bo
    engine: python
    job: extractors.run --source all --consolidate --sync-odkn
    repository: https://github.com/andres-chirinos/inmobiliaria-bo
    title: Pipeline modular GitHub Actions (extractors/)
  relations:
  - predicate: dct:spatial
    ref: wd:Q750
  - predicate: skos:related
    path: /concepts/mercado_inmobiliario_bolivia.md
  - predicate: skos:related
    path: /concepts/anticretico.md
---

# Oferta Inmobiliaria de Bolivia (Alquiler, Anticrético y Venta)

Este conjunto de datos consolidado armoniza los avisos públicos vigentes de alquiler, anticrético, venta, alquiler temporal y preventa publicados en seis portales bolivianos: **Century 21 Bolivia**,[^c21-bo] **ALFA Inmobiliaria**,[^alfa-bo] **RE/MAX Bolivia**,[^remax-bo] **InfoCasas Bolivia**,[^infocasas-bo] **Bien Inmuebles**,[^bieninmuebles-bo] y **Elite Group Bolivia**.[^elitegroup-bo]

## Arquitectura Contract-First y Privacidad

- La estructura física de las 35 columnas del catálogo (`listings.parquet` / `listings.csv`) y de las 12 columnas de la serie histórica (`price_history.parquet`) se especifica en [datapackage.yaml](datapackage.yaml),[^contrato-dp] [listings.schema.json](listings.schema.json) y [price_history.schema.json](price_history.schema.json).
- **Sin datos personales (PII):** Los extractores excluyen explícitamente teléfonos, WhatsApp, correos electrónicos y nombres de agentes individuales, conservando únicamente el nombre de la franquicia o inmobiliaria (`agency_name`) para preservar clasificación `TLP:CLEAR`.
- **Reglas analíticas obligatorias:** Antes de agregar precios en `BOB` y `USD` entre distintos portales, consulte [Regla de Moneda y Tipo de Cambio](../rules/moneda_tipo_cambio.md) y la variable [Precio Publicado](../variables/precio_publicado.md).

## Recursos Relacionados

- [Clasificaciones Controladas](../classifications/index.md)
- [Variables Semánticas](../variables/index.md)
- [Conceptos del Mercado Inmobiliario](../concepts/index.md)
- [Cómputo Sancionado: Mediana de Alquiler por Departamento](../computations/alquiler_mediano_departamento.md)

[^c21-bo]: Century 21 Bolivia (`c21.com.bo`).
[^alfa-bo]: ALFA Inmobiliaria Bolivia (`alfa.bo`).
[^remax-bo]: RE/MAX Bolivia (`remax.bo`).
[^infocasas-bo]: InfoCasas Bolivia (`infocasas.com.bo`).
[^bieninmuebles-bo]: Bien Inmuebles Bolivia (`bieninmuebles.com.bo`).
[^elitegroup-bo]: Elite Group Bolivia (`elitegroup.com.bo`).
[^contrato-dp]: Descriptor Frictionless Data Package v2.0 local.
