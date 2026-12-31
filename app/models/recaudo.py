from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base

if TYPE_CHECKING:
    from app.models.cliente import Cliente
    from app.models.factura import Factura
    from app.models.vendedor import Vendedor


class Recaudo(Base):
    __tablename__ = "recaudos"
    __table_args__ = (
        UniqueConstraint("numero_recibo", name="uq_recaudos_numero_recibo"),
        CheckConstraint("valor > 0", name="valor_positivo"),
        CheckConstraint(
            "(es_pago_sin_aplicar AND factura_id IS NULL) "
            "OR (NOT es_pago_sin_aplicar AND factura_id IS NOT NULL)",
            name="factura_coherente",
        ),
        CheckConstraint(
            "fecha_aplicacion IS NULL OR fecha_aplicacion >= fecha_pago",
            name="fecha_aplicacion_valida",
        ),
        CheckConstraint(
            "NOT es_pago_sin_aplicar OR fecha_aplicacion IS NULL",
            name="pago_sin_aplicar_sin_fecha_aplicacion",
        ),
        Index("ix_recaudos_factura_id", "factura_id"),
        Index("ix_recaudos_cliente_id", "cliente_id"),
        Index("ix_recaudos_vendedor_id", "vendedor_id"),
        Index("ix_recaudos_fecha_pago", "fecha_pago"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    numero_recibo: Mapped[str] = mapped_column(String(40), nullable=False)
    factura_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("facturas.id", ondelete="RESTRICT"),
        nullable=True,
    )
    cliente_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("clientes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    vendedor_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("vendedores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    fecha_pago: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_aplicacion: Mapped[date | None] = mapped_column(Date, nullable=True)
    valor: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    es_pago_sin_aplicar: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    factura: Mapped[Factura | None] = relationship(back_populates="recaudos")
    cliente: Mapped[Cliente] = relationship(back_populates="recaudos")
    vendedor: Mapped[Vendedor] = relationship(back_populates="recaudos")
