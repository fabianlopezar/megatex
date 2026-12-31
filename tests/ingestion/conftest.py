from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

from app.core.config import settings

ROOT = Path(__file__).resolve().parents[2]


def _url_pruebas() -> URL:
    valor = os.getenv("TEST_DATABASE_URL")
    if valor:
        return make_url(valor)
    return make_url(settings.database_url).set(database="megatex_test")


def _url_str(url: URL) -> str:
    return url.render_as_string(hide_password=False)


def _crear_base_si_no_existe(url: URL) -> None:
    if not url.database:
        raise ValueError("La URL de pruebas no define una base de datos")
    admin_url = url.set(database="postgres")
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            existe = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :nombre"),
                {"nombre": url.database},
            ).scalar()
            if not existe:
                connection.exec_driver_sql(
                    f'CREATE DATABASE "{url.database}"'
                )
    finally:
        engine.dispose()


def _migrar(url: URL) -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("prepend_sys_path", str(ROOT))
    config.attributes["sqlalchemy_url"] = _url_str(url)
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def test_engine():
    url = _url_pruebas()
    _crear_base_si_no_existe(url)
    _migrar(url)
    engine = create_engine(_url_str(url), pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(test_engine):
    with test_engine.begin() as connection:
        connection.exec_driver_sql(
            "TRUNCATE TABLE "
            "envios_log, recaudos, metas_vendedor, facturas, clientes, "
            "vendedores, control_sincronizacion, configuracion_sistema "
            "RESTART IDENTITY CASCADE"
        )
    session = Session(
        bind=test_engine,
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.rollback()
        session.close()
