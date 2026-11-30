"""Pruebas del webhook y del outbox de mermas hacia el ERP simulado (ADR-0012)."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest

from app.config import limpiar_cache_settings
from app.db.models import Camara, Lote
from app.erp import webhook
from app.services import erp_sync

AHORA = datetime(2026, 12, 2, 19, 10, tzinfo=UTC)
# Mismo vector que erp-sim/tests/test_erp.py: las dos firmas deben coincidir.
FIRMA_VECTOR = "sha256=842abc46f660f73c12ad69cbd6f7060a6e62e555493da6202618ef1d15a79499"


@pytest.fixture
def erp_prendido(monkeypatch):
    monkeypatch.setenv("ERP_URL", "https://erp.example.com/")
    monkeypatch.setenv("ERP_WEBHOOK_SECRET", "secreto")
    limpiar_cache_settings()
    yield
    limpiar_cache_settings()


class ResultadoFalso:
    def __init__(self, filas):
        self._filas = filas

    def all(self):
        return self._filas


class SesionFalsa:
    def __init__(self, lotes, camara):
        self.lotes = lotes
        self.camara = camara
        self.commits = 0
        self.consultas = []

    def scalars(self, consulta):
        self.consultas.append(consulta)
        return ResultadoFalso(self.lotes)

    def get(self, _modelo, _ident):
        return self.camara

    def commit(self):
        self.commits += 1


def _camara() -> Camara:
    return Camara(id=1, restaurante_id=1, nombre="Pescados y mariscos")


def _lote(**cambios) -> Lote:
    datos = {
        "id": 12,
        "producto": "Huachinango",
        "camara_id": 1,
        "cantidad": Decimal("8.50"),
        "unidad": "kg",
        "costo_total_mxn": Decimal("1530.00"),
        "caducidad": date(2026, 12, 5),
        "estado": "merma",
        "merma_en": AHORA,
        "erp_estado": "pendiente",
        "erp_intentos": 0,
    }
    datos.update(cambios)
    return Lote(**datos)


def test_firma_coincide_con_el_vector_del_erp():
    assert webhook.firmar("secreto", "1700000000", b'{"evento_id":"merma-1"}') == FIRMA_VECTOR


def test_evento_merma_lleva_lo_que_el_erp_necesita():
    evento = webhook.evento_merma(_lote(), _camara())

    assert evento == {
        "evento_id": "merma-12",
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


def test_marcar_pendiente_solo_con_el_erp_prendido(monkeypatch):
    monkeypatch.delenv("ERP_URL", raising=False)
    limpiar_cache_settings()
    lote = _lote(erp_estado=None)
    erp_sync.marcar_pendiente(lote)
    assert lote.erp_estado is None

    monkeypatch.setenv("ERP_URL", "https://erp.example.com")
    monkeypatch.setenv("ERP_WEBHOOK_SECRET", "secreto")
    limpiar_cache_settings()
    erp_sync.marcar_pendiente(lote)
    assert lote.erp_estado == "pendiente"
    limpiar_cache_settings()


def test_sin_erp_no_hace_nada(monkeypatch):
    monkeypatch.delenv("ERP_URL", raising=False)
    limpiar_cache_settings()
    sesion = SesionFalsa([_lote()], _camara())

    assert erp_sync.sincronizar_mermas(sesion, enviar=lambda *_: (200, {})) == 0
    assert sesion.consultas == []


def test_envia_firmado_y_guarda_la_referencia(erp_prendido):
    enviados = []

    def enviar(url, cuerpo, cabeceras):
        enviados.append((url, cuerpo, cabeceras))
        return 200, {"referencia": "OC-00001", "ajuste_id": 1, "duplicado": False}

    lote = _lote()
    sesion = SesionFalsa([lote], _camara())

    assert erp_sync.sincronizar_mermas(sesion, ahora=AHORA, enviar=enviar) == 1

    ((url, cuerpo, cabeceras),) = enviados
    assert url == "https://erp.example.com/webhooks/merma"
    assert json.loads(cuerpo)["evento_id"] == "merma-12"
    marca = cabeceras["X-FrioTrack-Timestamp"]
    assert cabeceras["X-FrioTrack-Firma"] == webhook.firmar("secreto", marca, cuerpo)
    assert lote.erp_estado == "enviado"
    assert lote.erp_referencia == "OC-00001"
    assert lote.erp_sincronizado_en == AHORA
    assert lote.erp_intentos == 1
    assert sesion.commits == 1


def test_error_del_erp_queda_para_reintento(erp_prendido):
    lote = _lote()
    sesion = SesionFalsa([lote], _camara())

    assert erp_sync.sincronizar_mermas(sesion, enviar=lambda *_: (503, {})) == 0

    assert lote.erp_estado == "error"
    assert lote.erp_referencia is None
    assert lote.erp_intentos == 1


def test_erp_caido_no_rompe_y_queda_en_error(erp_prendido):
    def enviar(*_):
        raise httpx.ConnectError("sin red")

    lote = _lote()
    sesion = SesionFalsa([lote], _camara())

    assert erp_sync.sincronizar_mermas(sesion, enviar=enviar) == 0
    assert lote.erp_estado == "error"
    assert sesion.commits == 1


def test_consulta_toma_pendientes_y_errores_con_skip_locked(erp_prendido):
    sesion = SesionFalsa([], _camara())

    erp_sync.sincronizar_mermas(sesion, enviar=lambda *_: (200, {}))

    sql = str(sesion.consultas[0].compile(compile_kwargs={"literal_binds": True}))
    assert "erp_estado IN ('pendiente', 'error')" in sql
    assert f"erp_intentos < {erp_sync.MAX_INTENTOS}" in sql
