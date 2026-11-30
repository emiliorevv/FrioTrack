"""Incidentes del playbook SOAR con SQLAlchemy (ADR-0013).

El detector SIEM escribe los mismos pasos con psycopg; los dos usan
`app.soar` para que el texto y el orden de los pasos no se separen.
"""

from __future__ import annotations

from datetime import datetime

from app import soar
from app.db.models import AlertaSeguridad, Incidente, IncidentePaso


def abrir_incidente(alerta: AlertaSeguridad, ahora: datetime) -> Incidente:
    """Incidente abierto con los pasos iniciales del playbook para `alerta`.

    No hace commit: se agrega a la sesión junto con la alerta para que los dos
    queden en la misma transacción.
    """
    incidente = Incidente(
        alerta=alerta,
        playbook=soar.PLAYBOOK,
        estado=soar.INCIDENTE_ABIERTO,
        abierto_en=ahora,
    )
    for paso in soar.pasos_iniciales(alerta.accion, alerta.ip_origen, alerta.detalle or {}):
        incidente.pasos.append(
            IncidentePaso(
                orden=paso.orden,
                paso=paso.paso,
                estado=paso.estado,
                detalle=paso.detalle,
                ts=ahora if paso.estado != soar.ESTADO_PENDIENTE else None,
            )
        )
    return incidente


def atender_incidente(
    incidente: Incidente, usuario: str, nota: str | None, ahora: datetime
) -> None:
    """Completa los pasos de atención y cierre, y cierra el incidente."""
    for paso in incidente.pasos:
        if paso.paso == soar.PASO_ATENCION:
            paso.estado = soar.ESTADO_OK
            paso.detalle = soar.detalle_atencion(usuario, nota)
            paso.ts = ahora
        elif paso.paso == soar.PASO_CIERRE:
            paso.estado = soar.ESTADO_OK
            paso.detalle = soar.DETALLE_CIERRE
            paso.ts = ahora
    incidente.estado = soar.INCIDENTE_CERRADO
    incidente.cerrado_en = ahora
    incidente.cerrado_por = usuario
