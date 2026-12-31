from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Callable

import pandas as pd
from pydantic import ValidationError

from app.ingestion.interfaces import (
    BaseSiesaConnector,
    ClienteOrigen,
    ExcepcionIngestion,
    ExtractionResult,
    FacturaOrigen,
    MetaVendedorOrigen,
    RecaudoOrigen,
    TipoExcepcion,
    VendedorOrigen,
)
from app.models.enums import EstadoFactura, TipoPersona

CENT = Decimal("0.01")

ALIAS_COLUMNAS = {
    "codigo_vendedor": "vendedor_codigo",
    "vendedor": "vendedor_codigo",
    "cliente": "cliente_codigo",
    "codigo_cliente": "cliente_codigo",
    "factura": "factura_numero",
    "numero_factura": "numero_factura",
    "recibo": "numero_recibo",
    "plazo_dias": "plazo_negociado_dias",
    "notas_credito": "notas_credito_aplicadas",
    "saldo_actual": "saldo",
    "valor_factura": "valor_total",
    "metas": "metas_vendedor",
    "meta_vendedor": "metas_vendedor",
}

NOMBRES_ARCHIVO = {
    "vendedores": ("vendedores",),
    "clientes": ("clientes",),
    "facturas": ("facturas",),
    "recaudos": ("recaudos",),
    "metas_vendedor": ("metas_vendedor", "metas"),
}

CAMPOS_CLAVE = {
    "vendedores": "codigo",
    "clientes": "codigo",
    "facturas": "numero_factura",
    "recaudos": "numero_recibo",
}

ESTADOS_FACTURA = {
    "activa": EstadoFactura.ACTIVA,
    "en_disputa": EstadoFactura.EN_DISPUTA,
    "acuerdo_pago": EstadoFactura.ACUERDO_PAGO,
    "cobro_juridico": EstadoFactura.COBRO_JURIDICO,
    "anulada": EstadoFactura.ANULADA,
    "pagada": EstadoFactura.PAGADA,
}

TIPOS_PERSONA = {
    "natural": TipoPersona.NATURAL,
    "persona_natural": TipoPersona.NATURAL,
    "juridica": TipoPersona.JURIDICA,
    "persona_juridica": TipoPersona.JURIDICA,
}

VALORES_BOOLEANOS = {
    "true": True,
    "verdadero": True,
    "si": True,
    "s": True,
    "yes": True,
    "y": True,
    "1": True,
    "x": True,
    "false": False,
    "falso": False,
    "no": False,
    "n": False,
    "0": False,
}


class CampoInvalido(ValueError):
    def __init__(self, campo: str, mensaje: str, valor: object | None = None) -> None:
        self.campo = campo
        self.mensaje = mensaje
        self.valor = valor
        super().__init__(f"{campo}: {mensaje}")


def _normalizar_texto(value: object) -> str:
    texto = unicodedata.normalize("NFKD", str(value))
    texto = texto.encode("ascii", "ignore").decode("ascii")
    return texto.strip().lower()


def _normalizar_columna(value: object) -> str:
    texto = _normalizar_texto(value)
    texto = re.sub(r"[^a-z0-9]+", "_", texto).strip("_")
    return ALIAS_COLUMNAS.get(texto, texto)


def _es_vacio(value: object) -> bool:
    if value is None:
        return True
    try:
        if bool(pd.isna(value)):
            return True
    except (TypeError, ValueError):
        pass
    return isinstance(value, str) and not value.strip()


def _texto(
    row: dict[str, Any],
    campo: str,
    *,
    requerido: bool = False,
    max_len: int | None = None,
) -> str | None:
    value = row.get(campo)
    if _es_vacio(value):
        if requerido:
            raise CampoInvalido(campo, "es obligatorio")
        return None
    if isinstance(value, float) and value.is_integer():
        texto = str(int(value))
    elif isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        texto = str(value)
    else:
        texto = str(value).strip()
    if not texto:
        if requerido:
            raise CampoInvalido(campo, "es obligatorio")
        return None
    if max_len is not None and len(texto) > max_len:
        raise CampoInvalido(
            campo,
            f"supera la longitud maxima permitida ({max_len})",
            texto,
        )
    return texto


def _codigo(
    row: dict[str, Any],
    campo: str,
    *,
    requerido: bool = False,
    max_len: int | None = None,
) -> str | None:
    texto = _texto(row, campo, requerido=requerido, max_len=max_len)
    return None if texto is None else texto.upper()


