"""Pruebas del playbook SOAR: pasos, listado y atención de incidentes (ADR-0013)."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app import soar
from app.config import limpiar_cache_settings
from app.core.auth import get_restaurante_id
from app.db.models import AlertaSeguridad, Incidente
from app.db.session import get_db
from app.main import create_app
from app.services.incidentes import abrir_incidente, atender_incidente

AHORA = datetime(2026, 12, 2, 19, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _sin_cache_settings():
    limpiar_cache_settings()
    yield
    limpiar_cache_settings()


class ResultadoFalso:
    def __init__(self, filas: list[object]) -> None:
        self._filas = filas

    def all(self) -> list[object]:
        return self._filas


class SesionFalsa:
    """Sesión falsa: `scalar` da el total de restaurantes, `scalars` y `get` los incidentes."""

    def __init__(
        self,
        *,
        restaurantes: int = 1,
        incidentes: list[Incidente] | None = None,
        obtener: Incidente | None = None,
    ) -> None:
        self.restaurantes = restaurantes
        self.incidentes = incidentes or []
        self.obtener = obtener
        self.commits = 0

    def scalar(self, _sentencia: object) -> int:
        return self.restaurantes

    def scalars(self, _sentencia: object) -> ResultadoFalso:
        return ResultadoFalso(self.incidentes)

    def get(self, _modelo: object, _ident: int) -> Incidente | None:
        return self.obtener

    def commit(self) -> None:
        self.commits += 1


def _cliente(sesion: SesionFalsa, restaurante_id: int | None = None) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: sesion
    if restaurante_id is not None:
        app.dependency_overrides[get_restaurante_id] = lambda: restaurante_id
    return TestClient(app)


def _alerta(**cambios: object) -> AlertaSeguridad:
    datos: dict[str, object] = {
        "id": 3,
        "regla_id": "3b8e2f6a-9c41-4d7e-8a15-2f6c0d9e7b41",
        "regla": "Fuerza bruta de credenciales en la API",
        "severidad": "high",
        "ts": AHORA,
        "ip_origen": "198.51.100.7",
        "detalle": {"clave": "ip:198.51.100.7", "intentos": 14, "ventana_s": 300},
        "accion": soar.ACCION_BLOQUEAR_IP,
    }
    datos.update(cambios)
    return AlertaSeguridad(**datos)


def _incidente(alerta: AlertaSeguridad | None = None) -> Incidente:
    incidente = abrir_incidente(alerta or _alerta(), AHORA)
    incidente.id = 11
    return incidente


# --- app.soar -----------------------------------------------------------------


def test_pasos_iniciales_bloqueo_de_ip():
    pasos = soar.pasos_iniciales(
        soar.ACCION_BLOQUEAR_IP, "198.51.100.7", {"intentos": 14, "ventana_s": 300}
    )

    assert [p.orden for p in pasos] == [1, 2, 3, 4, 5]
    assert [p.paso for p in pasos] == ["contener", "evidencia", "notificar", "atencion", "cierre"]
    assert [p.estado for p in pasos] == ["ok", "ok", "ok", "pendiente", "pendiente"]
    assert pasos[0].detalle == "IP 198.51.100.7 bloqueada 60 min en la API"
    assert pasos[1].detalle == "14 intentos fallidos en 300 s"


def test_pasos_iniciales_revocar_token():
    pasos = soar.pasos_iniciales(
        soar.ACCION_REVOCAR_TOKEN, "203.0.113.9", {"sensor_id": "S-PES-01"}
    )

    assert pasos[0].detalle == "Token del sensor S-PES-01 revocado"
    assert pasos[1].detalle == "Sensor S-PES-01"


def test_pasos_iniciales_lectura_sospechosa():
    pasos = soar.pasos_iniciales(
        soar.ACCION_MARCAR_LECTURAS,
        None,
        {"lectura_id": 90, "camara_id": 2, "delta_c": 12.5, "segundos": 30},
    )

    assert pasos[0].detalle == "Lectura 90 de la cámara 2 marcada como sospechosa"
    assert pasos[1].detalle == "Salto de 12.5 °C en 30 s"


def test_contencion_simulada_lo_dice():
    pasos = soar.pasos_iniciales(soar.ACCION_BLOQUEAR_IP, "203.0.113.66", {"simulado": True})

    assert pasos[0].detalle == (
        "Simulado en la demo: IP 203.0.113.66 bloqueada 60 min en la API (sin efecto real)"
    )


def test_abrir_incidente_fecha_solo_los_pasos_hechos():
    incidente = _incidente()

    assert incidente.estado == "abierto"
    assert incidente.playbook == soar.PLAYBOOK
    assert [p.ts for p in incidente.pasos] == [AHORA, AHORA, AHORA, None, None]


def test_atender_incidente_cierra_y_completa_los_pasos():
    incidente = _incidente()
    despues = datetime(2026, 12, 2, 19, 5, tzinfo=UTC)

    atender_incidente(incidente, "jefe", "Era el script de la demo", despues)

    assert incidente.estado == "cerrado"
    assert incidente.cerrado_en == despues
    assert incidente.cerrado_por == "jefe"
    assert [p.estado for p in incidente.pasos] == ["ok"] * 5
    assert incidente.pasos[3].detalle == "Atendido por jefe: Era el script de la demo"
    assert incidente.pasos[4].ts == despues


# --- GET /api/seguridad/incidentes ------------------------------------------


def test_listar_incidentes_con_su_linea_de_tiempo():
    sesion = SesionFalsa(incidentes=[_incidente()])

    with _cliente(sesion) as cliente:
        respuesta = cliente.get("/api/seguridad/incidentes")

    assert respuesta.status_code == 200
    (cuerpo,) = respuesta.json()
    assert cuerpo["id"] == 11
    assert cuerpo["estado"] == "abierto"
    assert cuerpo["alerta"]["ip_origen"] == "198.51.100.7"
    assert [p["paso"] for p in cuerpo["pasos"]] == [
        "contener",
        "evidencia",
        "notificar",
        "atencion",
        "cierre",
    ]
    assert cuerpo["pasos"][3]["ts"] is None


def test_listar_incidentes_vacio_con_dos_restaurantes():
    sesion = SesionFalsa(restaurantes=2, incidentes=[_incidente()])

    with _cliente(sesion) as cliente:
        respuesta = cliente.get("/api/seguridad/incidentes")

    assert respuesta.json() == []


def test_listar_incidentes_vacio_para_otro_tenant():
    sesion = SesionFalsa(incidentes=[_incidente()])

    with _cliente(sesion, restaurante_id=2) as cliente:
        respuesta = cliente.get("/api/seguridad/incidentes")

    assert respuesta.json() == []


# --- POST /api/seguridad/incidentes/{id}/atender ----------------------------


def test_atender_cierra_el_incidente():
    sesion = SesionFalsa(obtener=_incidente())

    with _cliente(sesion) as cliente:
        respuesta = cliente.post("/api/seguridad/incidentes/11/atender", json={"nota": "Revisado"})

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["estado"] == "cerrado"
    assert cuerpo["cerrado_por"] == "jefe"
    assert cuerpo["pasos"][3]["detalle"] == "Atendido por jefe: Revisado"
    assert sesion.commits == 1


def test_atender_un_incidente_cerrado_regresa_409():
    incidente = _incidente()
    atender_incidente(incidente, "jefe", None, AHORA)
    sesion = SesionFalsa(obtener=incidente)

    with _cliente(sesion) as cliente:
        respuesta = cliente.post("/api/seguridad/incidentes/11/atender", json={})

    assert respuesta.status_code == 409
    assert sesion.commits == 0


def test_atender_inexistente_regresa_404():
    with _cliente(SesionFalsa()) as cliente:
        respuesta = cliente.post("/api/seguridad/incidentes/99/atender", json={})

    assert respuesta.status_code == 404


def test_atender_desde_otro_tenant_regresa_404():
    sesion = SesionFalsa(obtener=_incidente())

    with _cliente(sesion, restaurante_id=2) as cliente:
        respuesta = cliente.post("/api/seguridad/incidentes/11/atender", json={})

    assert respuesta.status_code == 404
    assert sesion.commits == 0
