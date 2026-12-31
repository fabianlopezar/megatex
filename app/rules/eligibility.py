from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.ingestion.sync_service import normalizar_fecha_corte
from app.models import (
    Cliente,
    ConfiguracionSistema,
    ControlSincronizacion,
    EstadoControl,
    EstadoFactura,
    Factura,
    Recaudo,
    Vendedor,
)
from app.rules.calendar_co import OverridesCalendario, a_hora_colombia
from app.rules.types import (
    CandidatoCobroCliente,
    ClienteContacto,
    CodigoExcepcion,
    CorteValido,
    ExcepcionRegla,
    FacturaElegible,
    ResultadoFlujoA,
    VendedorResumen,
)

CENT = Decimal("0.01")
DIAS_COBRO_120 = 120
CLAVE_ULTIMO_CORTE = "ultimo_corte_valido"

ESTADOS_EXCLUIDOS = {
    EstadoFactura.EN_DISPUTA,
    EstadoFactura.ACUERDO_PAGO,
    EstadoFactura.COBRO_JURIDICO,
    EstadoFactura.ANULADA,
    EstadoFactura.PAGADA,
}


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def obtener_corte_valido(session: Session) -> CorteValido | None:
    config = session.get(ConfiguracionSistema, CLAVE_ULTIMO_CORTE)
    if config is None or not (config.valor or "").strip():
        return None
    try:
        fecha_corte = normalizar_fecha_corte(config.valor)
    except (TypeError, ValueError):
        return None

    control = session.scalars(
        select(ControlSincronizacion)
        .where(
            ControlSincronizacion.estado == EstadoControl.VALIDA,
            ControlSincronizacion.fecha_corte == fecha_corte,
        )
        .order_by(
            ControlSincronizacion.fecha_corte.desc(),
            ControlSincronizacion.id.desc(),
        )
        .limit(1)
    ).first()
    if control is None:
        return None
    return CorteValido(
        fecha_corte=fecha_corte,
        control_id=int(control.id),
        total_facturas=int(control.total_facturas_cargadas),
        saldo_total=_money(Decimal(control.saldo_total_cargado)),
    )


def fecha_vencimiento_efectiva(factura: Factura) -> date | None:
    if factura.fecha_vencimiento is not None:
        return factura.fecha_vencimiento
    if factura.plazo_negociado_dias is None:
        return None
    return factura.fecha_emision + timedelta(days=factura.plazo_negociado_dias)


def _cliente_contacto(cliente: Cliente) -> ClienteContacto:
    return ClienteContacto.model_validate(cliente)


def _vendedor_resumen(vendedor: Vendedor) -> VendedorResumen:
    return VendedorResumen.model_validate(vendedor)


def _excluir(
    factura: Factura,
    codigo: CodigoExcepcion,
    mensaje: str,
    **datos: object,
) -> ExcepcionRegla:
    return ExcepcionRegla(
        codigo=codigo,
        entidad="factura",
        registro=factura.numero_factura,
        cliente_codigo=factura.cliente.codigo,
        factura_numero=factura.numero_factura,
        mensaje=mensaje,
        datos={key: str(value) for key, value in datos.items()},
    )


