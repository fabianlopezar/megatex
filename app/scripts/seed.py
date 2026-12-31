from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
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
from app.scripts.seed_data import (
    CLIENTES,
    FACTURAS,
    METAS_SEMANALES_BASE,
    PAGO_SIN_APLICAR,
    SEED_CONTROL_OBSERVACION,
    VENDEDORES,
)

CENT = Decimal("0.01")


def money(value: int | str | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def upsert_vendedores(session: Session) -> dict[str, int]:
    rows = [
        {
            "codigo": vendedor["codigo"],
            "nombre": vendedor["nombre"],
            "celular": vendedor["celular"],
            "email": vendedor["email"],
            "jefe_o_zona": vendedor["jefe_o_zona"],
            "activo": vendedor["activo"],
        }
        for vendedor in VENDEDORES
    ]
    stmt = pg_insert(Vendedor).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Vendedor.codigo],
        set_={
            column: stmt.excluded[column]
            for column in ("nombre", "celular", "email", "jefe_o_zona", "activo")
        },
    ).returning(Vendedor.codigo, Vendedor.id)
    return {codigo: id_ for codigo, id_ in session.execute(stmt).all()}


def upsert_clientes(
    session: Session,
    vendedor_ids: dict[str, int],
    today: date,
) -> dict[str, int]:
    rows = []
    for cliente in CLIENTES:
        dias_autorizacion = cliente["dias_ultima_autorizacion"]
        fecha_autorizacion = (
            datetime.combine(
                today - timedelta(days=dias_autorizacion),
                time(9, 0),
                tzinfo=timezone.utc,
            )
            if dias_autorizacion is not None
            else None
        )
        rows.append(
            {
                "codigo": cliente["codigo"],
                "razon_social": cliente["razon_social"],
                "tipo_persona": cliente["tipo_persona"],
                "contacto_cartera": cliente["contacto_cartera"],
                "celular": cliente["celular"],
                "email": cliente["email"],
                "vendedor_id": vendedor_ids[cliente["vendedor_codigo"]],
                "autorizacion_whatsapp": cliente["autorizacion_whatsapp"],
                "autorizacion_email": cliente["autorizacion_email"],
                "es_consumidor_ley_2300": cliente["es_consumidor_ley_2300"],
                "fecha_ultima_autorizacion": fecha_autorizacion,
            }
        )

    stmt = pg_insert(Cliente).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Cliente.codigo],
        set_={
            column: stmt.excluded[column]
            for column in (
                "razon_social",
                "tipo_persona",
                "contacto_cartera",
                "celular",
                "email",
                "vendedor_id",
                "autorizacion_whatsapp",
                "autorizacion_email",
                "es_consumidor_ley_2300",
                "fecha_ultima_autorizacion",
            )
        },
    ).returning(Cliente.codigo, Cliente.id)
    return {codigo: id_ for codigo, id_ in session.execute(stmt).all()}


def build_facturas(
    today: date,
    cliente_ids: dict[str, int],
    vendedor_ids: dict[str, int],
) -> list[dict[str, object]]:
    clientes_por_codigo = {cliente["codigo"]: cliente for cliente in CLIENTES}
    rows: list[dict[str, object]] = []

    for (
        numero_factura,
        cliente_codigo,
        dias_desde_emision,
        plazo_dias,
        estado,
        valor_total,
        notas_credito,
        recaudo_aplicado,
    ) in FACTURAS:
        fecha_emision = today - timedelta(days=dias_desde_emision)
        fecha_vencimiento = (
            fecha_emision + timedelta(days=plazo_dias)
            if plazo_dias is not None
            else None
        )
        valor_total_dec = money(valor_total)
        notas_dec = money(notas_credito)
        recaudo_dec = money(recaudo_aplicado)
        saldo = valor_total_dec - notas_dec - recaudo_dec
        if saldo < 0:
            raise ValueError(f"La factura {numero_factura} tiene saldo negativo")

        cliente = clientes_por_codigo[cliente_codigo]
        rows.append(
            {
                "numero_factura": numero_factura,
                "cliente_id": cliente_ids[cliente_codigo],
                "vendedor_id": vendedor_ids[cliente["vendedor_codigo"]],
                "fecha_emision": fecha_emision,
                "plazo_negociado_dias": plazo_dias,
                "fecha_vencimiento": fecha_vencimiento,
                "valor_total": valor_total_dec,
                "saldo": saldo,
                "notas_credito_aplicadas": notas_dec,
                "estado": estado,
            }
        )

    return rows


def upsert_facturas(
    session: Session,
    facturas: list[dict[str, object]],
) -> dict[str, int]:
    stmt = pg_insert(Factura).values(facturas)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Factura.numero_factura],
        set_={
            column: stmt.excluded[column]
            for column in (
                "cliente_id",
                "vendedor_id",
                "fecha_emision",
                "plazo_negociado_dias",
                "fecha_vencimiento",
                "valor_total",
                "saldo",
                "notas_credito_aplicadas",
                "estado",
            )
        },
    ).returning(Factura.numero_factura, Factura.id)
    return {numero: id_ for numero, id_ in session.execute(stmt).all()}


