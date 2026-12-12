"""Pruebas unitarias para normalización, parsers de portales y sincronización ODKN."""

from __future__ import annotations

from pathlib import Path

from extractors import alfa, bieninmuebles, c21, common, elitegroup, infocasas, remax
from extractors.sync_odkn import sync_bundle


def test_parse_float_bolivian_formats() -> None:
    assert common.parse_float("2.150.000") == 2150000.0
    assert common.parse_float("3,600 Bs") == 3600.0
    assert common.parse_float("232.56 m²") == 232.56
    assert common.parse_float("573,61") == 573.61
    assert common.parse_float("1.234,56") == 1234.56
    assert common.parse_float("") is None


def test_normalizations() -> None:
    assert common.normalize_currency("Bs") == "BOB"
    assert common.normalize_currency("U$S") == "USD"
    assert common.normalize_currency("$") == "USD"
    assert common.normalize_operation("en renta") == "alquiler"
    assert common.normalize_operation("Anticrético") == "anticretico"
    assert common.normalize_operation("Venta", "Casa en anticrético") == "anticretico"
    assert common.normalize_property_type("Garzonier") == "departamento"
    assert common.normalize_property_type("Lote/Terreno") == "terreno"
    assert common.normalize_department("Quillacollo") == ("03", "Cochabamba")
    assert common.normalize_department("Santa Cruz de la Sierra") == ("07", "Santa Cruz")
    assert common.parse_coords(-17.7833, -63.1821) == (-17.7833, -63.1821)
    assert common.parse_coords(40.7128, -74.0060) == (None, None)


def test_c21_parser_dual_currency_and_fx() -> None:
    sample = {
        "id": "133101",
        "tipoOperacion": "renta",
        "tipoPropiedad": "Departamento",
        "encabezado": "Departamento amoblado en alquiler",
        "urlCorrectaPropiedad": "/propiedad/133101_depto",
        "precios": {
            "contrato": {"precio": 3480, "moneda": "BOB"},
            "vista": {"precio": 500, "moneda": "USD"},
        },
        "estado": "Santa Cruz",
        "municipio": "Santa Cruz de la Sierra",
        "colonia": "Equipetrol",
        "lat": -17.76,
        "lon": -63.19,
        "recamaras": 2,
        "banos": 2,
        "m2C": 80,
        "mascotas": True,
        "nombreAfiliado": "Century 21 Home",
        "fechaAlta": "2026-12-12",
    }
    rec = c21.parse_item(sample, "2026-12-12T00:00:00Z", "2026-12-12")
    assert rec is not None
    assert rec["listing_uid"] == "c21:133101"
    assert rec["operation"] == "alquiler"
    assert rec["price"] == 3480.0
    assert rec["currency"] == "BOB"
    assert rec["price_usd"] == 500.0
    assert rec["exchange_rate_source"] == 6.96
    assert rec["department_code"] == "07"
    assert rec["furnished"] is True
    assert rec["pets_allowed"] is True
    assert rec["price_per_m2"] == 43.5


def test_alfa_html_parser() -> None:
    html = """
    <html><body>
      <div>500 propiedades encontradas</div>
      <article>
        <a href="/propiedades/departamento-cochabamba-cercado-101"></a>
        <span>Alquiler</span>
        <button data-fav-btn data-slug="departamento-cochabamba-cercado-101" data-title="Depto en Queru Queru" data-price="3.500"></button>
        <div><span>Bs</span><span>3.500</span></div>
        <a href="/propiedades/departamento-cochabamba-cercado-101">
          <h3>Depto en Queru Queru</h3>
          <p>Cochabamba, Cochabamba</p>
          <span>2 hab · 2 baños · 73.00 m²</span>
          <span title="Acepta mascotas"></span>
        </a>
      </article>
    </body></html>
    """
    recs, total = alfa.parse_listing_page(html, "alquiler", "2026-12-12T00:00:00Z", "2026-12-12")
    assert total == 500
    assert len(recs) == 1
    r = recs[0]
    assert r["listing_uid"] == "alfa:departamento-cochabamba-cercado-101"
    assert r["operation"] == "alquiler"
    assert r["property_type"] == "departamento"
    assert r["price"] == 3500.0
    assert r["currency"] == "BOB"
    assert r["department_code"] == "03"
    assert r["bedrooms"] == 2
    assert r["bathrooms"] == 2.0
    assert r["area_m2"] == 73.0
    assert r["pets_allowed"] is True


