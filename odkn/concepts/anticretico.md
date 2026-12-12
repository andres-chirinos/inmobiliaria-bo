---
type: Concept
title: "Anticrético"
description: "Modalidad contractual real propia de Bolivia (Código Civil, art. 1429) mediante la cual el inquilino entrega un capital reembolsable al propietario a cambio del uso del inmueble sin canon mensual."
tags:
  - anticretico
  - bolivia
  - vivienda
  - "TLP:CLEAR"
status: stable
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
x-odkn:
  labels:
    pref_label:
      es: "Anticrético"
      en: "Anticresis (Bolivian lump-sum housing deposit contract)"
    alt_label:
      es:
        - "Anticresis"
        - "Contrato en anticrético"
      en:
        - "Anticretico"
  relations:
    - predicate: skos:related
      path: /concepts/mercado_inmobiliario_bolivia.md
    - predicate: dct:spatial
      ref: wd:Q750
---

# Anticrético

En Bolivia, el **anticrético** (anticresis regulada por el Código Civil) es una alternativa extendida al alquiler mensual: el ocupante entrega una suma global (usualmente expresada en `USD` o `BOB`) al propietario por un plazo pactado (típicamente 1 a 2 años) y recupera el 100% del capital al restituir el inmueble.

## Implicación Analítica

Los montos con `operation = 'anticretico'` **no son comparables** directamente con los cánones mensuales de `operation = 'alquiler'` ni con los precios de propiedad de `operation = 'venta'`. Deben analizarse en una cohorte separada o convertirse explícitamente a costo de oportunidad mensual usando una tasa de descuento documentada.
