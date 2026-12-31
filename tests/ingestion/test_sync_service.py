from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select

from app.ingestion.connectors import CSVConnector
from app.ingestion.interfaces import TipoExcepcion
from app.ingestion.sync_service import SyncService
from app.ingestion.validator import ResultadoValidacion
from app.models import (
    Cliente,
    ConfiguracionSistema,
    ControlSincronizacion,
    EstadoControl,
    EstadoFactura,
    Factura,
    MetaVendedor,
    Recaudo,
    Vendedor,
)
from tests.ingestion.helpers import escribir_snapshot, snapshot_valido

FECHA_CORTE = datetime(2026, 12, 30, 6, 0, tzinfo=timezone.utc)


def _contar(session, modelo) -> int:
    return session.scalar(select(func.count()).select_from(modelo)) or 0


def _sincronizar(
    session,
    directorio,
    datos=None,
    *,
    dry_run: bool = False,
):
    escribir_snapshot(directorio, datos or snapshot_valido())
    service = SyncService(session)
    return service.sincronizar(
        CSVConnector(directorio),
        fecha_corte=FECHA_CORTE,
        dry_run=dry_run,
    )


def test_sincronizacion_exitosa_persiste_todo_y_actualiza_control(db_session, tmp_path):
    resultado = _sincronizar(db_session, tmp_path)

    assert resultado.valida is True
    assert resultado.cuadra is True
    assert resultado.control_id is not None
    assert resultado.total_facturas_origen == 2
    assert resultado.total_facturas_cargadas == 2
    assert resultado.saldo_total_origen == resultado.saldo_total_cargado
    assert resultado.resumen_carga.vendedores == 1
    assert resultado.resumen_carga.clientes == 2
    assert resultado.resumen_carga.facturas == 2
    assert resultado.resumen_carga.recaudos == 2
    assert resultado.resumen_carga.metas_vendedor == 1

    assert _contar(db_session, Vendedor) == 1
    assert _contar(db_session, Cliente) == 2
    assert _contar(db_session, Factura) == 2
    assert _contar(db_session, Recaudo) == 2
    assert _contar(db_session, MetaVendedor) == 1
    assert _contar(db_session, ControlSincronizacion) == 1

    factura = db_session.scalar(
        select(Factura).where(Factura.numero_factura == "F-001")
    )
    assert factura is not None
    assert factura.fecha_vencimiento.isoformat() == "2025-02-09"

    recaudo_sin_aplicar = db_session.scalar(
        select(Recaudo).where(Recaudo.numero_recibo == "REC-002")
    )
    assert recaudo_sin_aplicar is not None
    assert recaudo_sin_aplicar.es_pago_sin_aplicar is True
    assert recaudo_sin_aplicar.factura_id is None
    assert recaudo_sin_aplicar.fecha_aplicacion is None

    control = db_session.scalars(select(ControlSincronizacion)).one()
    assert control.estado == EstadoControl.VALIDA
    assert control.cuadra is True
    assert control.total_facturas_origen == 2
    assert control.total_facturas_cargadas == 2
    assert control.fecha_corte == FECHA_CORTE

    config = db_session.get(ConfiguracionSistema, "ultimo_corte_valido")
    assert config is not None
    assert config.valor == FECHA_CORTE.isoformat()


def test_sincronizacion_es_idempotente(db_session, tmp_path):
    primero = _sincronizar(db_session, tmp_path)
    segundo = _sincronizar(db_session, tmp_path)

    assert primero.valida is True
    assert segundo.valida is True
    assert primero.control_id != segundo.control_id
    assert _contar(db_session, Vendedor) == 1
    assert _contar(db_session, Cliente) == 2
    assert _contar(db_session, Factura) == 2
    assert _contar(db_session, Recaudo) == 2
    assert _contar(db_session, MetaVendedor) == 1
    assert _contar(db_session, ControlSincronizacion) == 2


