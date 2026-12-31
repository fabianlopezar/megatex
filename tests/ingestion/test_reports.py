from __future__ import annotations

import csv
import json
from datetime import datetime, timezone

from app.ingestion.connectors import CSVConnector
from app.ingestion.reports import escribir_reporte
from app.ingestion.sync_service import SyncService
from tests.ingestion.helpers import escribir_snapshot, snapshot_valido


def test_escribir_reporte_genera_json_y_csv(db_session, tmp_path):
    datos = escribir_snapshot(tmp_path / "entrada", snapshot_valido())
    service = SyncService(db_session)
    resultado = service.sincronizar(
        CSVConnector(datos),
        fecha_corte=datetime(2026, 12, 30, 6, 0, tzinfo=timezone.utc),
        dry_run=True,
    )

    ruta_json, ruta_csv = escribir_reporte(resultado, tmp_path / "reportes")

    assert ruta_json.exists()
    assert ruta_csv.exists()

    contenido = json.loads(ruta_json.read_text(encoding="utf-8"))
    assert contenido["valida"] is True
    assert contenido["total_facturas_origen"] == 2
    assert contenido["total_facturas_cargadas"] == 2
    assert len(contenido["excepciones"]) == 1
    assert contenido["excepciones"][0]["tipo"] == "factura_sin_plazo"

    with ruta_csv.open(encoding="utf-8-sig", newline="") as archivo:
        filas = list(csv.DictReader(archivo))
    assert len(filas) == 1
    assert filas[0]["entidad"] == "facturas"
    assert filas[0]["tipo"] == "factura_sin_plazo"
    assert filas[0]["severidad"] == "advertencia"