def build_recaudos(
    today: date,
    factura_ids: dict[str, int],
    cliente_ids: dict[str, int],
    vendedor_ids: dict[str, int],
) -> list[dict[str, object]]:
    clientes_por_codigo = {cliente["codigo"]: cliente for cliente in CLIENTES}
    rows: list[dict[str, object]] = []
    secuencia = 0

    for (
        numero_factura,
        cliente_codigo,
        dias_desde_emision,
        _plazo_dias,
        _estado,
        _valor_total,
        _notas_credito,
        recaudo_aplicado,
    ) in FACTURAS:
        if recaudo_aplicado <= 0:
            continue

        secuencia += 1
        fecha_pago = today - timedelta(days=max(0, dias_desde_emision - 7))
        fecha_aplicacion = min(today, fecha_pago + timedelta(days=1))
        cliente = clientes_por_codigo[cliente_codigo]
        rows.append(
            {
                "numero_recibo": f"REC-{secuencia:04d}",
                "factura_id": factura_ids[numero_factura],
                "cliente_id": cliente_ids[cliente_codigo],
                "vendedor_id": vendedor_ids[cliente["vendedor_codigo"]],
                "fecha_pago": fecha_pago,
                "fecha_aplicacion": fecha_aplicacion,
                "valor": money(recaudo_aplicado),
                "es_pago_sin_aplicar": False,
            }
        )

    secuencia += 1
    cliente_codigo = PAGO_SIN_APLICAR["cliente_codigo"]
    cliente = clientes_por_codigo[cliente_codigo]
    rows.append(
        {
            "numero_recibo": f"REC-{secuencia:04d}",
            "factura_id": None,
            "cliente_id": cliente_ids[cliente_codigo],
            "vendedor_id": vendedor_ids[cliente["vendedor_codigo"]],
            "fecha_pago": today - timedelta(days=PAGO_SIN_APLICAR["dias_desde_pago"]),
            "fecha_aplicacion": None,
            "valor": money(PAGO_SIN_APLICAR["valor"]),
            "es_pago_sin_aplicar": True,
        }
    )
    return rows


def upsert_recaudos(session: Session, recaudos: list[dict[str, object]]) -> None:
    stmt = pg_insert(Recaudo).values(recaudos)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Recaudo.numero_recibo],
        set_={
            column: stmt.excluded[column]
            for column in (
                "factura_id",
                "cliente_id",
                "vendedor_id",
                "fecha_pago",
                "fecha_aplicacion",
                "valor",
                "es_pago_sin_aplicar",
            )
        },
    )
    session.execute(stmt)


def build_metas(today: date, vendedor_ids: dict[str, int]) -> list[dict[str, object]]:
    lunes_semana_actual = today - timedelta(days=today.weekday())
    rows: list[dict[str, object]] = []

    for semana_offset in range(4):
        lunes = lunes_semana_actual - timedelta(weeks=semana_offset)
        iso = lunes.isocalendar()
        for vendedor in VENDEDORES:
            rows.append(
                {
                    "vendedor_id": vendedor_ids[vendedor["codigo"]],
                    "anio": iso.year,
                    "mes": lunes.month,
                    "semana_iso": iso.week,
                    "meta_recaudo": money(METAS_SEMANALES_BASE[vendedor["codigo"]]),
                }
            )

    return rows


def upsert_metas(session: Session, metas: list[dict[str, object]]) -> None:
    stmt = pg_insert(MetaVendedor).values(metas)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_metas_vendedor_vendedor_anio_semana",
        set_={
            "mes": stmt.excluded.mes,
            "meta_recaudo": stmt.excluded.meta_recaudo,
        },
    )
    session.execute(stmt)


def upsert_control(
    session: Session,
    cutoff: datetime,
    facturas: list[dict[str, object]],
) -> None:
    total_facturas = len(facturas)
    saldo_total = sum(
        (factura["saldo"] for factura in facturas),
        Decimal("0.00"),
    )
    control = session.scalars(
        select(ControlSincronizacion)
        .where(ControlSincronizacion.observaciones == SEED_CONTROL_OBSERVACION)
        .order_by(ControlSincronizacion.id)
        .limit(1)
    ).first()

    if control is None:
        control = ControlSincronizacion(observaciones=SEED_CONTROL_OBSERVACION)
        session.add(control)

    control.fecha_corte = cutoff
    control.total_facturas_origen = total_facturas
    control.saldo_total_origen = saldo_total
    control.total_facturas_cargadas = total_facturas
    control.saldo_total_cargado = saldo_total
    control.cuadra = True
    control.estado = EstadoControl.VALIDA


