---
type: Variable
title: "Precio Publicado"
description: "Definición semántica de las columnas monetarias (`price`, `currency`, `price_bob`, `price_usd` y `exchange_rate_source`) en la oferta inmobiliaria de Bolivia."
tags:
  - precios
  - moneda
  - tipo-cambio
  - "TLP:CLEAR"
status: stable
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
sources:
  - id: schema-listings
    resource: "/datasets/listings.schema.json"
    title: "Table Schema v2.0 de listings"
x-odkn:
  labels:
    pref_label:
      es: "Precio publicado del inmueble"
      en: "Published listing price"
  relations:
    - predicate: skos:related
      path: /rules/moneda_tipo_cambio.md
---

# Precio Publicado

Representa el monto ofertado por el inmueble tal como aparece publicado en el portal de origen (`price` + `currency`).[^schema-listings]

- **Alquiler / Alquiler temporal:** Canon periódico (habitualmente mensual en `alquiler`).
- **Anticrético:** Monto total del capital entregado en depósito reembolsable (no es una cuota mensual). Véase [Anticrético](../concepts/anticretico.md).
- **Venta / Preventa:** Precio total de transferencia del inmueble.
- **Tipo de cambio:** Cuando un portal publica un precio convertido (`price_bob` / `price_usd`), `exchange_rate_source` registra el tipo de cambio implícito o explícito empleado por el portal. Véase [Regla de Moneda y Tipo de Cambio](../rules/moneda_tipo_cambio.md).

[^schema-listings]: Contrato físico `datasets/listings.schema.json`.
