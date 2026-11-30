"""Webhook firmado hacia el ERP simulado (ADR-0012).

Firma: HMAC-SHA256 con `ERP_WEBHOOK_SECRET` sobre ``"<timestamp>." + cuerpo``,
en las cabeceras `X-FrioTrack-Timestamp` y `X-FrioTrack-Firma: sha256=<hex>`.
El ERP (`erp-sim/erp.py`) verifica exactamente lo mismo y rechaza un webhook con
más de 5 minutos.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from app.db.models import Camara, Lote
from app.schemas.utils import iso

CABECERA_TS = "X-FrioTrack-Timestamp"
CABECERA_FIRMA = "X-FrioTrack-Firma"


def firmar(secreto: str, timestamp: str, cuerpo: bytes) -> str:
    """`sha256=<hex>` de HMAC-SHA256 sobre ``"<timestamp>." + cuerpo``."""
    mensaje = timestamp.encode("utf-8") + b"." + cuerpo
    return "sha256=" + hmac.new(secreto.encode("utf-8"), mensaje, hashlib.sha256).hexdigest()


def evento_merma(lote: Lote, camara: Camara) -> dict[str, Any]:
    """Cuerpo del webhook de una merma. `evento_id` hace idempotente el reenvío."""
    return {
        "evento_id": f"merma-{lote.id}",
        "tipo": "merma",
        "restaurante_id": camara.restaurante_id,
        "merma_en": iso(lote.merma_en),
        "lote": {
            "id": lote.id,
            "producto": lote.producto,
            "cantidad": float(lote.cantidad),
            "unidad": lote.unidad,
            "costo_total_mxn": float(lote.costo_total_mxn),
            "camara": camara.nombre,
        },
    }


def serializar(evento: dict[str, Any]) -> bytes:
    """JSON compacto y estable: se firma exactamente lo que se manda."""
    return json.dumps(evento, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