def test_remax_parser_with_market_fx() -> None:
    sample = {
        "id": 69475,
        "MLSID": "125004108-137",
        "slug": "alquiler-departamento-la-paz-sopocachi",
        "date_of_listing": "2026-11-11",
        "hidden_price": False,
        "transaction_type": {"id": 2, "name": "Alquiler"},
        "listing_information": {
            "number_bedrooms": 2,
            "number_bathrooms": 2,
            "construction_area_m": 85.0,
            "land_m2": None,
            "subtype_property": {"id": 10, "name": "Departamento"},
        },
        "location": {
            "latitude": "-16.512",
            "longitude": "-68.128",
            "zone": {"name": "Sopocachi"},
            "city": {
                "name": "La Paz",
                "province": {"name": "Murillo", "state": {"name": "La Paz"}},
            },
        },
        "price": {
            "amount": 500,
            "currency_id": 2,
            "price_in_dollars": 500,
            "exchange_rate_amount": 11.91,
        },
    }
    rec = remax.parse_item(sample, "alquiler", "2026-12-12T00:00:00Z", "2026-12-12")
    assert rec is not None
    assert rec["currency"] == "USD"
    assert rec["exchange_rate_source"] == 11.91
    assert rec["price_bob"] == 5955.0
    assert rec["department_code"] == "02"


def test_infocasas_bieninmuebles_and_elitegroup_parsers() -> None:
    ic = infocasas.parse_item(
        {
            "id": 191534723,
            "title": "DEPTO ALQUILER",
            "link": "/depto/191534723",
            "operation_type": {"name": "Alquiler"},
            "property_type": {"name": "Departamento"},
            "price": {"amount": 650, "currency": {"name": "U$S"}},
            "price_amount_usd": 650,
            "locations": {"state": [{"name": "Santa Cruz"}], "neighbourhood": [{"name": "Hamacas"}]},
            "latitude": -17.74,
            "longitude": -63.16,
            "bedrooms": 2,
            "bathrooms": 2,
            "m2Built": 100,
        },
        "alquiler",
        "2026-12-12T00:00:00Z",
        "2026-12-12",
    )
    assert ic is not None and ic["department_code"] == "07" and ic["price_usd"] == 650.0

    pts = bieninmuebles._extract_points('const points = [{"lat":-17.75,"lng":-63.19,"title":"Depto","url":"https://bieninmuebles.com.bo/inmueble/6569","price":"3,600 Bs","type":"Alquilar"}];')
    assert len(pts) == 1 and pts[0]["price"] == "3,600 Bs"

    eg = elitegroup.parse_item(
        {
            "id": 20116,
            "link": "https://elitegroup.com.bo/propiedad/test",
            "title": {"rendered": "MONOAMBIENTE EN ALQUILER"},
            "property_status": [29],
            "property_type": [72],
            "property_city": [106],
            "property_area": [118],
            "property_meta": {
                "fave_property_price": ["1450"],
                "fave_currency": ["BOB"],
                "fave_property_bedrooms": ["1"],
                "fave_property_bathrooms": ["1"],
                "fave_property_size": ["40"],
                "fave_property_location": ["-17.39,-66.15,15"],
            },
        },
        {
            "status": {29: "Alquiler"},
            "type": {72: "Departamento"},
            "city": {106: "Cochabamba"},
            "area": {118: "Zona Cala Cala"},
        },
        "2026-12-12T00:00:00Z",
        "2026-12-12",
    )
    assert eg is not None and eg["department_code"] == "03" and eg["price_bob"] == 1450.0


def test_odkn_sync_idempotent() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    sync_bundle(repo_root)
    second = sync_bundle(repo_root)
    assert second["updated_files"] == []
