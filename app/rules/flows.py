from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.ingestion.sync_service import normalizar_fecha_corte
from app.models import (
    Factura,
    MetaVendedor,
    Recaudo,
    Vendedor,
)
from app.models.enums import EstadoFactura
from app.rules.calendar_co import (
    OverridesCalendario,
    TZ_COLOMBIA,
    a_hora_colombia,
    restar_dias_habiles,
)
from app.rules.compliance import (
    ESTADOS_CONTACTO_DIRECTO,
    cargar_contactos_previos,
)
from app.rules.eligibility import (
    evaluar_elegibilidad_flujo_a,
    fecha_vencimiento_efectiva,
)
from app.rules.types import (
    ClienteContacto,
    ClientesPorEdad,
    CodigoExcepcion,
    EdadesCartera,
    ExcepcionRegla,
    InformeSemanalVendedor,
    RecordatorioPrevio,
    RecordatoriosVendedor,
    ResultadoFlujoA,
    ResultadoFlujoB,
    ResultadoFlujoC,
    VendedorResumen,
)

CENT = Decimal("0.01")
FRECUENCIA_DIAS_DEFECTO = 15
DIAS_RECORDATORIO = (5, 1)


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def calcular_flujo_a(
    session: Session,
    fecha_corte: datetime | date | str | None = None,
    *,
    frecuencia_dias: int = FRECUENCIA_DIAS_DEFECTO,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> ResultadoFlujoA:
    if frecuencia_dias < 0:
        raise ValueError("frecuencia_dias debe ser mayor o igual a 0")

    resultado = evaluar_elegibilidad_flujo_a(
        session,
        fecha_corte,
        overrides=overrides if isinstance(overrides, OverridesCalendario) else None,
    )
    if not resultado.corte_valido or frecuencia_dias == 0 or not resultado.candidatos:
        return resultado

    ids_clientes = [candidato.cliente.id for candidato in resultado.candidatos]
    contactos = cargar_contactos_previos(
        session,
        ids_clientes,
        resultado.fecha_corte,
    )
    fecha_ref = a_hora_colombia(resultado.fecha_corte).date()
    limite = fecha_ref - timedelta(days=frecuencia_dias)

    candidatos_filtrados = []
    exclusiones = list(resultado.exclusiones)
    for candidato in resultado.candidatos:
        contacto_reciente = None
        for contacto in contactos.get(candidato.cliente.id, []):
            if contacto.estado not in ESTADOS_CONTACTO_DIRECTO:
                continue
            fecha_contacto = a_hora_colombia(contacto.fecha).date()
            if fecha_contacto > limite:
                contacto_reciente = (contacto, fecha_contacto)
                break
        if contacto_reciente is not None:
            contacto, fecha_contacto = contacto_reciente
            exclusiones.append(
                ExcepcionRegla(
                    codigo=CodigoExcepcion.CONTACTO_RECIENTE,
                    entidad="cliente",
                    registro=candidato.cliente.codigo,
                    cliente_codigo=candidato.cliente.codigo,
                    mensaje=(
                        "Cliente con contacto directo dentro de la ventana "
                        f"de {frecuencia_dias} día(s); se aplaza el cobro."
                    ),
                    datos={
                        "fecha_contacto": fecha_contacto.isoformat(),
                        "canal": contacto.canal.value,
                        "dias_desde_contacto": str(
                            (fecha_ref - fecha_contacto).days
                        ),
                        "frecuencia_dias": str(frecuencia_dias),
                    },
                )
            )
            continue
        candidatos_filtrados.append(candidato)

    total_facturas = sum(item.cantidad_facturas for item in candidatos_filtrados)
    saldo_total = _money(
        sum((item.saldo_total for item in candidatos_filtrados), Decimal("0.00"))
    )
    return ResultadoFlujoA(
        corte_valido=True,
        fecha_corte=resultado.fecha_corte,
        candidatos=candidatos_filtrados,
        exclusiones=exclusiones,
        total_facturas_elegibles=total_facturas,
        saldo_total_elegible=saldo_total,
        mensaje=(
            f"Flujo A: {len(candidatos_filtrados)} cliente(s) candidato(s), "
            f"{total_facturas} factura(s), saldo {saldo_total}."
        ),
    )


def _rango_edades(dias: int) -> str:
    if dias <= 30:
        return "de_0_a_30"
    if dias <= 60:
        return "de_31_a_60"
    if dias <= 120:
        return "de_61_a_120"
    return "mayor_a_120"


def calcular_flujo_b(
    session: Session,
    fecha_corte: datetime | date | str,
) -> ResultadoFlujoB:
    fecha = normalizar_fecha_corte(fecha_corte)
    local = a_hora_colombia(fecha)
    fecha_ref = local.date()
    inicio_semana = fecha_ref - timedelta(days=fecha_ref.weekday())
    fin_semana = inicio_semana + timedelta(days=6)
    corte_semanal = datetime.combine(
        fin_semana,
        time(23, 59, 59, 999999),
        tzinfo=TZ_COLOMBIA,
    )
    anio_iso, semana_iso, _ = inicio_semana.isocalendar()

    vendedores = list(
        session.scalars(select(Vendedor).order_by(Vendedor.codigo)).all()
    )
    facturas = list(
        session.scalars(
            select(Factura)
            .options(joinedload(Factura.cliente))
            .where(
                Factura.saldo > 0,
                Factura.estado.notin_(
                    [EstadoFactura.ANULADA, EstadoFactura.PAGADA]
                ),
            )
            .order_by(Factura.id)
        ).all()
    )
    recaudos = list(
        session.scalars(
            select(Recaudo).where(
                Recaudo.fecha_pago >= inicio_semana,
                Recaudo.fecha_pago <= fin_semana,
            )
        ).all()
    )
    metas = list(
        session.scalars(
            select(MetaVendedor).where(
                MetaVendedor.anio == anio_iso,
                MetaVendedor.semana_iso == semana_iso,
            )
        ).all()
    )

    edades_por_vendedor: dict[int, dict[str, Decimal]] = defaultdict(
        lambda: {
            "de_0_a_30": Decimal("0.00"),
            "de_31_a_60": Decimal("0.00"),
            "de_61_a_120": Decimal("0.00"),
            "mayor_a_120": Decimal("0.00"),
        }
    )
    clientes_por_rango: dict[int, dict[str, set[int]]] = defaultdict(
        lambda: {
            "de_0_a_30": set(),
            "de_31_a_60": set(),
            "de_61_a_120": set(),
            "mayor_a_120": set(),
        }
    )
    clientes_unicos_por_vendedor: dict[int, set[int]] = defaultdict(set)
    for factura in facturas:
        dias = max(0, (fecha_ref - factura.fecha_emision).days)
        rango = _rango_edades(dias)
        edades_por_vendedor[int(factura.vendedor_id)][rango] += Decimal(
            factura.saldo
        )
        clientes_por_rango[int(factura.vendedor_id)][rango].add(
            int(factura.cliente_id)
        )
        clientes_unicos_por_vendedor[int(factura.vendedor_id)].add(
            int(factura.cliente_id)
        )

    recaudo_por_vendedor: dict[int, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for recaudo in recaudos:
        recaudo_por_vendedor[int(recaudo.vendedor_id)] += Decimal(recaudo.valor)

    meta_por_vendedor = {
        int(meta.vendedor_id): _money(Decimal(meta.meta_recaudo))
        for meta in metas
    }

    informes: list[InformeSemanalVendedor] = []
    for vendedor in vendedores:
        valores = edades_por_vendedor[int(vendedor.id)]
        conteos = clientes_por_rango[int(vendedor.id)]
        recaudo = _money(recaudo_por_vendedor[int(vendedor.id)])
        meta = _money(meta_por_vendedor.get(int(vendedor.id), Decimal("0.00")))
        porcentaje = (
            (recaudo / meta * Decimal("100")).quantize(
                CENT,
                rounding=ROUND_HALF_UP,
            )
            if meta > 0
            else Decimal("0.00")
        )
        informes.append(
            InformeSemanalVendedor(
                vendedor=VendedorResumen.model_validate(vendedor),
                inicio_semana=inicio_semana,
                fin_semana=fin_semana,
                anio_iso=anio_iso,
                semana_iso=semana_iso,
                edades=EdadesCartera(
                    de_0_a_30=_money(valores["de_0_a_30"]),
                    de_31_a_60=_money(valores["de_31_a_60"]),
                    de_61_a_120=_money(valores["de_61_a_120"]),
                    mayor_a_120=_money(valores["mayor_a_120"]),
                ),
                clientes_por_edad=ClientesPorEdad(
                    de_0_a_30=len(conteos["de_0_a_30"]),
                    de_31_a_60=len(conteos["de_31_a_60"]),
                    de_61_a_120=len(conteos["de_61_a_120"]),
                    mayor_a_120=len(conteos["mayor_a_120"]),
                ),
                clientes_unicos=len(clientes_unicos_por_vendedor[int(vendedor.id)]),
                recaudo_semana=recaudo,
                meta_semana=meta,
                porcentaje_cumplimiento=porcentaje,
            )
        )

    return ResultadoFlujoB(
        fecha_corte=fecha,
        inicio_semana=inicio_semana,
        fin_semana=fin_semana,
        corte_semanal=corte_semanal,
        anio_iso=anio_iso,
        semana_iso=semana_iso,
        informes=informes,
    )


def calcular_flujo_c(
    session: Session,
    fecha_corte: datetime | date | str,
    *,
    incluir_cliente: bool = False,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> ResultadoFlujoC:
    fecha = normalizar_fecha_corte(fecha_corte)
    fecha_ref = a_hora_colombia(fecha).date()
    facturas = list(
        session.scalars(
            select(Factura)
            .options(
                joinedload(Factura.cliente),
                joinedload(Factura.vendedor),
            )
            .where(
                Factura.saldo > 0,
                Factura.estado == EstadoFactura.ACTIVA,
            )
            .order_by(Factura.id)
        ).all()
    )

    exclusiones: list[ExcepcionRegla] = []
    por_vendedor: dict[int, list[RecordatorioPrevio]] = defaultdict(list)
    vendedores: dict[int, Vendedor] = {}

    for factura in facturas:
        if factura.plazo_negociado_dias is None:
            exclusiones.append(
                ExcepcionRegla(
                    codigo=CodigoExcepcion.FACTURA_SIN_PLAZO,
                    entidad="factura",
                    registro=factura.numero_factura,
                    cliente_codigo=factura.cliente.codigo,
                    factura_numero=factura.numero_factura,
                    mensaje=(
                        "Factura sin plazo negociado; no se puede calcular "
                        "recordatorio previo."
                    ),
                )
            )
            continue
        fecha_vencimiento = fecha_vencimiento_efectiva(factura)
        if fecha_vencimiento is None:
            exclusiones.append(
                ExcepcionRegla(
                    codigo=CodigoExcepcion.FACTURA_SIN_FECHA_VENCIMIENTO,
                    entidad="factura",
                    registro=factura.numero_factura,
                    cliente_codigo=factura.cliente.codigo,
                    factura_numero=factura.numero_factura,
                    mensaje="Factura sin fecha de vencimiento calculable.",
                )
            )
            continue

        dias_habiles_antes = None
        for dias in DIAS_RECORDATORIO:
            if fecha_ref == restar_dias_habiles(
                fecha_vencimiento,
                dias,
                overrides,
            ):
                dias_habiles_antes = dias
                break
        if dias_habiles_antes is None:
            continue

        vendedor = factura.vendedor
        vendedores[int(vendedor.id)] = vendedor
        por_vendedor[int(vendedor.id)].append(
            RecordatorioPrevio(
                cliente=ClienteContacto.model_validate(factura.cliente),
                vendedor=VendedorResumen.model_validate(vendedor),
                factura_id=int(factura.id),
                numero_factura=factura.numero_factura,
                fecha_vencimiento=fecha_vencimiento,
                saldo=_money(Decimal(factura.saldo)),
                dias_habiles_antes=dias_habiles_antes,
                enviar_a_cliente=incluir_cliente,
            )
        )

    grupos: list[RecordatoriosVendedor] = []
    for vendedor_id, recordatorios in por_vendedor.items():
        recordatorios.sort(
            key=lambda item: (item.fecha_vencimiento, item.numero_factura)
        )
        grupos.append(
            RecordatoriosVendedor(
                vendedor=VendedorResumen.model_validate(vendedores[vendedor_id]),
                recordatorios=recordatorios,
            )
        )
    grupos.sort(key=lambda item: item.vendedor.codigo)

    return ResultadoFlujoC(
        fecha_corte=fecha,
        incluir_cliente=incluir_cliente,
        por_vendedor=grupos,
        exclusiones=exclusiones,
    )
