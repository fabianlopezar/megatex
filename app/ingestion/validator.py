from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.interfaces import (
    ExcepcionIngestion,
    ExtraccionCompleta,
    SeveridadExcepcion,
    TipoExcepcion,
)
from app.models import Factura

CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class DiferenciaCuadre(BaseModel):
    concepto: str
    origen: Decimal
    cargado: Decimal
    diferencia: Decimal
    tolerancia: Decimal
    mensaje: str


class ResultadoValidacion(BaseModel):
    cuadra: bool
    valido: bool
    total_facturas_origen: int = 0
    saldo_total_origen: Decimal = Decimal("0.00")
    total_facturas_cargadas: int = 0
    saldo_total_cargado: Decimal = Decimal("0.00")
    tolerancia: Decimal = Decimal("0.01")
    diferencias: list[DiferenciaCuadre] = Field(default_factory=list)
    errores: list[ExcepcionIngestion] = Field(default_factory=list)
    advertencias: list[ExcepcionIngestion] = Field(default_factory=list)

    @property
    def excepciones(self) -> list[ExcepcionIngestion]:
        return [*self.errores, *self.advertencias]


class ValidadorCuadre:
    def __init__(self, tolerancia: Decimal | str | float = Decimal("0.01")) -> None:
        self.tolerancia = Decimal(str(tolerancia)).quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )
        if self.tolerancia < 0:
            raise ValueError("La tolerancia no puede ser negativa")

    def validar(
        self,
        extraccion: ExtraccionCompleta,
        session: Session,
    ) -> ResultadoValidacion:
        errores = [
            item
            for item in extraccion.excepciones
            if item.severidad == SeveridadExcepcion.ERROR
        ]
        advertencias = [
            item
            for item in extraccion.excepciones
            if item.severidad == SeveridadExcepcion.ADVERTENCIA
        ]

        errores.extend(self._validar_duplicados(extraccion))
        errores.extend(self._validar_referencias(extraccion))

        facturas = extraccion.facturas
        total_origen = len(facturas)
        saldo_origen = _money(
            sum((factura.saldo for factura in facturas), Decimal("0.00"))
        )

        numeros = [factura.numero_factura for factura in facturas]
        cargadas_por_numero: dict[str, Decimal] = {}
        if numeros:
            filas = session.execute(
                select(Factura.numero_factura, Factura.saldo).where(
                    Factura.numero_factura.in_(numeros)
                )
            ).all()
            cargadas_por_numero = {
                numero: saldo for numero, saldo in filas
            }

        total_cargado = len(cargadas_por_numero)
        saldo_cargado = _money(
            sum(cargadas_por_numero.values(), Decimal("0.00"))
        )

        diferencias: list[DiferenciaCuadre] = []
        if total_origen != total_cargado:
            diferencias.append(
                DiferenciaCuadre(
                    concepto="total_facturas",
                    origen=Decimal(total_origen),
                    cargado=Decimal(total_cargado),
                    diferencia=Decimal(total_origen - total_cargado),
                    tolerancia=Decimal("0"),
                    mensaje=(
                        "El numero de facturas cargadas no coincide con el origen"
                    ),
                )
            )

        diferencia_saldo = saldo_origen - saldo_cargado
        if abs(diferencia_saldo) > self.tolerancia:
            diferencias.append(
                DiferenciaCuadre(
                    concepto="saldo_total",
                    origen=saldo_origen,
                    cargado=saldo_cargado,
                    diferencia=_money(diferencia_saldo),
                    tolerancia=self.tolerancia,
                    mensaje="El saldo total cargado no coincide con el origen",
                )
            )

        for factura in facturas:
            saldo_cargado_factura = cargadas_por_numero.get(
                factura.numero_factura
            )
            if saldo_cargado_factura is None:
                diferencias.append(
                    DiferenciaCuadre(
                        concepto=f"factura:{factura.numero_factura}",
                        origen=factura.saldo,
                        cargado=Decimal("0.00"),
                        diferencia=factura.saldo,
                        tolerancia=self.tolerancia,
                        mensaje=(
                            "La factura del origen no fue encontrada en la base "
                            "de datos"
                        ),
                    )
                )
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="facturas",
                        tipo=TipoExcepcion.CUADRE_NO_COINCIDE,
                        codigo_registro=factura.numero_factura,
                        campo="saldo",
                        valor=factura.saldo,
                        mensaje=(
                            "La factura del origen no fue encontrada en la base "
                            "de datos"
                        ),
                    )
                )
                continue

            diferencia_factura = factura.saldo - saldo_cargado_factura
            if abs(diferencia_factura) > self.tolerancia:
                diferencias.append(
                    DiferenciaCuadre(
                        concepto=f"factura:{factura.numero_factura}",
                        origen=factura.saldo,
                        cargado=saldo_cargado_factura,
                        diferencia=_money(diferencia_factura),
                        tolerancia=self.tolerancia,
                        mensaje="El saldo de la factura no coincide con el origen",
                    )
                )
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="facturas",
                        tipo=TipoExcepcion.CUADRE_NO_COINCIDE,
                        codigo_registro=factura.numero_factura,
                        campo="saldo",
                        valor=factura.saldo,
                        mensaje=(
                            "El saldo cargado no coincide con el saldo del origen"
                        ),
                    )
                )

        cuadra = not diferencias
        valido = cuadra and not errores
        return ResultadoValidacion(
            cuadra=cuadra,
            valido=valido,
            total_facturas_origen=total_origen,
            saldo_total_origen=saldo_origen,
            total_facturas_cargadas=total_cargado,
            saldo_total_cargado=saldo_cargado,
            tolerancia=self.tolerancia,
            diferencias=diferencias,
            errores=errores,
            advertencias=advertencias,
        )

    def _validar_duplicados(
        self,
        extraccion: ExtraccionCompleta,
    ) -> list[ExcepcionIngestion]:
        errores: list[ExcepcionIngestion] = []

        def revisar(
            entidad: str,
            claves: list[tuple[tuple[object, ...], str | None]],
        ) -> None:
            vistos: set[tuple[object, ...]] = set()
            for clave, codigo in claves:
                if clave in vistos:
                    errores.append(
                        ExcepcionIngestion.error(
                            entidad=entidad,
                            tipo=TipoExcepcion.DUPLICADO_ORIGEN,
                            codigo_registro=codigo,
                            mensaje=f"Registro duplicado en el lote: {clave}",
                        )
                    )
                vistos.add(clave)

        revisar(
            "vendedores",
            [((v.codigo,), v.codigo) for v in extraccion.vendedores],
        )
        revisar(
            "clientes",
            [((c.codigo,), c.codigo) for c in extraccion.clientes],
        )
        revisar(
            "facturas",
            [((f.numero_factura,), f.numero_factura) for f in extraccion.facturas],
        )
        revisar(
            "recaudos",
            [((r.numero_recibo,), r.numero_recibo) for r in extraccion.recaudos],
        )
        revisar(
            "metas_vendedor",
            [
                (
                    (m.vendedor_codigo, m.anio, m.semana_iso),
                    f"{m.vendedor_codigo}-{m.anio}-{m.semana_iso}",
                )
                for m in extraccion.metas_vendedor
            ],
        )
        return errores

    def _validar_referencias(
        self,
        extraccion: ExtraccionCompleta,
    ) -> list[ExcepcionIngestion]:
        errores: list[ExcepcionIngestion] = []
        vendedores = {vendedor.codigo for vendedor in extraccion.vendedores}
        clientes = {cliente.codigo for cliente in extraccion.clientes}
        facturas = {factura.numero_factura for factura in extraccion.facturas}

        for cliente in extraccion.clientes:
            if cliente.vendedor_codigo not in vendedores:
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="clientes",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=cliente.codigo,
                        campo="vendedor_codigo",
                        valor=cliente.vendedor_codigo,
                        mensaje=(
                            "El cliente referencia un vendedor inexistente: "
                            f"{cliente.vendedor_codigo}"
                        ),
                    )
                )

        for factura in extraccion.facturas:
            if factura.cliente_codigo not in clientes:
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="facturas",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=factura.numero_factura,
                        campo="cliente_codigo",
                        valor=factura.cliente_codigo,
                        mensaje=(
                            "La factura referencia un cliente inexistente: "
                            f"{factura.cliente_codigo}"
                        ),
                    )
                )
            if (
                factura.vendedor_codigo is not None
                and factura.vendedor_codigo not in vendedores
            ):
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="facturas",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=factura.numero_factura,
                        campo="vendedor_codigo",
                        valor=factura.vendedor_codigo,
                        mensaje=(
                            "La factura referencia un vendedor inexistente: "
                            f"{factura.vendedor_codigo}"
                        ),
                    )
                )

        for recaudo in extraccion.recaudos:
            if recaudo.cliente_codigo not in clientes:
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="recaudos",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=recaudo.numero_recibo,
                        campo="cliente_codigo",
                        valor=recaudo.cliente_codigo,
                        mensaje=(
                            "El recaudo referencia un cliente inexistente: "
                            f"{recaudo.cliente_codigo}"
                        ),
                    )
                )
            if (
                recaudo.vendedor_codigo is not None
                and recaudo.vendedor_codigo not in vendedores
            ):
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="recaudos",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=recaudo.numero_recibo,
                        campo="vendedor_codigo",
                        valor=recaudo.vendedor_codigo,
                        mensaje=(
                            "El recaudo referencia un vendedor inexistente: "
                            f"{recaudo.vendedor_codigo}"
                        ),
                    )
                )
            if (
                recaudo.factura_numero is not None
                and recaudo.factura_numero not in facturas
            ):
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="recaudos",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=recaudo.numero_recibo,
                        campo="factura_numero",
                        valor=recaudo.factura_numero,
                        mensaje=(
                            "El recaudo referencia una factura inexistente: "
                            f"{recaudo.factura_numero}"
                        ),
                    )
                )

        for meta in extraccion.metas_vendedor:
            if meta.vendedor_codigo not in vendedores:
                errores.append(
                    ExcepcionIngestion.error(
                        entidad="metas_vendedor",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=meta.vendedor_codigo,
                        campo="vendedor_codigo",
                        valor=meta.vendedor_codigo,
                        mensaje=(
                            "La meta referencia un vendedor inexistente: "
                            f"{meta.vendedor_codigo}"
                        ),
                    )
                )

        return errores
