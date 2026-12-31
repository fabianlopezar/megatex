"""Aislamiento por vendedor con RLS y vistas de lectura.

Revision ID: 0002_rls_vendedor
Revises: 0001_initial_schema
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_rls_vendedor"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DOMAIN_TABLES = (
    "vendedores",
    "clientes",
    "facturas",
    "recaudos",
    "metas_vendedor",
    "envios_log",
    "control_sincronizacion",
    "configuracion_sistema",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_vendedor_id()
        RETURNS BIGINT
        LANGUAGE sql
        STABLE
        PARALLEL SAFE
        AS $$
            SELECT NULLIF(
                pg_catalog.current_setting('app.vendedor_id', true),
                ''
            )::bigint
        $$
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'megatex_app') THEN
                CREATE ROLE megatex_app
                    NOLOGIN
                    NOSUPERUSER
                    NOCREATEDB
                    NOCREATEROLE
                    NOBYPASSRLS;
            END IF;
        END
        $$
        """
    )

    op.execute("GRANT USAGE ON SCHEMA public TO megatex_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE "
        + ", ".join(DOMAIN_TABLES)
        + " TO megatex_app"
    )
    op.execute(
        "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO megatex_app"
    )

    op.execute("ALTER TABLE clientes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE facturas ENABLE ROW LEVEL SECURITY")

    op.execute("DROP POLICY IF EXISTS clientes_aislamiento_vendedor ON clientes")
    op.execute(
        """
        CREATE POLICY clientes_aislamiento_vendedor
        ON clientes
        FOR ALL
        TO megatex_app
        USING (vendedor_id = current_vendedor_id())
        WITH CHECK (vendedor_id = current_vendedor_id())
        """
    )

    op.execute("DROP POLICY IF EXISTS facturas_aislamiento_vendedor ON facturas")
    op.execute(
        """
        CREATE POLICY facturas_aislamiento_vendedor
        ON facturas
        FOR ALL
        TO megatex_app
        USING (vendedor_id = current_vendedor_id())
        WITH CHECK (vendedor_id = current_vendedor_id())
        """
    )

    op.execute(
        """
        CREATE OR REPLACE VIEW vw_clientes_por_vendedor
        WITH (security_invoker = true)
        AS
        SELECT
            id,
            codigo,
            razon_social,
            tipo_persona,
            contacto_cartera,
            celular,
            email,
            vendedor_id,
            autorizacion_whatsapp,
            autorizacion_email,
            es_consumidor_ley_2300,
            fecha_ultima_autorizacion
        FROM clientes
        WHERE vendedor_id = current_vendedor_id()
        """
    )

    op.execute(
        """
        CREATE OR REPLACE VIEW vw_facturas_por_vendedor
        WITH (security_invoker = true)
        AS
        SELECT
            id,
            numero_factura,
            cliente_id,
            vendedor_id,
            fecha_emision,
            plazo_negociado_dias,
            fecha_vencimiento,
            valor_total,
            saldo,
            notas_credito_aplicadas,
            estado
        FROM facturas
        WHERE vendedor_id = current_vendedor_id()
        """
    )

    op.execute("GRANT SELECT ON vw_clientes_por_vendedor TO megatex_app")
    op.execute("GRANT SELECT ON vw_facturas_por_vendedor TO megatex_app")


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS vw_facturas_por_vendedor")
    op.execute("DROP VIEW IF EXISTS vw_clientes_por_vendedor")

    op.execute("DROP POLICY IF EXISTS facturas_aislamiento_vendedor ON facturas")
    op.execute("DROP POLICY IF EXISTS clientes_aislamiento_vendedor ON clientes")

    op.execute("ALTER TABLE facturas DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE clientes DISABLE ROW LEVEL SECURITY")

    op.execute(
        "REVOKE ALL PRIVILEGES ON TABLE "
        + ", ".join(DOMAIN_TABLES)
        + " FROM megatex_app"
    )
    op.execute("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM megatex_app")
    op.execute("REVOKE USAGE ON SCHEMA public FROM megatex_app")

    op.execute("DROP FUNCTION IF EXISTS current_vendedor_id()")
    op.execute("DROP ROLE IF EXISTS megatex_app")
