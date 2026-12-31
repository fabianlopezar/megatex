from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    CanalEnvio,
    EstadoEnvio,
    EstadoFactura,
    FlujoEnvio,
)


class CodigoExcepcion(str, Enum):
    CORTE_NO_VALIDO = "corte_no_valido"
    KILL_SWITCH_ACTIVO = "kill_switch_activo"
    FACTURA_ESTADO_NO_ELEGIBLE = "factura_estado_no_elegible"
    FACTURA_SIN_PLAZO = "factura_sin_plazo"
    FACTURA_SALDO_CERO = "factura_saldo_cero"
    FACTURA_NO_MAYOR_120_DIAS = "factura_no_mayor_120_dias"
    FACTURA_PLAZO_VIGENTE = "factura_plazo_vigente"
    FACTURA_SIN_FECHA_VENCIMIENTO = "factura_sin_fecha_vencimiento"
    CLIENTE_CON_PAGO_SIN_APLICAR = "cliente_con_pago_sin_aplicar"
    CONTACTO_RECIENTE = "contacto_reciente"
    SIN_AUTORIZACION_WHATSAPP = "sin_autorizacion_whatsapp"
    SIN_AUTORIZACION_EMAIL = "sin_autorizacion_email"
    CANAL_SIN_DESTINATARIO_WHATSAPP = "canal_sin_destinatario_whatsapp"
    CANAL_SIN_DESTINATARIO_EMAIL = "canal_sin_destinatario_email"
    HORARIO_NO_PERMITIDO = "horario_no_permitido"
    FRECUENCIA_DIARIA = "frecuencia_diaria"
    DOBLE_CANAL_SEMANA = "doble_canal_semana"
    SIN_CANAL_DISPONIBLE = "sin_canal_disponible"


class EstadoSimulacion(str, Enum):
    OK = "ok"
    SIN_CORTE_VALIDO = "sin_corte_valido"
    KILL_SWITCH_ACTIVO = "kill_switch_activo"


class ClienteContacto(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    razon_social: str
    celular: str | None = None
    email: str | None = None
    autorizacion_whatsapp: bool = False
    autorizacion_email: bool = False
    es_consumidor_ley_2300: bool = True


class VendedorResumen(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    codigo: str
    nombre: str


class FacturaElegible(BaseModel):
    factura_id: int
    numero_factura: str
    fecha_emision: date
    fecha_vencimiento: date
    plazo_negociado_dias: int
    saldo: Decimal
    dias_antiguedad: int
    estado: EstadoFactura


class ExcepcionRegla(BaseModel):
    codigo: CodigoExcepcion
    entidad: str
    mensaje: str
    registro: str | None = None
    cliente_codigo: str | None = None
    factura_numero: str | None = None
    datos: dict[str, Any] = Field(default_factory=dict)


class CandidatoCobroCliente(BaseModel):
    tipo: Literal["cobro_120"] = "cobro_120"
    flujo: FlujoEnvio = FlujoEnvio.COBRO_120
    cliente: ClienteContacto
    vendedor: VendedorResumen
    saldo_total: Decimal
    cantidad_facturas: int
    facturas: list[FacturaElegible]


class VeredictoCompliance(BaseModel):
    permitido: bool
    canales_habilitados: list[CanalEnvio] = Field(default_factory=list)
    motivos_bloqueo: list[CodigoExcepcion] = Field(default_factory=list)
    omitir_referencia_correo: bool


class CandidatoBloqueado(BaseModel):
    flujo: FlujoEnvio
    referencia: str
    cliente: ClienteContacto | None = None
    vendedor: VendedorResumen | None = None
    saldo_total: Decimal | None = None
    veredicto: VeredictoCompliance


class ContactoPrevio(BaseModel):
    fecha: datetime
    canal: CanalEnvio
    estado: EstadoEnvio = EstadoEnvio.ENVIADO
    flujo: FlujoEnvio | None = None


class CorteValido(BaseModel):
    fecha_corte: datetime
    control_id: int
    total_facturas: int
    saldo_total: Decimal


class EdadesCartera(BaseModel):
    de_0_a_30: Decimal = Decimal("0.00")
    de_31_a_60: Decimal = Decimal("0.00")
    de_61_a_120: Decimal = Decimal("0.00")
    mayor_a_120: Decimal = Decimal("0.00")

    @property
    def total(self) -> Decimal:
        return (
            self.de_0_a_30
            + self.de_31_a_60
            + self.de_61_a_120
            + self.mayor_a_120
        )


class ClientesPorEdad(BaseModel):
    de_0_a_30: int = 0
    de_31_a_60: int = 0
    de_61_a_120: int = 0
    mayor_a_120: int = 0

    @property
    def suma_por_edad(self) -> int:
        return (
            self.de_0_a_30
            + self.de_31_a_60
            + self.de_61_a_120
            + self.mayor_a_120
        )


class InformeSemanalVendedor(BaseModel):
    tipo: Literal["informe_semanal"] = "informe_semanal"
    vendedor: VendedorResumen
    inicio_semana: date
    fin_semana: date
    anio_iso: int
    semana_iso: int
    edades: EdadesCartera
    clientes_por_edad: ClientesPorEdad
    clientes_unicos: int
    recaudo_semana: Decimal
    meta_semana: Decimal
    porcentaje_cumplimiento: Decimal


class RecordatorioPrevio(BaseModel):
    cliente: ClienteContacto
    vendedor: VendedorResumen
    factura_id: int
    numero_factura: str
    fecha_vencimiento: date
    saldo: Decimal
    dias_habiles_antes: int
    enviar_a_cliente: bool = False


class RecordatoriosVendedor(BaseModel):
    tipo: Literal["recordatorio_previo"] = "recordatorio_previo"
    vendedor: VendedorResumen
    recordatorios: list[RecordatorioPrevio]


class ResultadoFlujoA(BaseModel):
    corte_valido: bool
    fecha_corte: datetime
    candidatos: list[CandidatoCobroCliente] = Field(default_factory=list)
    exclusiones: list[ExcepcionRegla] = Field(default_factory=list)
    total_facturas_elegibles: int = 0
    saldo_total_elegible: Decimal = Decimal("0.00")
    mensaje: str


class ResultadoFlujoB(BaseModel):
    fecha_corte: datetime
    inicio_semana: date
    fin_semana: date
    corte_semanal: datetime
    anio_iso: int
    semana_iso: int
    informes: list[InformeSemanalVendedor] = Field(default_factory=list)
    nota_clientes: str = (
        "Los conteos por edad pueden incluir al mismo cliente en varios "
        "rangos. Para el total de clientes use siempre clientes_unicos."
    )


class ResultadoFlujoC(BaseModel):
    fecha_corte: datetime
    incluir_cliente: bool
    por_vendedor: list[RecordatoriosVendedor] = Field(default_factory=list)
    exclusiones: list[ExcepcionRegla] = Field(default_factory=list)


CandidatoSimulacion = Annotated[
    CandidatoCobroCliente | InformeSemanalVendedor | RecordatoriosVendedor,
    Field(discriminator="tipo"),
]


class ResultadoSimulacion(BaseModel):
    estado: EstadoSimulacion
    flujo: FlujoEnvio
    fecha_corte: datetime
    fecha_corte_co: datetime
    fecha_ejecucion: datetime | None = None
    kill_switch: bool
    corte_valido: CorteValido | None = None
    candidatos: list[CandidatoSimulacion] = Field(default_factory=list)
    bloqueados: list[CandidatoBloqueado] = Field(default_factory=list)
    excepciones: list[ExcepcionRegla] = Field(default_factory=list)
    mensaje: str
