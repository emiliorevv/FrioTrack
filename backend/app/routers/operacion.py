"""Alertas operativas, KPIs del dashboard y alertas de seguridad."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import soar
from app.core.auth import RestauranteId, get_current_user, require_rol
from app.db.base import utcnow
from app.db.models import (
    RESTAURANTE_DEMO_ID,
    Alerta,
    AlertaSeguridad,
    Camara,
    Incidente,
    Restaurante,
    Usuario,
)
from app.db.session import get_db
from app.realtime.bus import bus
from app.routers.camaras import camara_del_restaurante
from app.schemas.operacion import (
    AlertaSalida,
    AlertaSeguridadSalida,
    IncidenteSalida,
    KpisSalida,
    alerta_salida,
    alerta_seguridad_salida,
    incidente_salida,
)
from app.services.incidentes import atender_incidente
from app.services.kpis import calcular_kpis

router = APIRouter(prefix="/api", tags=["operacion"], dependencies=[Depends(get_current_user)])

SesionDb = Annotated[Session, Depends(get_db)]
JefeCocina = Annotated[Usuario | None, Depends(require_rol("jefe_cocina", "dueno"))]


class AtenderEntrada(BaseModel):
    """Cuerpo de `POST /alertas/{id}/atender`; la nota es opcional."""

    nota: str | None = None


# Con AUTH_REQUERIDA=0 estos endpoints quedan abiertos; con 1 exigen JWT.
@router.get("/alertas", response_model=list[AlertaSalida])
def listar_alertas(
    db: SesionDb,
    restaurante_id: RestauranteId,
    activas: bool = False,
    limite: int = Query(50, ge=1, le=200),
) -> list[AlertaSalida]:
    """Lista las alertas del restaurante de la más reciente a la más antigua.

    `activas` filtra las que siguen abiertas; `limite` acota cuántas se
    devuelven y por defecto son 50 (máximo 200).
    """
    consulta = (
        select(Alerta)
        .join(Camara, Camara.id == Alerta.camara_id)
        .where(Camara.restaurante_id == restaurante_id)
        .order_by(Alerta.abierta_en.desc(), Alerta.id.desc())
    )
    if activas:
        consulta = consulta.where(Alerta.cerrada_en.is_(None))
    consulta = consulta.limit(limite)
    return [alerta_salida(alerta) for alerta in db.scalars(consulta).all()]


@router.post("/alertas/{alerta_id}/atender", response_model=AlertaSalida)
def atender_alerta(
    alerta_id: int,
    entrada: AtenderEntrada,
    db: SesionDb,
    usuario: JefeCocina,
    restaurante_id: RestauranteId,
) -> AlertaSalida:
    """Marca quién atendió la alerta y cuándo; no la cierra.

    Es idempotente: si la alerta ya estaba atendida conserva `atendida_en` y
    `atendida_por` (para no empeorar el KPI de tiempo de respuesta) y solo
    actualiza la nota cuando viene en el cuerpo. Solo pueden llamarlo los roles
    `jefe_cocina` o `dueno` cuando la autenticación está activa. Una alerta de otro
    restaurante responde 404, igual que una inexistente.
    """
    alerta = db.get(Alerta, alerta_id)
    if alerta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alerta no encontrada")
    # La alerta hereda el tenant de su cámara; el helper responde 404 si es ajena.
    camara = camara_del_restaurante(
        db,
        alerta.camara_id,
        restaurante_id,
        detalle="Alerta no encontrada",
    )
    if alerta.cerrada_en is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="La alerta ya está cerrada"
        )

    if alerta.atendida_en is not None:
        if entrada.nota is not None:
            alerta.nota = entrada.nota
            db.commit()
            bus.publicar(
                "alerta_cerrada",
                alerta_salida(alerta).model_dump(),
                camara.restaurante_id,
            )
        return alerta_salida(alerta)

    if usuario is None:
        # Sin JWT (AUTH_REQUERIDA=0) se atribuye al primer `jefe_cocina` del
        # restaurante de la petición, que en la demo es el usuario `jefe`.
        usuario = db.scalar(
            select(Usuario)
            .where(
                Usuario.rol == "jefe_cocina",
                Usuario.restaurante_id == restaurante_id,
            )
            .order_by(Usuario.id)
            .limit(1)
        )
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "No hay un usuario con rol jefe_cocina; carga el seed (usuario «jefe») "
                "para poder atender alertas."
            ),
        )

    alerta.atendida_por = usuario.id
    alerta.atendida_en = utcnow()
    if entrada.nota is not None:
        alerta.nota = entrada.nota
    db.commit()

    # El contrato dice que `alerta_cerrada` también se manda cuando la atienden.
    salida = alerta_salida(alerta)
    bus.publicar("alerta_cerrada", salida.model_dump(), camara.restaurante_id)
    return salida


# Con AUTH_REQUERIDA=0 este endpoint queda abierto; con 1 exige JWT.
@router.get("/kpis", response_model=KpisSalida)
def obtener_kpis(db: SesionDb, restaurante_id: RestauranteId) -> KpisSalida:
    """Calcula los KPIs del restaurante a partir de lecturas, alertas y lotes."""
    return KpisSalida(**calcular_kpis(db, restaurante_id))


# Con AUTH_REQUERIDA=0 este endpoint queda abierto; con 1 exige JWT.
@router.get("/seguridad/alertas", response_model=list[AlertaSeguridadSalida])
def listar_alertas_seguridad(
    db: SesionDb,
    restaurante_id: RestauranteId,
) -> list[AlertaSeguridadSalida]:
    """Devuelve las últimas 20 alertas del detector SIEM.

    El SIEM es de plataforma y todavía no guarda el restaurante de cada
    hallazgo. Mientras solo exista el restaurante demo, el demo puede ver el
    feed; en cuanto hay un segundo restaurante nadie lo ve (fail closed) para no
    filtrar usuarios, IPs y detalles de un tenant a otro. Se aislará cuando el
    detector sea tenant-aware.
    """
    if not _siem_visible(db, restaurante_id):
        return []
    filas = db.scalars(
        select(AlertaSeguridad)
        .order_by(AlertaSeguridad.ts.desc(), AlertaSeguridad.id.desc())
        .limit(20)
    ).all()
    return [alerta_seguridad_salida(fila) for fila in filas]


def _siem_visible(db: Session, restaurante_id: int) -> bool:
    """Si el restaurante puede ver el feed del SIEM (ver `listar_alertas_seguridad`)."""
    if restaurante_id != RESTAURANTE_DEMO_ID:
        return False
    total_restaurantes = db.scalar(select(func.count()).select_from(Restaurante))
    return total_restaurantes == 1


@router.get("/seguridad/incidentes", response_model=list[IncidenteSalida])
def listar_incidentes(
    db: SesionDb,
    restaurante_id: RestauranteId,
) -> list[IncidenteSalida]:
    """Últimos 20 incidentes del playbook SOAR con su línea de tiempo (ADR-0013).

    Sigue la misma regla de visibilidad que `GET /seguridad/alertas`.
    """
    if not _siem_visible(db, restaurante_id):
        return []
    filas = db.scalars(
        select(Incidente)
        .options(selectinload(Incidente.pasos), selectinload(Incidente.alerta))
        .order_by(Incidente.abierto_en.desc(), Incidente.id.desc())
        .limit(20)
    ).all()
    return [incidente_salida(fila) for fila in filas]


@router.post("/seguridad/incidentes/{incidente_id}/atender", response_model=IncidenteSalida)
def atender_incidente_seguridad(
    incidente_id: int,
    entrada: AtenderEntrada,
    db: SesionDb,
    usuario: JefeCocina,
    restaurante_id: RestauranteId,
) -> IncidenteSalida:
    """Completa los pasos de atención y cierre del playbook.

    Solo `jefe_cocina` o `dueno` con la autenticación activa. Un incidente que
    el restaurante no puede ver responde 404, igual que uno inexistente, y uno
    ya cerrado responde 409.
    """
    incidente = db.get(Incidente, incidente_id) if _siem_visible(db, restaurante_id) else None
    if incidente is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incidente no encontrado"
        )
    if incidente.estado == soar.INCIDENTE_CERRADO:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="El incidente ya está cerrado"
        )
    # Sin JWT (AUTH_REQUERIDA=0) se atribuye al usuario `jefe` de la demo.
    nombre = usuario.usuario if usuario is not None else "jefe"
    atender_incidente(incidente, nombre, entrada.nota, utcnow())
    db.commit()
    return incidente_salida(incidente)
