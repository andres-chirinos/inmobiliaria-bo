---
type: API Endpoint
title: "RENAPSI — Consulta de Agente Inmobiliario por Documento"
description: "Servicio REST puntual (data-service, OpenAPI 3.1.0) para verificar un agente inmobiliario únicamente por tipo y número de documento exacto (CI/CIE), con restricciones de privacidad."
resource: "https://certificaciones-api.produccion.gob.bo/api/publico/renapsi/agentes"
tags:
  - renapsi
  - agentes
  - datos-personales
  - privacidad
  - data-service
  - "TLP:CLEAR"
status: draft
generated:
  by: "agent:inmobiliaria-bo-m2/0.1"
  at: "2026-12-24T23:59:00Z"
sources:
  - id: portal-renapsi
    resource: "https://certificaciones.produccion.gob.bo/renapsi"
    title: "Ventanilla Única de Trámites — Pestaña Agente inmobiliario (DGDDUC)"
  - id: api-openapi
    resource: "/services/renapsi.openapi.yaml"
    title: "Contrato OpenAPI 3.1.0 de la API pública RENAPSI"
x-odkn:
  labels:
    pref_label:
      es: "API Pública RENAPSI — Agentes por CI/CIE"
      en: "RENAPSI Public API — Agents by Exact ID"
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
      path: "/datasets/renapsi_agentes_vinculados.md"
    - predicate: "skos:related"
      path: "/services/renapsi_empresas.md"
---

# RENAPSI — Consulta de Agente Inmobiliario por Documento

Servicio público puntual (`data-service`, solo lectura) expuesto por el backend `certificaciones-backend v1.0.0` (entidad `DGDDUC`) para verificar si una persona natural se encuentra inscrita en RENAPSI.[^portal-renapsi]

## Aviso Explícito de Protección de Datos Personales

> *"Por protección de datos personales, los agentes se consultan únicamente por su número de documento exacto."*[^portal-renapsi]

Por esta razón, este concepto está **separado** de [`renapsi_empresas`](renapsi_empresas.md) y tiene configurada la política `.odkn/policy/services/renapsi_agentes.policy.json` con:

- `has_personal_data: true`
- `allow_external_llm_context: false` (excluido automáticamente de `llms.txt` y `llms-full.txt` en `odkn catalog export`)
- **Sin caché en disco y sin registro (`logs`) de números de documento (`CI`/`CIE`)**: los clientes CLI y MCP deben validar entradas en memoria, no persistir respuestas ni registrar `nroDocumento` en trazas ni mensajes de error.
- **Fail-closed por defecto en MCP**: la herramienta de consulta por CI exacto permanece oculta/deshabilitada salvo consentimiento explícito del operador.

## Contrato Técnico

Descrito en [`renapsi.openapi.yaml`](renapsi.openapi.yaml):[^api-openapi]

- **`GET /publico/renapsi/agentes`**:
  - `tipoDocumento` (requerido): `"CI"` (*Cédula de identidad*) o `"CIE"` (*CI de extranjero*).
  - `nroDocumento` (requerido): 4 a 10 caracteres (sin búsqueda parcial ni listado masivo).
  - Respuestas: `200 OK` (`nombre`, `vigente`, `fechaVigencia`, `empresas[]`), `400 Bad Request` (validación), `404 Not Found` (documento no registrado) y `429 Too Many Requests` (`Retry-After: 60`, límite `10 req / 60s` por ruta y réplica).
  - El esquema `200 OK` fue documentado a partir del cliente frontend público (`renapsi-9e1b9dbe70c9203e.js`) sin invocar el endpoint con documentos reales de ciudadanos.

## Alternativa Tabular Sin CI

Para análisis agregados de vinculación laboral sin consultar documentos de identidad, utilice el snapshot [Agentes Vinculados a Empresas Jurídicas RENAPSI](../datasets/renapsi_agentes_vinculados.md), que omite completamente cualquier columna de CI/CIE.

[^portal-renapsi]: Ventanilla Única de Trámites — Padrón Público RENAPSI (`https://certificaciones.produccion.gob.bo/renapsi`).
[^api-openapi]: Especificación OpenAPI 3.1.0 verificada del backend público `certificaciones-api.produccion.gob.bo`.
