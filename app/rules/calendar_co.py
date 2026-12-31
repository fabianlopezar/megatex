from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.models import ConfiguracionSistema

TZ_COLOMBIA = timezone(timedelta(hours=-5), name="COT")

INICIO_LUNES_VIERNES = time(7, 0)
FIN_LUNES_VIERNES = time(19, 0)
INICIO_SABADO = time(8, 0)
FIN_SABADO = time(15, 0)

CONFIG_AGREGAR_FESTIVOS = "calendario_festivos_agregar"
CONFIG_QUITAR_FESTIVOS = "calendario_festivos_quitar"


class OverridesCalendario(BaseModel):
    model_config = ConfigDict(frozen=True)

    agregar: frozenset[date] = Field(default_factory=frozenset)
    quitar: frozenset[date] = Field(default_factory=frozenset)


def _a_fecha(value: date | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def _normalizar_overrides(
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None,
) -> OverridesCalendario:
    if overrides is None:
        return OverridesCalendario()
    if isinstance(overrides, OverridesCalendario):
        return overrides
    if isinstance(overrides, Mapping):
        agregar: set[date] = set()
        quitar: set[date] = set()
        for clave, valor in overrides.items():
            fecha = _a_fecha(clave)
            if isinstance(valor, str):
                activo = valor.strip().lower() not in {
                    "",
                    "0",
                    "false",
                    "no",
                    "n",
                    "quitar",
                }
            else:
                activo = bool(valor)
            if activo:
                agregar.add(fecha)
            else:
                quitar.add(fecha)
        return OverridesCalendario(
            agregar=frozenset(agregar),
            quitar=frozenset(quitar),
        )
    raise TypeError("overrides debe ser OverridesCalendario o un mapping")


def _siguiente_lunes(fecha: date) -> date:
    if fecha.weekday() == 0:
        return fecha
    return fecha + timedelta(days=7 - fecha.weekday())


def domingo_pascua(anio: int) -> date:
    a = anio % 19
    b = anio // 100
    c = anio % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


@lru_cache(maxsize=128)
def _festivos_base(anio: int) -> frozenset[date]:
    fijos = {
        date(anio, 1, 1),
        date(anio, 5, 1),
        date(anio, 7, 20),
        date(anio, 8, 7),
        date(anio, 12, 8),
        date(anio, 12, 25),
    }
    ley_emiliani = {
        _siguiente_lunes(date(anio, mes, dia))
        for mes, dia in (
            (1, 6),
            (3, 19),
            (6, 29),
            (8, 15),
            (10, 12),
            (11, 1),
            (11, 11),
        )
    }
    pascua = domingo_pascua(anio)
    moviles = {
        pascua - timedelta(days=3),
        pascua - timedelta(days=2),
        pascua + timedelta(days=43),
        pascua + timedelta(days=64),
        pascua + timedelta(days=71),
    }
    return frozenset(fijos | ley_emiliani | moviles)


def festivos_colombia(
    anio: int,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> set[date]:
    datos = _normalizar_overrides(overrides)
    festivos = set(_festivos_base(anio))
    festivos.update(
        fecha for fecha in datos.agregar if fecha.year == anio
    )
    festivos.difference_update(
        fecha for fecha in datos.quitar if fecha.year == anio
    )
    return festivos


def es_festivo(
    fecha: date,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> bool:
    return fecha in festivos_colombia(fecha.year, overrides)


def es_dia_habil(
    fecha: date,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> bool:
    return fecha.weekday() < 5 and not es_festivo(fecha, overrides)


def a_hora_colombia(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=TZ_COLOMBIA)
    return dt.astimezone(TZ_COLOMBIA)


def es_horario_permitido(
    dt_co: datetime,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> bool:
    """Ley 2300 art. 3.

    La ventana es semiabierta: incluye la hora de inicio y excluye la hora
    de cierre. El sábado termina a las 3:00 p. m. y los domingos/festivos
    nunca son permitidos.
    """

    local = a_hora_colombia(dt_co)
    fecha = local.date()
    if fecha.weekday() == 6 or es_festivo(fecha, overrides):
        return False
    hora = local.timetz().replace(tzinfo=None)
    if fecha.weekday() == 5:
        return INICIO_SABADO <= hora < FIN_SABADO
    return INICIO_LUNES_VIERNES <= hora < FIN_LUNES_VIERNES


def restar_dias_habiles(
    fecha: date,
    dias: int,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> date:
    if dias < 0:
        raise ValueError("dias debe ser mayor o igual a 0")
    resultado = fecha
    pendientes = dias
    while pendientes > 0:
        resultado -= timedelta(days=1)
        if es_dia_habil(resultado, overrides):
            pendientes -= 1
    return resultado


def sumar_dias_habiles(
    fecha: date,
    dias: int,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> date:
    if dias < 0:
        raise ValueError("dias debe ser mayor o igual a 0")
    resultado = fecha
    pendientes = dias
    while pendientes > 0:
        resultado += timedelta(days=1)
        if es_dia_habil(resultado, overrides):
            pendientes -= 1
    return resultado


def _parsear_fechas_config(valor: str | None) -> frozenset[date]:
    if not valor:
        return frozenset()
    fechas: set[date] = set()
    for parte in valor.replace(";", ",").split(","):
        texto = parte.strip()
        if texto:
            fechas.add(date.fromisoformat(texto))
    return frozenset(fechas)


def cargar_overrides_configuracion(session: Session) -> OverridesCalendario:
    agregar = session.get(ConfiguracionSistema, CONFIG_AGREGAR_FESTIVOS)
    quitar = session.get(ConfiguracionSistema, CONFIG_QUITAR_FESTIVOS)
    return OverridesCalendario(
        agregar=_parsear_fechas_config(agregar.valor if agregar else None),
        quitar=_parsear_fechas_config(quitar.valor if quitar else None),
    )


def siguiente_dia_habil(
    fecha: date,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> date:
    return sumar_dias_habiles(fecha, 1, overrides)


def dia_habil_anterior(
    fecha: date,
    overrides: OverridesCalendario | Mapping[date | str, bool | str] | None = None,
) -> date:
    return restar_dias_habiles(fecha, 1, overrides)
