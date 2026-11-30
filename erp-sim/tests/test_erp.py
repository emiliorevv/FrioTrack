"""Pruebas del mini ERP: firma del webhook, idempotencia y página."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from erp import TOLERANCIA_SEG, crear_engine, create_app, firmar, verificar_firma

SECRETO = "secreto-de-prueba"


def _evento(evento_id: str = "merma-12") -> dict:
    return {
        "evento_id": evento_id,
        "tipo": "merma",
        "restaurante_id": 1,
        "merma_en": "2026-12-02T19:10:00+00:00",
        "lote": {
            "id": 12,
            "producto": "Huachinango",
            "cantidad": 8.5,
            "unidad": "kg",
            "costo_total_mxn": 1530.0,
            "camara": "Pescados y mariscos",
        },
    }


@pytest.fixture
def cliente(tmp_path):
    engine = crear_engine(f"sqlite:///{tmp_path / 'erp.db'}")
    return TestClient(create_app(engine, SECRETO))


def _enviar(cliente, cuerpo: dict, *, secreto: str = SECRETO, ts: int | None = None):
    crudo = json.dumps(cuerpo).encode()
    marca = str(ts if ts is not None else int(time.time()))
    return cliente.post(
        "/webhooks/merma",
        content=crudo,
        headers={
            "Content-Type": "application/json",
            "X-FrioTrack-Timestamp": marca,
            "X-FrioTrack-Firma": firmar(secreto, marca, crudo),
        },
    )


def test_firma_valida_y_tolerancia():
    cuerpo = b'{"a":1}'
    firma = firmar(SECRETO, "1000", cuerpo)
    assert firma.startswith("sha256=")
    assert verificar_firma(SECRETO, "1000", firma, cuerpo, 1000 + TOLERANCIA_SEG)
    assert not verificar_firma(SECRETO, "1000", firma, cuerpo, 1001 + TOLERANCIA_SEG)
    assert not verificar_firma(SECRETO, "1000", firma, b'{"a":2}', 1000)
    assert not verificar_firma("", "1000", firma, cuerpo, 1000)
    assert not verificar_firma(SECRETO, "no-es-numero", firma, cuerpo, 1000)


def test_merma_crea_ajuste_y_orden_de_compra(cliente):
    respuesta = _enviar(cliente, _evento())

    assert respuesta.status_code == 200
    assert respuesta.json() == {"referencia": "OC-00001", "ajuste_id": 1, "duplicado": False}
    (orden,) = cliente.get("/api/ordenes").json()
    assert orden["producto"] == "Huachinango"
    assert orden["cantidad"] == 8.5
    assert orden["costo_estimado_mxn"] == 1530.0
    assert orden["estado"] == "por_aprobar"


def test_el_mismo_evento_no_se_duplica(cliente):
    _enviar(cliente, _evento())
    respuesta = _enviar(cliente, _evento())

    assert respuesta.status_code == 200
    assert respuesta.json() == {"referencia": "OC-00001", "ajuste_id": 1, "duplicado": True}
    assert len(cliente.get("/api/ordenes").json()) == 1


def test_firma_con_otro_secreto_regresa_401(cliente):
    respuesta = _enviar(cliente, _evento(), secreto="otro")

    assert respuesta.status_code == 401
    assert cliente.get("/api/ordenes").json() == []


def test_webhook_viejo_regresa_401(cliente):
    respuesta = _enviar(cliente, _evento(), ts=int(time.time()) - TOLERANCIA_SEG - 5)

    assert respuesta.status_code == 401


def test_sin_cabeceras_regresa_401(cliente):
    respuesta = cliente.post("/webhooks/merma", json=_evento())

    assert respuesta.status_code == 401


def test_evento_invalido_regresa_422(cliente):
    evento = _evento()
    evento["lote"]["cantidad"] = -1
    assert _enviar(cliente, evento).status_code == 422

    evento = _evento()
    evento["tipo"] = "compra"
    assert _enviar(cliente, evento).status_code == 422


def test_pagina_lista_la_orden_y_escapa_html(cliente):
    evento = _evento()
    evento["lote"]["producto"] = "<script>x</script>"
    _enviar(cliente, evento)

    pagina = cliente.get("/")

    assert pagina.status_code == 200
    assert "OC-00001" in pagina.text
    assert "&lt;script&gt;" in pagina.text
    assert "<script>x" not in pagina.text


def test_firma_coincide_con_el_vector_del_backend():
    # Mismo vector que backend/tests/test_erp_sync.py: las dos firmas deben coincidir.
    assert firmar("secreto", "1700000000", b'{"evento_id":"merma-1"}') == (
        "sha256=842abc46f660f73c12ad69cbd6f7060a6e62e555493da6202618ef1d15a79499"
    )
