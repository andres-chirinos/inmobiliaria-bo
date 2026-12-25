# Inmobiliaria Bolivia — Base de Datos Abierta y Extractores ODKN

Base de datos abierta y armonizada de oferta inmobiliaria en Bolivia (**alquiler, anticrético, venta, alquiler temporal y preventa**) estructurada bajo el estándar **OKF v0.3 / ODKN v0.3–v0.4** ([`andres-chirinos/odkn`](https://github.com/andres-chirinos/odkn)) y actualizada automáticamente mediante extractores ligeros en **GitHub Actions** (sin navegadores headless).

## Fuentes Cubiertas

Todos los extractores son independientes, usan únicamente HTTP (`requests` + `BeautifulSoup`), excluyen datos personales de agentes (sin teléfonos/correos) y normalizan hacia un único esquema canónico de 35 columnas:

| Código | Portal | Volumen aprox. | Técnica de extracción (sin navegador) | Modalidades |
| :--- | :--- | :---: | :--- | :--- |
| `c21` | [Century 21 Bolivia](https://c21.com.bo/) | ~6,200 | JSON nativo (`/v/resultados/...?json=true`) con particionado automático por operación × departamento × tipo (tope 15 págs/consulta) | Alquiler/Renta, Venta |
| `alfa` | [ALFA Inmobiliaria](https://alfa.bo/) | ~1,173 | HTML SSR limpio (`/propiedades?tipo_operacion_id={1,2,3}&page=N`) | Alquiler, Anticrético, Venta |
| `remax` | [RE/MAX Bolivia](https://remax.bo/) | ~5,810 | Laravel Inertia JSON (`X-Inertia-Partial-Data: listingsData`) con tipo de cambio de mercado | Alquiler, Anticrético, Venta |
| `infocasas` | [InfoCasas Bolivia](https://www.infocasas.com.bo/) | ~16,600 | Next.js SSR `__NEXT_DATA__` (`fetchResult.searchFast`) | Alquiler, Anticrético, Alquiler temporal, Venta |
| `bieninmuebles` | [Bien Inmuebles](https://www.bieninmuebles.com.bo/) | ~260 | Arreglo JSON embebido `const points` + tarjetas HTML (`/busqueda-mapa`) | Alquiler, Anticrético, Venta |
| `elitegroup` | [Elite Group Bolivia](https://elitegroup.com.bo/) | ~280 | WordPress/Houzez REST API (`/wp-json/wp/v2/properties` + taxonomías) | Alquiler, Anticrético, Venta, Preventa |

> **Nota sobre otras fuentes evaluadas:** `ultracasas.com` actualmente redirige a una página de pausa (`pausanecesaria.ultracasas.com`); `capitalcorp.com.bo` responde `429` a consultas automatizadas; `casa-libre.com.bo` es un agregador secundario que republica avisos de C21 y RE/MAX, por lo que se priorizaron las fuentes primarias para minimizar duplicados.

## Estructura del Repositorio

```text
.
├── .github/workflows/
│   ├── extract-real-estate.yml   # Matriz de 6 jobs independientes (cron diario + manual) + consolidación + validación estricta
│   ├── extract-renapsi.yml       # Cron semanal (domingos 03:00 UTC) + manual: padrón corporativo RENAPSI + crosswalk
│   └── validate-odkn.yml         # CI de pruebas unitarias, validación estricta OKF/ODKN/crosswalk y schema-index
├── extractors/
│   ├── common.py                 # Esquema canónico (35 cols), normalización boliviana (INE DPA, BOB/USD, FX), CSV/Parquet
│   ├── c21.py                    # Century 21 Bolivia
│   ├── alfa.py                   # ALFA Inmobiliaria Bolivia
│   ├── remax.py                  # RE/MAX Bolivia
│   ├── infocasas.py              # InfoCasas Bolivia
│   ├── bieninmuebles.py          # Bien Inmuebles Bolivia
│   ├── elitegroup.py             # Elite Group Bolivia
│   ├── renapsi.py                # Extractor paginado respetuoso del padrón corporativo RENAPSI (unipersonal: false)
│   ├── renapsi_crosswalk.py      # Reconciliación conservadora listings ↔ RENAPSI y redacción de PII en agencias
│   ├── run.py                    # CLI unificado + consolidación + historial diario de precios
│   └── sync_odkn.py              # Sincronización determinística e idempotente de SHA-256, tamaños y cobertura en odkn/
├── inmobiliaria_bo/
│   ├── cli.py                    # CLI `inmobiliaria-bo` (`renapsi`, `mcp`)
│   ├── mcp_server.py             # Servidor MCP `stdio` JSON-RPC 2.0 fail-closed
│   └── renapsi/                  # SDK tipado: models, client (httpx), offline (Parquet/CSV) y coverage (DuckDB)
├── data/
│   ├── raw/<fuente>.{parquet,csv}# Snapshots individuales por portal
│   ├── listings.{parquet,csv}    # Tabla consolidada más reciente (35 columnas)
│   ├── price_history.parquet     # Serie longitudinal diaria (snapshot_date × listing_uid)
│   ├── summary.json              # Resumen de conteos por fuente, operación, departamento y moneda
│   ├── renapsi_empresas.{parquet,csv}           # Personas jurídicas RENAPSI (unipersonal: false)
│   ├── renapsi_agentes_vinculados.{parquet,csv} # Agentes vinculados a personas jurídicas (sin CI)
│   └── renapsi_reconciliation_report.json       # Estadísticas agregadas, redacción PII y candidatos difusos
├── odkn/                         # Bundle ODKN v0.3/v0.4 validado (`odkn validate --check-crosswalk --strict --json odkn` -> `[]`)
│   ├── index.md                  # Manifiesto OKF v0.3 + x-odkn (TLP:CLEAR, prefijos incl. xkos, type_map)
│   ├── log.md                    # Bitácora newest-first
│   ├── .odkn/{access,policy}/    # Sidecars L0 no autoritativos (`0.4` data-service / `0.3` policy sin clave `tlp`)
│   ├── services/                 # API Endpoints RENAPSI (`renapsi_empresas`, `renapsi_agentes`) + `renapsi.openapi.yaml`
│   ├── datasets/                 # listings, renapsi_empresas, renapsi_agentes_vinculados + DataPackages y esquemas JSON
│   ├── classifications/          # departamentos, operaciones, tipos_inmueble, fuentes, agencias_listings, renapsi_empresas
│   ├── crosswalks/               # `agencias_listings_renapsi` (estricto 1:1 / N:1 / 1:0)
│   ├── variables/                # Índice autogenerado (`odkn schema-index odkn`) + variables Contract-First
│   ├── concepts/                 # anticretico, mercado_inmobiliario_bolivia
│   ├── rules/                    # moneda_tipo_cambio, reconciliacion_agencias_renapsi
│   └── computations/             # Consultas DuckDB (`alquiler_mediano_departamento`, `cobertura_renapsi_mercado`)
└── tests/
    ├── test_extractors.py
    ├── test_renapsi_extractor.py
    ├── test_renapsi_odkn.py
    └── test_renapsi_cli_mcp.py
```

## Servicio de Datos RENAPSI (Arquitectura Híbrida ODKN v0.4)

El módulo RENAPSI integra el padrón público de la Ventanilla Única de Trámites ([`certificaciones.produccion.gob.bo/renapsi`](https://certificaciones.produccion.gob.bo/renapsi), entidad `DGDDUC`) combinando:

1. **Capa `data-service` en vivo (`odkn/services/`):** contrato `openapi/3.1.0` (`odkn/services/renapsi.openapi.yaml`) y sidecars `.odkn/access/services/*.access.json` (`schema_version: "0.4"`, `access_kind: "data-service"`, `read_only: true`).
2. **Snapshot tabular materializado (`data/renapsi_*.{csv,parquet}`):** personas jurídicas (`unipersonal: false`) y sus agentes vinculados sin número de documento, referenciados por `ref:` remoto + `sha256:` + `byte_size:` para compatibilidad con `sparse-checkout` en `subpath: odkn`.
3. **Grafo semántico y cobertura (`odkn/crosswalks/` + `odkn/computations/`):** crosswalk conservador estricto `agencias_listings_renapsi` con preservación explícita de `1:0` y `sin_agencia` en DuckDB (`all_varchar=true`).

### Hallazgos verificados de la API en vivo (`2026-12-24`)

- **Búsqueda y paginación:** el backend público `https://certificaciones-api.produccion.gob.bo/api` (`GET /api/publico/renapsi/empresas`) usa coincidencia `ILIKE` por subcadena (insensible a mayúsculas, sensible a acentos, mínimo `3` caracteres tras recorte) y acepta `limite ∈ [5, 100]`, `pagina >= 1`. El extractor usa siempre `limite=100` para evitar la anomalía observada en `limite=5/6` (omisión de razones sociales con comillas `"` y duplicación en bordes de página).
- **Límite de tasa:** `@nestjs/throttler` aplica `10 req / 60s` por ruta y por réplica (2 réplicas observadas), devolviendo `HTTP 429` con `Retry-After: 60`. Tanto `extractors/renapsi.py` como `inmobiliaria_bo.renapsi.client` respetan `X-Ratelimit-*` y `Retry-After`.
- **Protección de personas naturales (`unipersonal: true`):** el universo total en `/empresas` fue `967` registros; **`871` (`unipersonal: true`)** exponen nombres de personas naturales y NITs de longitud de cédula de identidad (principalmente `7–8` o `10` dígitos). El snapshot público `TLP:CLEAR` excluye estrictamente esos `871` registros y conserva únicamente las **`96` personas jurídicas** (todas con NIT de `9` dígitos) y sus **`148` vínculos de agentes** (sin CI).
- **Redacción en `listings.agency_name` (`infocasas`):** se detectaron y redactaron **`2` correos electrónicos** y **`1` teléfono** en `odkn/classifications/agencias_listings.csv` (`[redacted email]` / `[redacted phone]`, forzados a `1:0`).

### Política TLP 2.0 y guardrails `.odkn/policy/`

Todos los conceptos nuevos mantienen `tlp_ceiling: TLP:CLEAR` (`L0`, `authoritative: false`, sin clave `tlp` dentro de `.policy.json`), `status: draft`, `generated: {by, at}` y **cero** firmas `verified[]` automatizadas (`ADR D10/D14`):

| Concepto | `access_tier_hint` | `has_personal_data` | `allow_external_llm_context` | Alcance |
| :--- | :---: | :---: | :---: | :--- |
| `services/renapsi_empresas` | `L0` | `false` | `true` | Búsqueda y detalle de personas jurídicas (`unipersonal: false`). |
| `datasets/renapsi_empresas` | `L0` | `false` | `true` | Snapshot materializado corporativo (`96` filas). |
| `datasets/renapsi_agentes_vinculados` | `L0` | `true` | `true` | Agentes vinculados a personas jurídicas sin CI (`148` filas). |
| `services/renapsi_agentes` | `L0` | `true` | `false` | Consulta puntual por `CI`/`CIE` exacto; excluida de `llms.txt`, sin caché ni logs de CI. |

### Resultado del Crosswalk Conservador Estricto

Reconciliación `data/listings.parquet` (`26,767` avisos, `1,021` agencias distintas) ↔ `data/renapsi_empresas.parquet` (`96` personas jurídicas):

- **`1:1`**: `1` empresa (`BluRealty Bolivia` → NIT `410648021`, `BLUREALTY BOLIVIA S.R.L.`, **`11`** avisos = **`0.0411%`** del mercado)
- **`N:1`**: `0`
- **`1:0`**: `1,020` agencias no registradas / sin coincidencia exacta unívoca (`25,977` avisos)
- **`sin_agencia`**: `779` avisos sin `agency_name`
- **Candidatos difusos para curación humana**: **`46`** registrados en `data/renapsi_reconciliation_report.json` (sin promoverlos automáticamente)

## Instalación y Uso Local (`uv`, CLI y MCP)

```bash
# 1. Entorno virtual reproducible con uv (Python 3.12+)
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev,mcp]"
uv pip install --python .venv/bin/python "odkn @ git+https://github.com/andres-chirinos/odkn.git@03e9f60#subdirectory=usecases/odkn/python"

# Nota: use `uv run --no-sync` para no desinstalar `odkn` (instalado fuera de pyproject.toml)
uv run --no-sync pytest -v

# 2. Extractores de portales (flujo diario existente)
pip install -r requirements.txt
python -m extractors.run --source all --max-pages 2 --consolidate --sync-odkn

# 3. CLI `inmobiliaria-bo renapsi` (en vivo y --offline)
uv run --no-sync inmobiliaria-bo renapsi empresas "blurealty" --offline --json
uv run --no-sync inmobiliaria-bo renapsi empresas "inm" --limite 20 --pagina 1 --json
uv run --no-sync inmobiliaria-bo renapsi empresa 1c6ecce9-7253-4aa0-a0a8-f99e08ebd570 --json
uv run --no-sync inmobiliaria-bo renapsi cobertura --json

# Consulta puntual de agente por documento exacto (solo en vivo; --offline devuelve código 2)
# Códigos de salida: 0=ok, 1=error API/red, 2=entrada inválida o --offline, 3=no encontrado (404)
uv run --no-sync inmobiliaria-bo renapsi agente --tipo CI --numero <DOCUMENTO> --json
```

### Servidor MCP local fail-closed (`inmobiliaria-bo mcp`)

El servidor MCP habla JSON-RPC 2.0 sobre `stdio` (logs estrictamente en `stderr`, **cero** logs ni caché en disco de `CI`/`CIE`):

```bash
# Por defecto (fail-closed): expone exactamente 4 herramientas corporativas/agregadas
#   1. renapsi_buscar_empresas          (excluye unipersonal: true)
#   2. renapsi_obtener_empresa          (rechaza unipersonal: true)
#   3. renapsi_listar_agentes_vinculados (snapshot offline sin CI)
#   4. renapsi_cobertura_listings       (DuckDB preservando 1:0 y sin_agencia)
uv run --no-sync inmobiliaria-bo mcp --offline

# Opt-in explícito: habilita la 5ta herramienta `renapsi_consultar_agente_por_ci`
# (también activable con INMOBILIARIA_BO_ALLOW_PERSONAL_DATA=1 / true / yes)
uv run --no-sync inmobiliaria-bo mcp --allow-personal-data
```

## Validación Estricta Dual

```bash
git clone --depth 1 https://github.com/andres-chirinos/odkn.git /tmp/odkn-ref
uv run --no-sync python /tmp/odkn-ref/skills/okf-generate/scripts/validate.py --strict odkn
uv run --no-sync odkn validate --check-crosswalk --strict --json odkn   # debe imprimir []
uv run --no-sync odkn schema-index --check odkn
```

## Automatización con GitHub Actions

1. **[`.github/workflows/extract-real-estate.yml`](.github/workflows/extract-real-estate.yml)** (diario `06:00 UTC` / `02:00 BOT` + manual): matriz de **6 jobs paralelos** (`fail-fast: false`), consolidación en `data/listings.{parquet,csv}` + `data/price_history.parquet`, sincronización ODKN, validación `odkn validate --check-crosswalk --strict --json odkn` y push con reintentos `git pull --rebase`.
2. **[`.github/workflows/extract-renapsi.yml`](.github/workflows/extract-renapsi.yml)** (semanal domingos `03:00 UTC` + manual): extrae el padrón corporativo RENAPSI (`--delay 6.1`, limpieza de checkpoints), reconstruye el crosswalk, sincroniza `odkn/`, actualiza y verifica `schema-index`, valida en estricto y hace `git add` **acotado** únicamente a los 5 archivos RENAPSI y `odkn/` con reintentos `git pull --rebase`.
3. **[`.github/workflows/validate-odkn.yml`](.github/workflows/validate-odkn.yml)** (push/PR a `main`): ejecuta `pytest -v`, `validate.py --strict odkn`, `odkn validate --check-crosswalk --strict --json odkn` y `odkn schema-index --check odkn`.

## Integración en `datos-bo/bundles.yaml`

Entrada lista para registrar en `andres-chirinos/datos-bo` (reemplazar `sha` por el commit mergeado en `main` de `inmobiliaria-bo` antes de mergear el PR en `datos-bo`, ya que `build_catalog.py` ejecuta `git fetch --depth=1 --no-tags origin <sha>` sobre `subpath: odkn`):

```yaml
  - id: inmobiliaria-bo
    title: Mercado Inmobiliario de Bolivia (Alquiler, Anticrético y Venta)
    repo: https://github.com/andres-chirinos/inmobiliaria-bo.git
    sha: "<SHA-40-HEX-DEL-MERGE-EN-MAIN>"
    subpath: odkn
    status: active
    max_size_mb: 50
    attributions:
      - name: Andres Chirinos
        role: curator
        uri: https://github.com/andres-chirinos/inmobiliaria-bo
    notes: Oferta inmobiliaria armonizada de Bolivia (6 portales públicos), capa data-service RENAPSI (OpenAPI 3.1 + snapshot corporativo sin unipersonales) y crosswalk estricto listings ↔ RENAPSI en formato ODKN v0.3/v0.4.
```

## Notas Metodológicas Clave (Bolivia)

- **Bimonetarismo y tipo de cambio:** En Bolivia coexisten avisos en `BOB` y `USD`, y cada portal usa un tipo de cambio distinto para sus conversiones visuales (`6.96` en `c21`, `~11.91` en `remax`). El dataset conserva el precio/moneda original (`price`, `currency`) junto con `exchange_rate_source`. Véase [`odkn/rules/moneda_tipo_cambio.md`](odkn/rules/moneda_tipo_cambio.md).
- **Anticrético:** Separado explícitamente en `operation = 'anticretico'` porque representa un depósito de capital reembolsable, no un canon mensual. Véase [`odkn/concepts/anticretico.md`](odkn/concepts/anticretico.md).
- **Privacidad de agencias y agentes:** Véanse [`odkn/rules/reconciliacion_agencias_renapsi.md`](odkn/rules/reconciliacion_agencias_renapsi.md) y [`odkn/services/renapsi_agentes.md`](odkn/services/renapsi_agentes.md).

## Explorador Web Editorial (Oferta y Demanda)

El directorio [`dashboard/`](dashboard/) implementa un explorador público minimalista en **Astro 5 + Observable Plot + D3 Geo** (100% *offline-first*, sin CDNs ni rastreadores externos) que cruza:

- **Oferta y absorción observada (`data/`):** `26,767` avisos activos en 6 portales, `282,255` registros diarios de `price_history.parquet` (salidas/rotación, ingresos, rebajas y antigüedad) y el padrón corporativo RENAPSI (`96` sociedades vigentes, `148` agentes vinculados sin CI).
- **Señales estructurales de demanda (`datos-bo`):**
  - **INE — Censo de Población y Vivienda 2024** (archivo completo en Parquet con los 9 departamentos: `4,490,488` viviendas, `82,575` vacantes para alquilar/vender, tenencia en alquiler/anticrético/propia en pago).
  - **ASFI — Cartera de créditos a unidades económicas (2012–2021, USD)** en construcción y servicios inmobiliarios empresariales (`dashboard/src/data/demanda_referencia.json`).
  - **BCB y mercado P2P (2024–2026):** brecha entre paridad fija histórica (`Bs 6,96`), referencial BCB, oficial de compra (`Bs 11,68`) y mercado P2P (`Bs 11,50`).

```bash
# 1. Sincronizar datos en modo solo lectura (data/ -> dashboard/public/data/)
uv run --no-project --with pyarrow --with duckdb --with pyyaml python3 dashboard/scripts/sync_data.py

# 2. Vista previa local y compilación estática
cd dashboard
npm ci
npm run dev      # http://localhost:4321/
npm run build    # salida estática en dashboard/dist/

# 3. Verificación automática con Playwright (5 rutas × escritorio y móvil)
npx playwright install --with-deps chromium
BASE_PATH=/inmobiliaria-bo/ npm run verify
```

El workflow [`.github/workflows/deploy-pages.yml`](.github/workflows/deploy-pages.yml) sincroniza los datos, compila Astro 5 con `SITE_URL`/`BASE_PATH` dinámicos, ejecuta Playwright en cada PR/push y publica `odkn/` junto al sitio estático en GitHub Pages.

