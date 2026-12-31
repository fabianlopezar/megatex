from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.sync_service import normalizar_fecha_corte
from app.models import Cliente, EnvioLog
from app.models.enums import CanalEnvio, EstadoEnvio
from app.rules.calendar_co import (
    TZ_COLOMBIA,
    OverridesCalendario,
    a_hora_colombia,
    es_horario_permitido,
)
from app.rules.types import (
    ClienteContacto,
    CodigoExcepcion,
    ContactoPrevio,
    VeredictoCompliance,
)

ESTADOS_CONTACTO_DIRECTO = {
    EstadoEnvio.ENVIADO,
    EstadoEnvio.ENTREGADO,
    EstadoEnvio.LEIDO,
    EstadoEnvio.RESPONDIDO,
}

ORDEN_CANALES = (CanalEnvio.WHATSAPP, CanalEnvio.EMAIL)


def _agregar_motivo(
    motivos: list[CodigoExcepcion],
    codigo: CodigoExcepcion,
) -> None:
    if codigo not in motivos:
        motivos.append(codigo)


def _cliente_contacto(cliente: Cliente | ClienteContacto) -> ClienteContacto:
    if isinstance(cliente, ClienteContacto):
        return cliente
    return ClienteContacto.model_validate(cliente)


def cargar_contactos_previos(
    session: Session,
    cliente_ids: Sequence[int],
    fecha_corte: datetime | date | str | None = None,
) -> dict[int, list[ContactoPrevio]]:
    ids = list(cliente_ids)
    if not ids:
        return {}
    envios = session.scalars(
        select(EnvioLog)
        .where(
            EnvioLog.cliente_id.in_(ids),
            EnvioLog.estado.in_(ESTADOS_CONTACTO_DIRECTO),
        )
        .order_by(EnvioLog.id)
    ).all()

    resultado: dict[int, list[ContactoPrevio]] = defaultdict(list)
    for envio in envios:
        fecha_contacto = envio.sent_at or envio.created_at
        if fecha_contacto is None:
            fecha_contacto = datetime.combine(
                envio.fecha_corte,
                time.min,
                tzinfo=TZ_COLOMBIA,
            )
        resultado[int(envio.cliente_id)].append(
            ContactoPrevio(
                fecha=fecha_contacto,
                canal=envio.canal,
                estado=envio.estado,
                flujo=envio.flujo,
            )
        )
    return dict(resultado)


def evaluar_compliance(
    cliente: Cliente | ClienteContacto,
    fecha_corte: datetime | date | str,
    *,
    historial: Sequence[ContactoPrevio] = (),
    permitir_doble_canal_semana: bool = False,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
    canales_solicitados: Sequence[CanalEnvio] | None = None,
) -> VeredictoCompliance:
    datos = _cliente_contacto(cliente)
    fecha = normalizar_fecha_corte(fecha_corte)
    local = a_hora_colombia(fecha)
    fecha_dia = local.date()
    inicio_semana = fecha_dia - timedelta(days=fecha_dia.weekday())
    fin_semana = inicio_semana + timedelta(days=6)

    motivos: list[CodigoExcepcion] = []
    horario_ok = es_horario_permitido(fecha, overrides)
    if not horario_ok:
        _agregar_motivo(motivos, CodigoExcepcion.HORARIO_NO_PERMITIDO)

    solicitados = (
        list(dict.fromkeys(canales_solicitados))
        if canales_solicitados is not None
        else list(ORDEN_CANALES)
    )
    if not solicitados:
        _agregar_motivo(motivos, CodigoExcepcion.SIN_CANAL_DISPONIBLE)

    autorizados: list[CanalEnvio] = []
    for canal in solicitados:
        if canal == CanalEnvio.WHATSAPP:
            if not datos.autorizacion_whatsapp:
                _agregar_motivo(motivos, CodigoExcepcion.SIN_AUTORIZACION_WHATSAPP)
                continue
            if not (datos.celular or "").strip():
                _agregar_motivo(
                    motivos,
                    CodigoExcepcion.CANAL_SIN_DESTINATARIO_WHATSAPP,
                )
                continue
        elif canal == CanalEnvio.EMAIL:
            if not datos.autorizacion_email:
                _agregar_motivo(motivos, CodigoExcepcion.SIN_AUTORIZACION_EMAIL)
                continue
            if not (datos.email or "").strip():
                _agregar_motivo(
                    motivos,
                    CodigoExcepcion.CANAL_SIN_DESTINATARIO_EMAIL,
                )
                continue
        autorizados.append(canal)

    contactos_directos: list[tuple[ContactoPrevio, date]] = []
    for contacto in historial:
        if contacto.estado not in ESTADOS_CONTACTO_DIRECTO:
            continue
        fecha_contacto = a_hora_colombia(contacto.fecha).date()
        contactos_directos.append((contacto, fecha_contacto))

    contacto_hoy = [
        item for item, fecha_contacto in contactos_directos
        if fecha_contacto == fecha_dia
    ]
    if contacto_hoy:
        _agregar_motivo(motivos, CodigoExcepcion.FRECUENCIA_DIARIA)

    contactos_semana = [
        item for item, fecha_contacto in contactos_directos
        if inicio_semana <= fecha_contacto <= fin_semana
    ]
    canales_usados = {item.canal for item in contactos_semana}

    doble_canal_habilitado = (
        permitir_doble_canal_semana and not datos.es_consumidor_ley_2300
    )
    habilitados: list[CanalEnvio] = []

    if horario_ok and not contacto_hoy:
        if doble_canal_habilitado:
            habilitados = [canal for canal in ORDEN_CANALES if canal in autorizados]
        elif len(canales_usados) >= 2:
            _agregar_motivo(motivos, CodigoExcepcion.DOBLE_CANAL_SEMANA)
        elif len(canales_usados) == 1:
            canal_usado = next(iter(canales_usados))
            if canal_usado in autorizados:
                habilitados = [canal_usado]
            if any(canal != canal_usado for canal in autorizados):
                _agregar_motivo(motivos, CodigoExcepcion.DOBLE_CANAL_SEMANA)
        elif autorizados:
            habilitados = [autorizados[0]]

    if not habilitados:
        _agregar_motivo(motivos, CodigoExcepcion.SIN_CANAL_DISPONIBLE)

    return VeredictoCompliance(
        permitido=bool(habilitados),
        canales_habilitados=habilitados,
        motivos_bloqueo=motivos,
        omitir_referencia_correo=CanalEnvio.EMAIL not in habilitados,
    )
