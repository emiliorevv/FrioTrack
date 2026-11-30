"""Mini ERP simulado de FríoTrack (ADR-0012).

Servicio aparte que representa el sistema empresarial del restaurante. Recibe
las mermas de FríoTrack por un webhook firmado con HMAC-SHA256 y por cada una:

- registra un **ajuste de inventario** (salida por merma, con su costo), y
- genera una **orden de compra** para reponer el producto.

`GET /` muestra las dos tablas en una página simple para la demo.

Variables de entorno:
- ``DATABASE_URL``: Postgres (Supabase) en producción; SQLite local por defecto.
- ``ERP_WEBHOOK_SECRET``: secreto compartido con la API de FríoTrack.
"""

import hashlib
import hmac
import html
import json
import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import DateTime, Integer, Numeric, Text, create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

# Un webhook más viejo que esto se rechaza para que no se pueda reenviar uno capturado.
TOLERANCIA_SEG = 300
CABECERA_TS = "X-FrioTrack-Timestamp"
CABECERA_FIRMA = "X-FrioTrack-Firma"


# --- Firma ------------------------------------------------------------------


def firmar(secreto: str, timestamp: str, cuerpo: bytes) -> str:
    """`sha256=<hex>` de HMAC-SHA256 sobre ``"<timestamp>." + cuerpo``.

    Es el mismo esquema que usa la API de FríoTrack (`app/erp/webhook.py`).
    """
    mensaje = timestamp.encode("utf-8") + b"." + cuerpo
    return "sha256=" + hmac.new(secreto.encode("utf-8"), mensaje, hashlib.sha256).hexdigest()


def verificar_firma(
    secreto: str, timestamp: str | None, firma: str | None, cuerpo: bytes, ahora: float
) -> bool:
    """True si la firma es válida y el timestamp está dentro de la tolerancia."""
    if not secreto or not timestamp or not firma:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    if abs(ahora - ts) > TOLERANCIA_SEG:
        return False
    return hmac.compare_digest(firmar(secreto, timestamp, cuerpo), firma)


# --- Base de datos -----------------------------------------------------------


class Base(DeclarativeBase):
    pass


