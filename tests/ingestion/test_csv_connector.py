from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from openpyxl import Workbook

from app.ingestion.connectors import CSVConnector, SiesaApiStubConnector
from app.ingestion.interfaces import TipoExcepcion
from app.models.enums import EstadoFactura
from tests.ingestion.helpers import (
    escribir_snapshot,
    snapshot_valido,
)


def _escribir_libro(ruta, datos):
    libro = Workbook()
    libro.remove(libro.active)
    for nombre, filas in datos.items():
        hoja = libro.create_sheet(title=nombre)
        columnas = list(filas[0].keys())
        hoja.append(columnas)
        for fila in filas:
            hoja.append([fila.get(columna) for columna in columnas])
    libro.save(ruta)


def test_normaliza_dinero_fechas_booleanos_y_genera_advertencias(tmp_path):
    datos = snapshot_valido()
    datos["clientes"].append(
        {
            "codigo": "C003",
            "razon_social": "Cliente Sin Contacto S.A.S.",
            "tipo_persona": "juridica",
            "contacto_cartera": "",
            "celular": "",
            "email": "",
            "vendedor_codigo": "V001",
            "autorizacion_whatsapp": "no",
            "autorizacion_email": "no",
            "es_consumidor_ley_2300": "si",
            "fecha_ultima_autorizacion": "",
        }
    )
    datos["facturas"][0].update(
        {
            "fecha_emision": "10/01/2025",
            "valor_total": "1.500.000,50",
            "saldo": "900.000,25",
            "notas_credito_aplicadas": "0,00",
            "estado": "Activa",
        }
    )
    escribir_snapshot(tmp_path, datos)

    extraccion = CSVConnector(tmp_path).extract_all()

    assert extraccion.errores == []
    assert len(extraccion.vendedores) == 1
    assert len(extraccion.clientes) == 3
    assert len(extraccion.facturas) == 2
    assert len(extraccion.recaudos) == 2
    assert len(extraccion.metas_vendedor) == 1

    factura = extraccion.facturas[0]
    assert factura.valor_total == Decimal("1500000.50")
    assert factura.saldo == Decimal("900000.25")
    assert factura.fecha_emision == date(2025, 1, 10)
    assert factura.fecha_vencimiento == date(2025, 2, 9)
    assert factura.estado == EstadoFactura.ACTIVA

    recaudo_sin_aplicar = extraccion.recaudos[1]
    assert recaudo_sin_aplicar.es_pago_sin_aplicar is True
    assert recaudo_sin_aplicar.factura_numero is None
    assert recaudo_sin_aplicar.fecha_aplicacion is None

    tipos_advertencia = {item.tipo for item in extraccion.advertencias}
    assert TipoExcepcion.FACTURA_SIN_PLAZO in tipos_advertencia
    assert TipoExcepcion.CLIENTE_SIN_CELULAR in tipos_advertencia
    assert TipoExcepcion.CLIENTE_SIN_EMAIL in tipos_advertencia


def test_reporta_duplicados_corruptos_y_referencias_huerfanas(tmp_path):
    datos = snapshot_valido()
    datos["vendedores"].append(dict(datos["vendedores"][0]))

    cliente_orfano = dict(datos["clientes"][0])
    cliente_orfano["codigo"] = "C001"
    cliente_orfano["vendedor_codigo"] = "V999"
    cliente_valido = dict(datos["clientes"][1])
    cliente_valido["codigo"] = "C002"
    datos["clientes"] = [cliente_orfano, cliente_valido]

    factura_orfana = dict(datos["facturas"][0])
    factura_orfana["numero_factura"] = "F-001"
    factura_orfana["cliente_codigo"] = "C001"
    factura_corrupta = dict(datos["facturas"][0])
    factura_corrupta["numero_factura"] = "F-002"
    factura_corrupta["cliente_codigo"] = "C002"
    factura_corrupta["valor_total"] = "no-es-numero"
    factura_valida = dict(datos["facturas"][0])
    factura_valida["numero_factura"] = "F-003"
    factura_valida["cliente_codigo"] = "C002"
    factura_valida["plazo_negociado_dias"] = ""
    datos["facturas"] = [
        factura_orfana,
        factura_corrupta,
        factura_valida,
    ]

    recaudo_orfano = dict(datos["recaudos"][0])
    recaudo_orfano["numero_recibo"] = "REC-001"
    recaudo_orfano["factura_numero"] = "F-999"
    recaudo_orfano["cliente_codigo"] = "C002"
    recaudo_valido = dict(datos["recaudos"][0])
    recaudo_valido["numero_recibo"] = "REC-002"
    recaudo_valido["factura_numero"] = "F-003"
    recaudo_valido["cliente_codigo"] = "C002"
    datos["recaudos"] = [recaudo_orfano, recaudo_valido]

    datos["metas_vendedor"] = [
        {
            "vendedor_codigo": "V999",
            "anio": 2026,
            "mes": 12,
            "semana_iso": 52,
            "meta_recaudo": "1000000.00",
        }
    ]

    escribir_snapshot(tmp_path, datos)
    extraccion = CSVConnector(tmp_path).extract_all()

    assert [v.codigo for v in extraccion.vendedores] == ["V001"]
    assert [c.codigo for c in extraccion.clientes] == ["C002"]
    assert [f.numero_factura for f in extraccion.facturas] == ["F-003"]
    assert [r.numero_recibo for r in extraccion.recaudos] == ["REC-002"]
    assert extraccion.metas_vendedor == []

    tipos = {item.tipo for item in extraccion.errores}
    assert TipoExcepcion.DUPLICADO_ORIGEN in tipos
    assert TipoExcepcion.CAMPO_INVALIDO in tipos
    assert TipoExcepcion.REFERENCIA_HUERFANA in tipos


def test_informa_archivo_faltante(tmp_path):
    connector = CSVConnector(tmp_path)
    resultado = connector.extract_vendedores()

    assert resultado.registros == []
    assert len(resultado.errores) == 1
    assert resultado.errores[0].tipo == TipoExcepcion.ARCHIVO_NO_ENCONTRADO

    extraccion = connector.extract_all()
    assert len(extraccion.errores) == 5


def test_lee_libro_xlsx_con_hojas_por_entidad(tmp_path):
    ruta = tmp_path / "siesa.xlsx"
    _escribir_libro(ruta, snapshot_valido())

    extraccion = CSVConnector(tmp_path).extract_all()

    assert extraccion.errores == []
    assert len(extraccion.vendedores) == 1
    assert len(extraccion.clientes) == 2
    assert len(extraccion.facturas) == 2
    assert len(extraccion.recaudos) == 2
    assert len(extraccion.metas_vendedor) == 1


def test_stub_api_siesa_no_esta_implementado():
    with pytest.raises(NotImplementedError):
        SiesaApiStubConnector().extract_all()
