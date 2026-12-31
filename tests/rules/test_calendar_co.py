from __future__ import annotations

from datetime import date, datetime, timedelta

from app.rules.calendar_co import (
    OverridesCalendario,
    TZ_COLOMBIA,
    domingo_pascua,
    es_dia_habil,
    es_festivo,
    es_horario_permitido,
    festivos_colombia,
    restar_dias_habiles,
)


def _dt(anio: int, mes: int, dia: int, hora: int, minuto: int = 0) -> datetime:
    return datetime(anio, mes, dia, hora, minuto, tzinfo=TZ_COLOMBIA)


def test_domingo_pascua_calcula_fechas_conocidas():
    assert domingo_pascua(2024) == date(2024, 3, 31)
    assert domingo_pascua(2025) == date(2025, 4, 20)
    assert domingo_pascua(2026) == date(2026, 4, 5)


def test_festivos_colombia_2026_incluye_fijos_emiliani_y_moviles():
    festivos = festivos_colombia(2026)

    assert date(2026, 1, 1) in festivos
    assert date(2026, 5, 1) in festivos
    assert date(2026, 7, 20) in festivos
    assert date(2026, 8, 7) in festivos
    assert date(2026, 12, 8) in festivos
    assert date(2026, 12, 25) in festivos

    assert date(2026, 1, 12) in festivos
    assert date(2026, 3, 23) in festivos
    assert date(2026, 5, 18) in festivos
    assert date(2026, 6, 8) in festivos
    assert date(2026, 6, 15) in festivos
    assert date(2026, 6, 29) in festivos
    assert date(2026, 8, 17) in festivos
    assert date(2026, 10, 12) in festivos
    assert date(2026, 11, 2) in festivos
    assert date(2026, 11, 16) in festivos

    assert date(2026, 4, 2) in festivos
    assert date(2026, 4, 3) in festivos


def test_horario_lunes_a_viernes_limites():
    lunes = date(2026, 12, 28)

    assert es_horario_permitido(_dt(lunes.year, lunes.month, lunes.day, 6, 59)) is False
    assert es_horario_permitido(_dt(lunes.year, lunes.month, lunes.day, 7, 0)) is True
    assert es_horario_permitido(_dt(lunes.year, lunes.month, lunes.day, 18, 59)) is True
    assert es_horario_permitido(_dt(lunes.year, lunes.month, lunes.day, 19, 0)) is False


def test_horario_sabado_limites():
    sabado = date(2026, 12, 26)

    assert es_horario_permitido(_dt(sabado.year, sabado.month, sabado.day, 7, 59)) is False
    assert es_horario_permitido(_dt(sabado.year, sabado.month, sabado.day, 8, 0)) is True
    assert es_horario_permitido(_dt(sabado.year, sabado.month, sabado.day, 14, 59)) is True
    assert es_horario_permitido(_dt(sabado.year, sabado.month, sabado.day, 15, 0)) is False


def test_domingo_y_festivo_nunca_permitidos():
    domingo = date(2026, 12, 27)
    festivo = date(2026, 12, 8)

    assert es_horario_permitido(_dt(domingo.year, domingo.month, domingo.day, 10, 0)) is False
    assert es_horario_permitido(_dt(festivo.year, festivo.month, festivo.day, 10, 0)) is False


def test_overrides_agregan_y_quitan_festivos():
    overrides = OverridesCalendario(
        agregar=frozenset({date(2026, 12, 31)}),
        quitar=frozenset({date(2026, 12, 8)}),
    )

    assert es_festivo(date(2026, 12, 31), overrides) is True
    assert es_horario_permitido(
        _dt(2026, 12, 31, 10),
        overrides,
    ) is False

    assert es_festivo(date(2026, 12, 8), overrides) is False
    assert es_dia_habil(date(2026, 12, 8), overrides) is True
    assert es_horario_permitido(
        _dt(2026, 12, 8, 10),
        overrides,
    ) is True


def test_restar_dias_habiles_respeta_festivos():
    fecha = date(2026, 12, 30)

    assert restar_dias_habiles(fecha, 1) == date(2026, 12, 29)
    assert restar_dias_habiles(fecha, 5) == date(2026, 12, 22)
    assert restar_dias_habiles(fecha, 5) == fecha - timedelta(days=8)
