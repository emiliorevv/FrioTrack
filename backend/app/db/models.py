"""Modelos SQLAlchemy 2.0 de las tablas descritas en docs/modelo-datos.md."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    desc,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utcnow

# Restaurante demo que insertan la migración 0002 y el seed. Hasta que exista el
# sign-up, la demo y las pruebas locales operan siempre sobre este tenant.
RESTAURANTE_DEMO_ID = 1
NOMBRE_RESTAURANTE_DEMO = "FríoTrack Demo"


class Restaurante(Base):
    """Inquilino raíz: los datos operativos cuelgan de un restaurante."""

    __tablename__ = "restaurantes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Camara(Base):
    """Equipo de frío monitoreado y su configuración de tiempos."""

    __tablename__ = "camaras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurante_id: Mapped[int] = mapped_column(ForeignKey("restaurantes.id"), index=True)
    # Solo las cámaras sembradas participan en el tick simulado de la demo.
    es_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    nombre: Mapped[str] = mapped_column(Text)
    rango_min_c: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    rango_max_c: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    min_para_riesgo: Mapped[int] = mapped_column(Integer)
    min_para_merma: Mapped[int] = mapped_column(Integer)
    estado: Mapped[str] = mapped_column(Text, default="en_rango")
    fuera_de_rango_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    puerta_abierta_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Sin ForeignKey a propósito: camaras -> lecturas y lecturas -> camaras forman un ciclo,
    # y SQLAlchemy no puede ordenar el alta de ambas tablas. La integridad la cuida la API.
    ultima_lectura_id: Mapped[int | None] = mapped_column(Integer)

    sensores: Mapped[list[Sensor]] = relationship(back_populates="camara")
    lotes: Mapped[list[Lote]] = relationship(back_populates="camara")
    lecturas: Mapped[list[Lectura]] = relationship(back_populates="camara")
    alertas: Mapped[list[Alerta]] = relationship(back_populates="camara")


class Sensor(Base):
    """Sensor (o gateway) autorizado a escribir telemetría de una cámara."""

    __tablename__ = "sensores"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    token_hash: Mapped[str] = mapped_column(Text)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    # Última lectura real recibida; la mantiene la ingesta para listar sin GROUP BY.
    ultima_lectura_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    camara: Mapped[Camara] = relationship(back_populates="sensores")


class Lectura(Base):
    """Una medición de temperatura, humedad y puerta."""

    __tablename__ = "lecturas"
    __table_args__ = (
        Index("ix_lecturas_camara_id_recibida_en", "camara_id", desc("recibida_en")),
        # Borrado/baja de sensores y filtros por sensor sin escanear la tabla.
        Index("ix_lecturas_sensor_id", "sensor_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    # Sin ForeignKey a propósito: /simulador/tick manda "SIM-CRON", que no es una fila
    # de sensores; la API valida los demás sensor_id contra la tabla.
    sensor_id: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recibida_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    temperatura_c: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    humedad_pct: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    puerta_abierta: Mapped[bool] = mapped_column(Boolean, default=False)
    sospechosa: Mapped[bool] = mapped_column(Boolean, default=False)

    camara: Mapped[Camara] = relationship(back_populates="lecturas")


class Lote(Base):
    """Inventario del restaurante asignado a una cámara.

    No guarda `restaurante_id`: el tenant se deriva de la cámara, igual que en
    `lecturas`, para no tener dos fuentes de verdad que puedan divergir.
    """

    __tablename__ = "lotes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    producto: Mapped[str] = mapped_column(Text)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    cantidad: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    unidad: Mapped[str] = mapped_column(Text)
    costo_total_mxn: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    caducidad: Mapped[date] = mapped_column(Date)
    estado: Mapped[str] = mapped_column(Text, default="ok")
    merma_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Envío de la merma al ERP simulado (ADR-0012): `pendiente`, `enviado` o
    # `error`; null si la merma no se manda (ERP apagado o lote sin merma).
    erp_estado: Mapped[str | None] = mapped_column(Text)
    erp_referencia: Mapped[str | None] = mapped_column(Text)
    erp_intentos: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    erp_sincronizado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    camara: Mapped[Camara] = relationship(back_populates="lotes")


class Alerta(Base):
    """Alerta operativa abierta por temperatura o por puerta.

    No guarda `restaurante_id`: el tenant se deriva de la cámara que la abrió.
    """

    __tablename__ = "alertas"
    __table_args__ = (
        # Una sola alerta abierta por cámara y tipo; las cerradas no participan.
        Index(
            "uq_alertas_abierta_camara_tipo",
            "camara_id",
            "tipo",
            unique=True,
            postgresql_where=text("cerrada_en IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    tipo: Mapped[str] = mapped_column(Text)
    abierta_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    cerrada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    temperatura_max_c: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    atendida_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    atendida_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    nota: Mapped[str | None] = mapped_column(Text)
    sms_enviados: Mapped[int] = mapped_column(Integer, default=0)

    camara: Mapped[Camara] = relationship(back_populates="alertas")
    atendida_por_usuario: Mapped[Usuario | None] = relationship(foreign_keys=[atendida_por])


class Usuario(Base):
    """Usuario del dashboard."""

    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurante_id: Mapped[int] = mapped_column(ForeignKey("restaurantes.id"), index=True)
    usuario: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    rol: Mapped[str] = mapped_column(Text)
    telefono: Mapped[str | None] = mapped_column(Text)


class LogAcceso(Base):
    """Una fila por petición HTTP, en el formato que consume el SIEM."""

    __tablename__ = "logs_acceso"
    __table_args__ = (
        Index("ix_logs_acceso_ruta_status_ts", "ruta", "status", desc("ts")),
        Index("ix_logs_acceso_ip_origen_ts", "ip_origen", desc("ts")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ip_origen: Mapped[str] = mapped_column(Text)
    metodo: Mapped[str] = mapped_column(Text)
    ruta: Mapped[str] = mapped_column(Text)
    status: Mapped[int] = mapped_column(Integer)
    credencial: Mapped[str] = mapped_column(Text)
    sujeto: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str] = mapped_column(Text)
    latencia_ms: Mapped[int] = mapped_column(Integer)


class AlertaSeguridad(Base):
    """Hallazgo del detector SIEM."""

    __tablename__ = "alertas_seguridad"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    regla_id: Mapped[str] = mapped_column(Text)
    regla: Mapped[str] = mapped_column(Text)
    severidad: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ip_origen: Mapped[str | None] = mapped_column(Text)
    detalle: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    accion: Mapped[str] = mapped_column(Text)


class IpBloqueada(Base):
    """IP bloqueada temporalmente por el detector SIEM."""

    __tablename__ = "ips_bloqueadas"

    ip: Mapped[str] = mapped_column(Text, primary_key=True)
    hasta: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    motivo: Mapped[str] = mapped_column(Text)


class Incidente(Base):
    """Incidente que abre el playbook SOAR por cada alerta de seguridad (ADR-0013)."""

    __tablename__ = "incidentes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alerta_id: Mapped[int] = mapped_column(
        ForeignKey("alertas_seguridad.id", ondelete="CASCADE"), unique=True
    )
    playbook: Mapped[str] = mapped_column(Text)
    estado: Mapped[str] = mapped_column(Text, default="abierto")
    abierto_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    cerrado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Login de quien lo atendió; texto y no FK para que sobreviva a la baja del usuario.
    cerrado_por: Mapped[str | None] = mapped_column(Text)

    alerta: Mapped[AlertaSeguridad] = relationship()
    pasos: Mapped[list[IncidentePaso]] = relationship(
        back_populates="incidente",
        order_by="IncidentePaso.orden",
        cascade="all, delete-orphan",
    )


class IncidentePaso(Base):
    """Un paso del playbook con su resultado y la hora en que se ejecutó."""

    __tablename__ = "incidente_pasos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incidente_id: Mapped[int] = mapped_column(
        ForeignKey("incidentes.id", ondelete="CASCADE"), index=True
    )
    orden: Mapped[int] = mapped_column(Integer)
    paso: Mapped[str] = mapped_column(Text)
    estado: Mapped[str] = mapped_column(Text)
    detalle: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    incidente: Mapped[Incidente] = relationship(back_populates="pasos")
