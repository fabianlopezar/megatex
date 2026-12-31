from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.ingestion.sync_service import normalizar_fecha_corte
from app.models import ConfiguracionSistema
from app.models.enums import FlujoEnvio
from app.rules.calendar_co import (
    OverridesCalendario,
    a_hora_colombia,
    cargar_overrides_configuracion,
)
from app.rules.compliance import (
    cargar_contactos_previos,
    evaluar_compliance,
)
from app.rules.eligibility import obtener_corte_valido
from app.rules.flows import (
    FRECUENCIA_DIAS_DEFECTO,
    calcular_flujo_a,
    calcular_flujo_b,
    calcular_flujo_c,
)
from app.rules.types import (
    CandidatoBloqueado,
    CodigoExcepcion,
    EstadoSimulacion,
    ExcepcionRegla,
    RecordatoriosVendedor,
    ResultadoSimulacion,
)

CLAVE_KILL_SWITCH = "kill_switch_envios"
CLAVE_FRECUENCIA = "frecuencia_cobro_120_dias"
CLAVE_DOBLE_CANAL = "permitir_doble_canal_semana"
CLAVE_RECORDATORIO_CLIENTE = "recordatorio_cliente_habilitado"

VALORES_BOOLEANOS_TRUE = {"1", "true", "si", "sí", "s", "yes", "y"}


def _config_texto(session: Session, clave: str) -> str | None:
    config = session.get(ConfiguracionSistema, clave)
    return None if config is None else (config.valor or "").strip()


def _config_bool(session: Session, clave: str, default: bool = False) -> bool:
    valor = _config_texto(session, clave)
    if valor is None or valor == "":
        return default
    return valor.lower() in VALORES_BOOLEANOS_TRUE


def _config_int(session: Session, clave: str, default: int) -> int:
    valor = _config_texto(session, clave)
    if valor is None or valor == "":
        return default
    try:
        return int(valor)
    except ValueError:
        return default


def _normalizar_flujo(flow: FlujoEnvio | str) -> FlujoEnvio:
    if isinstance(flow, FlujoEnvio):
        return flow
    texto = str(flow).strip().lower()
    try:
        return FlujoEnvio(texto)
    except ValueError as exc:
        opciones = ", ".join(item.value for item in FlujoEnvio)
        raise ValueError(f"Flujo inválido '{flow}'. Opciones: {opciones}") from exc


def _resultado_base(
    flujo: FlujoEnvio,
    fecha: datetime,
    fecha_ejecucion: datetime,
    corte_valido,
    kill_switch: bool,
    estado: EstadoSimulacion,
    mensaje: str,
) -> ResultadoSimulacion:
    return ResultadoSimulacion(
        estado=estado,
        flujo=flujo,
        fecha_corte=fecha,
        fecha_corte_co=a_hora_colombia(fecha),
        fecha_ejecucion=fecha_ejecucion,
        kill_switch=kill_switch,
        corte_valido=corte_valido,
        mensaje=mensaje,
    )


