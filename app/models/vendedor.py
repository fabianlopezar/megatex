from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, Identity, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base

if TYPE_CHECKING:
    from app.models.cliente import Cliente
    from app.models.factura import Factura
    from app.models.meta_vendedor import MetaVendedor
    from app.models.recaudo import Recaudo


class Vendedor(Base):
    __tablename__ = "vendedores"
    __table_args__ = (UniqueConstraint("codigo", name="uq_vendedores_codigo"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    codigo: Mapped[str] = mapped_column(String(20), nullable=False)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    celular: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email: Mapped[str | None] = mapped_column(String(150), nullable=True)
    jefe_o_zona: Mapped[str | None] = mapped_column(String(120), nullable=True)
    activo: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    clientes: Mapped[list[Cliente]] = relationship(back_populates="vendedor")
    facturas: Mapped[list[Factura]] = relationship(back_populates="vendedor")
    recaudos: Mapped[list[Recaudo]] = relationship(back_populates="vendedor")
    metas: Mapped[list[MetaVendedor]] = relationship(back_populates="vendedor")
