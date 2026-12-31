from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.ingestion.interfaces import (
    BaseSiesaConnector,
    ExcepcionIngestion,
    ExtraccionCompleta,
    SeveridadExcepcion,
    TipoExcepcion,
)
from app.ingestion.validator import (
    DiferenciaCuadre,
    ResultadoValidacion,
    ValidadorCuadre,
)
from app.models import (
    Cliente,
    ConfiguracionSistema,
    ControlSincronizacion,
    EstadoControl,
    EstadoFactura,
    Factura,
    MetaVendedor,
    Recaudo,
    Vendedor,
)

CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def normalizar_fecha_corte(
    value: datetime | date | str | None,
) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        fecha_hora = value
    elif isinstance(value, date):
        fecha_hora = datetime.combine(value, time(6, 0))
    else:
        texto = str(value).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
            fecha_hora = datetime.combine(date.fromisoformat(texto), time(6, 0))
        else:
            try:
                fecha_hora = datetime.fromisoformat(texto.replace("Z", "+00:00"))
            except ValueError:
                fecha_hora = datetime.combine(
                    date.fromisoformat(texto),
                    time(6, 0),
                )
    if fecha_hora.tzinfo is None:
        fecha_hora = fecha_hora.replace(tzinfo=timezone.utc)
    return fecha_hora


class ResumenCarga(BaseModel):
    vendedores: int = 0
    clientes: int = 0
    facturas: int = 0
    recaudos: int = 0
    metas_vendedor: int = 0

    @property
    def total(self) -> int:
        return (
            self.vendedores
            + self.clientes
            + self.facturas
            + self.recaudos
            + self.metas_vendedor
        )


class ResultadoSincronizacion(BaseModel):
    fecha_corte: datetime
    estado: EstadoControl
    valida: bool
    cuadra: bool
    dry_run: bool
    control_id: int | None = None
    total_facturas_origen: int = 0
    saldo_total_origen: Decimal = Decimal("0.00")
    total_facturas_cargadas: int = 0
    saldo_total_cargado: Decimal = Decimal("0.00")
    diferencias: list[DiferenciaCuadre] = Field(default_factory=list)
    excepciones: list[ExcepcionIngestion] = Field(default_factory=list)
    resumen_carga: ResumenCarga = Field(default_factory=ResumenCarga)
    mensaje: str