def run_simulation(
    fecha_corte: datetime | date | str | None = None,
    flow: FlujoEnvio | str = FlujoEnvio.COBRO_120,
    *,
    fecha_ejecucion: datetime | date | str | None = None,
    session: Session | None = None,
    frecuencia_dias: int | None = None,
    incluir_cliente_recordatorio: bool | None = None,
    permitir_doble_canal_semana: bool | None = None,
    overrides: OverridesCalendario | None = None,
) -> ResultadoSimulacion:
    if session is None:
        with SessionLocal() as propia:
            return run_simulation(
                fecha_corte,
                flow,
                fecha_ejecucion=fecha_ejecucion,
                session=propia,
                frecuencia_dias=frecuencia_dias,
                incluir_cliente_recordatorio=incluir_cliente_recordatorio,
                permitir_doble_canal_semana=permitir_doble_canal_semana,
                overrides=overrides,
            )

    flujo = _normalizar_flujo(flow)
    corte = obtener_corte_valido(session)
    if fecha_corte is not None:
        fecha = normalizar_fecha_corte(fecha_corte)
    elif corte is not None:
        fecha = corte.fecha_corte
    else:
        fecha = datetime.now(timezone.utc)
    fecha_eval = (
        normalizar_fecha_corte(fecha_ejecucion)
        if fecha_ejecucion is not None
        else fecha
    )

    kill_switch = _config_bool(session, CLAVE_KILL_SWITCH, False)
    if kill_switch:
        resultado = _resultado_base(
            flujo,
            fecha,
            fecha_eval,
            corte,
            True,
            EstadoSimulacion.KILL_SWITCH_ACTIVO,
            "Simulación bloqueada: kill_switch_envios está activo.",
        )
        resultado.excepciones.append(
            ExcepcionRegla(
                codigo=CodigoExcepcion.KILL_SWITCH_ACTIVO,
                entidad="configuracion",
                registro=CLAVE_KILL_SWITCH,
                mensaje=(
                    "kill_switch_envios=true; no se generan ni envían "
                    "comunicaciones."
                ),
            )
        )
        return resultado

    if corte is None:
        resultado = _resultado_base(
            flujo,
            fecha,
            fecha_eval,
            None,
            False,
            EstadoSimulacion.SIN_CORTE_VALIDO,
            "Cálculo detenido: no existe un corte válido.",
        )
        resultado.excepciones.append(
            ExcepcionRegla(
                codigo=CodigoExcepcion.CORTE_NO_VALIDO,
                entidad="corte",
                mensaje=(
                    "No existe ultimo_corte_valido respaldado por "
                    "control_sincronizacion.estado='valida'."
                ),
            )
        )
        return resultado

    overrides_efectivos = (
        overrides if overrides is not None else cargar_overrides_configuracion(session)
    )
    frecuencia = (
        frecuencia_dias
        if frecuencia_dias is not None
        else _config_int(session, CLAVE_FRECUENCIA, FRECUENCIA_DIAS_DEFECTO)
    )
    incluir_cliente = (
        incluir_cliente_recordatorio
        if incluir_cliente_recordatorio is not None
        else _config_bool(session, CLAVE_RECORDATORIO_CLIENTE, False)
    )
    permitir_doble = (
        permitir_doble_canal_semana
        if permitir_doble_canal_semana is not None
        else _config_bool(session, CLAVE_DOBLE_CANAL, False)
    )

    if flujo == FlujoEnvio.COBRO_120:
        resultado_a = calcular_flujo_a(
            session,
            fecha,
            frecuencia_dias=frecuencia,
            overrides=overrides_efectivos,
        )
        resultado = _resultado_base(
            flujo,
            resultado_a.fecha_corte,
            fecha_eval,
            corte,
            False,
            EstadoSimulacion.OK,
            resultado_a.mensaje,
        )
        resultado.excepciones.extend(resultado_a.exclusiones)
        contactos = cargar_contactos_previos(
            session,
            [item.cliente.id for item in resultado_a.candidatos],
            resultado_a.fecha_corte,
        )
        for candidato in resultado_a.candidatos:
            veredicto = evaluar_compliance(
                candidato.cliente,
                fecha_eval,
                historial=contactos.get(candidato.cliente.id, []),
                permitir_doble_canal_semana=permitir_doble,
                overrides=overrides_efectivos,
            )
            if veredicto.permitido:
                resultado.candidatos.append(candidato)
            else:
                resultado.bloqueados.append(
                    CandidatoBloqueado(
                        flujo=flujo,
                        referencia=f"cobro_120:{candidato.cliente.codigo}",
                        cliente=candidato.cliente,
                        vendedor=candidato.vendedor,
                        saldo_total=candidato.saldo_total,
                        veredicto=veredicto,
                    )
                )
        return resultado

    if flujo == FlujoEnvio.INFORME_SEMANAL:
        resultado_b = calcular_flujo_b(session, fecha)
        resultado = _resultado_base(
            flujo,
            resultado_b.fecha_corte,
            fecha_eval,
            corte,
            False,
            EstadoSimulacion.OK,
            (
                f"Flujo B: {len(resultado_b.informes)} vendedor(es), "
                f"semana ISO {resultado_b.anio_iso}-W{resultado_b.semana_iso:02d}, "
                f"corte semanal {resultado_b.corte_semanal.isoformat()}."
            ),
        )
        resultado.candidatos.extend(resultado_b.informes)
        return resultado

    resultado_c = calcular_flujo_c(
        session,
        fecha,
        incluir_cliente=incluir_cliente,
        overrides=overrides_efectivos,
    )
    resultado = _resultado_base(
        flujo,
        resultado_c.fecha_corte,
        fecha_eval,
        corte,
        False,
        EstadoSimulacion.OK,
        "Flujo C: recordatorios previos al vencimiento.",
    )
    resultado.excepciones.extend(resultado_c.exclusiones)
    if not incluir_cliente:
        resultado.candidatos.extend(resultado_c.por_vendedor)
        return resultado

    contactos = cargar_contactos_previos(
        session,
        [
            recordatorio.cliente.id
            for grupo in resultado_c.por_vendedor
            for recordatorio in grupo.recordatorios
        ],
        resultado_c.fecha_corte,
    )
    for grupo in resultado_c.por_vendedor:
        permitidos = []
        for recordatorio in grupo.recordatorios:
            veredicto = evaluar_compliance(
                recordatorio.cliente,
                fecha_eval,
                historial=contactos.get(recordatorio.cliente.id, []),
                permitir_doble_canal_semana=permitir_doble,
                overrides=overrides_efectivos,
            )
            if veredicto.permitido:
                permitidos.append(recordatorio)
            else:
                resultado.bloqueados.append(
                    CandidatoBloqueado(
                        flujo=flujo,
                        referencia=(
                            f"recordatorio_previo:{recordatorio.numero_factura}"
                        ),
                        cliente=recordatorio.cliente,
                        vendedor=recordatorio.vendedor,
                        saldo_total=recordatorio.saldo,
                        veredicto=veredicto,
                    )
                )
        if permitidos:
            resultado.candidatos.append(
                RecordatoriosVendedor(
                    vendedor=grupo.vendedor,
                    recordatorios=permitidos,
                )
            )
    return resultado
