from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import (
    Cliente,
    ConfiguracionSistema,
    ControlSincronizacion,
    EnvioLog,
    EstadoControl,
    EstadoEnvio,
    EstadoFactura,
    Factura,
    Recaudo,
    TipoPersona,
    Vendedor,
)
from app.models.enums import CanalEnvio, FlujoEnvio

CORTE = datetime(2026, 12, 30, 6, 0, tzinfo=timezone.utc)
CORTE_DIA = CORTE.date()


def crear_vendedor(
    session: Session,
    codigo: str = "V001",
    nombre: str = "Vendedor Uno",
) -> Vendedor:
    vendedor = Vendedor(
        codigo=codigo,
        nombre=nombre,
        celular="3000000001",
        email=f"{codigo.lower()}@example.com",
        jefe_o_zona="Zona Norte",
        activo=True,
    )
    session.add(vendedor)
    session.flush()
    return vendedor


def crear_cliente(
    session: Session,
    vendedor: Vendedor,
    codigo: str = "C001",
    *,
    autorizacion_whatsapp: bool = True,
    autorizacion_email: bool = True,
    es_consumidor_ley_2300: bool = True,
    celular: str | None = "3000000011",
    email: str | None = "c001@example.com",
) -> Cliente:
    cliente = Cliente(
        codigo=codigo,
        razon_social=f"Cliente {codigo}",
        tipo_persona=TipoPersona.JURIDICA,
        contacto_cartera="Contacto",
        celular=celular,
        email=email,
        vendedor_id=vendedor.id,
        autorizacion_whatsapp=autorizacion_whatsapp,
        autorizacion_email=autorizacion_email,
        es_consumidor_ley_2300=es_consumidor_ley_2300,
    )
    session.add(cliente)
    session.flush()
    return cliente


def crear_factura(
    session: Session,
    cliente: Cliente,
    vendedor: Vendedor,
    numero: str = "F-001",
    *,
    fecha_emision: date | None = None,
    saldo: Decimal | str = Decimal("1000000.00"),
    plazo_negociado_dias: int | None = 30,
    fecha_vencimiento: date | None = None,
    estado: EstadoFactura = EstadoFactura.ACTIVA,
) -> Factura:
    saldo_dec = Decimal(str(saldo))
    emision = fecha_emision or (CORTE_DIA - timedelta(days=130))
    factura = Factura(
        numero_factura=numero,
        cliente_id=cliente.id,
        vendedor_id=vendedor.id,
        fecha_emision=emision,
        plazo_negociado_dias=plazo_negociado_dias,
        fecha_vencimiento=fecha_vencimiento,
        valor_total=saldo_dec,
        saldo=saldo_dec,
        notas_credito_aplicadas=Decimal("0.00"),
        estado=estado,
    )
    session.add(factura)
    session.flush()
    return factura


def crear_pago_sin_aplicar(
    session: Session,
    cliente: Cliente,
    vendedor: Vendedor,
    numero: str = "REC-001",
) -> Recaudo:
    recaudo = Recaudo(
        numero_recibo=numero,
        factura_id=None,
        cliente_id=cliente.id,
        vendedor_id=vendedor.id,
        fecha_pago=CORTE_DIA - timedelta(days=2),
        fecha_aplicacion=None,
        valor=Decimal("100000.00"),
        es_pago_sin_aplicar=True,
    )
    session.add(recaudo)
    session.flush()
    return recaudo


def crear_corte_valido(
    session: Session,
    fecha_corte: datetime = CORTE,
    *,
    estado: EstadoControl = EstadoControl.VALIDA,
    con_config: bool = True,
) -> ControlSincronizacion:
    control = ControlSincronizacion(
        fecha_corte=fecha_corte,
        total_facturas_origen=1,
        saldo_total_origen=Decimal("1000000.00"),
        total_facturas_cargadas=1,
        saldo_total_cargado=Decimal("1000000.00"),
        cuadra=estado == EstadoControl.VALIDA,
        estado=estado,
        observaciones="Corte de prueba",
    )
    session.add(control)
    session.flush()
    if con_config:
        session.add(
            ConfiguracionSistema(
                clave="ultimo_corte_valido",
                valor=fecha_corte.isoformat(),
            )
        )
    session.flush()
    return control


def crear_envio(
    session: Session,
    cliente: Cliente,
    *,
    canal: CanalEnvio = CanalEnvio.WHATSAPP,
    estado: EstadoEnvio = EstadoEnvio.ENVIADO,
    fecha: datetime | None = None,
    flujo: FlujoEnvio = FlujoEnvio.COBRO_120,
    clave: str | None = None,
) -> EnvioLog:
    fecha_contacto = fecha or CORTE
    clave_idempotencia = clave or (
        f"test-{cliente.codigo}-{canal.value}-{estado.value}-"
        f"{fecha_contacto.isoformat()}"
    )
    envio = EnvioLog(
        cliente_id=cliente.id,
        factura_id=None,
        flujo=flujo,
        canal=canal,
        estado=estado,
        clave_idempotencia=clave_idempotencia,
        fecha_corte=fecha_contacto.date(),
        sent_at=fecha_contacto,
    )
    session.add(envio)
    session.flush()
    return envio
