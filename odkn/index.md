---
okf_version: "0.3"
title: "Mercado Inmobiliario de Bolivia (Alquiler, Anticrético y Venta)"
description: "Base de datos abierta y armonizada de oferta inmobiliaria en Bolivia extraída periódicamente vía GitHub Actions desde Century 21, ALFA Inmobiliaria, RE/MAX, InfoCasas, Bien Inmuebles y Elite Group bajo el estándar ODKN v0.3/v0.4."
license: "CC-BY-4.0"
x-odkn:
  did: "did:web:datos.bo:inmobiliaria-bo"
  base_uri: "https://datos.bo/bundles/inmobiliaria-bo/"
  tlp_ceiling: "TLP:CLEAR"
  trust_policy: "gradual"
  prefixes:
    inmo: "https://datos.bo/bundles/inmobiliaria-bo/"
    dct: "http://purl.org/dc/terms/"
    dcat: "http://www.w3.org/ns/dcat#"
    skos: "http://www.w3.org/2004/02/skos/core#"
    prov: "http://www.w3.org/ns/prov#"
    wd: "https://www.wikidata.org/wiki/"
    schema: "https://schema.org/"
  type_map:
    Classification: data
    Crosswalk: data
    Variable: generic
    Rule: generic
---

# Mercado Inmobiliario de Bolivia (Alquiler, Anticrético y Venta)

Paquete de conocimiento y datos abiertos estructurado según **OKF v0.3** y **ODKN v0.3/v0.4** (`github.com/andres-chirinos/odkn`). Reúne avisos públicos de alquiler, anticrético, venta, alquiler temporal y preventa en los nueve departamentos de Bolivia, actualizados automáticamente mediante extractores ligeros en GitHub Actions.

## Contenidos del Bundle

* [Datasets](datasets/index.md) - Catálogo consolidado (`listings`) e historial longitudinal de precios (`price_history`).
* [Clasificaciones](classifications/index.md) - Vocabularios controlados de departamentos (INE DPA), operaciones, tipos de inmueble y fuentes.
* [Variables](variables/index.md) - Definiciones semánticas Contract-First de las variables clave del mercado inmobiliario.
* [Conceptos](concepts/index.md) - Glosario semántico del mercado inmobiliario boliviano (incluyendo anticrético).
* [Reglas Analíticas](rules/index.md) - Reglas metodológicas sobre monedas (BOB/USD), tipo de cambio y deduplicación entre portales.
* [Cómputos Sancionados](computations/index.md) - Consultas DuckDB reproducibles para calcular medianas de alquiler y precio por metro cuadrado.

## Registro de Curación

* [Bitácora del Bundle](log.md) - Registro cronológico de extracciones y cambios del paquete ODKN.
