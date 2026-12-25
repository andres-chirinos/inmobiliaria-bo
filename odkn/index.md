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
    xkos: "http://rdf-vocabulary.ddialliance.org/xkos#"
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

Paquete de conocimiento y datos abiertos estructurado según **OKF v0.3** y **ODKN v0.3/v0.4** (`github.com/andres-chirinos/odkn`). Reúne avisos públicos de alquiler, anticrético, venta, alquiler temporal y preventa en los nueve departamentos de Bolivia, actualizados automáticamente mediante extractores ligeros en GitHub Actions, junto con la capa híbrida (`data-service` + snapshot corporativo) del Padrón Público **RENAPSI**.

## Contenidos del Bundle

* [Servicios (`data-service`)](services/index.md) - Endpoints REST públicos en vivo del Padrón RENAPSI (empresas y consulta puntual de agentes por CI/CIE) con contrato OpenAPI 3.1.0.
* [Datasets](datasets/index.md) - Catálogo consolidado (`listings`), historial longitudinal (`price_history`) y snapshots corporativos RENAPSI (`renapsi_empresas`, `renapsi_agentes_vinculados`).
* [Clasificaciones](classifications/index.md) - Vocabularios controlados de departamentos (INE DPA), operaciones, tipos de inmueble, fuentes, agencias de portales y empresas jurídicas RENAPSI.
* [Crosswalks](crosswalks/index.md) - Correspondencia conservadora estricta (`1:1`, `N:1`, `1:0`) entre agencias publicadas en portales y empresas jurídicas RENAPSI.
* [Variables](variables/index.md) - Definiciones semánticas Contract-First de las variables clave del mercado inmobiliario e índice de esquemas.
* [Conceptos](concepts/index.md) - Glosario semántico del mercado inmobiliario boliviano (incluyendo anticrético).
* [Reglas Analíticas](rules/index.md) - Reglas metodológicas sobre monedas (BOB/USD), tipo de cambio y reconciliación conservadora con RENAPSI.
* [Cómputos Sancionados](computations/index.md) - Consultas DuckDB reproducibles para medianas de alquiler y cobertura formal RENAPSI del mercado.

## Registro de Curación

* [Bitácora del Bundle](log.md) - Registro cronológico de extracciones y cambios del paquete ODKN.
