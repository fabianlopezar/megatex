from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import EstadoFactura, TipoPersona


class SeveridadExcepcion(str, Enum):
    ERROR = "error"
    ADVERTENCIA = "advertencia"


class TipoExcepcion(str, Enum):
    ARCHIVO_NO_ENCONTRADO = "archivo_no_encontrado"
    ARCHIVO_INVALIDO = "archivo_invalido"
    FILA_CORRUPTA = "fila_corrupta"
    CAMPO_INVALIDO = "campo_invalido"
    DUPLICADO_ORIGEN = "duplicado_origen"
    REFERENCIA_HUERFANA = "referencia_huerfana"
    FACTURA_SIN_PLAZO = "factura_sin_plazo"
    CLIENTE_SIN_CELULAR = "cliente_sin_celular"
    CLIENTE_SIN_EMAIL = "cliente_sin_email"
    CUADRE_NO_COINCIDE = "cuadre_no_coincide"
    ERROR_CARGA = "error_carga"
    CONECTOR_NO_IMPLEMENTADO = "conector_no_implementado"


class ExcepcionIngestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    entidad: str
    tipo: TipoExcepcion
    severidad: SeveridadExcepcion
    mensaje: str
    codigo_registro: str | None = None
    campo: str | None = None
    fila: int | None = None
    valor: str | None = None

    @classmethod
    def error(
        cls,
        *,
        entidad: str,
        tipo: TipoExcepcion,
        mensaje: str,
        codigo_registro: str | None = None,
        campo: str | None = None,
        fila: int | None = None,
        valor: object | None = None,
    ) -> "ExcepcionIngestion":
        return cls(
            entidad=entidad,
            tipo=tipo,
            severidad=SeveridadExcepcion.ERROR,
            mensaje=mensaje,
            codigo_registro=codigo_registro,
            campo=campo,
            fila=fila,
            valor=None if valor is None else str(valor),
        )

    @classmethod
    def advertencia(
        cls,
        *,
        entidad: str,
        tipo: TipoExcepcion,
        mensaje: str,
        codigo_registro: str | None = None,
        campo: str | None = None,
        fila: int | None = None,
        valor: object | None = None,
    ) -> "ExcepcionIngestion":
        return cls(
            entidad=entidad,
            tipo=tipo,
            severidad=SeveridadExcepcion.ADVERTENCIA,
            mensaje=mensaje,
            codigo_registro=codigo_registro,
            campo=campo,
            fila=fila,
            valor=None if valor is None else str(valor),
        )


