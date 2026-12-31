from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base

if TYPE_CHECKING:
    from app.models.vendedor import Vendedor


class MetaVendedor(Base):
    __tablename__ = "metas_vendedor"
    __table_args__ = (
        UniqueConstraint(
            "vendedor_id",
            "anio",
            "semana_iso",
            name="uq_metas_vendedor_vendedor_anio_semana",
        ),
        CheckConstraint("anio >= 2000", name="anio_valido"),
        CheckConstraint("mes BETWEEN 1 AND 12", name="mes_valido"),
        CheckConstraint("semana_iso BETWEEN 1 AND 53", name="semana_iso_valida"),
        CheckConstraint("meta_recaudo >= 0", name="meta_recaudo_no_negativa"),
        Index("ix_metas_vendedor_anio_semana", "anio", "semana_iso"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vendedor_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("vendedores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    anio: Mapped[int] = mapped_column(Integer, nullable=False)
    mes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    semana_iso: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    meta_recaudo: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    vendedor: Mapped[Vendedor] = relationship(back_populates="metas")