class SyncService:
    def __init__(
        self,
        session: Session,
        validador: ValidadorCuadre | None = None,
    ) -> None:
        self.session = session
        self.validador = validador or ValidadorCuadre()

    def sincronizar(
        self,
        connector: BaseSiesaConnector,
        fecha_corte: datetime | date | str | None = None,
        dry_run: bool = False,
    ) -> ResultadoSincronizacion:
        fecha = normalizar_fecha_corte(fecha_corte)
        try:
            extraccion = connector.extract_all()
        except Exception as exc:
            extraccion = ExtraccionCompleta(
                excepciones=[
                    ExcepcionIngestion.error(
                        entidad="extraccion",
                        tipo=TipoExcepcion.ERROR_CARGA,
                        mensaje=f"Error critico extrayendo datos: {exc}",
                    )
                ]
            )
            return self._resultado_por_error(extraccion, fecha, dry_run, exc)

        if dry_run:
            return self._ejecutar_dry_run(extraccion, fecha)

        self.session.rollback()
        try:
            self.session.begin()
            resumen = self._cargar(extraccion)
            self.session.flush()
            validacion = self.validador.validar(extraccion, self.session)
            if not validacion.valido:
                self.session.rollback()
                control_id = self._registrar_control_invalido(validacion, fecha)
                return self._resultado(
                    validacion=validacion,
                    resumen=resumen,
                    fecha=fecha,
                    control_id=control_id,
                    dry_run=False,
                )

            control_id = self._registrar_control_valido(validacion, fecha)
            self._actualizar_ultimo_corte(fecha)
            self.session.commit()
            return self._resultado(
                validacion=validacion,
                resumen=resumen,
                fecha=fecha,
                control_id=control_id,
                dry_run=False,
            )
        except Exception as exc:
            self.session.rollback()
            return self._resultado_por_error(
                extraccion,
                fecha,
                dry_run,
                exc,
            )

    def _ejecutar_dry_run(
        self,
        extraccion: ExtraccionCompleta,
        fecha: datetime,
    ) -> ResultadoSincronizacion:
        self.session.rollback()
        try:
            self.session.begin()
            resumen = self._cargar(extraccion)
            self.session.flush()
            validacion = self.validador.validar(extraccion, self.session)
            self.session.rollback()
            return self._resultado(
                validacion=validacion,
                resumen=resumen,
                fecha=fecha,
                control_id=None,
                dry_run=True,
            )
        except Exception as exc:
            self.session.rollback()
            validacion = self._validacion_por_error(extraccion, exc)
            return self._resultado(
                validacion=validacion,
                resumen=ResumenCarga(),
                fecha=fecha,
                control_id=None,
                dry_run=True,
            )

    def _resultado_por_error(
        self,
        extraccion: ExtraccionCompleta,
        fecha: datetime,
        dry_run: bool,
        exc: Exception,
    ) -> ResultadoSincronizacion:
        self.session.rollback()
        validacion = self._validacion_por_error(extraccion, exc)
        control_id: int | None = None
        if not dry_run:
            try:
                control_id = self._registrar_control_invalido(validacion, fecha)
            except Exception:
                self.session.rollback()
                control_id = None
        return self._resultado(
            validacion=validacion,
            resumen=ResumenCarga(),
            fecha=fecha,
            control_id=control_id,
            dry_run=dry_run,
        )

    def _validacion_por_error(
        self,
        extraccion: ExtraccionCompleta,
        exc: Exception,
    ) -> ResultadoValidacion:
        errores = [
            item
            for item in extraccion.excepciones
            if item.severidad == SeveridadExcepcion.ERROR
        ]
        errores.append(
            ExcepcionIngestion.error(
                entidad="carga",
                tipo=TipoExcepcion.ERROR_CARGA,
                mensaje=f"Error critico durante la carga: {exc}",
            )
        )
        advertencias = [
            item
            for item in extraccion.excepciones
            if item.severidad == SeveridadExcepcion.ADVERTENCIA
        ]
        total_origen = len(extraccion.facturas)
        saldo_origen = _money(
            sum(
                (factura.saldo for factura in extraccion.facturas),
                Decimal("0.00"),
            )
        )
        diferencia = DiferenciaCuadre(
            concepto="error_carga",
            origen=saldo_origen,
            cargado=Decimal("0.00"),
            diferencia=saldo_origen,
            tolerancia=self.validador.tolerancia,
            mensaje=str(exc),
        )
        return ResultadoValidacion(
            cuadra=False,
            valido=False,
            total_facturas_origen=total_origen,
            saldo_total_origen=saldo_origen,
            total_facturas_cargadas=0,
            saldo_total_cargado=Decimal("0.00"),
            tolerancia=self.validador.tolerancia,
            diferencias=[diferencia],
            errores=errores,
            advertencias=advertencias,
        )

    def _resultado(
        self,
        *,
        validacion: ResultadoValidacion,
        resumen: ResumenCarga,
        fecha: datetime,
        control_id: int | None,
        dry_run: bool,
    ) -> ResultadoSincronizacion:
        valida = validacion.valido
        if valida:
            mensaje = (
                "Sincronizacion valida"
                if not dry_run
                else "Simulacion valida; no se persistieron cambios"
            )
        else:
            mensaje = (
                "Sincronizacion invalida; se revirtieron los cambios de negocio"
                if not dry_run
                else "Simulacion invalida; no se persistieron cambios"
            )
        return ResultadoSincronizacion(
            fecha_corte=fecha,
            estado=EstadoControl.VALIDA if valida else EstadoControl.INVALIDA,
            valida=valida,
            cuadra=valida,
            dry_run=dry_run,
            control_id=control_id,
            total_facturas_origen=validacion.total_facturas_origen,
            saldo_total_origen=validacion.saldo_total_origen,
            total_facturas_cargadas=validacion.total_facturas_cargadas,
            saldo_total_cargado=validacion.saldo_total_cargado,
            diferencias=validacion.diferencias,
            excepciones=validacion.excepciones,
            resumen_carga=resumen,
            mensaje=mensaje,
        )

    def _cargar(self, extraccion: ExtraccionCompleta) -> ResumenCarga:
        vendedor_ids = self._upsert_vendedores(extraccion)
        cliente_ids, clientes_por_codigo = self._upsert_clientes(
            extraccion,
            vendedor_ids,
        )
        factura_ids, facturas_por_numero = self._upsert_facturas(
            extraccion,
            vendedor_ids,
            cliente_ids,
            clientes_por_codigo,
        )
        recaudos = self._upsert_recaudos(
            extraccion,
            vendedor_ids,
            cliente_ids,
            clientes_por_codigo,
            factura_ids,
            facturas_por_numero,
        )
        metas = self._upsert_metas(extraccion, vendedor_ids)
        return ResumenCarga(
            vendedores=len(extraccion.vendedores),
            clientes=len(extraccion.clientes),
            facturas=len(extraccion.facturas),
            recaudos=recaudos,
            metas_vendedor=metas,
        )

    def _upsert_vendedores(
        self,
        extraccion: ExtraccionCompleta,
    ) -> dict[str, int]:
        if not extraccion.vendedores:
            return {}
        rows = [
            {
                "codigo": vendedor.codigo,
                "nombre": vendedor.nombre,
                "celular": vendedor.celular,
                "email": vendedor.email,
                "jefe_o_zona": vendedor.jefe_o_zona,
                "activo": vendedor.activo,
            }
            for vendedor in extraccion.vendedores
        ]
        stmt = pg_insert(Vendedor).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Vendedor.codigo],
            set_={
                columna: stmt.excluded[columna]
                for columna in (
                    "nombre",
                    "celular",
                    "email",
                    "jefe_o_zona",
                    "activo",
                )
            },
        ).returning(Vendedor.codigo, Vendedor.id)
        return {
            codigo: id_
            for codigo, id_ in self.session.execute(stmt).all()
        }

    def _upsert_clientes(
        self,
        extraccion: ExtraccionCompleta,
        vendedor_ids: dict[str, int],
    ) -> tuple[dict[str, int], dict[str, object]]:
        if not extraccion.clientes:
            return {}, {}
        rows = []
        for cliente in extraccion.clientes:
            vendedor_id = vendedor_ids.get(cliente.vendedor_codigo)
            if vendedor_id is None:
                raise ValueError(
                    "Vendedor inexistente para cliente "
                    f"{cliente.codigo}: {cliente.vendedor_codigo}"
                )
            rows.append(
                {
                    "codigo": cliente.codigo,
                    "razon_social": cliente.razon_social,
                    "tipo_persona": cliente.tipo_persona,
                    "contacto_cartera": cliente.contacto_cartera,
                    "celular": cliente.celular,
                    "email": cliente.email,
                    "vendedor_id": vendedor_id,
                    "autorizacion_whatsapp": cliente.autorizacion_whatsapp,
                    "autorizacion_email": cliente.autorizacion_email,
                    "es_consumidor_ley_2300": cliente.es_consumidor_ley_2300,
                    "fecha_ultima_autorizacion": cliente.fecha_ultima_autorizacion,
                }
            )
        stmt = pg_insert(Cliente).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Cliente.codigo],
            set_={
                columna: stmt.excluded[columna]
                for columna in (
                    "razon_social",
                    "tipo_persona",
                    "contacto_cartera",
                    "celular",
                    "email",
                    "vendedor_id",
                    "autorizacion_whatsapp",
                    "autorizacion_email",
                    "es_consumidor_ley_2300",
                    "fecha_ultima_autorizacion",
                )
            },
        ).returning(Cliente.codigo, Cliente.id)
        ids = {
            codigo: id_
            for codigo, id_ in self.session.execute(stmt).all()
        }
        por_codigo = {cliente.codigo: cliente for cliente in extraccion.clientes}
        return ids, por_codigo

    def _upsert_facturas(
        self,
        extraccion: ExtraccionCompleta,
        vendedor_ids: dict[str, int],
        cliente_ids: dict[str, int],
        clientes_por_codigo: dict[str, object],
    ) -> tuple[dict[str, int], dict[str, object]]:
        if not extraccion.facturas:
            return {}, {}
        numeros = [factura.numero_factura for factura in extraccion.facturas]
        existentes = self.session.execute(
            select(Factura.numero_factura, Factura.estado).where(
                Factura.numero_factura.in_(numeros)
            )
        ).all()
        estado_existente = {
            numero: estado for numero, estado in existentes
        }

        rows = []
        for factura in extraccion.facturas:
            cliente_id = cliente_ids.get(factura.cliente_codigo)
            if cliente_id is None:
                raise ValueError(
                    "Cliente inexistente para factura "
                    f"{factura.numero_factura}: {factura.cliente_codigo}"
                )
            cliente = clientes_por_codigo[factura.cliente_codigo]
            vendedor_codigo = (
                factura.vendedor_codigo
                or getattr(cliente, "vendedor_codigo", None)
            )
            vendedor_id = vendedor_ids.get(vendedor_codigo or "")
            if vendedor_id is None:
                raise ValueError(
                    "Vendedor inexistente para factura "
                    f"{factura.numero_factura}: {vendedor_codigo}"
                )
            estado = factura.estado
            if estado is None:
                estado = estado_existente.get(
                    factura.numero_factura,
                    EstadoFactura.ACTIVA,
                )
            rows.append(
                {
                    "numero_factura": factura.numero_factura,
                    "cliente_id": cliente_id,
                    "vendedor_id": vendedor_id,
                    "fecha_emision": factura.fecha_emision,
                    "plazo_negociado_dias": factura.plazo_negociado_dias,
                    "fecha_vencimiento": factura.fecha_vencimiento,
                    "valor_total": factura.valor_total,
                    "saldo": factura.saldo,
                    "notas_credito_aplicadas": factura.notas_credito_aplicadas,
                    "estado": estado,
                }
            )
        stmt = pg_insert(Factura).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Factura.numero_factura],
            set_={
                columna: stmt.excluded[columna]
                for columna in (
                    "cliente_id",
                    "vendedor_id",
                    "fecha_emision",
                    "plazo_negociado_dias",
                    "fecha_vencimiento",
                    "valor_total",
                    "saldo",
                    "notas_credito_aplicadas",
                    "estado",
                )
            },
        ).returning(Factura.numero_factura, Factura.id)
        ids = {
            numero: id_
            for numero, id_ in self.session.execute(stmt).all()
        }
        por_numero = {
            factura.numero_factura: factura for factura in extraccion.facturas
        }
        return ids, por_numero

    def _upsert_recaudos(
        self,
        extraccion: ExtraccionCompleta,
        vendedor_ids: dict[str, int],
        cliente_ids: dict[str, int],
        clientes_por_codigo: dict[str, object],
        factura_ids: dict[str, int],
        facturas_por_numero: dict[str, object],
    ) -> int:
        if not extraccion.recaudos:
            return 0
        rows = []
        for recaudo in extraccion.recaudos:
            cliente_id = cliente_ids.get(recaudo.cliente_codigo)
            if cliente_id is None:
                raise ValueError(
                    "Cliente inexistente para recaudo "
                    f"{recaudo.numero_recibo}: {recaudo.cliente_codigo}"
                )
            factura_id: int | None = None
            factura = None
            if recaudo.factura_numero is not None:
                factura_id = factura_ids.get(recaudo.factura_numero)
                if factura_id is None:
                    raise ValueError(
                        "Factura inexistente para recaudo "
                        f"{recaudo.numero_recibo}: {recaudo.factura_numero}"
                    )
                factura = facturas_por_numero[recaudo.factura_numero]
            vendedor_codigo = recaudo.vendedor_codigo
            if vendedor_codigo is None and factura is not None:
                vendedor_codigo = getattr(factura, "vendedor_codigo", None)
            if vendedor_codigo is None:
                vendedor_codigo = getattr(
                    clientes_por_codigo[recaudo.cliente_codigo],
                    "vendedor_codigo",
                    None,
                )
            vendedor_id = vendedor_ids.get(vendedor_codigo or "")
            if vendedor_id is None:
                raise ValueError(
                    "Vendedor inexistente para recaudo "
                    f"{recaudo.numero_recibo}: {vendedor_codigo}"
                )
            rows.append(
                {
                    "numero_recibo": recaudo.numero_recibo,
                    "factura_id": factura_id,
                    "cliente_id": cliente_id,
                    "vendedor_id": vendedor_id,
                    "fecha_pago": recaudo.fecha_pago,
                    "fecha_aplicacion": recaudo.fecha_aplicacion,
                    "valor": recaudo.valor,
                    "es_pago_sin_aplicar": recaudo.es_pago_sin_aplicar,
                }
            )
        stmt = pg_insert(Recaudo).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Recaudo.numero_recibo],
            set_={
                columna: stmt.excluded[columna]
                for columna in (
                    "factura_id",
                    "cliente_id",
                    "vendedor_id",
                    "fecha_pago",
                    "fecha_aplicacion",
                    "valor",
                    "es_pago_sin_aplicar",
                )
            },
        )
        self.session.execute(stmt)
        return len(rows)

    def _upsert_metas(
        self,
        extraccion: ExtraccionCompleta,
        vendedor_ids: dict[str, int],
    ) -> int:
        if not extraccion.metas_vendedor:
            return 0
        rows = []
        for meta in extraccion.metas_vendedor:
            vendedor_id = vendedor_ids.get(meta.vendedor_codigo)
            if vendedor_id is None:
                raise ValueError(
                    "Vendedor inexistente para meta "
                    f"{meta.vendedor_codigo}-{meta.anio}-{meta.semana_iso}"
                )
            rows.append(
                {
                    "vendedor_id": vendedor_id,
                    "anio": meta.anio,
                    "mes": meta.mes,
                    "semana_iso": meta.semana_iso,
                    "meta_recaudo": meta.meta_recaudo,
                }
            )
        stmt = pg_insert(MetaVendedor).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_metas_vendedor_vendedor_anio_semana",
            set_={
                "mes": stmt.excluded.mes,
                "meta_recaudo": stmt.excluded.meta_recaudo,
            },
        )
        self.session.execute(stmt)
        return len(rows)

    def _registrar_control_valido(
        self,
        validacion: ResultadoValidacion,
        fecha: datetime,
    ) -> int:
        control = ControlSincronizacion(
            fecha_corte=fecha,
            total_facturas_origen=validacion.total_facturas_origen,
            saldo_total_origen=validacion.saldo_total_origen,
            total_facturas_cargadas=validacion.total_facturas_cargadas,
            saldo_total_cargado=validacion.saldo_total_cargado,
            cuadra=True,
            estado=EstadoControl.VALIDA,
            observaciones=self._observaciones(validacion, valida=True),
        )
        self.session.add(control)
        self.session.flush()
        return int(control.id)

    def _registrar_control_invalido(
        self,
        validacion: ResultadoValidacion,
        fecha: datetime,
    ) -> int:
        self.session.rollback()
        self.session.begin()
        control = ControlSincronizacion(
            fecha_corte=fecha,
            total_facturas_origen=validacion.total_facturas_origen,
            saldo_total_origen=validacion.saldo_total_origen,
            total_facturas_cargadas=validacion.total_facturas_cargadas,
            saldo_total_cargado=validacion.saldo_total_cargado,
            cuadra=False,
            estado=EstadoControl.INVALIDA,
            observaciones=self._observaciones(validacion, valida=False),
        )
        self.session.add(control)
        self.session.flush()
        control_id = int(control.id)
        self.session.commit()
        return control_id

    def _actualizar_ultimo_corte(self, fecha: datetime) -> None:
        ahora = datetime.now(timezone.utc)
        stmt = pg_insert(ConfiguracionSistema).values(
            clave="ultimo_corte_valido",
            valor=fecha.isoformat(),
            updated_at=ahora,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[ConfiguracionSistema.clave],
            set_={
                "valor": stmt.excluded.valor,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        self.session.execute(stmt)

    def _observaciones(
        self,
        validacion: ResultadoValidacion,
        *,
        valida: bool,
    ) -> str:
        if valida:
            return (
                f"Sincronizacion valida: {validacion.total_facturas_origen} "
                f"facturas, saldo {validacion.saldo_total_origen}; "
                f"{len(validacion.advertencias)} advertencia(s)."
            )
        resumen_errores = "; ".join(
            f"{error.entidad}/{error.codigo_registro or '-'}: {error.mensaje}"
            for error in validacion.errores[:3]
        )
        texto = (
            f"Sincronizacion invalida: {len(validacion.errores)} error(es), "
            f"{len(validacion.advertencias)} advertencia(s)."
        )
        if resumen_errores:
            texto = f"{texto} {resumen_errores}"
        return texto[:2000]