def evaluar_elegibilidad_flujo_a(
    session: Session,
    fecha_corte: datetime | date | str | None = None,
    *,
    overrides: OverridesCalendario | None = None,
) -> ResultadoFlujoA:
    corte = obtener_corte_valido(session)
    if fecha_corte is None and corte is not None:
        fecha = corte.fecha_corte
    elif fecha_corte is None:
        fecha = datetime.now(timezone.utc)
    else:
        fecha = normalizar_fecha_corte(fecha_corte)

    if corte is None:
        return ResultadoFlujoA(
            corte_valido=False,
            fecha_corte=fecha,
            exclusiones=[
                ExcepcionRegla(
                    codigo=CodigoExcepcion.CORTE_NO_VALIDO,
                    entidad="corte",
                    mensaje=(
                        "No existe un ultimo_corte_valido respaldado por un "
                        "control_sincronizacion con estado 'valida'."
                    ),
                )
            ],
            mensaje="Cálculo detenido: no hay un corte válido.",
        )

    fecha_ref = a_hora_colombia(fecha).date()
    clientes_con_pago_sin_aplicar = set(
        session.scalars(
            select(Recaudo.cliente_id)
            .where(Recaudo.es_pago_sin_aplicar.is_(True))
            .distinct()
        ).all()
    )

    facturas = session.scalars(
        select(Factura)
        .options(
            joinedload(Factura.cliente),
            joinedload(Factura.vendedor),
        )
        .where(Factura.saldo > 0)
        .order_by(Factura.id)
    ).all()

    exclusiones: list[ExcepcionRegla] = []
    por_cliente: dict[int, list[Factura]] = defaultdict(list)

    for factura in facturas:
        if factura.estado in ESTADOS_EXCLUIDOS:
            exclusiones.append(
                _excluir(
                    factura,
                    CodigoExcepcion.FACTURA_ESTADO_NO_ELEGIBLE,
                    f"Factura excluida por estado {factura.estado.value}.",
                    estado=factura.estado.value,
                )
            )
            continue

        if factura.plazo_negociado_dias is None:
            exclusiones.append(
                _excluir(
                    factura,
                    CodigoExcepcion.FACTURA_SIN_PLAZO,
                    "Factura sin plazo negociado; no se inventa el plazo.",
                )
            )
            continue

        if factura.cliente_id in clientes_con_pago_sin_aplicar:
            exclusiones.append(
                _excluir(
                    factura,
                    CodigoExcepcion.CLIENTE_CON_PAGO_SIN_APLICAR,
                    (
                        "Cliente con pagos sin aplicar; se excluye hasta "
                        "conciliar el pago."
                    ),
                )
            )
            continue

        if factura.saldo <= 0:
            exclusiones.append(
                _excluir(
                    factura,
                    CodigoExcepcion.FACTURA_SALDO_CERO,
                    "Factura sin saldo pendiente.",
                )
            )
            continue

        dias_antiguedad = (fecha_ref - factura.fecha_emision).days
        if dias_antiguedad <= DIAS_COBRO_120:
            exclusiones.append(
                _excluir(
                    factura,
                    CodigoExcepcion.FACTURA_NO_MAYOR_120_DIAS,
                    (
                        "Factura no supera 120 días de antigüedad desde la "
                        "fecha de emisión."
                    ),
                    dias_antiguedad=dias_antiguedad,
                )
            )
            continue

        fecha_vencimiento = fecha_vencimiento_efectiva(factura)
        if fecha_vencimiento is None:
            exclusiones.append(
                _excluir(
                    factura,
                    CodigoExcepcion.FACTURA_SIN_FECHA_VENCIMIENTO,
                    "Factura sin fecha de vencimiento calculable.",
                )
            )
            continue

        if fecha_vencimiento > fecha_ref:
            exclusiones.append(
                _excluir(
                    factura,
                    CodigoExcepcion.FACTURA_PLAZO_VIGENTE,
                    "Factura mayor a 120 días pero con plazo aún vigente.",
                    fecha_vencimiento=fecha_vencimiento.isoformat(),
                )
            )
            continue

        por_cliente[factura.cliente_id].append(factura)

    candidatos: list[CandidatoCobroCliente] = []
    for facturas_cliente in por_cliente.values():
        facturas_cliente.sort(key=lambda item: (item.fecha_emision, item.numero_factura))
        primera = facturas_cliente[0]
        facturas_elegibles = [
            FacturaElegible(
                factura_id=int(factura.id),
                numero_factura=factura.numero_factura,
                fecha_emision=factura.fecha_emision,
                fecha_vencimiento=fecha_vencimiento_efectiva(factura),  # type: ignore[arg-type]
                plazo_negociado_dias=int(factura.plazo_negociado_dias),
                saldo=_money(Decimal(factura.saldo)),
                dias_antiguedad=(fecha_ref - factura.fecha_emision).days,
                estado=factura.estado,
            )
            for factura in facturas_cliente
        ]
        candidatos.append(
            CandidatoCobroCliente(
                cliente=_cliente_contacto(primera.cliente),
                vendedor=_vendedor_resumen(primera.vendedor),
                saldo_total=_money(
                    sum((item.saldo for item in facturas_elegibles), Decimal("0.00"))
                ),
                cantidad_facturas=len(facturas_elegibles),
                facturas=facturas_elegibles,
            )
        )

    candidatos.sort(key=lambda item: item.cliente.codigo)
    total_facturas = sum(item.cantidad_facturas for item in candidatos)
    saldo_total = _money(
        sum((item.saldo_total for item in candidatos), Decimal("0.00"))
    )
    return ResultadoFlujoA(
        corte_valido=True,
        fecha_corte=fecha,
        candidatos=candidatos,
        exclusiones=exclusiones,
        total_facturas_elegibles=total_facturas,
        saldo_total_elegible=saldo_total,
        mensaje=(
            f"Corte válido al {fecha_ref.isoformat()}: "
            f"{len(candidatos)} cliente(s) candidato(s), "
            f"{total_facturas} factura(s), saldo {saldo_total}."
        ),
    )
