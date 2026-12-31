from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from app.models.enums import EstadoControl, EstadoFactura
from app.rules.eligibility import (
    evaluar_elegibilidad_flujo_a,
    obtener_corte_valido,
)
from app.rules.types import CodigoExcepcion
from tests.rules.helpers import (
    CORTE,
    CORTE_DIA,
    crear_cliente,
    crear_corte_valido,
    crear_factura,
    crear_pago_sin_aplicar,
    crear_vendedor,
)


def _factura_vencida(session, cliente, vendedor, numero: str = "F-001"):
    return crear_factura(
        session,
        cliente,
        vendedor,
        numero,
        fecha_emision=CORTE_DIA - timedelta(days=130),
        plazo_negociado_dias=30,
        fecha_vencimiento=CORTE_DIA - timedelta(days=100),
    )


def test_corte_valido_exige_config_y_control_valida(db_session):
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    _factura_vencida(db_session, cliente, vendedor)

    assert obtener_corte_valido(db_session) is None
    resultado = evaluar_elegibilidad_flujo_a(db_session, CORTE)
    assert resultado.corte_valido is False
    assert resultado.candidatos == []
    assert resultado.exclusiones[0].codigo == CodigoExcepcion.CORTE_NO_VALIDO


def test_corte_invalido_no_es_valido(db_session):
    crear_corte_valido(db_session, estado=EstadoControl.INVALIDA)

    assert obtener_corte_valido(db_session) is None


def test_factura_mayor_120_con_plazo_vigente_no_es_elegible(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=130),
        plazo_negociado_dias=180,
        fecha_vencimiento=CORTE_DIA + timedelta(days=50),
    )

    resultado = evaluar_elegibilidad_flujo_a(db_session, CORTE)

    assert resultado.corte_valido is True
    assert resultado.candidatos == []
    assert [e.codigo for e in resultado.exclusiones] == [
        CodigoExcepcion.FACTURA_PLAZO_VIGENTE
    ]


def test_factura_mayor_120_con_plazo_vencido_es_elegible(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    factura = _factura_vencida(db_session, cliente, vendedor)

    resultado = evaluar_elegibilidad_flujo_a(db_session, CORTE)

    assert resultado.corte_valido is True
    assert len(resultado.candidatos) == 1
    candidato = resultado.candidatos[0]
    assert candidato.cliente.codigo == cliente.codigo
    assert candidato.saldo_total == Decimal("1000000.00")
    assert candidato.cantidad_facturas == 1
    assert candidato.facturas[0].factura_id == factura.id
    assert candidato.facturas[0].dias_antiguedad == 130
    assert resultado.total_facturas_elegibles == 1
    assert resultado.saldo_total_elegible == Decimal("1000000.00")


def test_estados_excluidos_no_generan_candidatos(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    estados = [
        EstadoFactura.EN_DISPUTA,
        EstadoFactura.ACUERDO_PAGO,
        EstadoFactura.COBRO_JURIDICO,
        EstadoFactura.ANULADA,
        EstadoFactura.PAGADA,
    ]
    for indice, estado in enumerate(estados, start=1):
        crear_factura(
            db_session,
            cliente,
            vendedor,
            f"F-{indice:03d}",
            fecha_emision=CORTE_DIA - timedelta(days=130),
            plazo_negociado_dias=30,
            fecha_vencimiento=CORTE_DIA - timedelta(days=100),
            estado=estado,
        )

    resultado = evaluar_elegibilidad_flujo_a(db_session, CORTE)

    assert resultado.candidatos == []
    assert len(resultado.exclusiones) == len(estados)
    assert {
        e.codigo for e in resultado.exclusiones
    } == {CodigoExcepcion.FACTURA_ESTADO_NO_ELEGIBLE}


def test_factura_sin_plazo_no_es_elegible(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=130),
        plazo_negociado_dias=None,
        fecha_vencimiento=CORTE_DIA - timedelta(days=1),
    )

    resultado = evaluar_elegibilidad_flujo_a(db_session, CORTE)

    assert resultado.candidatos == []
    assert [e.codigo for e in resultado.exclusiones] == [
        CodigoExcepcion.FACTURA_SIN_PLAZO
    ]


def test_cliente_con_pago_sin_aplicar_es_excluido(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    _factura_vencida(db_session, cliente, vendedor)
    crear_pago_sin_aplicar(db_session, cliente, vendedor)

    resultado = evaluar_elegibilidad_flujo_a(db_session, CORTE)

    assert resultado.candidatos == []
    assert [e.codigo for e in resultado.exclusiones] == [
        CodigoExcepcion.CLIENTE_CON_PAGO_SIN_APLICAR
    ]


def test_agrupa_facturas_por_cliente_y_suma_saldos(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente_uno = crear_cliente(db_session, vendedor, "C001")
    cliente_dos = crear_cliente(db_session, vendedor, "C002")
    crear_factura(
        db_session,
        cliente_uno,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=130),
        plazo_negociado_dias=30,
        fecha_vencimiento=CORTE_DIA - timedelta(days=100),
        saldo=Decimal("100000.00"),
    )
    crear_factura(
        db_session,
        cliente_uno,
        vendedor,
        "F-002",
        fecha_emision=CORTE_DIA - timedelta(days=125),
        plazo_negociado_dias=30,
        fecha_vencimiento=CORTE_DIA - timedelta(days=95),
        saldo=Decimal("250000.00"),
    )
    crear_factura(
        db_session,
        cliente_dos,
        vendedor,
        "F-003",
        fecha_emision=CORTE_DIA - timedelta(days=121),
        plazo_negociado_dias=30,
        fecha_vencimiento=CORTE_DIA - timedelta(days=91),
        saldo=Decimal("300000.00"),
    )

    resultado = evaluar_elegibilidad_flujo_a(db_session, CORTE)

    assert [c.cliente.codigo for c in resultado.candidatos] == ["C001", "C002"]
    primero, segundo = resultado.candidatos
    assert primero.cantidad_facturas == 2
    assert primero.saldo_total == Decimal("350000.00")
    assert [f.numero_factura for f in primero.facturas] == ["F-001", "F-002"]
    assert segundo.cantidad_facturas == 1
    assert segundo.saldo_total == Decimal("300000.00")
    assert resultado.total_facturas_elegibles == 3
    assert resultado.saldo_total_elegible == Decimal("650000.00")
