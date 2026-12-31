"""Esquema inicial de cartera y recaudo.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

tipo_persona_enum = postgresql.ENUM(
    "natural",
    "juridica",
    name="tipo_persona_enum",
    create_type=False,
)
estado_factura_enum = postgresql.ENUM(
    "activa",
    "en_disputa",
    "acuerdo_pago",
    "cobro_juridico",
    "anulada",
    "pagada",
    name="estado_factura_enum",
    create_type=False,
)
flujo_envio_enum = postgresql.ENUM(
    "cobro_120",
    "informe_semanal",
    "recordatorio_previo",
    name="flujo_envio_enum",
    create_type=False,
)
canal_envio_enum = postgresql.ENUM(
    "whatsapp",
    "email",
    name="canal_envio_enum",
    create_type=False,
)
estado_envio_enum = postgresql.ENUM(
    "pendiente",
    "aprobado",
    "enviado",
    "entregado",
    "leido",
    "fallido",
    "respondido",
    "bloqueado",
    name="estado_envio_enum",
    create_type=False,
)
estado_control_enum = postgresql.ENUM(
    "valida",
    "invalida",
    "en_proceso",
    name="estado_control_enum",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    for enum_type_ in (
        tipo_persona_enum,
        estado_factura_enum,
        flujo_envio_enum,
        canal_envio_enum,
        estado_envio_enum,
        estado_control_enum,
    ):
        enum_type_.create(bind, checkfirst=True)

    op.create_table(
        "vendedores",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("codigo", sa.String(length=20), nullable=False),
        sa.Column("nombre", sa.String(length=150), nullable=False),
        sa.Column("celular", sa.String(length=20), nullable=True),
        sa.Column("email", sa.String(length=150), nullable=True),
        sa.Column("jefe_o_zona", sa.String(length=120), nullable=True),
        sa.Column(
            "activo",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_vendedores"),
        sa.UniqueConstraint("codigo", name="uq_vendedores_codigo"),
    )

    op.create_table(
        "clientes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("codigo", sa.String(length=20), nullable=False),
        sa.Column("razon_social", sa.String(length=200), nullable=False),
        sa.Column("tipo_persona", tipo_persona_enum, nullable=False),
        sa.Column("contacto_cartera", sa.String(length=150), nullable=True),
        sa.Column("celular", sa.String(length=20), nullable=True),
        sa.Column("email", sa.String(length=150), nullable=True),
        sa.Column("vendedor_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "autorizacion_whatsapp",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "autorizacion_email",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "es_consumidor_ley_2300",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "fecha_ultima_autorizacion",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["vendedor_id"],
            ["vendedores.id"],
            name="fk_clientes_vendedor_id_vendedores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_clientes"),
        sa.UniqueConstraint("codigo", name="uq_clientes_codigo"),
    )

    op.create_table(
        "facturas",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("numero_factura", sa.String(length=40), nullable=False),
        sa.Column("cliente_id", sa.BigInteger(), nullable=False),
        sa.Column("vendedor_id", sa.BigInteger(), nullable=False),
        sa.Column("fecha_emision", sa.Date(), nullable=False),
        sa.Column("plazo_negociado_dias", sa.Integer(), nullable=True),
        sa.Column("fecha_vencimiento", sa.Date(), nullable=True),
        sa.Column("valor_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("saldo", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "notas_credito_aplicadas",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "estado",
            estado_factura_enum,
            nullable=False,
            server_default=sa.text("'activa'"),
        ),
        sa.CheckConstraint(
            "plazo_negociado_dias IS NULL OR plazo_negociado_dias >= 0",
            name="ck_facturas_plazo_no_negativo",
        ),
        sa.CheckConstraint(
            "valor_total >= 0",
            name="ck_facturas_valor_total_no_negativo",
        ),
        sa.CheckConstraint(
            "notas_credito_aplicadas >= 0",
            name="ck_facturas_notas_credito_no_negativas",
        ),
        sa.CheckConstraint("saldo >= 0", name="ck_facturas_saldo_no_negativo"),
        sa.CheckConstraint(
            "saldo <= valor_total - notas_credito_aplicadas",
            name="ck_facturas_saldo_menor_igual_valor_neto",
        ),
        sa.CheckConstraint(
            "fecha_vencimiento IS NULL OR fecha_vencimiento >= fecha_emision",
            name="ck_facturas_fecha_vencimiento_valida",
        ),
        sa.ForeignKeyConstraint(
            ["cliente_id"],
            ["clientes.id"],
            name="fk_facturas_cliente_id_clientes",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vendedor_id"],
            ["vendedores.id"],
            name="fk_facturas_vendedor_id_vendedores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_facturas"),
        sa.UniqueConstraint("numero_factura", name="uq_facturas_numero_factura"),
    )

    op.create_table(
        "recaudos",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("numero_recibo", sa.String(length=40), nullable=False),
        sa.Column("factura_id", sa.BigInteger(), nullable=True),
        sa.Column("cliente_id", sa.BigInteger(), nullable=False),
        sa.Column("vendedor_id", sa.BigInteger(), nullable=False),
        sa.Column("fecha_pago", sa.Date(), nullable=False),
        sa.Column("fecha_aplicacion", sa.Date(), nullable=True),
        sa.Column("valor", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "es_pago_sin_aplicar",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.CheckConstraint("valor > 0", name="ck_recaudos_valor_positivo"),
        sa.CheckConstraint(
            "(es_pago_sin_aplicar AND factura_id IS NULL) "
            "OR (NOT es_pago_sin_aplicar AND factura_id IS NOT NULL)",
            name="ck_recaudos_factura_coherente",
        ),
        sa.CheckConstraint(
            "fecha_aplicacion IS NULL OR fecha_aplicacion >= fecha_pago",
            name="ck_recaudos_fecha_aplicacion_valida",
        ),
        sa.CheckConstraint(
            "NOT es_pago_sin_aplicar OR fecha_aplicacion IS NULL",
            name="ck_recaudos_pago_sin_aplicar_sin_fecha_aplicacion",
        ),
        sa.ForeignKeyConstraint(
            ["factura_id"],
            ["facturas.id"],
            name="fk_recaudos_factura_id_facturas",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["cliente_id"],
            ["clientes.id"],
            name="fk_recaudos_cliente_id_clientes",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vendedor_id"],
            ["vendedores.id"],
            name="fk_recaudos_vendedor_id_vendedores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_recaudos"),
        sa.UniqueConstraint("numero_recibo", name="uq_recaudos_numero_recibo"),
    )

    op.create_table(
        "metas_vendedor",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("vendedor_id", sa.BigInteger(), nullable=False),
        sa.Column("anio", sa.Integer(), nullable=False),
        sa.Column("mes", sa.SmallInteger(), nullable=False),
        sa.Column("semana_iso", sa.SmallInteger(), nullable=False),
        sa.Column("meta_recaudo", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.CheckConstraint("anio >= 2000", name="ck_metas_vendedor_anio_valido"),
        sa.CheckConstraint(
            "mes BETWEEN 1 AND 12",
            name="ck_metas_vendedor_mes_valido",
        ),
        sa.CheckConstraint(
            "semana_iso BETWEEN 1 AND 53",
            name="ck_metas_vendedor_semana_iso_valida",
        ),
        sa.CheckConstraint(
            "meta_recaudo >= 0",
            name="ck_metas_vendedor_meta_recaudo_no_negativa",
        ),
        sa.ForeignKeyConstraint(
            ["vendedor_id"],
            ["vendedores.id"],
            name="fk_metas_vendedor_vendedor_id_vendedores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_metas_vendedor"),
        sa.UniqueConstraint(
            "vendedor_id",
            "anio",
            "semana_iso",
            name="uq_metas_vendedor_vendedor_anio_semana",
        ),
    )

    op.create_table(
        "envios_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("cliente_id", sa.BigInteger(), nullable=False),
        sa.Column("factura_id", sa.BigInteger(), nullable=True),
        sa.Column("flujo", flujo_envio_enum, nullable=False),
        sa.Column("canal", canal_envio_enum, nullable=False),
        sa.Column(
            "estado",
            estado_envio_enum,
            nullable=False,
            server_default=sa.text("'pendiente'"),
        ),
        sa.Column("clave_idempotencia", sa.String(length=255), nullable=False),
        sa.Column("fecha_corte", sa.Date(), nullable=False),
        sa.Column("mensaje_preview", sa.Text(), nullable=True),
        sa.Column("error_detalle", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["cliente_id"],
            ["clientes.id"],
            name="fk_envios_log_cliente_id_clientes",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["factura_id"],
            ["facturas.id"],
            name="fk_envios_log_factura_id_facturas",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_envios_log"),
        sa.UniqueConstraint(
            "clave_idempotencia",
            name="uq_envios_log_clave_idempotencia",
        ),
    )

    op.create_table(
        "control_sincronizacion",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("fecha_corte", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "total_facturas_origen",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "saldo_total_origen",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "total_facturas_cargadas",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "saldo_total_cargado",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cuadra",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "estado",
            estado_control_enum,
            nullable=False,
            server_default=sa.text("'en_proceso'"),
        ),
        sa.Column("observaciones", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "total_facturas_origen >= 0",
            name="ck_control_sincronizacion_total_facturas_origen_no_negativo",
        ),
        sa.CheckConstraint(
            "total_facturas_cargadas >= 0",
            name="ck_control_sincronizacion_total_facturas_cargadas_no_negativo",
        ),
        sa.CheckConstraint(
            "saldo_total_origen >= 0",
            name="ck_control_sincronizacion_saldo_origen_no_negativo",
        ),
        sa.CheckConstraint(
            "saldo_total_cargado >= 0",
            name="ck_control_sincronizacion_saldo_cargado_no_negativo",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_control_sincronizacion"),
    )

    op.create_table(
        "configuracion_sistema",
        sa.Column("clave", sa.String(length=100), nullable=False),
        sa.Column("valor", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("clave", name="pk_configuracion_sistema"),
    )

    op.create_index("ix_clientes_vendedor_id", "clientes", ["vendedor_id"])
    op.create_index("ix_facturas_cliente_id", "facturas", ["cliente_id"])
    op.create_index("ix_facturas_vendedor_id", "facturas", ["vendedor_id"])
    op.create_index("ix_facturas_estado", "facturas", ["estado"])
    op.create_index("ix_facturas_fecha_emision", "facturas", ["fecha_emision"])
    op.create_index("ix_facturas_fecha_vencimiento", "facturas", ["fecha_vencimiento"])
    op.create_index(
        "ix_facturas_vendedor_estado",
        "facturas",
        ["vendedor_id", "estado"],
    )
    op.create_index(
        "ix_facturas_cliente_estado",
        "facturas",
        ["cliente_id", "estado"],
    )
    op.create_index("ix_recaudos_factura_id", "recaudos", ["factura_id"])
    op.create_index("ix_recaudos_cliente_id", "recaudos", ["cliente_id"])
    op.create_index("ix_recaudos_vendedor_id", "recaudos", ["vendedor_id"])
    op.create_index("ix_recaudos_fecha_pago", "recaudos", ["fecha_pago"])
    op.create_index(
        "ix_metas_vendedor_anio_semana",
        "metas_vendedor",
        ["anio", "semana_iso"],
    )
    op.create_index("ix_envios_log_cliente_id", "envios_log", ["cliente_id"])
    op.create_index("ix_envios_log_factura_id", "envios_log", ["factura_id"])
    op.create_index("ix_envios_log_estado", "envios_log", ["estado"])
    op.create_index("ix_envios_log_fecha_corte", "envios_log", ["fecha_corte"])
    op.create_index(
        "ix_envios_log_flujo_estado",
        "envios_log",
        ["flujo", "estado"],
    )
    op.create_index(
        "ix_control_sincronizacion_fecha_corte",
        "control_sincronizacion",
        ["fecha_corte"],
    )
    op.create_index(
        "ix_control_sincronizacion_estado",
        "control_sincronizacion",
        ["estado"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_control_sincronizacion_estado",
        table_name="control_sincronizacion",
    )
    op.drop_index(
        "ix_control_sincronizacion_fecha_corte",
        table_name="control_sincronizacion",
    )
    op.drop_index("ix_envios_log_flujo_estado", table_name="envios_log")
    op.drop_index("ix_envios_log_fecha_corte", table_name="envios_log")
    op.drop_index("ix_envios_log_estado", table_name="envios_log")
    op.drop_index("ix_envios_log_factura_id", table_name="envios_log")
    op.drop_index("ix_envios_log_cliente_id", table_name="envios_log")
    op.drop_index("ix_metas_vendedor_anio_semana", table_name="metas_vendedor")
    op.drop_index("ix_recaudos_fecha_pago", table_name="recaudos")
    op.drop_index("ix_recaudos_vendedor_id", table_name="recaudos")
    op.drop_index("ix_recaudos_cliente_id", table_name="recaudos")
    op.drop_index("ix_recaudos_factura_id", table_name="recaudos")
    op.drop_index("ix_facturas_cliente_estado", table_name="facturas")
    op.drop_index("ix_facturas_vendedor_estado", table_name="facturas")
    op.drop_index("ix_facturas_fecha_vencimiento", table_name="facturas")
    op.drop_index("ix_facturas_fecha_emision", table_name="facturas")
    op.drop_index("ix_facturas_estado", table_name="facturas")
    op.drop_index("ix_facturas_vendedor_id", table_name="facturas")
    op.drop_index("ix_facturas_cliente_id", table_name="facturas")
    op.drop_index("ix_clientes_vendedor_id", table_name="clientes")

    op.drop_table("configuracion_sistema")
    op.drop_table("control_sincronizacion")
    op.drop_table("envios_log")
    op.drop_table("metas_vendedor")
    op.drop_table("recaudos")
    op.drop_table("facturas")
    op.drop_table("clientes")
    op.drop_table("vendedores")

    bind = op.get_bind()
    for enum_type_ in (
        estado_control_enum,
        estado_envio_enum,
        canal_envio_enum,
        flujo_envio_enum,
        estado_factura_enum,
        tipo_persona_enum,
    ):
        enum_type_.drop(bind, checkfirst=True)