def upsert_configuracion(session: Session, cutoff: datetime) -> None:
    valores = {
        "kill_switch_envios": "false",
        "ultimo_corte_valido": cutoff.isoformat(),
    }
    for clave, valor in valores.items():
        stmt = pg_insert(ConfiguracionSistema).values(
            clave=clave,
            valor=valor,
            updated_at=cutoff,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[ConfiguracionSistema.clave],
            set_={
                "valor": stmt.excluded.valor,
                "updated_at": cutoff,
            },
        )
        session.execute(stmt)


def print_summary(session: Session, today: date) -> None:
    limite_120 = today - timedelta(days=120)

    total_vendedores = session.scalar(select(func.count()).select_from(Vendedor))
    total_clientes = session.scalar(select(func.count()).select_from(Cliente))
    total_facturas = session.scalar(select(func.count()).select_from(Factura))
    total_recaudos = session.scalar(select(func.count()).select_from(Recaudo))
    total_metas = session.scalar(select(func.count()).select_from(MetaVendedor))

    elegibles = session.scalar(
        select(func.count())
        .select_from(Factura)
        .where(
            Factura.estado == EstadoFactura.ACTIVA,
            Factura.fecha_emision < limite_120,
            Factura.plazo_negociado_dias.is_not(None),
            Factura.fecha_vencimiento < today,
            Factura.saldo > 0,
        )
    )
    plazo_vigente = session.scalar(
        select(func.count())
        .select_from(Factura)
        .where(
            Factura.estado == EstadoFactura.ACTIVA,
            Factura.fecha_emision < limite_120,
            Factura.fecha_vencimiento >= today,
            Factura.saldo > 0,
        )
    )
    sin_plazo = session.scalar(
        select(func.count())
        .select_from(Factura)
        .where(
            Factura.estado == EstadoFactura.ACTIVA,
            Factura.plazo_negociado_dias.is_(None),
            Factura.saldo > 0,
        )
    )
    en_disputa = session.scalar(
        select(func.count())
        .select_from(Factura)
        .where(Factura.estado == EstadoFactura.EN_DISPUTA)
    )
    acuerdo_pago = session.scalar(
        select(func.count())
        .select_from(Factura)
        .where(Factura.estado == EstadoFactura.ACUERDO_PAGO)
    )
    cobro_juridico = session.scalar(
        select(func.count())
        .select_from(Factura)
        .where(Factura.estado == EstadoFactura.COBRO_JURIDICO)
    )
    pagos_sin_aplicar = session.scalar(
        select(func.count())
        .select_from(Recaudo)
        .where(Recaudo.es_pago_sin_aplicar.is_(True))
    )
    clientes_sin_celular = session.scalar(
        select(func.count()).select_from(Cliente).where(Cliente.celular.is_(None))
    )
    clientes_no_ley_2300 = session.scalar(
        select(func.count())
        .select_from(Cliente)
        .where(Cliente.es_consumidor_ley_2300.is_(False))
    )

    print("Seed Megatex completado correctamente.")
    print(f"  Vendedores: {total_vendedores}")
    print(f"  Clientes: {total_clientes}")
    print(f"  Facturas: {total_facturas}")
    print(f"  Recaudos: {total_recaudos}")
    print(f"  Metas semanales: {total_metas}")
    print("Casos borde:")
    print(f"  Elegibles >120 dias y plazo vencido: {elegibles}")
    print(f"  >120 dias con plazo vigente (no elegibles): {plazo_vigente}")
    print(f"  Sin plazo registrado: {sin_plazo}")
    print(f"  En disputa: {en_disputa}")
    print(f"  Con acuerdo de pago: {acuerdo_pago}")
    print(f"  En cobro juridico: {cobro_juridico}")
    print(f"  Pagos sin aplicar: {pagos_sin_aplicar}")
    print(f"  Clientes sin celular: {clientes_sin_celular}")
    print(f"  Clientes no cubiertos por Ley 2300: {clientes_no_ley_2300}")


def main() -> None:
    today = date.today()
    cutoff = datetime.combine(today, time(6, 0), tzinfo=timezone.utc)

    with SessionLocal() as session:
        with session.begin():
            vendedor_ids = upsert_vendedores(session)
            cliente_ids = upsert_clientes(session, vendedor_ids, today)
            facturas = build_facturas(today, cliente_ids, vendedor_ids)
            factura_ids = upsert_facturas(session, facturas)
            recaudos = build_recaudos(
                today,
                factura_ids,
                cliente_ids,
                vendedor_ids,
            )
            upsert_recaudos(session, recaudos)
            metas = build_metas(today, vendedor_ids)
            upsert_metas(session, metas)
            upsert_control(session, cutoff, facturas)
            upsert_configuracion(session, cutoff)

    with SessionLocal() as session:
        print_summary(session, today)


if __name__ == "__main__":
    main()
