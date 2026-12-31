from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.enums import EstadoControl, enum_type


class ControlSincronizacion(Base):
    __tablename__ = "control_sincronizacion"
    __table_args__ = (
        CheckConstraint(
            "total_facturas_origen >= 0",
            name="total_facturas_origen_no_negativo",
        ),
        CheckConstraint(
            "total_facturas_cargadas >= 0",
            name="total_facturas_cargadas_no_negativo",
        ),
        CheckConstraint("saldo_total_origen >= 0", name="saldo_origen_no_negativo"),
        CheckConstraint("saldo_total_cargado >= 0", name="saldo_cargado_no_negativo"),
        Index("ix_control_sincronizacion_fecha_corte", "fecha_corte"),
        Index("ix_control_sincronizacion_estado", "estado"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    fecha_corte: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_facturas_origen: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    saldo_total_origen: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0"),
    )
    total_facturas_cargadas: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    saldo_total_cargado: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0"),
    )
    cuadra: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    estado: Mapped[EstadoControl] = mapped_column(
        enum_type(EstadoControl, "estado_control_enum"),
        nullable=False,
        default=EstadoControl.EN_PROCESO,
        server_default=text("'en_proceso'"),
    )
    observaciones: Mapped[str | None] = mapped_column(Text, nullable=True)
