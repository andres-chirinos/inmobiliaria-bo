---
type: API Endpoint
title: "RENAPSI — Padrón de Empresas Registradas"
description: "Servicio REST público (data-service, OpenAPI 3.1.0) para búsqueda paginada y consulta de detalle con agentes vinculados de empresas en RENAPSI."
resource: "https://certificaciones-api.produccion.gob.bo/api/publico/renapsi/empresas"
tags:
  - renapsi
  - empresas
  - seprec
  - inmobiliaria
  - data-service
  - "TLP:CLEAR"
status: draft
generated:
  by: "agent:inmobiliaria-bo-m2/0.1"
  at: "2026-12-24T23:59:00Z"
sources:
  - id: portal-renapsi
    resource: "https://certificaciones.produccion.gob.bo/renapsi"
    title: "Ventanilla Única de Trámites — Padrón Público RENAPSI (DGDDUC)"
  - id: api-openapi
    resource: "/services/renapsi.openapi.yaml"
    title: "Contrato OpenAPI 3.1.0 de la API pública RENAPSI"
x-odkn:
  labels:
    pref_label:
      es: "API Pública RENAPSI — Empresas"
      en: "RENAPSI Public API — Companies"
  contracts:
    - standard: "openapi/3.1.0"
      path: "/services/renapsi.openapi.yaml"
      sha256: "79569153c7a600cd82e2c3043a23fcd677dd0f26162be29eee412f878ceca27e"
      format: "yaml"
      title: "Contrato OpenAPI 3.1.0 de la API pública RENAPSI"
  relations:
    - predicate: "dct:spatial"
      ref: "wd:Q750"
    - predicate: "skos:related"
      path: "/datasets/renapsi_empresas.md"
    - predicate: "skos:related"
      path: "/rules/reconciliacion_agencias_renapsi.md"
---

# RENAPSI — Padrón de Empresas Registradas

Servicio público en vivo (`data-service`, solo lectura, sin autenticación ni CAPTCHA) expuesto por el backend `certificaciones-backend v1.0.0` del Ministerio de Producción Sostenible, Medio Ambiente y Agua — VCLIyDUC (entidad `DGDDUC`).[^portal-renapsi]

## Operaciones Cubiertas

El contrato técnico en [`renapsi.openapi.yaml`](renapsi.openapi.yaml) describe las dos operaciones de consulta empresarial:[^api-openapi]

- **`GET /publico/renapsi/empresas`**: búsqueda por subcadena (`ILIKE`, insensible a mayúsculas, sensible a acentos, `filtro` mínimo 3 caracteres tras recorte) sobre `nit` o `razonSocial`, con paginación `pagina >= 1` y `limite ∈ [5, 100]` (por defecto `5`).
- **`GET /publico/renapsi/empresas/{id}`**: detalle de una empresa por identificador UUID (no acepta NIT), retornando `vigente`, `fechaVigencia` (ISO `YYYY-MM-DD`), `unipersonal` y `agentes[]` (`nombre`, `desde`, sin número de documento ni UUID de agente).

## Consideraciones Operativas y de Privacidad

- **Límite de tasa (`@nestjs/throttler`)**: `10 req / 60s` por ruta y por réplica (2 réplicas observadas). Las respuestas `429` incluyen `Retry-After: 60`; los clientes deben respetar las cabeceras `X-Ratelimit-Limit`, `X-Ratelimit-Remaining` y `X-Ratelimit-Reset`.
- **Anomalía de paginación en `limite=5` y `limite=6`**: se observó omisión de filas cuya `razonSocial` contiene comillas dobles (`"`) y repetición en el borde de página. Use siempre `limite=100`, deduplique por `id` y verifique `len(unique_ids) == datos.total`.
- **Protección de empresas unipersonales (`unipersonal: true`)**: en vivo, el listado `/empresas` incluye registros `unipersonal: true` cuyos nombres corresponden a personas naturales y cuyos `nit` tienen longitud de cédula de identidad (7–8 dígitos) o derivados (10 dígitos). Por ello, el snapshot materializado [`renapsi_empresas`](../datasets/renapsi_empresas.md) excluye `unipersonal: true` (871 registros retenidos en el corte `2026-12-24`) y conserva únicamente personas jurídicas (`unipersonal: false`).
- **Contexto institucional NIT / SEPREC**: en Bolivia las personas jurídicas se inscriben ante el Servicio Plurinacional de Registro de Comercio (`SEPREC`, código institucional registrado en `datos-gob-bo`, portal oficial [seprec.gob.bo](https://www.seprec.gob.bo/)). No se declara un URI persistente `datos.bo` inexistente para SEPREC/NIT.

## Recursos Relacionados

- [Dataset materializado de empresas jurídicas](../datasets/renapsi_empresas.md)
- [Dataset materializado de agentes vinculados (sin CI)](../datasets/renapsi_agentes_vinculados.md)
- [Regla de reconciliación y exclusión de unipersonales](../rules/reconciliacion_agencias_renapsi.md)
- [Servicio separado de consulta de agentes por CI/CIE](renapsi_agentes.md)

[^portal-renapsi]: Ventanilla Única de Trámites — Padrón Público RENAPSI (`https://certificaciones.produccion.gob.bo/renapsi`).
[^api-openapi]: Especificación OpenAPI 3.1.0 verificada del backend público `certificaciones-api.produccion.gob.bo`.