def _decimal(
    row: dict[str, Any],
    campo: str,
    *,
    requerido: bool = False,
    default: Decimal | None = None,
) -> Decimal | None:
    value = row.get(campo)
    if _es_vacio(value):
        if requerido:
            raise CampoInvalido(campo, "es obligatorio")
        return default
    if isinstance(value, bool):
        raise CampoInvalido(campo, "debe ser numerico", value)
    if isinstance(value, Decimal):
        numero = value
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            raise CampoInvalido(campo, "debe ser numerico", value)
        numero = Decimal(str(value))
    else:
        texto = str(value).strip().replace("\u00a0", " ")
        negativo = texto.startswith("(") and texto.endswith(")")
        texto = texto.strip("()")
        texto = (
            texto.replace("$", "")
            .replace("COP", "")
            .replace("cop", "")
            .replace(" ", "")
        )
        if texto.startswith("-"):
            negativo = True
            texto = texto[1:]
        elif texto.startswith("+"):
            texto = texto[1:]
        if not texto:
            raise CampoInvalido(campo, "debe ser numerico", value)
        if "," in texto and "." in texto:
            if texto.rfind(",") > texto.rfind("."):
                texto = texto.replace(".", "").replace(",", ".")
            else:
                texto = texto.replace(",", "")
        elif "," in texto:
            if re.fullmatch(r"\d{1,3}(,\d{3})+", texto):
                texto = texto.replace(",", "")
            else:
                texto = texto.replace(",", ".")
        elif "." in texto:
            if re.fullmatch(r"\d{1,3}(\.\d{3})+", texto):
                texto = texto.replace(".", "")
        try:
            numero = Decimal(texto)
        except InvalidOperation as exc:
            raise CampoInvalido(campo, "debe ser numerico", value) from exc
        if negativo:
            numero = -numero
    return numero.quantize(CENT, rounding=ROUND_HALF_UP)


def _entero(
    row: dict[str, Any],
    campo: str,
    *,
    requerido: bool = False,
    minimo: int | None = None,
    maximo: int | None = None,
) -> int | None:
    numero = _decimal(row, campo, requerido=requerido)
    if numero is None:
        return None
    if numero != numero.to_integral_value():
        raise CampoInvalido(campo, "debe ser un numero entero", row.get(campo))
    entero = int(numero)
    if minimo is not None and entero < minimo:
        raise CampoInvalido(campo, f"debe ser mayor o igual a {minimo}", entero)
    if maximo is not None and entero > maximo:
        raise CampoInvalido(campo, f"debe ser menor o igual a {maximo}", entero)
    return entero


def _fecha(
    row: dict[str, Any],
    campo: str,
    *,
    requerido: bool = False,
) -> date | None:
    value = row.get(campo)
    if _es_vacio(value):
        if requerido:
            raise CampoInvalido(campo, "es obligatoria")
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    texto = str(value).strip()
    for formato in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%Y%m%d",
    ):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).date()
    except ValueError as exc:
        raise CampoInvalido(
            campo,
            "fecha invalida; use YYYY-MM-DD o DD/MM/YYYY",
            value,
        ) from exc


def _fecha_hora(
    row: dict[str, Any],
    campo: str,
    *,
    requerido: bool = False,
) -> datetime | None:
    value = row.get(campo)
    if _es_vacio(value):
        if requerido:
            raise CampoInvalido(campo, "es obligatoria")
        return None
    if isinstance(value, pd.Timestamp):
        fecha_hora = value.to_pydatetime()
    elif isinstance(value, datetime):
        fecha_hora = value
    elif isinstance(value, date):
        fecha_hora = datetime.combine(value, time.min)
    else:
        texto = str(value).strip()
        try:
            fecha_hora = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        except ValueError:
            fecha = _fecha(row, campo, requerido=True)
            assert fecha is not None
            fecha_hora = datetime.combine(fecha, time.min)
    if fecha_hora.tzinfo is None:
        fecha_hora = fecha_hora.replace(tzinfo=timezone.utc)
    return fecha_hora


def _booleano(
    row: dict[str, Any],
    campo: str,
    *,
    default: bool = False,
) -> bool:
    value = row.get(campo)
    if _es_vacio(value):
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if int(value) in (0, 1):
            return bool(int(value))
        raise CampoInvalido(campo, "debe ser booleano", value)
    clave = _normalizar_texto(value).replace(" ", "_")
    if clave in VALORES_BOOLEANOS:
        return VALORES_BOOLEANOS[clave]
    raise CampoInvalido(campo, "debe ser booleano (true/false, si/no)", value)


