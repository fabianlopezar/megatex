from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import ControlSincronizacion, Factura
from app.scripts import run_sync
from tests.ingestion.helpers import escribir_snapshot, snapshot_valido


def _contar(session, modelo) -> int:
    return session.scalar(select(func.count()).select_from(modelo)) or 0


def test_cli_dry_run_con_reporte(monkeypatch, db_session, test_engine, tmp_path, capsys):
    entrada = escribir_snapshot(tmp_path / "entrada", snapshot_valido())
    reportes = tmp_path / "reportes"
    session_factory = sessionmaker(
        bind=test_engine,
        autoflush=False,
        expire_on_commit=False,
    )
    monkeypatch.setattr(run_sync, "SessionLocal", session_factory)

    codigo = run_sync.main(
        [
            "--input-dir",
            str(entrada),
            "--dry-run",
            "--fecha-corte",
            "2026-12-30",
            "--report-dir",
            str(reportes),
        ]
    )

    salida = capsys.readouterr().out
    assert codigo == 0
    assert "Resultado: VALIDA" in salida
    assert "Dry-run: si" in salida
    assert list(reportes.glob("*.json"))
    assert list(reportes.glob("*_excepciones.csv"))
    assert _contar(db_session, Factura) == 0
    assert _contar(db_session, ControlSincronizacion) == 0


def test_cli_retorna_uno_si_snapshot_invalido(
    monkeypatch,
    db_session,
    test_engine,
    tmp_path,
    capsys,
):
    session_factory = sessionmaker(
        bind=test_engine,
        autoflush=False,
        expire_on_commit=False,
    )
    monkeypatch.setattr(run_sync, "SessionLocal", session_factory)

    codigo = run_sync.main(
        [
            "--input-dir",
            str(tmp_path / "vacio"),
            "--dry-run",
        ]
    )

    salida = capsys.readouterr().out
    assert codigo == 1
    assert "Resultado: INVALIDA" in salida
