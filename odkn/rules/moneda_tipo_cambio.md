---
type: Rule
title: "Moneda y Tipo de Cambio (BOB / USD)"
description: "Regla metodológica para evitar sesgos al comparar o agregar precios publicados en BOB y USD entre portales con distintos tipos de cambio implícitos."
tags:
  - moneda
  - tipo-cambio
  - calidad-datos
  - "TLP:CLEAR"
status: stable
generated:
  by: "inmobiliaria-bo-etl/0.1"
  at: "2026-12-12T22:20:00Z"
x-odkn:
  relations:
    - predicate: skos:related
      path: /variables/precio_publicado.md
    - predicate: skos:related
      path: /datasets/listings.md
---

# Regla de Moneda y Tipo de Cambio (BOB / USD)

En Bolivia coexisten publicaciones en bolivianos (`BOB`) y dólares (`USD`), y los distintos portales aplican tipos de cambio heterogéneos para sus conversiones visuales:

- Algunos portales convierten internamente al tipo de cambio oficial (~6.96 BOB/USD, p. ej. `c21`).
- Otros portales publican un tipo de cambio de mercado/paralelo explícito (`exchange_rate_source`, p. ej. ~11.91 BOB/USD en `remax`).
- Otros publican únicamente el monto en la moneda original (`currency = 'BOB'` o `'USD'`).

## Regla de Uso

1. **Nunca promedie `price` sin agrupar por `currency`.**
2. **Para series de alquileres en bolivianos**, filtre `currency = 'BOB'` o aplique explícitamente una tasa de conversión única y documentada al conjunto en `USD` (evitando mezclar `price_bob` convertidos a 6.96 con `price_bob` convertidos a ~11.91).
3. Inspeccione siempre `exchange_rate_source` cuando utilice columnas convertidas (`price_bob` o `price_usd`).