class AjusteInventario(Base):
    """Salida de inventario por merma, con su costo."""

    __tablename__ = "erp_ajustes_inventario"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Idempotencia: el mismo evento de FríoTrack no genera dos ajustes.
    evento_id: Mapped[str] = mapped_column(Text, unique=True)
    restaurante_id: Mapped[int] = mapped_column(Integer)
    producto: Mapped[str] = mapped_column(Text)
    cantidad: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    unidad: Mapped[str] = mapped_column(Text)
    costo_mxn: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    motivo: Mapped[str] = mapped_column(Text)
    registrado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OrdenCompra(Base):
    """Orden de compra para reponer el producto perdido."""

    __tablename__ = "erp_ordenes_compra"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folio: Mapped[str] = mapped_column(Text, unique=True)
    ajuste_id: Mapped[int] = mapped_column(Integer, unique=True)
    producto: Mapped[str] = mapped_column(Text)
    cantidad: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    unidad: Mapped[str] = mapped_column(Text)
    costo_estimado_mxn: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    estado: Mapped[str] = mapped_column(Text, default="por_aprobar")
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def _url_base() -> str:
    url = os.getenv("DATABASE_URL", "").strip() or "sqlite:///./erp.db"
    # Supabase entrega `postgresql://`; SQLAlchemy necesita el driver psycopg.
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def crear_engine(url: str | None = None) -> Engine:
    engine = create_engine(url or _url_base(), pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return engine


# --- Esquemas ----------------------------------------------------------------


class LoteEvento(BaseModel):
    id: int
    producto: str = Field(min_length=1, max_length=200)
    cantidad: Decimal = Field(gt=0)
    unidad: str = Field(min_length=1, max_length=20)
    costo_total_mxn: Decimal = Field(ge=0)
    camara: str = ""


class EventoMerma(BaseModel):
    evento_id: str = Field(min_length=1, max_length=100)
    tipo: str
    restaurante_id: int
    merma_en: datetime
    lote: LoteEvento


class RespuestaWebhook(BaseModel):
    referencia: str
    ajuste_id: int
    duplicado: bool


# --- App ---------------------------------------------------------------------


def create_app(engine: Engine | None = None, secreto: str | None = None) -> FastAPI:
    app = FastAPI(title="FríoTrack ERP simulado", version="1.0.0")
    motor = engine or crear_engine()
    fabrica = sessionmaker(bind=motor, expire_on_commit=False)
    clave = secreto if secreto is not None else os.getenv("ERP_WEBHOOK_SECRET", "")

    def get_db() -> Iterator[Session]:
        with fabrica() as sesion:
            yield sesion

    Db = Annotated[Session, Depends(get_db)]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhooks/merma", response_model=RespuestaWebhook)
    async def recibir_merma(
        request: Request,
        db: Db,
        timestamp: Annotated[str | None, Header(alias=CABECERA_TS)] = None,
        firma: Annotated[str | None, Header(alias=CABECERA_FIRMA)] = None,
    ) -> RespuestaWebhook:
        """Registra el ajuste y la orden de compra de una merma.

        401 si la firma no es válida o el webhook es viejo; 422 si el cuerpo no
        es un evento de merma. Es idempotente por `evento_id`: reenviar el mismo
        evento regresa la misma referencia con `duplicado: true`.
        """
        cuerpo = await request.body()
        if not verificar_firma(clave, timestamp, firma, cuerpo, time.time()):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Firma del webhook inválida o expirada.",
            )
        try:
            evento = EventoMerma.model_validate(json.loads(cuerpo))
        except (ValueError, ValidationError) as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="El cuerpo no es un evento de merma válido.",
            ) from error
        if evento.tipo != "merma":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Solo se aceptan eventos de tipo merma.",
            )

        existente = db.scalar(
            select(AjusteInventario).where(AjusteInventario.evento_id == evento.evento_id)
        )
        if existente is not None:
            orden = db.scalar(select(OrdenCompra).where(OrdenCompra.ajuste_id == existente.id))
            return RespuestaWebhook(
                referencia=orden.folio if orden else "", ajuste_id=existente.id, duplicado=True
            )

        ahora = datetime.now(UTC)
        lote = evento.lote
        ajuste = AjusteInventario(
            evento_id=evento.evento_id,
            restaurante_id=evento.restaurante_id,
            producto=lote.producto,
            cantidad=lote.cantidad,
            unidad=lote.unidad,
            costo_mxn=lote.costo_total_mxn,
            motivo=f"Merma por cadena de frío ({lote.camara or 'cámara'})",
            registrado_en=ahora,
        )
        db.add(ajuste)
        db.flush()
        orden = OrdenCompra(
            folio=f"OC-{ajuste.id:05d}",
            ajuste_id=ajuste.id,
            producto=lote.producto,
            cantidad=lote.cantidad,
            unidad=lote.unidad,
            costo_estimado_mxn=lote.costo_total_mxn,
            estado="por_aprobar",
            creada_en=ahora,
        )
        db.add(orden)
        db.commit()
        return RespuestaWebhook(referencia=orden.folio, ajuste_id=ajuste.id, duplicado=False)

    @app.get("/api/ordenes")
    def listar_ordenes(db: Db) -> list[dict[str, Any]]:
        filas = db.scalars(select(OrdenCompra).order_by(OrdenCompra.id.desc()).limit(50)).all()
        return [
            {
                "folio": fila.folio,
                "producto": fila.producto,
                "cantidad": float(fila.cantidad),
                "unidad": fila.unidad,
                "costo_estimado_mxn": float(fila.costo_estimado_mxn),
                "estado": fila.estado,
                "creada_en": fila.creada_en.isoformat(),
            }
            for fila in filas
        ]

    @app.get("/", response_class=HTMLResponse)
    def inicio(db: Db) -> str:
        ajustes = db.scalars(
            select(AjusteInventario).order_by(AjusteInventario.id.desc()).limit(50)
        ).all()
        ordenes = db.scalars(select(OrdenCompra).order_by(OrdenCompra.id.desc()).limit(50)).all()
        return _pagina(ajustes, ordenes)

    return app


