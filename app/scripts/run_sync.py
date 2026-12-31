from __future__ import annotations

import argparse
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.db.session import SessionLocal
from app.ingestion.connectors import CSVConnector
from app.ingestion.reports import escribir_reporte
from app.ingestion.sync_service import (
    ResultadoSincronizacion,
    SyncService,
    normalizar_fecha_corte,
)
from app.ingestion.validator import ValidadorCuadre
from app.ingestion.interfaces import SeveridadExcepcion


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Sincroniza el snapshot CSV/XLSX de SIESA hacia PostgreSQL "
            "con validacion de cuadre."
        )
    )
    parser.add_argument(
        "--input-dir",
        required=True,
        help="Directorio con vendedores, clientes, facturas, recaudos y metas.",
    )
    parser.add_argument(
        "--fecha-corte",
        default=None,
        help=(
            "Fecha o fecha-hora ISO del corte. Si se omite se usa la fecha "
            "y hora UTC actual."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Carga y valida dentro de una transaccion, pero revierte todo.",
    )
    parser.add_argument(
        "--tolerancia",
        default="0.01",
        help="Tolerancia monetaria para el cuadre (por defecto 0.01).",
    )
    parser.add_argument(
        "--report-dir",
        default=None,
        help="Directorio donde exportar reporte JSON y CSV de excepciones.",
    )
    return parser


def imprimir_resultado(
    resultado: ResultadoSincronizacion,
    rutas_reporte: tuple[Path, Path] | None,
) -> None:
    errores = [
        item
        for item in resultado.excepciones
        if item.severidad == SeveridadExcepcion.ERROR
    ]
    advertencias = [
        item
        for item in resultado.excepciones
        if item.severidad == SeveridadExcepcion.ADVERTENCIA
    ]
    print("Sincronizacion Megatex")
    print(f"  Resultado: {'VALIDA' if resultado.valida else 'INVALIDA'}")
    print(f"  Dry-run: {'si' if resultado.dry_run else 'no'}")
    print(f"  Fecha de corte: {resultado.fecha_corte.isoformat()}")
    print(
        "  Facturas origen/cargadas: "
        f"{resultado.total_facturas_origen}/{resultado.total_facturas_cargadas}"
    )
    print(
        "  Saldo origen/cargado: "
        f"{resultado.saldo_total_origen}/{resultado.saldo_total_cargado}"
    )
    print(
        "  Registros cargados: "
        f"vendedores={resultado.resumen_carga.vendedores}, "
        f"clientes={resultado.resumen_carga.clientes}, "
        f"facturas={resultado.resumen_carga.facturas}, "
        f"recaudos={resultado.resumen_carga.recaudos}, "
        f"metas={resultado.resumen_carga.metas_vendedor}"
    )
    print(
        f"  Excepciones: {len(errores)} error(es), "
        f"{len(advertencias)} advertencia(s)"
    )
    for excepcion in resultado.excepciones[:10]:
        ubicacion = excepcion.codigo_registro or "-"
        fila = f" fila {excepcion.fila}" if excepcion.fila is not None else ""
        print(
            f"    [{excepcion.severidad.value}] {excepcion.entidad}/"
            f"{ubicacion}{fila}: {excepcion.mensaje}"
        )
    if len(resultado.excepciones) > 10:
        print(f"    ... y {len(resultado.excepciones) - 10} mas")
    if rutas_reporte is not None:
        print(f"  Reporte JSON: {rutas_reporte[0]}")
        print(f"  Excepciones CSV: {rutas_reporte[1]}")


def main(argv: list[str] | None = None) -> int:
    parser = construir_parser()
    args = parser.parse_args(argv)

    try:
        tolerancia = Decimal(args.tolerancia)
    except InvalidOperation:
        parser.error("--tolerancia debe ser un numero decimal")

    try:
        fecha_corte = normalizar_fecha_corte(args.fecha_corte)
    except ValueError as exc:
        parser.error(f"--fecha-corte invalida: {exc}")

    connector = CSVConnector(args.input_dir)
    validador = ValidadorCuadre(tolerancia)
    with SessionLocal() as session:
        servicio = SyncService(session, validador=validador)
        resultado = servicio.sincronizar(
            connector,
            fecha_corte=fecha_corte,
            dry_run=args.dry_run,
        )

    rutas_reporte = None
    if args.report_dir:
        rutas_reporte = escribir_reporte(resultado, args.report_dir)

    imprimir_resultado(resultado, rutas_reporte)
    return 0 if resultado.valida else 1


if __name__ == "__main__":
    raise SystemExit(main())
