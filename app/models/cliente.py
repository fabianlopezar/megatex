from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base_class import Base
from app.models.enums import TipoPersona, enum_type

if TYPE_CHECKING:
    from app.models.envio_log import EnvioLog
    from app.models.factura import Factura
    from app.models.recaudo import Recaudo
    from app.models.vendedor import Vendedor


class Cliente(Base):
    __tablename__ = "clientes"
    __table_args__ = (
        UniqueConstraint("codigo", name="uq_clientes_codigo"),
        Index("ix_clientes_vendedor_id", "vendedor_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    codigo: Mapped[str] = mapped_column(String(20), nullable=False)
    razon_social: Mapped[str] = mapped_column(String(200), nullable=False)
    tipo_persona: Mapped[TipoPersona] = mapped_column(
        enum_type(TipoPersona, "tipo_persona_enum"),
        nullable=False,
    )
    contacto_cartera: Mapped[str | None] = mapped_column(String(150), nullable=True)
    celular: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email: Mapped[str | None] = mapped_column(String(150), nullable=True)
    vendedor_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("vendedores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    autorizacion_whatsapp: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    autorizacion_email: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    es_consumidor_ley_2300: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    fecha_ultima_autorizacion: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    vendedor: Mapped[Vendedor] = relationship(back_populates="clientes")
    facturas: Mapped[list[Factura]] = relationship(back_populates="cliente")
    recaudos: Mapped[list[Recaudo]] = relationship(back_populates="cliente")
    envios: Mapped[list[EnvioLog]] = relationship(back_populates="cliente")
