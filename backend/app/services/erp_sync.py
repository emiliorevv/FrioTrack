"""Outbox de mermas hacia el ERP simulado (ADR-0012).

Cuando un lote pasa a merma queda con `erp_estado = "pendiente"`. Esta función
manda los pendientes (y reintenta los que fallaron) por el webhook firmado. La
llaman el tick del cron cada minuto y la merma manual en segundo plano, así que
si el ERP está dormido o caído la merma no se pierde: se reintenta en el
siguiente tick hasta `MAX_INTENTOS`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import utcnow
from app.db.models import Camara, Lote
from app.erp import webhook

logger = logging.getLogger(__name__)

ERP_PENDIENTE = "pendiente"
ERP_ENVIADO = "enviado"
ERP_ERROR = "error"

MAX_INTENTOS = 10
LIMITE_POR_CORRIDA = 20
# Render Free puede tardar en despertar el ERP; más que esto se reintenta luego.
TIMEOUT_SEG = 8.0

# (url, cuerpo, cabeceras) -> (status, json). Inyectable para las pruebas.
Enviar = Callable[[str, bytes, dict[str, str]], tuple[int, dict]]


def _enviar_httpx(url: str, cuerpo: bytes, cabeceras: dict[str, str]) -> tuple[int, dict]:
    respuesta = httpx.post(url, content=cuerpo, headers=cabeceras, timeout=TIMEOUT_SEG)
    try:
        datos = respuesta.json()
    except ValueError:
        datos = {}
    return respuesta.status_code, datos if isinstance(datos, dict) else {}


def marcar_pendiente(lote: Lote) -> None:
    """Deja el lote listo para mandarse al ERP, si la integración está prendida."""
    if get_settings().erp_habilitado() and lote.erp_estado != ERP_ENVIADO:
        lote.erp_estado = ERP_PENDIENTE


def sincronizar_mermas(
    session: Session,
    *,
    ahora: datetime | None = None,
    enviar: Enviar | None = None,
) -> int:
    """Manda al ERP las mermas pendientes. Regresa cuántas quedaron enviadas.

    Cada lote se confirma por separado: un ERP caído a la mitad no deshace los
    envíos que ya pasaron. `SKIP LOCKED` evita que dos ticks manden el mismo
    lote al mismo tiempo (y aun así el ERP es idempotente por `evento_id`).
    """
    ajustes = get_settings()
    if not ajustes.erp_habilitado():
        return 0
    enviar = enviar or _enviar_httpx
    url = ajustes.erp_url.strip().rstrip("/") + "/webhooks/merma"
    secreto = ajustes.erp_webhook_secret.strip()

    lotes = session.scalars(
        select(Lote)
        .where(
            Lote.estado == "merma",
            Lote.erp_estado.in_((ERP_PENDIENTE, ERP_ERROR)),
            Lote.erp_intentos < MAX_INTENTOS,
        )
        .order_by(Lote.merma_en, Lote.id)
        .limit(LIMITE_POR_CORRIDA)
        .with_for_update(skip_locked=True)
    ).all()

    enviados = 0
    for lote in lotes:
        camara = session.get(Camara, lote.camara_id)
        if camara is None:
            continue
        cuerpo = webhook.serializar(webhook.evento_merma(lote, camara))
        marca = str(int(time.time()))
        cabeceras = {
            "Content-Type": "application/json",
            webhook.CABECERA_TS: marca,
            webhook.CABECERA_FIRMA: webhook.firmar(secreto, marca, cuerpo),
        }
        lote.erp_intentos = (lote.erp_intentos or 0) + 1
        try:
            status, datos = enviar(url, cuerpo, cabeceras)
        except httpx.HTTPError as error:
            logger.warning("No se pudo enviar la merma del lote %s al ERP: %s", lote.id, error)
            status, datos = 0, {}
        if status == 200:
            lote.erp_estado = ERP_ENVIADO
            lote.erp_referencia = str(datos.get("referencia") or "") or None
            lote.erp_sincronizado_en = ahora or utcnow()
            enviados += 1
        else:
            lote.erp_estado = ERP_ERROR
            logger.warning("El ERP respondió %s a la merma del lote %s", status, lote.id)
        session.commit()
    return enviados
