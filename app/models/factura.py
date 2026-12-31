from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.enums import EstadoFactura, enum_type

if TYPE_CHECKING:
    from app.models.cliente import Cliente
    from app.models.envio_log import EnvioLog
    from app.models.recaudo import Recaudo
    from app.models.vendedor import Vendedor


class Factura(Base):
    __tablename__ = "facturas"
    __table_args__ = (
        UniqueConstraint("numero_factura", name="uq_facturas_numero_factura"),
        CheckConstraint(
            "plazo_negociado_dias IS NULL OR plazo_negociado_dias >= 0",
            name="plazo_no_negativo",
        ),
        CheckConstraint("valor_total >= 0", name="valor_total_no_negativo"),
        CheckConstraint(
            "notas_credito_aplicadas >= 0",
            name="notas_credito_no_negativas",
        ),
        CheckConstraint("saldo >= 0", name="saldo_no_negativo"),
        CheckConstraint(
            "saldo <= valor_total - notas_credito_aplicadas",
            name="saldo_menor_igual_valor_neto",
        ),
        CheckConstraint(
            "fecha_vencimiento IS NULL OR fecha_vencimiento >= fecha_emision",
            name="fecha_vencimiento_valida",
        ),
        Index("ix_facturas_cliente_id", "cliente_id"),
        Index("ix_facturas_vendedor_id", "vendedor_id"),
        Index("ix_facturas_estado", "estado"),
        Index("ix_facturas_fecha_emision", "fecha_emision"),
        Index("ix_facturas_fecha_vencimiento", "fecha_vencimiento"),
        Index("ix_facturas_vendedor_estado", "vendedor_id", "estado"),
        Index("ix_facturas_cliente_estado", "cliente_id", "estado"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    numero_factura: Mapped[str] = mapped_column(String(40), nullable=False)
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
    fecha_emision: Mapped[date] = mapped_column(Date, nullable=False)
    plazo_negociado_dias: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fecha_vencimiento: Mapped[date | None] = mapped_column(Date, nullable=True)
    valor_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    saldo: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    notas_credito_aplicadas: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0"),
    )
    estado: Mapped[EstadoFactura] = mapped_column(
        enum_type(EstadoFactura, "estado_factura_enum"),
        nullable=False,
        default=EstadoFactura.ACTIVA,
        server_default=text("'activa'"),
    )

    cliente: Mapped[Cliente] = relationship(back_populates="facturas")
    vendedor: Mapped[Vendedor] = relationship(back_populates="facturas")
    recaudos: Mapped[list[Recaudo]] = relationship(back_populates="factura")
    envios: Mapped[list[EnvioLog]] = relationship(back_populates="factura")
