from __future__ import annotations

from datetime import datetime, timezone

from app.models.enums import CanalEnvio, EstadoEnvio, FlujoEnvio
from app.rules.calendar_co import TZ_COLOMBIA
from app.rules.compliance import evaluar_compliance
from app.rules.types import ClienteContacto, CodigoExcepcion, ContactoPrevio

EVAL = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)


def _cliente(
    *,
    whatsapp: bool = True,
    email: bool = True,
    ley_2300: bool = True,
    celular: str | None = "3000000011",
    correo: str | None = "cliente@example.com",
) -> ClienteContacto:
    return ClienteContacto(
        id=1,
        codigo="C001",
        razon_social="Cliente Prueba",
        celular=celular,
        email=correo,
        autorizacion_whatsapp=whatsapp,
        autorizacion_email=email,
        es_consumidor_ley_2300=ley_2300,
    )


def _contacto(
    fecha: datetime,
    canal: CanalEnvio,
    estado: EstadoEnvio = EstadoEnvio.ENVIADO,
) -> ContactoPrevio:
    return ContactoPrevio(
        fecha=fecha,
        canal=canal,
        estado=estado,
        flujo=FlujoEnvio.COBRO_120,
    )


def test_sin_autorizacion_bloquea_todos_los_canales():
    veredicto = evaluar_compliance(
        _cliente(whatsapp=False, email=False),
        EVAL,
    )

    assert veredicto.permitido is False
    assert veredicto.canales_habilitados == []
    assert veredicto.omitir_referencia_correo is True
    assert CodigoExcepcion.SIN_AUTORIZACION_WHATSAPP in veredicto.motivos_bloqueo
    assert CodigoExcepcion.SIN_AUTORIZACION_EMAIL in veredicto.motivos_bloqueo
    assert CodigoExcepcion.SIN_CANAL_DISPONIBLE in veredicto.motivos_bloqueo


def test_solo_email_habilitado_omite_referencia_solo_si_no_hay_email():
    veredicto = evaluar_compliance(
        _cliente(whatsapp=False, email=True),
        EVAL,
    )

    assert veredicto.permitido is True
    assert veredicto.canales_habilitados == [CanalEnvio.EMAIL]
    assert veredicto.omitir_referencia_correo is False
    assert CodigoExcepcion.SIN_AUTORIZACION_WHATSAPP in veredicto.motivos_bloqueo


def test_por_defecto_solo_un_canal_por_semana():
    veredicto = evaluar_compliance(_cliente(), EVAL)

    assert veredicto.permitido is True
    assert veredicto.canales_habilitados == [CanalEnvio.WHATSAPP]
    assert veredicto.omitir_referencia_correo is True


def test_doble_canal_solo_con_parametro_y_no_consumidor_ley_2300():
    no_consumidor = evaluar_compliance(
        _cliente(ley_2300=False),
        EVAL,
        permitir_doble_canal_semana=True,
    )
    assert no_consumidor.permitido is True
    assert no_consumidor.canales_habilitados == [
        CanalEnvio.WHATSAPP,
        CanalEnvio.EMAIL,
    ]

    consumidor = evaluar_compliance(
        _cliente(ley_2300=True),
        EVAL,
        permitir_doble_canal_semana=True,
    )
    assert consumidor.permitido is True
    assert consumidor.canales_habilitados == [CanalEnvio.WHATSAPP]

    sin_parametro = evaluar_compliance(
        _cliente(ley_2300=False),
        EVAL,
        permitir_doble_canal_semana=False,
    )
    assert sin_parametro.canales_habilitados == [CanalEnvio.WHATSAPP]


def test_frecuencia_diaria_bloquea_si_ya_hubo_contacto_directo_hoy():
    historial = [
        _contacto(
            datetime(2026, 12, 30, 9, 0, tzinfo=TZ_COLOMBIA),
            CanalEnvio.WHATSAPP,
        )
    ]

    veredicto = evaluar_compliance(_cliente(), EVAL, historial=historial)

    assert veredicto.permitido is False
    assert veredicto.canales_habilitados == []
    assert CodigoExcepcion.FRECUENCIA_DIARIA in veredicto.motivos_bloqueo


def test_estado_no_directo_no_cuenta_como_contacto():
    historial = [
        _contacto(
            datetime(2026, 12, 30, 9, 0, tzinfo=TZ_COLOMBIA),
            CanalEnvio.WHATSAPP,
            EstadoEnvio.PENDIENTE,
        )
    ]

    veredicto = evaluar_compliance(_cliente(), EVAL, historial=historial)

    assert veredicto.permitido is True
    assert veredicto.canales_habilitados == [CanalEnvio.WHATSAPP]


def test_un_canal_usado_en_la_semana_bloquea_el_otro():
    historial = [
        _contacto(
            datetime(2026, 12, 28, 10, 0, tzinfo=TZ_COLOMBIA),
            CanalEnvio.WHATSAPP,
        )
    ]

    veredicto = evaluar_compliance(_cliente(), EVAL, historial=historial)

    assert veredicto.permitido is True
    assert veredicto.canales_habilitados == [CanalEnvio.WHATSAPP]
    assert CodigoExcepcion.DOBLE_CANAL_SEMANA in veredicto.motivos_bloqueo


def test_dos_canales_usados_en_la_semana_bloquean_nuevo_contacto():
    historial = [
        _contacto(
            datetime(2026, 12, 28, 10, 0, tzinfo=TZ_COLOMBIA),
            CanalEnvio.WHATSAPP,
        ),
        _contacto(
            datetime(2026, 12, 29, 10, 0, tzinfo=TZ_COLOMBIA),
            CanalEnvio.EMAIL,
        ),
    ]

    veredicto = evaluar_compliance(_cliente(), EVAL, historial=historial)

    assert veredicto.permitido is False
    assert CodigoExcepcion.DOBLE_CANAL_SEMANA in veredicto.motivos_bloqueo


def test_horario_no_permitido_bloquea():
    domingo = datetime(2026, 12, 27, 10, 0, tzinfo=TZ_COLOMBIA)

    veredicto = evaluar_compliance(_cliente(), domingo)

    assert veredicto.permitido is False
    assert veredicto.canales_habilitados == []
    assert CodigoExcepcion.HORARIO_NO_PERMITIDO in veredicto.motivos_bloqueo


def test_canal_sin_destinatario_no_se_habilita():
    veredicto = evaluar_compliance(
        _cliente(celular=None, email=True),
        EVAL,
    )

    assert veredicto.permitido is True
    assert veredicto.canales_habilitados == [CanalEnvio.EMAIL]
    assert CodigoExcepcion.CANAL_SIN_DESTINATARIO_WHATSAPP in veredicto.motivos_bloqueo
