from __future__ import annotations

from app.ingestion.interfaces import (
    BaseSiesaConnector,
    ClienteOrigen,
    ExtractionResult,
    FacturaOrigen,
    MetaVendedorOrigen,
    RecaudoOrigen,
    VendedorOrigen,
)


class SiesaApiStubConnector(BaseSiesaConnector):
    def __init__(
        self,
        base_url: str | None = None,
        timeout: int = 30,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout

    def _no_implementado(self) -> None:
        raise NotImplementedError(
            "El conector de la API SIESA es un stub del Modulo 2; "
            "la integracion real se implementa en una etapa posterior."
        )

    def extract_vendedores(self) -> ExtractionResult[VendedorOrigen]:
        self._no_implementado()
        raise AssertionError("inalcanzable")

    def extract_clientes(self) -> ExtractionResult[ClienteOrigen]:
        self._no_implementado()
        raise AssertionError("inalcanzable")

    def extract_facturas(self) -> ExtractionResult[FacturaOrigen]:
        self._no_implementado()
        raise AssertionError("inalcanzable")

    def extract_recaudos(self) -> ExtractionResult[RecaudoOrigen]:
        self._no_implementado()
        raise AssertionError("inalcanzable")

    def extract_metas_vendedor(self) -> ExtractionResult[MetaVendedorOrigen]:
        self._no_implementado()
        raise AssertionError("inalcanzable")
