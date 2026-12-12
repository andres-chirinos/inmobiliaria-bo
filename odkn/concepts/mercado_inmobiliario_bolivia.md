---
type: Concept
title: "Mercado Inmobiliario de Bolivia"
description: "Panorama estructural de la oferta inmobiliaria digital en Bolivia, su concentración metropolitana y la coexistencia de precios en bolivianos (BOB) y dólares (USD)."
tags:
  - mercado-inmobiliario
  - bolivia
  - "TLP:CLEAR"
status: stable
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Mercado Inmobiliario de Bolivia"
      en: "Bolivia Real Estate Market"
  relations:
    - predicate: dct:spatial
      ref: wd:Q750
    - predicate: skos:narrower
      path: /concepts/anticretico.md
---

# Mercado Inmobiliario de Bolivia

La oferta inmobiliaria digital en Bolivia se concentra principalmente en el eje troncal (Santa Cruz, La Paz y Cochabamba), con presencia creciente de redes franquiciadas (Century 21, RE/MAX, ALFA Inmobiliaria) y portales clasificados (InfoCasas, Bien Inmuebles, Elite Group).

Una propiedad puede aparecer publicada simultáneamente en más de un portal (p. ej., una oficina RE/MAX que también publica en InfoCasas). La clave primaria `listing_uid` deduplica de manera exacta dentro de cada fuente (`<source>:<source_id>`), mientras que la deduplicación inter-portal se deja al nivel analítico para preservar el linaje completo por fuente.