class RegistroOrigen(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class VendedorOrigen(RegistroOrigen):
    codigo: str
    nombre: str
    celular: str | None = None
    email: str | None = None
    jefe_o_zona: str | None = None
    activo: bool = True


class ClienteOrigen(RegistroOrigen):
    codigo: str
    razon_social: str
    tipo_persona: TipoPersona
    contacto_cartera: str | None = None
    celular: str | None = None
    email: str | None = None
    vendedor_codigo: str
    autorizacion_whatsapp: bool = False
    autorizacion_email: bool = False
    es_consumidor_ley_2300: bool = True
    fecha_ultima_autorizacion: datetime | None = None


class FacturaOrigen(RegistroOrigen):
    numero_factura: str
    cliente_codigo: str
    vendedor_codigo: str | None = None
    fecha_emision: date
    plazo_negociado_dias: int | None = Field(default=None, ge=0)
    fecha_vencimiento: date | None = None
    valor_total: Decimal = Field(ge=0)
    saldo: Decimal = Field(ge=0)
    notas_credito_aplicadas: Decimal = Field(default=Decimal("0.00"), ge=0)
    estado: EstadoFactura | None = None

    @model_validator(mode="after")
    def validar_coherencia(self) -> "FacturaOrigen":
        if self.fecha_vencimiento is None and self.plazo_negociado_dias is not None:
            self.fecha_vencimiento = self.fecha_emision + timedelta(
                days=self.plazo_negociado_dias
            )
        if (
            self.fecha_vencimiento is not None
            and self.fecha_vencimiento < self.fecha_emision
        ):
            raise ValueError(
                "fecha_vencimiento no puede ser anterior a fecha_emision"
            )
        if self.saldo > self.valor_total - self.notas_credito_aplicadas:
            raise ValueError(
                "saldo no puede superar valor_total menos notas_credito_aplicadas"
            )
        return self


class RecaudoOrigen(RegistroOrigen):
    numero_recibo: str
    factura_numero: str | None = None
    cliente_codigo: str
    vendedor_codigo: str | None = None
    fecha_pago: date
    fecha_aplicacion: date | None = None
    valor: Decimal = Field(gt=0)
    es_pago_sin_aplicar: bool = False

    @model_validator(mode="after")
    def validar_coherencia(self) -> "RecaudoOrigen":
        if self.es_pago_sin_aplicar:
            if self.factura_numero is not None:
                raise ValueError(
                    "un pago sin aplicar no puede tener factura_numero"
                )
            if self.fecha_aplicacion is not None:
                raise ValueError(
                    "un pago sin aplicar no puede tener fecha_aplicacion"
                )
        elif self.factura_numero is None:
            raise ValueError(
                "un recaudo aplicado debe tener factura_numero"
            )
        if (
            self.fecha_aplicacion is not None
            and self.fecha_aplicacion < self.fecha_pago
        ):
            raise ValueError(
                "fecha_aplicacion no puede ser anterior a fecha_pago"
            )
        return self


class MetaVendedorOrigen(RegistroOrigen):
    vendedor_codigo: str
    anio: int = Field(ge=2000)
    mes: int = Field(ge=1, le=12)
    semana_iso: int = Field(ge=1, le=53)
    meta_recaudo: Decimal = Field(ge=0)


T = TypeVar("T", bound=BaseModel)


class ExtractionResult(BaseModel, Generic[T]):
    entidad: str
    registros: list[T] = Field(default_factory=list)
    excepciones: list[ExcepcionIngestion] = Field(default_factory=list)
    archivo: str | None = None

    @property
    def errores(self) -> list[ExcepcionIngestion]:
        return [
            item
            for item in self.excepciones
            if item.severidad == SeveridadExcepcion.ERROR
        ]

    @property
    def advertencias(self) -> list[ExcepcionIngestion]:
        return [
            item
            for item in self.excepciones
            if item.severidad == SeveridadExcepcion.ADVERTENCIA
        ]


class ExtraccionCompleta(BaseModel):
    vendedores: list[VendedorOrigen] = Field(default_factory=list)
    clientes: list[ClienteOrigen] = Field(default_factory=list)
    facturas: list[FacturaOrigen] = Field(default_factory=list)
    recaudos: list[RecaudoOrigen] = Field(default_factory=list)
    metas_vendedor: list[MetaVendedorOrigen] = Field(default_factory=list)
    excepciones: list[ExcepcionIngestion] = Field(default_factory=list)
    archivos: dict[str, str] = Field(default_factory=dict)

    @property
    def errores(self) -> list[ExcepcionIngestion]:
        return [
            item
            for item in self.excepciones
            if item.severidad == SeveridadExcepcion.ERROR
        ]

    @property
    def advertencias(self) -> list[ExcepcionIngestion]:
        return [
            item
            for item in self.excepciones
            if item.severidad == SeveridadExcepcion.ADVERTENCIA
        ]


class BaseSiesaConnector(ABC):
    @abstractmethod
    def extract_vendedores(self) -> ExtractionResult[VendedorOrigen]:
        raise NotImplementedError

    @abstractmethod
    def extract_clientes(self) -> ExtractionResult[ClienteOrigen]:
        raise NotImplementedError

    @abstractmethod
    def extract_facturas(self) -> ExtractionResult[FacturaOrigen]:
        raise NotImplementedError

    @abstractmethod
    def extract_recaudos(self) -> ExtractionResult[RecaudoOrigen]:
        raise NotImplementedError

    @abstractmethod
    def extract_metas_vendedor(self) -> ExtractionResult[MetaVendedorOrigen]:
        raise NotImplementedError

    def extract_all(self) -> ExtraccionCompleta:
        resultados = [
            self.extract_vendedores(),
            self.extract_clientes(),
            self.extract_facturas(),
            self.extract_recaudos(),
            self.extract_metas_vendedor(),
        ]

        excepciones: list[ExcepcionIngestion] = []
        for resultado in resultados:
            excepciones.extend(resultado.excepciones)

        vendedores = list(resultados[0].registros)
        clientes = list(resultados[1].registros)
        facturas = list(resultados[2].registros)
        recaudos = list(resultados[3].registros)
        metas = list(resultados[4].registros)

        vendedor_codigos = {vendedor.codigo for vendedor in vendedores}

        clientes_validos: list[ClienteOrigen] = []
        for cliente in clientes:
            if cliente.vendedor_codigo not in vendedor_codigos:
                excepciones.append(
                    ExcepcionIngestion.error(
                        entidad="clientes",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=cliente.codigo,
                        campo="vendedor_codigo",
                        valor=cliente.vendedor_codigo,
                        mensaje=(
                            "El cliente referencia un vendedor inexistente en el lote: "
                            f"{cliente.vendedor_codigo}"
                        ),
                    )
                )
                continue
            clientes_validos.append(cliente)

        cliente_por_codigo = {
            cliente.codigo: cliente for cliente in clientes_validos
        }

        facturas_validas: list[FacturaOrigen] = []
        for factura in facturas:
            if factura.cliente_codigo not in cliente_por_codigo:
                excepciones.append(
                    ExcepcionIngestion.error(
                        entidad="facturas",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=factura.numero_factura,
                        campo="cliente_codigo",
                        valor=factura.cliente_codigo,
                        mensaje=(
                            "La factura referencia un cliente inexistente en el lote: "
                            f"{factura.cliente_codigo}"
                        ),
                    )
                )
                continue
            if (
                factura.vendedor_codigo is not None
                and factura.vendedor_codigo not in vendedor_codigos
            ):
                excepciones.append(
                    ExcepcionIngestion.error(
                        entidad="facturas",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=factura.numero_factura,
                        campo="vendedor_codigo",
                        valor=factura.vendedor_codigo,
                        mensaje=(
                            "La factura referencia un vendedor inexistente en el lote: "
                            f"{factura.vendedor_codigo}"
                        ),
                    )
                )
                continue
            if factura.vendedor_codigo is None:
                factura = factura.model_copy(
                    update={
                        "vendedor_codigo": cliente_por_codigo[
                            factura.cliente_codigo
                        ].vendedor_codigo
                    }
                )
            facturas_validas.append(factura)

        factura_por_numero = {
            factura.numero_factura: factura for factura in facturas_validas
        }

        recaudos_validos: list[RecaudoOrigen] = []
        for recaudo in recaudos:
            if recaudo.cliente_codigo not in cliente_por_codigo:
                excepciones.append(
                    ExcepcionIngestion.error(
                        entidad="recaudos",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=recaudo.numero_recibo,
                        campo="cliente_codigo",
                        valor=recaudo.cliente_codigo,
                        mensaje=(
                            "El recaudo referencia un cliente inexistente en el lote: "
                            f"{recaudo.cliente_codigo}"
                        ),
                    )
                )
                continue
            if (
                recaudo.vendedor_codigo is not None
                and recaudo.vendedor_codigo not in vendedor_codigos
            ):
                excepciones.append(
                    ExcepcionIngestion.error(
                        entidad="recaudos",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=recaudo.numero_recibo,
                        campo="vendedor_codigo",
                        valor=recaudo.vendedor_codigo,
                        mensaje=(
                            "El recaudo referencia un vendedor inexistente en el lote: "
                            f"{recaudo.vendedor_codigo}"
                        ),
                    )
                )
                continue

            factura = None
            if recaudo.factura_numero is not None:
                factura = factura_por_numero.get(recaudo.factura_numero)
                if factura is None:
                    excepciones.append(
                        ExcepcionIngestion.error(
                            entidad="recaudos",
                            tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                            codigo_registro=recaudo.numero_recibo,
                            campo="factura_numero",
                            valor=recaudo.factura_numero,
                            mensaje=(
                                "El recaudo referencia una factura inexistente en el lote: "
                                f"{recaudo.factura_numero}"
                            ),
                        )
                    )
                    continue

            if recaudo.vendedor_codigo is None:
                vendedor_codigo = (
                    factura.vendedor_codigo
                    if factura is not None
                    else cliente_por_codigo[recaudo.cliente_codigo].vendedor_codigo
                )
                recaudo = recaudo.model_copy(
                    update={"vendedor_codigo": vendedor_codigo}
                )
            recaudos_validos.append(recaudo)

        metas_validas: list[MetaVendedorOrigen] = []
        for meta in metas:
            if meta.vendedor_codigo not in vendedor_codigos:
                excepciones.append(
                    ExcepcionIngestion.error(
                        entidad="metas_vendedor",
                        tipo=TipoExcepcion.REFERENCIA_HUERFANA,
                        codigo_registro=meta.vendedor_codigo,
                        campo="vendedor_codigo",
                        valor=meta.vendedor_codigo,
                        mensaje=(
                            "La meta referencia un vendedor inexistente en el lote: "
                            f"{meta.vendedor_codigo}"
                        ),
                    )
                )
                continue
            metas_validas.append(meta)

        for cliente in clientes_validos:
            if not cliente.celular:
                excepciones.append(
                    ExcepcionIngestion.advertencia(
                        entidad="clientes",
                        tipo=TipoExcepcion.CLIENTE_SIN_CELULAR,
                        codigo_registro=cliente.codigo,
                        campo="celular",
                        mensaje="El cliente no tiene celular registrado",
                    )
                )
            if not cliente.email:
                excepciones.append(
                    ExcepcionIngestion.advertencia(
                        entidad="clientes",
                        tipo=TipoExcepcion.CLIENTE_SIN_EMAIL,
                        codigo_registro=cliente.codigo,
                        campo="email",
                        mensaje="El cliente no tiene email registrado",
                    )
                )

        for factura in facturas_validas:
            if factura.plazo_negociado_dias is None:
                excepciones.append(
                    ExcepcionIngestion.advertencia(
                        entidad="facturas",
                        tipo=TipoExcepcion.FACTURA_SIN_PLAZO,
                        codigo_registro=factura.numero_factura,
                        campo="plazo_negociado_dias",
                        mensaje="La factura no tiene plazo negociado",
                    )
                )

        archivos = {
            resultado.entidad: resultado.archivo
            for resultado in resultados
            if resultado.archivo
        }

        return ExtraccionCompleta(
            vendedores=vendedores,
            clientes=clientes_validos,
            facturas=facturas_validas,
            recaudos=recaudos_validos,
            metas_vendedor=metas_validas,
            excepciones=excepciones,
            archivos=archivos,
        )
