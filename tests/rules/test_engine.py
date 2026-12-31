from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import ConfiguracionSistema
from app.models.enums import FlujoEnvio
from app.rules.calendar_co import sumar_dias_habiles
from app.rules.engine import run_simulation
from app.rules.types import CodigoExcepcion, EstadoSimulacion
from tests.rules.helpers import (
    CORTE,
    CORTE_DIA,
    crear_cliente,
    crear_corte_valido,
    crear_factura,
    crear_vendedor,
)

EVAL = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)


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


def test_simulacion_sin_corte_valido_detiene_calculo(db_session):
    resultado = run_simulation(
        CORTE,
        FlujoEnvio.COBRO_120,
        fecha_ejecucion=EVAL,
        session=db_session,
    )

    assert resultado.estado == EstadoSimulacion.SIN_CORTE_VALIDO
    assert resultado.corte_valido is None
    assert resultado.candidatos == []
    assert resultado.excepciones[0].codigo == CodigoExcepcion.CORTE_NO_VALIDO


def test_kill_switch_bloquea_simulacion(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    _factura_vencida(db_session, cliente, vendedor)
    db_session.add(
        ConfiguracionSistema(
            clave="kill_switch_envios",
            valor="true",
        )
    )
    db_session.flush()

    resultado = run_simulation(
        CORTE,
        FlujoEnvio.COBRO_120,
        fecha_ejecucion=EVAL,
        session=db_session,
    )

    assert resultado.estado == EstadoSimulacion.KILL_SWITCH_ACTIVO
    assert resultado.kill_switch is True
    assert resultado.candidatos == []
    assert resultado.bloqueados == []
    assert resultado.excepciones[0].codigo == CodigoExcepcion.KILL_SWITCH_ACTIVO


def test_flujo_a_entrega_candidatos_y_bloqueados(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente_ok = crear_cliente(db_session, vendedor, "C001")
    cliente_bloqueado = crear_cliente(
        db_session,
        vendedor,
        "C002",
        autorizacion_whatsapp=False,
        autorizacion_email=False,
    )
    _factura_vencida(db_session, cliente_ok, vendedor, "F-001")
    _factura_vencida(db_session, cliente_bloqueado, vendedor, "F-002")

    resultado = run_simulation(
        CORTE,
        FlujoEnvio.COBRO_120,
        fecha_ejecucion=EVAL,
        session=db_session,
    )

    assert resultado.estado == EstadoSimulacion.OK
    assert resultado.fecha_ejecucion == EVAL
    assert len(resultado.candidatos) == 1
    assert resultado.candidatos[0].tipo == "cobro_120"
    assert resultado.candidatos[0].cliente.codigo == "C001"

    assert len(resultado.bloqueados) == 1
    bloqueado = resultado.bloqueados[0]
    assert bloqueado.cliente is not None
    assert bloqueado.cliente.codigo == "C002"
    assert bloqueado.veredicto.permitido is False
    assert CodigoExcepcion.SIN_AUTORIZACION_WHATSAPP in (
        bloqueado.veredicto.motivos_bloqueo
    )


def test_flujo_b_devuelve_informe_semanal(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente = crear_cliente(db_session, vendedor)
    crear_factura(
        db_session,
        cliente,
        vendedor,
        "F-001",
        fecha_emision=CORTE_DIA - timedelta(days=10),
    )

    resultado = run_simulation(
        CORTE,
        FlujoEnvio.INFORME_SEMANAL,
        fecha_ejecucion=EVAL,
        session=db_session,
    )

    assert resultado.estado == EstadoSimulacion.OK
    assert len(resultado.candidatos) == 1
    assert resultado.candidatos[0].tipo == "informe_semanal"
    assert resultado.candidatos[0].vendedor.codigo == "V001"


def test_flujo_c_aplica_compliance_al_cliente_opcional(db_session):
    crear_corte_valido(db_session)
    vendedor = crear_vendedor(db_session)
    cliente_ok = crear_cliente(db_session, vendedor, "C001")
    cliente_bloqueado = crear_cliente(
        db_session,
        vendedor,
        "C002",
        autorizacion_whatsapp=False,
        autorizacion_email=False,
    )
    vencimiento = sumar_dias_habiles(CORTE_DIA, 5)
    for numero, cliente in (("F-001", cliente_ok), ("F-002", cliente_bloqueado)):
        crear_factura(
            db_session,
            cliente,
            vendedor,
            numero,
            fecha_emision=CORTE_DIA - timedelta(days=20),
            plazo_negociado_dias=30,
            fecha_vencimiento=vencimiento,
        )

    resultado = run_simulation(
        CORTE,
        FlujoEnvio.RECORDATORIO_PREVIO,
        fecha_ejecucion=EVAL,
        session=db_session,
        incluir_cliente_recordatorio=True,
    )

    assert resultado.estado == EstadoSimulacion.OK
    assert len(resultado.candidatos) == 1
    assert resultado.candidatos[0].tipo == "recordatorio_previo"
    recordatorios = resultado.candidatos[0].recordatorios
    assert [r.numero_factura for r in recordatorios] == ["F-001"]

    assert len(resultado.bloqueados) == 1
    assert resultado.bloqueados[0].referencia == "recordatorio_previo:F-002"
