from __future__ import annotations

import enum

from sqlalchemy import Enum as SAEnum


class TipoPersona(str, enum.Enum):
    NATURAL = "natural"
    JURIDICA = "juridica"


class EstadoFactura(str, enum.Enum):
    ACTIVA = "activa"
    EN_DISPUTA = "en_disputa"
    ACUERDO_PAGO = "acuerdo_pago"
    COBRO_JURIDICO = "cobro_juridico"
    ANULADA = "anulada"
    PAGADA = "pagada"


class FlujoEnvio(str, enum.Enum):
    COBRO_120 = "cobro_120"
    INFORME_SEMANAL = "informe_semanal"
    RECORDATORIO_PREVIO = "recordatorio_previo"


class CanalEnvio(str, enum.Enum):
    WHATSAPP = "whatsapp"
    EMAIL = "email"


class EstadoEnvio(str, enum.Enum):
    PENDIENTE = "pendiente"
    APROBADO = "aprobado"
    ENVIADO = "enviado"
    ENTREGADO = "entregado"
    LEIDO = "leido"
    FALLIDO = "fallido"
    RESPONDIDO = "respondido"
    BLOQUEADO = "bloqueado"


class EstadoControl(str, enum.Enum):
    VALIDA = "valida"
    INVALIDA = "invalida"
    EN_PROCESO = "en_proceso"


def enum_type(enum_cls: type[enum.Enum], name: str) -> SAEnum:
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=True,
        create_constraint=False,
        validate_strings=True,
        values_callable=lambda cls: [member.value for member in cls],
    )
