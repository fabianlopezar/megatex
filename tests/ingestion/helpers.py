from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Iterable, Mapping


def escribir_csv(
    directorio: str | Path,
    nombre: str,
    filas: Iterable[Mapping[str, Any]],
    columnas: list[str] | None = None,
) -> Path:
    filas_lista = list(filas)
    if columnas is None:
        columnas = list(filas_lista[0].keys()) if filas_lista else []
    ruta = Path(directorio) / f"{nombre}.csv"
    with ruta.open("w", newline="", encoding="utf-8") as archivo:
        writer = csv.DictWriter(
            archivo,
            fieldnames=columnas,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(filas_lista)
    return ruta


def escribir_snapshot(
    directorio: str | Path,
    datos: Mapping[str, Iterable[Mapping[str, Any]]],
) -> Path:
    destino = Path(directorio)
    destino.mkdir(parents=True, exist_ok=True)
    for nombre, filas in datos.items():
        escribir_csv(destino, nombre, filas)
    return destino


def snapshot_valido() -> dict[str, list[dict[str, Any]]]:
    return {
        "vendedores": [
            {
                "codigo": "V001",
                "nombre": "Vendedor Uno",
                "celular": "3000000001",
                "email": "v001@example.com",
                "jefe_o_zona": "Zona Norte",
                "activo": True,
            }
        ],
        "clientes": [
            {
                "codigo": "C001",
                "razon_social": "Cliente Uno S.A.S.",
                "tipo_persona": "juridica",
                "contacto_cartera": "Contacto Uno",
                "celular": "3000000011",
                "email": "c001@example.com",
                "vendedor_codigo": "V001",
                "autorizacion_whatsapp": True,
                "autorizacion_email": True,
                "es_consumidor_ley_2300": True,
                "fecha_ultima_autorizacion": "2026-11-01",
            },
            {
                "codigo": "C002",
                "razon_social": "Cliente Dos Ltda",
                "tipo_persona": "juridica",
                "contacto_cartera": "Contacto Dos",
                "celular": "3000000012",
                "email": "c002@example.com",
                "vendedor_codigo": "V001",
                "autorizacion_whatsapp": False,
                "autorizacion_email": True,
                "es_consumidor_ley_2300": True,
                "fecha_ultima_autorizacion": "",
            },
        ],
        "facturas": [
            {
                "numero_factura": "F-001",
                "cliente_codigo": "C001",
                "vendedor_codigo": "V001",
                "fecha_emision": "2025-01-10",
                "plazo_negociado_dias": 30,
                "fecha_vencimiento": "",
                "valor_total": "1500000.00",
                "saldo": "900000.00",
                "notas_credito_aplicadas": "0.00",
                "estado": "activa",
            },
            {
                "numero_factura": "F-002",
                "cliente_codigo": "C002",
                "vendedor_codigo": "V001",
                "fecha_emision": "2025-02-15",
                "plazo_negociado_dias": "",
                "fecha_vencimiento": "",
                "valor_total": "500000.00",
                "saldo": "500000.00",
                "notas_credito_aplicadas": "0.00",
                "estado": "en_disputa",
            },
        ],
        "recaudos": [
            {
                "numero_recibo": "REC-001",
                "factura_numero": "F-001",
                "cliente_codigo": "C001",
                "vendedor_codigo": "V001",
                "fecha_pago": "2025-02-01",
                "fecha_aplicacion": "2025-02-02",
                "valor": "600000.00",
                "es_pago_sin_aplicar": "false",
            },
            {
                "numero_recibo": "REC-002",
                "factura_numero": "",
                "cliente_codigo": "C002",
                "vendedor_codigo": "V001",
                "fecha_pago": "2025-03-01",
                "fecha_aplicacion": "",
                "valor": "250000.00",
                "es_pago_sin_aplicar": "true",
            },
        ],
        "metas_vendedor": [
            {
                "vendedor_codigo": "V001",
                "anio": 2026,
                "mes": 12,
                "semana_iso": 52,
                "meta_recaudo": "5000000.00",
            }
        ],
    }