def test_preserva_estado_especial_cuando_origen_viene_vacio(db_session, tmp_path):
    datos_iniciales = snapshot_valido()
    datos_iniciales["facturas"][0]["estado"] = "en_disputa"
    _sincronizar(db_session, tmp_path, datos_iniciales)

    factura = db_session.scalar(
        select(Factura).where(Factura.numero_factura == "F-001")
    )
    assert factura.estado == EstadoFactura.EN_DISPUTA

    datos_sin_estado = snapshot_valido()
    datos_sin_estado["facturas"][0]["estado"] = ""
    _sincronizar(db_session, tmp_path, datos_sin_estado)

    db_session.refresh(factura)
    assert factura.estado == EstadoFactura.EN_DISPUTA

    datos_pagada = snapshot_valido()
    datos_pagada["facturas"][0]["estado"] = "pagada"
    _sincronizar(db_session, tmp_path, datos_pagada)

    db_session.refresh(factura)
    assert factura.estado == EstadoFactura.PAGADA


def test_error_critico_revierte_negocio_y_registra_control_invalido(
    db_session,
    tmp_path,
):
    corte_previo = "2026-01-01T06:00:00+00:00"
    db_session.add(
        ConfiguracionSistema(
            clave="ultimo_corte_valido",
            valor=corte_previo,
        )
    )
    db_session.commit()

    datos = snapshot_valido()
    factura_orfana = dict(datos["facturas"][0])
    factura_orfana["numero_factura"] = "F-ORPH"
    factura_orfana["cliente_codigo"] = "C999"
    datos["facturas"].append(factura_orfana)

    resultado = _sincronizar(db_session, tmp_path, datos)

    assert resultado.valida is False
    assert resultado.cuadra is False
    assert resultado.control_id is not None
    assert any(
        item.tipo == TipoExcepcion.REFERENCIA_HUERFANA
        for item in resultado.excepciones
    )

    assert _contar(db_session, Vendedor) == 0
    assert _contar(db_session, Cliente) == 0
    assert _contar(db_session, Factura) == 0
    assert _contar(db_session, Recaudo) == 0
    assert _contar(db_session, MetaVendedor) == 0

    control = db_session.scalars(select(ControlSincronizacion)).one()
    assert control.estado == EstadoControl.INVALIDA
    assert control.cuadra is False
    assert control.total_facturas_origen == 2
    assert control.total_facturas_cargadas == 2

    config = db_session.get(ConfiguracionSistema, "ultimo_corte_valido")
    assert config is not None
    assert config.valor == corte_previo


def test_cuadre_invalido_revierte_negocio_y_registra_control(
    db_session,
    tmp_path,
    monkeypatch,
):
    escribir_snapshot(tmp_path, snapshot_valido())
    service = SyncService(db_session)

    def validar_invalido(extraccion, session):
        return ResultadoValidacion(
            cuadra=False,
            valido=False,
            total_facturas_origen=len(extraccion.facturas),
            saldo_total_origen=sum(
                (factura.saldo for factura in extraccion.facturas),
                start=0,
            ),
            total_facturas_cargadas=0,
            saldo_total_cargado=0,
            tolerancia=service.validador.tolerancia,
        )

    monkeypatch.setattr(service.validador, "validar", validar_invalido)
    resultado = service.sincronizar(
        CSVConnector(tmp_path),
        fecha_corte=FECHA_CORTE,
    )

    assert resultado.valida is False
    assert _contar(db_session, Vendedor) == 0
    assert _contar(db_session, Factura) == 0
    control = db_session.scalars(select(ControlSincronizacion)).one()
    assert control.estado == EstadoControl.INVALIDA
    assert control.cuadra is False


def test_dry_run_no_persiste_ningun_dato(db_session, tmp_path):
    resultado = _sincronizar(db_session, tmp_path, dry_run=True)

    assert resultado.valida is True
    assert resultado.dry_run is True
    assert resultado.control_id is None
    assert resultado.total_facturas_origen == 2
    assert resultado.total_facturas_cargadas == 2

    assert _contar(db_session, Vendedor) == 0
    assert _contar(db_session, Cliente) == 0
    assert _contar(db_session, Factura) == 0
    assert _contar(db_session, Recaudo) == 0
    assert _contar(db_session, MetaVendedor) == 0
    assert _contar(db_session, ControlSincronizacion) == 0
    assert db_session.get(ConfiguracionSistema, "ultimo_corte_valido") is None
