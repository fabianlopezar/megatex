from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from app.ingestion.sync_service import ResultadoSincronizacion

CAMPOS_EXCEPCIONES = [
    "entidad",
    "fila",
    "codigo_registro",
    "campo",
    "tipo",
    "severidad",
    "mensaje",
    "valor",
]


def serializar_reporte(resultado: ResultadoSincronizacion) -> dict[str, object]:
    return resultado.model_dump(mode="json")


def escribir_reporte(
    resultado: ResultadoSincronizacion,
    report_dir: str | Path,
    prefijo: str = "sync",
) -> tuple[Path, Path]:
    destino = Path(report_dir)
    destino.mkdir(parents=True, exist_ok=True)
    marca = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    base = f"{prefijo}_{marca}"
    ruta_json = destino / f"{base}.json"
    ruta_csv = destino / f"{base}_excepciones.csv"

    ruta_json.write_text(
        json.dumps(
            serializar_reporte(resultado),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    with ruta_csv.open("w", newline="", encoding="utf-8-sig") as archivo:
        writer = csv.DictWriter(archivo, fieldnames=CAMPOS_EXCEPCIONES)
        writer.writeheader()
        for excepcion in resultado.excepciones:
            writer.writerow(
                {
                    "entidad": excepcion.entidad,
                    "fila": excepcion.fila if excepcion.fila is not None else "",
                    "codigo_registro": excepcion.codigo_registro or "",
                    "campo": excepcion.campo or "",
                    "tipo": excepcion.tipo.value,
                    "severidad": excepcion.severidad.value,
                    "mensaje": excepcion.mensaje,
                    "valor": excepcion.valor or "",
                }
            )
    return ruta_json, ruta_csv
