---
type: Rule
title: "Reconciliación Conservadora Estricta: Agencias de Listings a RENAPSI"
description: "Regla metodológica para cruzar nombres de agencias en portales inmobiliarios contra personas jurídicas RENAPSI (unipersonal = false), preservando 1:0, redactando PII y documentando límites de cobertura."
tags:
  - renapsi
  - crosswalk
  - reconciliacion
  - privacidad
  - seprec
  - "TLP:CLEAR"
status: draft
generated:
  by: "agent:inmobiliaria-bo-m2/0.1"
  at: "2026-12-24T23:59:00Z"
sources:
  - id: svc-renapsi-emp
    resource: "/services/renapsi_empresas.md"
    title: "Servicio REST público RENAPSI — Empresas"
  - id: seprec-portal
    resource: "https://www.seprec.gob.bo/"
    title: "Servicio Plurinacional de Registro de Comercio (SEPREC)"
  - id: ds-listings
    resource: "/datasets/listings.md"
    title: "Oferta Inmobiliaria de Bolivia (listings)"
x-odkn:
  relations:
    - predicate: "skos:related"
      path: "/crosswalks/agencias_listings_renapsi.md"
    - predicate: "skos:related"
      path: "/classifications/agencias_listings.md"
    - predicate: "skos:related"
      path: "/classifications/renapsi_empresas.md"
    - predicate: "skos:related"
      path: "/computations/cobertura_renapsi_mercado.md"
---

# Reconciliación Conservadora Estricta: Agencias de Listings a RENAPSI

Esta regla define el criterio determinístico implementado en `extractors/renapsi_crosswalk.py` para vincular nombres comerciales publicados en portales inmobiliarios ([`listings`](../datasets/listings.md))[^ds-listings] con razones sociales de personas jurídicas registradas en [RENAPSI](../services/renapsi_empresas.md).[^svc-renapsi-emp]

## 1. Algoritmo de Normalización y Emparejamiento Estricto

Solo se emite un vínculo positivo (`1:1` o `N:1`) cuando la **clave normalizada** de la agencia coincide de forma exacta e **unívoca** con un único NIT corporativo:

1. **Sanitización IPI y redacción PII**: se eliminan caracteres invisibles/BiDi/BOM y comentarios HTML. Si `agency_name` contiene un correo electrónico o consiste únicamente en un teléfono (`>= 7` dígitos), se redacta la etiqueta a `[redacted email]` o `[redacted phone]`, se marca `notes = "pii_redacted"` y se fuerza `cardinality = "1:0"`.
2. **Normalización de clave de comparación** (sin alterar la etiqueta visible):
   - Descomposición Unicode NFKD y eliminación de diacríticos (`ø` → `o`).
   - Minúsculas, sustitución de comillas/apóstrofos (`´`, `’`, `‘`, `¨`, `“`, `”`, `"`, `'`) y puntuación `[.,;:()/\-&]+` por espacio.
   - Colapso de espacios y retiro iterativo de sufijos societarios **únicamente al final** (`sociedad de responsabilidad limitada`, `sociedad anonima`, `empresa unipersonal`, `s r l`, `srl`, `s a`, `sa`, `ltda`, `limitada`).
3. **Exclusión de marcadores genéricos**: cadenas genéricas como `"inmobiliaria"`, `"bienes raices"`, `"corporacion"`, `"propiedades"`, `"sin agencia"`, `"particular"` o `"independiente"` nunca se emparejan (`1:0`).
4. **Asignación de cardinalidad**:
   - `1:1`: una sola agencia `ag_<12hex>` coincide con un único NIT corporativo.
   - `N:1`: dos o más variantes `ag_<12hex>` (p. ej. diferencias de mayúsculas/acentos) coinciden con el mismo único NIT corporativo.
   - `1:0` (`target_code = ""`): sin coincidencia exacta, colisión ambigua (`> 1` NITs), marcador genérico o entrada redactada por PII. **Nunca se descartan agencias no registradas.**

## 2. Política de Exclusión de Empresas Unipersonales (`unipersonal: true`)

En el padrón vivo `/publico/renapsi/empresas`, `871` de `967` registros (`90.1%`) tienen `unipersonal: true`, con nombres de personas naturales y NITs de longitud de cédula de identidad (histograma agregado de longitudes: `6:1, 7:704, 8:81, 9:5, 10:75, 11:5`). Para mantener el bundle `TLP:CLEAR` sin exponer PII de personas naturales, esos **`871` registros se excluyen** de la clasificación `renapsi_empresas` y del crosswalk. En consecuencia, una agencia en `1:0` puede corresponder a: (a) una empresa no registrada, (b) una razón social distinta de la marca comercial, o (c) una empresa unipersonal excluida por privacidad.

## 3. Calidad de Datos y Advertencias de los Portales

- **Filtración en `infocasas`**: aunque `extractors/infocasas.py` filtra `owner.type == "inmobiliaria"`, el campo `agency_name` expuso **2 correos electrónicos**, **1 número telefónico** (redactados en `agencias_listings.csv`) y múltiples nombres de asesores individuales o concatenaciones agente–franquicia (p. ej. `Nombre - Century21 Oficina`). Además, `779` avisos (`2.91%`) carecen de `agency_name` y se preservan como `sin_agencia`.
- **Marcas paraguas fijas en 4 portales**: `alfa` (`1,173` avisos), `bieninmuebles` (`263`), `elitegroup` (`262`) y `remax` (`5,060`) asignan una única cadena fija por portal (`6,758` avisos, `25.25%` del mercado), impidiendo resolver oficinas franquiciadas individuales por nombre de agencia.
- **Candidatos difusos para curación humana**: las coincidencias por tokens distintivos (excluyendo palabras genéricas como `inmobiliaria`, `bienes`, `raices`, `bolivia`, `casa`, `house`, `century`, `remax`), subcadena o similitud `SequenceMatcher >= 0.90` se registran únicamente como sugerencias en `data/renapsi_reconciliation_report.json` (`fuzzy_candidates`, sin correos ni teléfonos) y **no** se promueven automáticamente al crosswalk.

## 4. Contexto SEPREC y NIT

En Bolivia, la matrícula comercial y personería de sociedades (`S.R.L.`, `S.A.`, `Ltda.`) corresponde al **Servicio Plurinacional de Registro de Comercio (SEPREC)**,[^seprec-portal] entidad descentralizada registrada con el código `SEPREC` en el bundle hermano `datos-gob-bo` de `datos-bo`. Actualmente no existe un registro persistente `datos.bo` para SEPREC/NIT; por ello, las referencias cruzadas utilizan el NIT numérico corporativo de 9 dígitos tal como lo publica RENAPSI sin inventar URIs no respaldados.

[^svc-renapsi-emp]: Concepto de servicio `services/renapsi_empresas.md`.
[^seprec-portal]: Portal oficial del Servicio Plurinacional de Registro de Comercio (`https://www.seprec.gob.bo/`).
[^ds-listings]: Dataset fuente `datasets/listings.md`.
