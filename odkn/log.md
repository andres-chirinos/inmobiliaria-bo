# Bitácora de Curación — Mercado Inmobiliario de Bolivia

## 2026-12-24

- Integración híbrida ODKN v0.4 del **Padrón Público RENAPSI** (`DGDDUC`): capa `data-service` en `services/` (`renapsi_empresas`, `renapsi_agentes`) con contrato `openapi/3.1.0` (`services/renapsi.openapi.yaml`) y sidecars `.odkn/access/` (`0.4`) y `.odkn/policy/` (`0.3`) diferenciados por privacidad.
- Incorporación del snapshot corporativo inicial (`unipersonal: false`: `96` empresas jurídicas de `967` totales, `871` unipersonales retenidos por privacidad, `148` vinculaciones de agentes sin CI) en `datasets/renapsi_empresas.md` y `datasets/renapsi_agentes_vinculados.md`.
- Publicación de clasificaciones controladas (`classifications/agencias_listings.csv`, `classifications/renapsi_empresas.csv`) con redacción preventiva de PII (`2` correos y `1` teléfono), crosswalk conservador estricto (`crosswalks/agencias_listings_renapsi.csv`: `1` vínculo `1:1`, `0` `N:1`, `1,020` `1:0`), regla metodológica (`rules/reconciliacion_agencias_renapsi.md`) y cómputo DuckDB (`computations/cobertura_renapsi_mercado.md`).

## 2026-12-12

- Creación inicial del paquete ODKN v0.3/v0.4 y de seis extractores modulares accionados por GitHub Actions (`c21`, `alfa`, `remax`, `infocasas`, `bieninmuebles`, `elitegroup`).
- Armonización de esquema canónico de 35 columnas, historial diario de precios (`price_history.parquet`) y cuatro clasificaciones controladas (`departamentos`, `operaciones`, `tipos_inmueble`, `fuentes`).
