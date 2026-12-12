# Inmobiliaria Bolivia — Base de Datos Abierta y Extractores ODKN

Base de datos abierta y armonizada de oferta inmobiliaria en Bolivia (**alquiler, anticrético, venta, alquiler temporal y preventa**) estructurada bajo el estándar **OKF v0.3 / ODKN v0.3–v0.4** ([`andres-chirinos/odkn`](https://github.com/andres-chirinos/odkn)) y actualizada automáticamente mediante extractores ligeros en **GitHub Actions** (sin navegadores headless).

## Fuentes Cubiertas

Todos los extractores son independientes, usan únicamente HTTP (`requests` + `BeautifulSoup`), excluyen datos personales de agentes (sin teléfonos/correos) y normalizan hacia un único esquema canónico de 35 columnas:

| Código | Portal | Volumen aprox. | Técnica de extracción (sin navegador) | Modalidades |
| :--- | :--- | :---: | :--- | :--- |
| `c21` | [Century 21 Bolivia](https://c21.com.bo/) | ~6,200 | JSON nativo (`/v/resultados/...?json=true`) con particionado automático por operación × departamento × tipo (tope 15 págs/consulta) | Alquiler/Renta, Venta |
| `alfa` | [ALFA Inmobiliaria](https://alfa.bo/) | ~5,150 | HTML SSR limpio (`/propiedades?tipo_operacion_id={1,2,3}&page=N`) | Alquiler, Anticrético, Venta |
| `remax` | [RE/MAX Bolivia](https://remax.bo/) | ~5,810 | Laravel Inertia JSON (`X-Inertia-Partial-Data: listingsData`) con tipo de cambio de mercado | Alquiler, Anticrético, Venta |
| `infocasas` | [InfoCasas Bolivia](https://www.infocasas.com.bo/) | ~16,600 | Next.js SSR `__NEXT_DATA__` (`fetchResult.searchFast`) | Alquiler, Anticrético, Alquiler temporal, Venta |
| `bieninmuebles` | [Bien Inmuebles](https://www.bieninmuebles.com.bo/) | ~260 | Arreglo JSON embebido `const points` + tarjetas HTML (`/busqueda-mapa`) | Alquiler, Anticrético, Venta |
| `elitegroup` | [Elite Group Bolivia](https://elitegroup.com.bo/) | ~280 | WordPress/Houzez REST API (`/wp-json/wp/v2/properties` + taxonomías) | Alquiler, Anticrético, Venta, Preventa |

> **Nota sobre otras fuentes evaluadas:** `ultracasas.com` actualmente redirige a una página de pausa (`pausanecesaria.ultracasas.com`); `capitalcorp.com.bo` responde `429` a consultas automatizadas; `casa-libre.com.bo` es un agregador secundario que republica avisos de C21 y RE/MAX, por lo que se priorizaron las fuentes primarias para minimizar duplicados.

## Estructura del Repositorio

```text
.
├── .github/workflows/
│   ├── extract-real-estate.yml   # Matriz de 6 jobs independientes (cron diario + manual) + consolidación + validación ODKN
│   └── validate-odkn.yml         # CI de pruebas unitarias y conformidad estricta OKF/ODKN
├── extractors/
│   ├── common.py                 # Esquema canónico (35 cols), normalización boliviana (INE DPA, BOB/USD, FX), CSV/Parquet
│   ├── c21.py                    # Century 21 Bolivia
│   ├── alfa.py                   # ALFA Inmobiliaria Bolivia
│   ├── remax.py                  # RE/MAX Bolivia
│   ├── infocasas.py              # InfoCasas Bolivia
│   ├── bieninmuebles.py          # Bien Inmuebles Bolivia
│   ├── elitegroup.py             # Elite Group Bolivia
│   ├── run.py                    # CLI unificado + consolidación + historial diario de precios
│   └── sync_odkn.py              # Sincronización determinística de SHA-256, tamaños y cobertura temporal en odkn/
├── data/
│   ├── raw/<fuente>.{parquet,csv}# Snapshots individuales por portal
│   ├── listings.{parquet,csv}    # Tabla consolidada más reciente (35 columnas)
│   ├── price_history.parquet     # Serie longitudinal diaria (snapshot_date × listing_uid)
│   └── summary.json              # Resumen de conteos por fuente, operación, departamento y moneda
├── odkn/                         # Bundle ODKN v0.3/v0.4 validado (`odkn validate odkn --json` -> `[]`)
│   ├── index.md                  # Manifiesto OKF v0.3 + x-odkn (TLP:CLEAR, prefijos, type_map)
│   ├── log.md                    # Bitácora append-only
│   ├── .odkn/{access,policy}/    # Sidecars L0 no autoritativos (has_personal_data: false)
│   ├── datasets/                 # listings.md, datapackage.yaml, listings.schema.json, price_history.schema.json
│   ├── classifications/          # departamentos (INE DPA), operaciones, tipos_inmueble, fuentes
│   ├── variables/                # Semántica Contract-First (precio_publicado, tipo_operacion, departamento, superficie_m2)
│   ├── concepts/                 # anticretico, mercado_inmobiliario_bolivia
│   ├── rules/                    # moneda_tipo_cambio (BOB/USD y tipos de cambio divergentes)
│   └── computations/             # Consulta DuckDB sancionada (alquiler_mediano_departamento)
└── tests/
    └── test_extractors.py
```

## Uso Local

```bash
pip install -r requirements.txt

# Prueba rápida (máximo 2 páginas por fuente)
python -m extractors.run --source all --max-pages 2 --consolidate --sync-odkn

# Extraer solo alquiler y anticrético de c21 y alfa
python -m extractors.run --source c21,alfa --operations alquiler,anticretico --consolidate --sync-odkn

# Extracción completa de una sola fuente
python -m extractors.run --source remax --consolidate --sync-odkn
```

## Automatización con GitHub Actions

El workflow [`.github/workflows/extract-real-estate.yml`](.github/workflows/extract-real-estate.yml) se ejecuta diariamente (`06:00 UTC` / `02:00 BOT`) o bajo demanda (`workflow_dispatch`):

1. Lanza **6 jobs paralelos independientes** (`fail-fast: false`), uno por portal. Si un sitio falla temporalmente, los demás completan y se conserva el snapshot previo del portal afectado.
2. El job `consolidate-and-publish` descarga los artefactos, consolida `data/listings.{parquet,csv}`, agrega las observaciones del día en `data/price_history.parquet`, sincroniza los hashes SHA-256 en `odkn/`, ejecuta `odkn validate odkn --json` exigiendo `[]` y realiza commit automático.

## Notas Metodológicas Clave (Bolivia)

- **Bimonetarismo y tipo de cambio:** En Bolivia coexisten avisos en `BOB` y `USD`, y cada portal usa un tipo de cambio distinto para sus conversiones visuales (`6.96` en `c21`, `~11.91` en `remax`). El dataset conserva el precio/moneda original (`price`, `currency`) junto con `exchange_rate_source`. Véase [`odkn/rules/moneda_tipo_cambio.md`](odkn/rules/moneda_tipo_cambio.md).
- **Anticrético:** Separado explícitamente en `operation = 'anticretico'` porque representa un depósito de capital reembolsable, no un canon mensual. Véase [`odkn/concepts/anticretico.md`](odkn/concepts/anticretico.md).
- **Federación en `datos-bo`:** El subdirectorio `odkn/` está listo para registrarse como bundle externo en `datos-bo/bundles.yaml` (`subpath: odkn`).
