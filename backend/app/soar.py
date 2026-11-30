"""Playbook SOAR de FríoTrack (ADR-0013).

Lógica pura, sin base de datos ni dependencias fuera de la librería estándar:
la usan la API (demo del ataque y cierre de incidentes) y el detector SIEM
(`security/detector/`), que escribe con psycopg. Así los dos registran
exactamente los mismos pasos.

Cada alerta de seguridad abre un incidente con cinco pasos:

1. ``contener``: la acción automática (bloquear IP, revocar token o marcar la
   lectura). La ejecuta el detector antes de abrir el incidente; si falla, se
   revierte todo y el siguiente ciclo reintenta, así que aquí siempre es ``ok``.
2. ``evidencia``: resumen de lo que disparó la regla.
3. ``notificar``: el aviso al responsable.
4. ``atencion``: queda ``pendiente`` hasta que alguien lo atiende.
5. ``cierre``: se completa junto con la atención.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PLAYBOOK = "respuesta-incidente-v1"

PASO_CONTENER = "contener"
PASO_EVIDENCIA = "evidencia"
PASO_NOTIFICAR = "notificar"
PASO_ATENCION = "atencion"
PASO_CIERRE = "cierre"

ESTADO_OK = "ok"
ESTADO_PENDIENTE = "pendiente"
ESTADO_FALLIDO = "fallido"

INCIDENTE_ABIERTO = "abierto"
INCIDENTE_CERRADO = "cerrado"

# Deben coincidir con las acciones del detector (security/detector/detector.py).
ACCION_BLOQUEAR_IP = "bloquear_ip"
ACCION_REVOCAR_TOKEN = "revocar_token"
ACCION_MARCAR_LECTURAS = "marcar_lecturas"


@dataclass(frozen=True)
class Paso:
    """Un paso del playbook tal como se guarda en `incidente_pasos`."""

    orden: int
    paso: str
    estado: str
    detalle: str


def _contencion(accion: str, ip_origen: str | None, detalle: Mapping[str, Any]) -> str:
    simulado = bool(detalle.get("simulado"))
    if accion == ACCION_BLOQUEAR_IP:
        minutos = detalle.get("bloqueo_min", 60)
        texto = f"IP {ip_origen or '-'} bloqueada {minutos} min en la API"
    elif accion == ACCION_REVOCAR_TOKEN:
        texto = f"Token del sensor {detalle.get('sensor_id', '-')} revocado"
    elif accion == ACCION_MARCAR_LECTURAS:
        texto = (
            f"Lectura {detalle.get('lectura_id', '-')} de la cámara "
            f"{detalle.get('camara_id', '-')} marcada como sospechosa"
        )
    else:
        texto = f"Acción {accion} ejecutada"
    if simulado:
        return f"Simulado en la demo: {texto} (sin efecto real)"
    return texto


def _evidencia(detalle: Mapping[str, Any]) -> str:
    partes: list[str] = []
    if "intentos" in detalle:
        ventana = detalle.get("ventana_s")
        partes.append(
            f"{detalle['intentos']} intentos fallidos"
            + (f" en {ventana} s" if ventana is not None else "")
        )
    if detalle.get("rutas"):
        partes.append("rutas: " + ", ".join(str(r) for r in detalle["rutas"]))
    if "sensor_id" in detalle:
        partes.append(f"sensor {detalle['sensor_id']}")
    if "delta_c" in detalle:
        partes.append(
            f"salto de {detalle['delta_c']} °C en {detalle.get('segundos', '-')} s"
        )
    if not partes:
        return "Detalle de la regla guardado en la alerta"
    texto = "; ".join(partes)
    return texto[0].upper() + texto[1:]


def pasos_iniciales(
    accion: str, ip_origen: str | None, detalle: Mapping[str, Any]
) -> list[Paso]:
    """Los cinco pasos de un incidente recién abierto, ya contenido."""
    return [
        Paso(1, PASO_CONTENER, ESTADO_OK, _contencion(accion, ip_origen, detalle)),
        Paso(2, PASO_EVIDENCIA, ESTADO_OK, _evidencia(detalle)),
        Paso(
            3,
            PASO_NOTIFICAR,
            ESTADO_OK,
            "Aviso en el panel SIEM del dashboard (SMS al responsable en producción)",
        ),
        Paso(
            4,
            PASO_ATENCION,
            ESTADO_PENDIENTE,
            "Esperando a que el dueño o el jefe de cocina lo atienda",
        ),
        Paso(5, PASO_CIERRE, ESTADO_PENDIENTE, "Se cierra al atenderlo"),
    ]


def detalle_atencion(usuario: str, nota: str | None) -> str:
    """Texto del paso de atención cuando alguien atiende el incidente."""
    texto = f"Atendido por {usuario}"
    return f"{texto}: {nota}" if nota else texto


DETALLE_CIERRE = "Incidente cerrado"