def _mxn(valor: Decimal) -> str:
    return f"${valor:,.2f}"


def _fecha(valor: datetime) -> str:
    return valor.strftime("%d/%m/%Y %H:%M")


def _pagina(ajustes: list[AjusteInventario], ordenes: list[OrdenCompra]) -> str:
    e = html.escape
    filas_ordenes = "".join(
        f"<tr><td>{e(o.folio)}</td><td>{e(o.producto)}</td>"
        f"<td>{o.cantidad} {e(o.unidad)}</td><td>{_mxn(o.costo_estimado_mxn)}</td>"
        f"<td><span class='pill'>Por aprobar</span></td><td>{_fecha(o.creada_en)}</td></tr>"
        for o in ordenes
    ) or "<tr><td colspan='6' class='vacio'>Sin órdenes todavía.</td></tr>"
    filas_ajustes = "".join(
        f"<tr><td>AJ-{a.id:05d}</td><td>{e(a.producto)}</td>"
        f"<td>−{a.cantidad} {e(a.unidad)}</td><td>{_mxn(a.costo_mxn)}</td>"
        f"<td>{e(a.motivo)}</td><td>{_fecha(a.registrado_en)}</td></tr>"
        for a in ajustes
    ) or "<tr><td colspan='6' class='vacio'>Sin ajustes todavía.</td></tr>"
    total = sum((a.costo_mxn for a in ajustes), Decimal("0"))
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="15">
<title>ERP del restaurante</title>
<style>
body{{margin:0;font-family:system-ui,sans-serif;background:#f4f5f7;color:#1d2433}}
header{{background:#1d3557;color:#fff;padding:16px 20px}}
header h1{{margin:0;font-size:1.2rem}} header p{{margin:4px 0 0;opacity:.8;font-size:.85rem}}
main{{padding:16px;max-width:1000px;margin:0 auto}}
.kpi{{background:#fff;border-radius:10px;padding:12px 16px;margin-bottom:16px;
box-shadow:0 1px 3px #0001}}
section{{background:#fff;border-radius:10px;padding:12px;margin-bottom:16px;overflow-x:auto;
box-shadow:0 1px 3px #0001}}
h2{{font-size:1rem;margin:4px 4px 10px}}
table{{width:100%;border-collapse:collapse;font-size:.85rem}}
th,td{{text-align:left;padding:8px;border-bottom:1px solid #e5e7eb;white-space:nowrap}}
th{{color:#5b6475;font-weight:600}} .vacio{{color:#8a93a3;text-align:center}}
.pill{{background:#fff4d6;color:#8a5a00;border-radius:999px;padding:2px 8px}}
</style></head><body>
<header><h1>ERP del restaurante · Compras e inventario</h1>
<p>Sistema empresarial simulado. Recibe las mermas de FríoTrack por webhook firmado.</p></header>
<main>
<div class="kpi">Merma registrada: <strong>{_mxn(total)}</strong> en {len(ajustes)} ajustes</div>
<section><h2>Órdenes de compra</h2><table>
<tr><th>Folio</th><th>Producto</th><th>Cantidad</th><th>Costo estimado</th><th>Estado</th>
<th>Creada</th></tr>{filas_ordenes}</table></section>
<section><h2>Ajustes de inventario</h2><table>
<tr><th>Ajuste</th><th>Producto</th><th>Cantidad</th><th>Costo</th><th>Motivo</th>
<th>Registrado</th></tr>{filas_ajustes}</table></section>
</main></body></html>"""

