from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.ingestion.interfaces import (
    ClienteOrigen,
    ExtraccionCompleta,
    FacturaOrigen,
    TipoExcepcion,
    VendedorOrigen,
)
from app.ingestion.validator import ValidadorCuadre
from app.models import (
    Cliente,
    EstadoFactura,
    Factura,
    TipoPersona,
    Vendedor,
)


def _insertar_factura(
    session,
    *,
    numero: str = "F-001",
    saldo: Decimal = Decimal("900.00"),
):
    vendedor = Vendedor(codigo="V001", nombre="Vendedor Uno")
    session.add(vendedor)
    session.flush()
    cliente = Cliente(
        codigo="C001",
        razon_social="Cliente Uno S.A.S.",
        tipo_persona=TipoPersona.JURIDICA,
        vendedor_id=vendedor.id,
    )
    session.add(cliente)
    session.flush()
    factura = Factura(
        numero_factura=numero,
        cliente_id=cliente.id,
        vendedor_id=vendedor.id,
        fecha_emision=date(2025, 1, 10),
        plazo_negociado_dias=30,
        fecha_vencimiento=date(2025, 2, 9),
        valor_total=Decimal("1500.00"),
        saldo=saldo,
        notas_credito_aplicadas=Decimal("0.00"),
        estado=EstadoFactura.ACTIVA,
    )
    session.add(factura)
    session.flush()
    return vendedor, cliente, factura


def _extraccion(
    *,
    saldo: Decimal = Decimal("900.00"),
    facturas: list[FacturaOrigen] | None = None,
    incluir_vendedor: bool = True,
) -> ExtraccionCompleta:
    vendedor = VendedorOrigen(codigo="V001", nombre="Vendedor Uno")
    cliente = ClienteOrigen(
        codigo="C001",
        razon_social="Cliente Uno S.A.S.",
        tipo_persona=TipoPersona.JURIDICA,
        vendedor_codigo="V001",
        celular="3000000011",
        email="c001@example.com",
    )
    factura = FacturaOrigen(
        numero_factura="F-001",
        cliente_codigo="C001",
        vendedor_codigo="V001",
        fecha_emision=date(2025, 1, 10),
        plazo_negociado_dias=30,
        valor_total=Decimal("1500.00"),
        saldo=saldo,
        notas_credito_aplicadas=Decimal("0.00"),
        estado=EstadoFactura.ACTIVA,
    )
    return ExtraccionCompleta(
        vendedores=[vendedor] if incluir_vendedor else [],
        clientes=[cliente],
        facturas=facturas if facturas is not None else [factura],
    )


def test_cuadre_valido(db_session):
    _insertar_factura(db_session)
    resultado = ValidadorCuadre().validar(_extraccion(), db_session)

    assert resultado.cuadra is True
    assert resultado.valido is True
    assert resultado.total_facturas_origen == 1
    assert resultado.total_facturas_cargadas == 1
    assert resultado.saldo_total_origen == Decimal("900.00")
    assert resultado.saldo_total_cargado == Decimal("900.00")
    assert resultado.diferencias == []
    assert resultado.errores == []


def test_detecta_saldo_distinto_por_factura(db_session):
    _insertar_factura(db_session)
    resultado = ValidadorCuadre().validar(
        _extraccion(saldo=Decimal("800.00")),
        db_session,
    )

    assert resultado.cuadra is False
    assert resultado.valido is False
    conceptos = {diferencia.concepto for diferencia in resultado.diferencias}
    assert "saldo_total" in conceptos
    assert "factura:F-001" in conceptos
    assert any(
        error.tipo == TipoExcepcion.CUADRE_NO_COINCIDE
        for error in resultado.errores
    )


def test_detecta_factura_no_cargada(db_session):
    _insertar_factura(db_session)
    extraccion = _extraccion()
    extraccion.facturas.append(
        FacturaOrigen(
            numero_factura="F-002",
            cliente_codigo="C001",
            vendedor_codigo="V001",
            fecha_emision=date(2025, 2, 1),
            plazo_negociado_dias=30,
            valor_total=Decimal("500.00"),
            saldo=Decimal("500.00"),
            notas_credito_aplicadas=Decimal("0.00"),
            estado=EstadoFactura.ACTIVA,
        )
    )

    resultado = ValidadorCuadre().validar(extraccion, db_session)

    assert resultado.cuadra is False
    assert resultado.total_facturas_origen == 2
    assert resultado.total_facturas_cargadas == 1
    conceptos = {diferencia.concepto for diferencia in resultado.diferencias}
    assert "total_facturas" in conceptos
    assert "factura:F-002" in conceptos


def test_detecta_duplicados_y_referencias_huerfanas(db_session):
    extraccion = _extraccion(incluir_vendedor=False)
    extraccion.facturas.append(extraccion.facturas[0].model_copy())

    resultado = ValidadorCuadre().validar(extraccion, db_session)

    assert resultado.cuadra is False
    assert resultado.valido is False
    tipos = {error.tipo for error in resultado.errores}
    assert TipoExcepcion.DUPLICADO_ORIGEN in tipos
    assert TipoExcepcion.REFERENCIA_HUERFANA in tipos


def test_respeta_tolerancia_configurada(db_session):
    _insertar_factura(db_session)
    resultado = ValidadorCuadre(Decimal("0.50")).validar(
        _extraccion(saldo=Decimal("900.50")),
        db_session,
    )

    assert resultado.cuadra is True
    assert resultado.valido is True
    assert resultado.diferencias == []