def _enumerado(
    row: dict[str, Any],
    campo: str,
    valores: dict[str, Any],
    *,
    requerido: bool = False,
) -> Any | None:
    value = row.get(campo)
    if _es_vacio(value):
        if requerido:
            raise CampoInvalido(campo, "es obligatorio")
        return None
    clave = _normalizar_texto(value)
    clave = re.sub(r"[^a-z0-9]+", "_", clave).strip("_")
    if clave not in valores:
        opciones = ", ".join(sorted(valores))
        raise CampoInvalido(campo, f"valor invalido; opciones: {opciones}", value)
    return valores[clave]


class CSVConnector(BaseSiesaConnector):
    def __init__(self, input_dir: str | Path, encoding: str = "utf-8-sig") -> None:
        self.input_dir = Path(input_dir)
        self.encoding = encoding

    def _localizar_archivo(self, entidad: str) -> tuple[Path, str | None] | None:
        if not self.input_dir.exists():
            return None
        nombres = NOMBRES_ARCHIVO[entidad]
        for nombre in nombres:
            for extension in (".csv", ".xlsx"):
                ruta = self.input_dir / f"{nombre}{extension}"
                if ruta.exists():
                    return ruta, None

        libro = self.input_dir / "siesa.xlsx"
        if libro.exists():
            try:
                with pd.ExcelFile(libro, engine="openpyxl") as archivo:
                    hojas = archivo.sheet_names
            except Exception:
                hojas = []
            for hoja in hojas:
                if _normalizar_columna(hoja) == entidad:
                    return libro, hoja
        return None

    def _leer_csv(self, ruta: Path) -> pd.DataFrame:
        ultimo_error: Exception | None = None
        codificaciones = dict.fromkeys(
            [self.encoding, "utf-8-sig", "utf-8", "latin-1"]
        )
        for codificacion in codificaciones:
            try:
                return pd.read_csv(
                    ruta,
                    dtype=object,
                    keep_default_na=False,
                    encoding=codificacion,
                    sep=None,
                    engine="python",
                )
            except UnicodeDecodeError as exc:
                ultimo_error = exc
        if ultimo_error is not None:
            raise ultimo_error
        raise ValueError(f"No fue posible leer {ruta}")

    def _normalizar_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df.columns = [_normalizar_columna(columna) for columna in df.columns]
        df = df.loc[:, ~df.columns.duplicated()]
        if df.empty:
            return df
        mascara_vacia = df.apply(
            lambda row: all(_es_vacio(value) for value in row),
            axis=1,
        )
        return df.loc[~mascara_vacia]

    def _leer_tabla(
        self,
        entidad: str,
    ) -> tuple[pd.DataFrame | None, str | None, ExcepcionIngestion | None]:
        localizado = self._localizar_archivo(entidad)
        if localizado is None:
            return None, None, None
        ruta, hoja = localizado
        try:
            if ruta.suffix.lower() == ".csv":
                df = self._leer_csv(ruta)
            else:
                df = pd.read_excel(
                    ruta,
                    sheet_name=hoja if hoja is not None else 0,
                    dtype=object,
                    keep_default_na=False,
                    engine="openpyxl",
                )
            return self._normalizar_dataframe(df), str(ruta), None
        except Exception as exc:
            return (
                None,
                str(ruta),
                ExcepcionIngestion.error(
                    entidad=entidad,
                    tipo=TipoExcepcion.ARCHIVO_INVALIDO,
                    mensaje=f"No fue posible leer el archivo {ruta.name}: {exc}",
                ),
            )

    def _codigo_registro(self, entidad: str, row: dict[str, Any]) -> str | None:
        if entidad == "metas_vendedor":
            vendedor = row.get("vendedor_codigo")
            anio = row.get("anio")
            semana = row.get("semana_iso")
            partes = [
                str(valor).strip().upper()
                for valor in (vendedor, anio, semana)
                if not _es_vacio(valor)
            ]
            return "-".join(partes) if partes else None
        campo = CAMPOS_CLAVE[entidad]
        valor = row.get(campo)
        if _es_vacio(valor):
            return None
        return str(valor).strip().upper()

    def _clave(self, entidad: str, registro: Any) -> tuple[Any, ...]:
        if entidad == "vendedores":
            return (registro.codigo,)
        if entidad == "clientes":
            return (registro.codigo,)
        if entidad == "facturas":
            return (registro.numero_factura,)
        if entidad == "recaudos":
            return (registro.numero_recibo,)
        return (
            registro.vendedor_codigo,
            registro.anio,
            registro.semana_iso,
        )

    def _parsear_vendedor(
        self,
        row: dict[str, Any],
        _fila: int,
    ) -> VendedorOrigen:
        return VendedorOrigen(
            codigo=_codigo(row, "codigo", requerido=True, max_len=20),
            nombre=_texto(row, "nombre", requerido=True, max_len=150),
            celular=_texto(row, "celular", max_len=20),
            email=_texto(row, "email", max_len=150),
            jefe_o_zona=_texto(row, "jefe_o_zona", max_len=120),
            activo=_booleano(row, "activo", default=True),
        )

    def _parsear_cliente(
        self,
        row: dict[str, Any],
        _fila: int,
    ) -> ClienteOrigen:
        return ClienteOrigen(
            codigo=_codigo(row, "codigo", requerido=True, max_len=20),
            razon_social=_texto(row, "razon_social", requerido=True, max_len=200),
            tipo_persona=_enumerado(
                row,
                "tipo_persona",
                TIPOS_PERSONA,
                requerido=True,
            ),
            contacto_cartera=_texto(row, "contacto_cartera", max_len=150),
            celular=_texto(row, "celular", max_len=20),
            email=_texto(row, "email", max_len=150),
            vendedor_codigo=_codigo(
                row,
                "vendedor_codigo",
                requerido=True,
                max_len=20,
            ),
            autorizacion_whatsapp=_booleano(
                row,
                "autorizacion_whatsapp",
                default=False,
            ),
            autorizacion_email=_booleano(
                row,
                "autorizacion_email",
                default=False,
            ),
            es_consumidor_ley_2300=_booleano(
                row,
                "es_consumidor_ley_2300",
                default=True,
            ),
            fecha_ultima_autorizacion=_fecha_hora(
                row,
                "fecha_ultima_autorizacion",
            ),
        )

    def _parsear_factura(
        self,
        row: dict[str, Any],
        _fila: int,
    ) -> FacturaOrigen:
        fecha_emision = _fecha(row, "fecha_emision", requerido=True)
        assert fecha_emision is not None
        return FacturaOrigen(
            numero_factura=_codigo(
                row,
                "numero_factura",
                requerido=True,
                max_len=40,
            ),
            cliente_codigo=_codigo(
                row,
                "cliente_codigo",
                requerido=True,
                max_len=20,
            ),
            vendedor_codigo=_codigo(row, "vendedor_codigo", max_len=20),
            fecha_emision=fecha_emision,
            plazo_negociado_dias=_entero(
                row,
                "plazo_negociado_dias",
                minimo=0,
            ),
            fecha_vencimiento=_fecha(row, "fecha_vencimiento"),
            valor_total=_decimal(row, "valor_total", requerido=True),
            saldo=_decimal(row, "saldo", requerido=True),
            notas_credito_aplicadas=_decimal(
                row,
                "notas_credito_aplicadas",
                default=Decimal("0.00"),
            ),
            estado=_enumerado(row, "estado", ESTADOS_FACTURA),
        )

    def _parsear_recaudo(
        self,
        row: dict[str, Any],
        _fila: int,
    ) -> RecaudoOrigen:
        factura_numero = _codigo(row, "factura_numero", max_len=40)
        if _es_vacio(row.get("es_pago_sin_aplicar")):
            es_pago_sin_aplicar = factura_numero is None
        else:
            es_pago_sin_aplicar = _booleano(
                row,
                "es_pago_sin_aplicar",
                default=False,
            )
        fecha_pago = _fecha(row, "fecha_pago", requerido=True)
        assert fecha_pago is not None
        return RecaudoOrigen(
            numero_recibo=_codigo(
                row,
                "numero_recibo",
                requerido=True,
                max_len=40,
            ),
            factura_numero=factura_numero,
            cliente_codigo=_codigo(
                row,
                "cliente_codigo",
                requerido=True,
                max_len=20,
            ),
            vendedor_codigo=_codigo(row, "vendedor_codigo", max_len=20),
            fecha_pago=fecha_pago,
            fecha_aplicacion=_fecha(row, "fecha_aplicacion"),
            valor=_decimal(row, "valor", requerido=True),
            es_pago_sin_aplicar=es_pago_sin_aplicar,
        )

    def _parsear_meta(
        self,
        row: dict[str, Any],
        _fila: int,
    ) -> MetaVendedorOrigen:
        return MetaVendedorOrigen(
            vendedor_codigo=_codigo(
                row,
                "vendedor_codigo",
                requerido=True,
                max_len=20,
            ),
            anio=_entero(row, "anio", requerido=True, minimo=2000),
            mes=_entero(row, "mes", requerido=True, minimo=1, maximo=12),
            semana_iso=_entero(
                row,
                "semana_iso",
                requerido=True,
                minimo=1,
                maximo=53,
            ),
            meta_recaudo=_decimal(row, "meta_recaudo", requerido=True),
        )

    def _extraer(
        self,
        entidad: str,
        parser: Callable[[dict[str, Any], int], Any],
    ) -> ExtractionResult[Any]:
        resultado: ExtractionResult[Any] = ExtractionResult(entidad=entidad)
        df, archivo, error_archivo = self._leer_tabla(entidad)
        if archivo is not None:
            resultado.archivo = archivo
        if error_archivo is not None:
            resultado.excepciones.append(error_archivo)
            return resultado
        if df is None:
            resultado.excepciones.append(
                ExcepcionIngestion.error(
                    entidad=entidad,
                    tipo=TipoExcepcion.ARCHIVO_NO_ENCONTRADO,
                    mensaje=(
                        f"No se encontro archivo CSV/XLSX para {entidad} "
                        f"en {self.input_dir}"
                    ),
                )
            )
            return resultado

        vistos: set[tuple[Any, ...]] = set()
        for indice, row in enumerate(df.to_dict(orient="records"), start=2):
            codigo_registro = self._codigo_registro(entidad, row)
            try:
                registro = parser(row, indice)
            except CampoInvalido as exc:
                resultado.excepciones.append(
                    ExcepcionIngestion.error(
                        entidad=entidad,
                        tipo=TipoExcepcion.CAMPO_INVALIDO,
                        mensaje=f"{exc.campo}: {exc.mensaje}",
                        codigo_registro=codigo_registro,
                        campo=exc.campo,
                        fila=indice,
                        valor=exc.valor,
                    )
                )
                continue
            except ValidationError as exc:
                for detalle in exc.errors():
                    campo = ".".join(
                        str(parte) for parte in detalle.get("loc", ())
                    ) or None
                    resultado.excepciones.append(
                        ExcepcionIngestion.error(
                            entidad=entidad,
                            tipo=TipoExcepcion.CAMPO_INVALIDO,
                            mensaje=detalle.get("msg", "registro invalido"),
                            codigo_registro=codigo_registro,
                            campo=campo,
                            fila=indice,
                            valor=detalle.get("input"),
                        )
                    )
                continue
            except Exception as exc:
                resultado.excepciones.append(
                    ExcepcionIngestion.error(
                        entidad=entidad,
                        tipo=TipoExcepcion.FILA_CORRUPTA,
                        mensaje=f"No fue posible interpretar la fila: {exc}",
                        codigo_registro=codigo_registro,
                        fila=indice,
                    )
                )
                continue

            clave = self._clave(entidad, registro)
            if clave in vistos:
                resultado.excepciones.append(
                    ExcepcionIngestion.error(
                        entidad=entidad,
                        tipo=TipoExcepcion.DUPLICADO_ORIGEN,
                        mensaje=f"Registro duplicado en el archivo: {clave}",
                        codigo_registro=codigo_registro,
                        fila=indice,
                    )
                )
                continue
            vistos.add(clave)
            resultado.registros.append(registro)
        return resultado

    def extract_vendedores(self) -> ExtractionResult[VendedorOrigen]:
        return self._extraer("vendedores", self._parsear_vendedor)

    def extract_clientes(self) -> ExtractionResult[ClienteOrigen]:
        return self._extraer("clientes", self._parsear_cliente)

    def extract_facturas(self) -> ExtractionResult[FacturaOrigen]:
        return self._extraer("facturas", self._parsear_factura)

    def extract_recaudos(self) -> ExtractionResult[RecaudoOrigen]:
        return self._extraer("recaudos", self._parsear_recaudo)

    def extract_metas_vendedor(self) -> ExtractionResult[MetaVendedorOrigen]:
        return self._extraer("metas_vendedor", self._parsear_meta)
