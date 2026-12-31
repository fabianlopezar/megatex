from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app.models import MetaVendedor, Recaudo
from app.models.enums import CanalEnvio
from app.rules.calendar_co import TZ_COLOMBIA, sumar_dias_habiles
from app.rules.flows import (
    calcular_flujo_a,
    calcular_flujo_b,
    calcular_flujo_c,
)
from app.rules.types import CodigoExcepcion
from tests.rules.helpers import (
    CORTE,
    CORTE_DIA,
    crear_cliente,
    crear_corte_valido,
    crear_envio,
    crear_factura,
    crear_vendedor,
)


def test_flujo_a_excluye_cliente_contactado_en_ventana(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=130),
        plazo_negociado_dias=30,
        fecha_vencimiento=CORTE_DIA - timedelta(days=100),
    )
    crear_envio(
        db_session,
        cliente,
        canal=CanalEnvio.WHATSAPP,
        fecha=datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc),
    )

    resultado = calcular_flujo_a(db_session, CORTE, frecuencia_dias=15)

    assert resultado.candidatos == []
    assert resultado.exclusiones[-1].codigo == CodigoExcepcion.CONTACTO_RECIENTE


def test_flujo_a_permite_contacto_antiguo_segun_frecuencia(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=130),
        plazo_negociado_dias=30,
        fecha_vencimiento=CORTE_DIA - timedelta(days=100),
    )
    crear_envio(
        db_session,
        cliente,
        canal=CanalEnvio.WHATSAPP,
        fecha=datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc),
    )

    resultado = calcular_flujo_a(db_session, CORTE, frecuencia_dias=1)

    assert len(resultado.candidatos) == 1
    assert resultado.exclusiones == []


def test_flujo_b_agrupa_edades_recaudo_y_meta(db_session):
    vendedor = crear_vendedor(db_session)
    cliente_uno = crear_cliente(db_session, vendedor, "C001")
    cliente_dos = crear_cliente(db_session, vendedor, "C002")

    factura_uno = crear_factura(
        db_session,
        cliente_uno,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=10),
        saldo=Decimal("100000.00"),
    )
    crear_factura(
        db_session,
        cliente_uno,
        vendedor,
        "F-002",
        fecha_emision=CORTE_DIA - timedelta(days=100),
        saldo=Decimal("200000.00"),
    )
    crear_factura(
        db_session,
        cliente_dos,
        vendedor,
        "F-003",
        fecha_emision=CORTE_DIA - timedelta(days=40),
        saldo=Decimal("300000.00"),
    )
    db_session.add(
        Recaudo(
            numero_recibo="REC-001",
            factura_id=factura_uno.id,
            cliente_id=cliente_uno.id,
            vendedor_id=vendedor.id,
            fecha_pago=CORTE_DIA,
            fecha_aplicacion=CORTE_DIA,
            valor=Decimal("500000.00"),
            es_pago_sin_aplicar=False,
        )
    )
    db_session.add(
        MetaVendedor(
            vendedor_id=vendedor.id,
            anio=2026,
            mes=12,
            semana_iso=53,
            meta_recaudo=Decimal("1000000.00"),
        )
    )
    db_session.flush()

    resultado = calcular_flujo_b(db_session, CORTE)

    assert resultado.inicio_semana == date(2026, 12, 28)
    assert resultado.fin_semana == date(2027, 1, 3)
    assert resultado.corte_semanal == datetime(
        2027,
        1,
        3,
        23,
        59,
        59,
        999999,
        tzinfo=TZ_COLOMBIA,
    )
    assert resultado.anio_iso == 2026
    assert resultado.semana_iso == 53
    assert len(resultado.informes) == 1

    informe = resultado.informes[0]
    assert informe.vendedor.codigo == "V001"
    assert informe.edades.de_0_a_30 == Decimal("100000.00")
    assert informe.edades.de_31_a_60 == Decimal("300000.00")
    assert informe.edades.de_61_a_120 == Decimal("200000.00")
    assert informe.edades.mayor_a_120 == Decimal("0.00")
    assert informe.clientes_por_edad.de_0_a_30 == 1
    assert informe.clientes_por_edad.de_31_a_60 == 1
    assert informe.clientes_por_edad.de_61_a_120 == 1
    assert informe.clientes_por_edad.mayor_a_120 == 0
    assert informe.clientes_por_edad.suma_por_edad == 3
    assert informe.clientes_unicos == 2
    assert informe.recaudo_semana == Decimal("500000.00")
    assert informe.meta_semana == Decimal("1000000.00")
    assert informe.porcentaje_cumplimiento == Decimal("50.00")


def test_flujo_c_recordatorios_cinco_y_un_dia_habil_antes(db_session):
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    vencimiento_cinco = sumar_dias_habiles(CORTE_DIA, 5)
    vencimiento_uno = sumar_dias_habiles(CORTE_DIA, 1)
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=20),
        plazo_negociado_dias=30,
        fecha_vencimiento=vencimiento_cinco,
    )
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-002",
        fecha_emision=CORTE_DIA - timedelta(days=20),
        plazo_negociado_dias=30,
        fecha_vencimiento=vencimiento_uno,
    )
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-003",
        fecha_emision=CORTE_DIA - timedelta(days=20),
        plazo_negociado_dias=30,
        fecha_vencimiento=sumar_dias_habiles(CORTE_DIA, 10),
    )

    resultado = calcular_flujo_c(
        db_session,
        CORTE,
        incluir_cliente=True,
    )

    assert len(resultado.por_vendedor) == 1
    grupo = resultado.por_vendedor[0]
    assert [r.numero_factura for r in grupo.recordatorios] == ["F-002", "F-001"]
    assert [r.dias_habiles_antes for r in grupo.recordatorios] == [1, 5]
    assert all(r.enviar_a_cliente is True for r in grupo.recordatorios)
    assert all(
        r.fecha_vencimiento in {vencimiento_cinco, vencimiento_uno}
        for r in grupo.recordatorios
    )
