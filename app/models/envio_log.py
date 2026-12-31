from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.enums import CanalEnvio, EstadoEnvio, FlujoEnvio, enum_type

if TYPE_CHECKING:
    from app.models.cliente import Cliente
    from app.models.factura import Factura


class EnvioLog(Base):
    __tablename__ = "envios_log"
    __table_args__ = (
        UniqueConstraint("clave_idempotencia", name="uq_envios_log_clave_idempotencia"),
        Index("ix_envios_log_cliente_id", "cliente_id"),
        Index("ix_envios_log_factura_id", "factura_id"),
        Index("ix_envios_log_estado", "estado"),
        Index("ix_envios_log_fecha_corte", "fecha_corte"),
        Index("ix_envios_log_flujo_estado", "flujo", "estado"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    cliente_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("clientes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    factura_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("facturas.id", ondelete="SET NULL"),
        nullable=True,
    )
    flujo: Mapped[FlujoEnvio] = mapped_column(
        enum_type(FlujoEnvio, "flujo_envio_enum"),
        nullable=False,
    )
    canal: Mapped[CanalEnvio] = mapped_column(
        enum_type(CanalEnvio, "canal_envio_enum"),
        nullable=False,
    )
    estado: Mapped[EstadoEnvio] = mapped_column(
        enum_type(EstadoEnvio, "estado_envio_enum"),
        nullable=False,
        default=EstadoEnvio.PENDIENTE,
        server_default=text("'pendiente'"),
    )
    clave_idempotencia: Mapped[str] = mapped_column(String(255), nullable=False)
    fecha_corte: Mapped[date] = mapped_column(Date, nullable=False)
    mensaje_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_detalle: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    cliente: Mapped[Cliente] = relationship(back_populates="envios")
    factura: Mapped[Factura | None] = relationship(back_populates="envios")
