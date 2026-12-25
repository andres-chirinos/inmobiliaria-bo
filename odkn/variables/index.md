# Variables Semánticas

* [Precio Publicado](precio_publicado.md) - Semántica de `price`, `currency`, `price_bob`, `price_usd` y `exchange_rate_source`.
* [Tipo de Operación](tipo_operacion.md) - Modalidad contractual del aviso (`alquiler`, `anticretico`, `venta`, `alquiler_temporal`, `preventa`).
* [Departamento](departamento.md) - Ubicación departamental armonizada al código INE DPA (`01` a `09`).
* [Superficie en Metros Cuadrados](superficie_m2.md) - Relación entre `area_built_m2`, `area_land_m2` y `area_m2`.

## Schema Index

| Resource | Column | Type | Local Variable | Relation |
| :--- | :--- | :--- | :--- | :--- |
| `AgenteDetailResponse` | `datos` | `object` | — | — |
| `AgenteDetailResponse` | `finalizado` | `boolean` | — | — |
| `AgenteDetailResponse` | `mensaje` | `string` | — | — |
| `AgenteDetalle` | `empresas` | `array` | — | — |
| `AgenteDetalle` | `fechaVigencia` | `string (date)` | — | — |
| `AgenteDetalle` | `nombre` | `string` | — | — |
| `AgenteDetalle` | `vigente` | `boolean` | — | — |
| `AgenteVinculado` | `desde` | `string (date)` | — | — |
| `AgenteVinculado` | `nombre` | `string` | — | — |
| `EmpresaDetailResponse` | `datos` | `object` | — | — |
| `EmpresaDetailResponse` | `finalizado` | `boolean` | — | — |
| `EmpresaDetailResponse` | `mensaje` | `string` | — | — |
| `EmpresaDetalle` | `agentes` | `array` | — | — |
| `EmpresaDetalle` | `fechaVigencia` | `string (date)` | — | — |
| `EmpresaDetalle` | `nit` | `string` | — | — |
| `EmpresaDetalle` | `razonSocial` | `string` | — | — |
| `EmpresaDetalle` | `unipersonal` | `boolean` | — | — |
| `EmpresaDetalle` | `vigente` | `boolean` | — | — |
| `EmpresaResumen` | `fechaVigencia` | `string (date)` | — | — |
| `EmpresaResumen` | `id` | `string (uuid)` | — | — |
| `EmpresaResumen` | `nit` | `string` | — | — |
| `EmpresaResumen` | `razonSocial` | `string` | — | — |
| `EmpresaResumen` | `unipersonal` | `boolean` | — | — |
| `EmpresaResumen` | `vigente` | `boolean` | — | — |
| `EmpresaVinculada` | `desde` | `string (date)` | — | — |
| `EmpresaVinculada` | `nit` | `string` | — | — |
| `EmpresaVinculada` | `razonSocial` | `string` | — | — |
| `EmpresasListDatos` | `filas` | `array` | — | — |
| `EmpresasListDatos` | `total` | `integer` | — | — |
| `EmpresasListResponse` | `datos` | `object` | — | — |
| `EmpresasListResponse` | `finalizado` | `boolean` | — | — |
| `EmpresasListResponse` | `mensaje` | `string` | — | — |
| `ErrorResponse` | `codigo` | `integer` | — | — |
| `ErrorResponse` | `finalizado` | `boolean` | — | — |
| `ErrorResponse` | `mensaje` | `string` | — | — |
| `ErrorResponse` | `timestamp` | `integer` | — | — |
| `agencias_listings` | `code` | `string` | — | — |
| `agencias_listings` | `label` | `string` | — | — |
| `agencias_listings` | `notes` | `string` | — | — |
| `agencias_listings` | `parent_code` | `string` | — | — |
| `agencias_listings` | `valid_from` | `date` | — | — |
| `agencias_listings` | `valid_to` | `date` | — | — |
| `agencias_listings_renapsi` | `cardinality` | `string` | — | — |
| `agencias_listings_renapsi` | `rule_ref` | `string` | — | — |
| `agencias_listings_renapsi` | `source_code` | `string` | — | — |
| `agencias_listings_renapsi` | `target_code` | `string` | — | — |
| `agencias_listings_renapsi` | `valid_from` | `date` | — | — |
| `agencias_listings_renapsi` | `valid_to` | `date` | — | — |
| `classification` | `code` | `string` | — | — |
| `classification` | `label` | `string` | — | — |
| `classification` | `notes` | `string` | — | — |
| `classification` | `parent_code` | `string` | — | — |
| `classification` | `valid_from` | `date` | — | — |
| `classification` | `valid_to` | `date` | — | — |
| `departamentos` | `code` | `string` | — | — |
| `departamentos` | `label` | `string` | — | — |
| `departamentos` | `notes` | `string` | — | — |
| `departamentos` | `parent_code` | `string` | — | — |
| `departamentos` | `valid_from` | `date` | — | — |
| `departamentos` | `valid_to` | `date` | — | — |
| `fuentes` | `code` | `string` | — | — |
| `fuentes` | `label` | `string` | — | — |
| `fuentes` | `notes` | `string` | — | — |
| `fuentes` | `parent_code` | `string` | — | — |
| `fuentes` | `valid_from` | `date` | — | — |
| `fuentes` | `valid_to` | `date` | — | — |
| `listings` | `address` | `string` | — | — |
| `listings` | `agency_name` | `string` | — | — |
| `listings` | `area_built_m2` | `number` | — | — |
| `listings` | `area_land_m2` | `number` | — | — |
| `listings` | `area_m2` | `number` | — | — |
| `listings` | `bathrooms` | `number` | — | — |
| `listings` | `bedrooms` | `integer` | — | — |
| `listings` | `currency` | `string` | — | — |
| `listings` | `department` | `string` | — | — |
| `listings` | `department_code` | `string` | — | — |
| `listings` | `exchange_rate_source` | `number` | — | — |
| `listings` | `furnished` | `boolean` | — | — |
| `listings` | `latitude` | `number` | — | — |
| `listings` | `listing_uid` | `string` | — | — |
| `listings` | `longitude` | `number` | — | — |
| `listings` | `maintenance_fee` | `number` | — | — |
| `listings` | `municipality` | `string` | — | — |
| `listings` | `operation` | `string` | — | — |
| `listings` | `parking_spaces` | `integer` | — | — |
| `listings` | `pets_allowed` | `boolean` | — | — |
| `listings` | `price` | `number` | — | — |
| `listings` | `price_bob` | `number` | — | — |
| `listings` | `price_per_m2` | `number` | — | — |
| `listings` | `price_usd` | `number` | — | — |
| `listings` | `property_subtype_raw` | `string` | — | — |
| `listings` | `property_type` | `string` | — | — |
| `listings` | `published_at` | `date` | — | — |
| `listings` | `scraped_at` | `datetime (date-time)` | — | — |
| `listings` | `snapshot_date` | `date` | — | — |
| `listings` | `source` | `string` | — | — |
| `listings` | `source_id` | `string` | — | — |
| `listings` | `title` | `string` | — | — |
| `listings` | `updated_at` | `date` | — | — |
| `listings` | `url` | `string (uri)` | — | — |
| `listings` | `zone` | `string` | — | — |
| `listings_csv` | `address` | `string` | — | — |
| `listings_csv` | `agency_name` | `string` | — | — |
| `listings_csv` | `area_built_m2` | `number` | — | — |
| `listings_csv` | `area_land_m2` | `number` | — | — |
| `listings_csv` | `area_m2` | `number` | — | — |
| `listings_csv` | `bathrooms` | `number` | — | — |
| `listings_csv` | `bedrooms` | `integer` | — | — |
| `listings_csv` | `currency` | `string` | — | — |
| `listings_csv` | `department` | `string` | — | — |
| `listings_csv` | `department_code` | `string` | — | — |
| `listings_csv` | `exchange_rate_source` | `number` | — | — |
| `listings_csv` | `furnished` | `boolean` | — | — |
| `listings_csv` | `latitude` | `number` | — | — |
| `listings_csv` | `listing_uid` | `string` | — | — |
| `listings_csv` | `longitude` | `number` | — | — |
| `listings_csv` | `maintenance_fee` | `number` | — | — |
| `listings_csv` | `municipality` | `string` | — | — |
| `listings_csv` | `operation` | `string` | — | — |
| `listings_csv` | `parking_spaces` | `integer` | — | — |
| `listings_csv` | `pets_allowed` | `boolean` | — | — |
| `listings_csv` | `price` | `number` | — | — |
| `listings_csv` | `price_bob` | `number` | — | — |
| `listings_csv` | `price_per_m2` | `number` | — | — |
| `listings_csv` | `price_usd` | `number` | — | — |
| `listings_csv` | `property_subtype_raw` | `string` | — | — |
| `listings_csv` | `property_type` | `string` | — | — |
| `listings_csv` | `published_at` | `date` | — | — |
| `listings_csv` | `scraped_at` | `datetime (date-time)` | — | — |
| `listings_csv` | `snapshot_date` | `date` | — | — |
| `listings_csv` | `source` | `string` | — | — |
| `listings_csv` | `source_id` | `string` | — | — |
| `listings_csv` | `title` | `string` | — | — |
| `listings_csv` | `updated_at` | `date` | — | — |
| `listings_csv` | `url` | `string (uri)` | — | — |
| `listings_csv` | `zone` | `string` | — | — |
| `listings_parquet` | `address` | `string` | — | — |
| `listings_parquet` | `agency_name` | `string` | — | — |
| `listings_parquet` | `area_built_m2` | `number` | — | — |
| `listings_parquet` | `area_land_m2` | `number` | — | — |
| `listings_parquet` | `area_m2` | `number` | — | — |
| `listings_parquet` | `bathrooms` | `number` | — | — |
| `listings_parquet` | `bedrooms` | `integer` | — | — |
| `listings_parquet` | `currency` | `string` | — | — |
| `listings_parquet` | `department` | `string` | — | — |
| `listings_parquet` | `department_code` | `string` | — | — |
| `listings_parquet` | `exchange_rate_source` | `number` | — | — |
| `listings_parquet` | `furnished` | `boolean` | — | — |
| `listings_parquet` | `latitude` | `number` | — | — |
| `listings_parquet` | `listing_uid` | `string` | — | — |
| `listings_parquet` | `longitude` | `number` | — | — |
| `listings_parquet` | `maintenance_fee` | `number` | — | — |
| `listings_parquet` | `municipality` | `string` | — | — |
| `listings_parquet` | `operation` | `string` | — | — |
| `listings_parquet` | `parking_spaces` | `integer` | — | — |
| `listings_parquet` | `pets_allowed` | `boolean` | — | — |
| `listings_parquet` | `price` | `number` | — | — |
| `listings_parquet` | `price_bob` | `number` | — | — |
| `listings_parquet` | `price_per_m2` | `number` | — | — |
| `listings_parquet` | `price_usd` | `number` | — | — |
| `listings_parquet` | `property_subtype_raw` | `string` | — | — |
| `listings_parquet` | `property_type` | `string` | — | — |
| `listings_parquet` | `published_at` | `date` | — | — |
| `listings_parquet` | `scraped_at` | `datetime (date-time)` | — | — |
| `listings_parquet` | `snapshot_date` | `date` | — | — |
| `listings_parquet` | `source` | `string` | — | — |
| `listings_parquet` | `source_id` | `string` | — | — |
| `listings_parquet` | `title` | `string` | — | — |
| `listings_parquet` | `updated_at` | `date` | — | — |
| `listings_parquet` | `url` | `string (uri)` | — | — |
| `listings_parquet` | `zone` | `string` | — | — |
| `operaciones` | `code` | `string` | — | — |
| `operaciones` | `label` | `string` | — | — |
| `operaciones` | `notes` | `string` | — | — |
| `operaciones` | `parent_code` | `string` | — | — |
| `operaciones` | `valid_from` | `date` | — | — |
| `operaciones` | `valid_to` | `date` | — | — |
| `price_history` | `area_m2` | `number` | — | — |
| `price_history` | `currency` | `string` | — | — |
| `price_history` | `department_code` | `string` | — | — |
| `price_history` | `exchange_rate_source` | `number` | — | — |
| `price_history` | `listing_uid` | `string` | — | — |
| `price_history` | `operation` | `string` | — | — |
| `price_history` | `price` | `number` | — | — |
| `price_history` | `price_bob` | `number` | — | — |
| `price_history` | `price_usd` | `number` | — | — |
| `price_history` | `property_type` | `string` | — | — |
| `price_history` | `snapshot_date` | `date` | — | — |
| `price_history` | `source` | `string` | — | — |
| `renapsi_agentes_vinculados` | `agente_nombre` | `string` | — | — |
| `renapsi_agentes_vinculados` | `empresa_id` | `string` | — | — |
| `renapsi_agentes_vinculados` | `empresa_nit` | `string` | — | — |
| `renapsi_agentes_vinculados` | `empresa_razon_social` | `string` | — | — |
| `renapsi_agentes_vinculados` | `scraped_at` | `datetime (date-time)` | — | — |
| `renapsi_agentes_vinculados` | `snapshot_date` | `date` | — | — |
| `renapsi_agentes_vinculados` | `vinculado_desde` | `date` | — | — |
| `renapsi_agentes_vinculados_csv` | `agente_nombre` | `string` | — | — |
| `renapsi_agentes_vinculados_csv` | `empresa_id` | `string` | — | — |
| `renapsi_agentes_vinculados_csv` | `empresa_nit` | `string` | — | — |
| `renapsi_agentes_vinculados_csv` | `empresa_razon_social` | `string` | — | — |
| `renapsi_agentes_vinculados_csv` | `scraped_at` | `datetime (date-time)` | — | — |
| `renapsi_agentes_vinculados_csv` | `snapshot_date` | `date` | — | — |
| `renapsi_agentes_vinculados_csv` | `vinculado_desde` | `date` | — | — |
| `renapsi_agentes_vinculados_parquet` | `agente_nombre` | `string` | — | — |
| `renapsi_agentes_vinculados_parquet` | `empresa_id` | `string` | — | — |
| `renapsi_agentes_vinculados_parquet` | `empresa_nit` | `string` | — | — |
| `renapsi_agentes_vinculados_parquet` | `empresa_razon_social` | `string` | — | — |
| `renapsi_agentes_vinculados_parquet` | `scraped_at` | `datetime (date-time)` | — | — |
| `renapsi_agentes_vinculados_parquet` | `snapshot_date` | `date` | — | — |
| `renapsi_agentes_vinculados_parquet` | `vinculado_desde` | `date` | — | — |
| `renapsi_empresas` | `agentes_count` | `integer` | — | — |
| `renapsi_empresas` | `code` | `string` | — | — |
| `renapsi_empresas` | `detail_fetched` | `boolean` | — | — |
| `renapsi_empresas` | `fecha_vigencia` | `date` | — | — |
| `renapsi_empresas` | `id` | `string` | — | — |
| `renapsi_empresas` | `label` | `string` | — | — |
| `renapsi_empresas` | `nit` | `string` | — | — |
| `renapsi_empresas` | `notes` | `string` | — | — |
| `renapsi_empresas` | `parent_code` | `string` | — | — |
| `renapsi_empresas` | `razon_social` | `string` | — | — |
| `renapsi_empresas` | `scraped_at` | `datetime (date-time)` | — | — |
| `renapsi_empresas` | `snapshot_date` | `date` | — | — |
| `renapsi_empresas` | `unipersonal` | `boolean` | — | — |
| `renapsi_empresas` | `valid_from` | `date` | — | — |
| `renapsi_empresas` | `valid_to` | `date` | — | — |
| `renapsi_empresas` | `vigente` | `boolean` | — | — |
| `renapsi_empresas_csv` | `agentes_count` | `integer` | — | — |
| `renapsi_empresas_csv` | `detail_fetched` | `boolean` | — | — |
| `renapsi_empresas_csv` | `fecha_vigencia` | `date` | — | — |
| `renapsi_empresas_csv` | `id` | `string` | — | — |
| `renapsi_empresas_csv` | `nit` | `string` | — | — |
| `renapsi_empresas_csv` | `razon_social` | `string` | — | — |
| `renapsi_empresas_csv` | `scraped_at` | `datetime (date-time)` | — | — |
| `renapsi_empresas_csv` | `snapshot_date` | `date` | — | — |
| `renapsi_empresas_csv` | `unipersonal` | `boolean` | — | — |
| `renapsi_empresas_csv` | `vigente` | `boolean` | — | — |
| `renapsi_empresas_parquet` | `agentes_count` | `integer` | — | — |
| `renapsi_empresas_parquet` | `detail_fetched` | `boolean` | — | — |
| `renapsi_empresas_parquet` | `fecha_vigencia` | `date` | — | — |
| `renapsi_empresas_parquet` | `id` | `string` | — | — |
| `renapsi_empresas_parquet` | `nit` | `string` | — | — |
| `renapsi_empresas_parquet` | `razon_social` | `string` | — | — |
| `renapsi_empresas_parquet` | `scraped_at` | `datetime (date-time)` | — | — |
| `renapsi_empresas_parquet` | `snapshot_date` | `date` | — | — |
| `renapsi_empresas_parquet` | `unipersonal` | `boolean` | — | — |
| `renapsi_empresas_parquet` | `vigente` | `boolean` | — | — |
| `tipos_inmueble` | `code` | `string` | — | — |
| `tipos_inmueble` | `label` | `string` | — | — |
| `tipos_inmueble` | `notes` | `string` | — | — |
| `tipos_inmueble` | `parent_code` | `string` | — | — |
| `tipos_inmueble` | `valid_from` | `date` | — | — |
| `tipos_inmueble` | `valid_to` | `date` | — | — |
