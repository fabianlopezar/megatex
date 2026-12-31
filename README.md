# Megatex - Cartera y Recaudo

Proyecto backend para la gestión de cartera y recaudo de Megatex S.A. sobre PostgreSQL, SQLAlchemy 2.0 y Alembic.

## Documentación

- [Tutorial de uso desde Visual Studio/VS Code](docs/Tutorial_Uso_Megatex_Visual_Studio.docx)
- [Documentación técnica del Módulo 1](docs/Documentacion_Modulo_1_Megatex.docx)
- [Diagrama de flujo del código (Mermaid)](docs/diagrama_flujo.mmd)

## Estado actual

- **Módulo 1:** modelo de datos, migraciones, RLS por vendedor, seed idempotente, vistas de consulta y casos borde verificados.
- **Módulo 2:** motor de sincronización/ETL de solo lectura con conector CSV/XLSX, validación de cuadre, carga transaccional, control de sincronización, reportes y CLI.
- **Módulo 3:** motor de reglas determinista con calendario Ley 2300, elegibilidad de cobro a 120 días, cumplimiento y simulación de flujos A, B y C sin envíos reales.
- **Pendiente para etapas posteriores:** Playwright, Meta Cloud API, Amazon SES, agentes de IA e integración real con la API de SIESA.

## Requisitos

- Python 3.12
- Docker Desktop con Docker Compose
- `uv` (recomendado) o `pip`

## Inicio rápido

```powershell
Copy-Item .env.example .env
docker compose up -d
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m app.scripts.seed
```

Si el entorno virtual no existe:

```powershell
uv venv --python 3.12 .venv
```

En Linux/macOS los ejecutables quedan en `.venv/bin/`.

Verificar el estado de migraciones:

```powershell
.\.venv\Scripts\alembic.exe current
```

Resultado esperado: `0002_rls_vendedor (head)`.

## Variables de entorno

Archivo `.env` (no se versiona):

```env
POSTGRES_DB=megatex
POSTGRES_USER=megatex
POSTGRES_PASSWORD=megatex_dev_password
POSTGRES_PORT=5432
DATABASE_URL=postgresql+psycopg://megatex:megatex_dev_password@localhost:5432/megatex
DB_ECHO=false
```

## Módulo 1: base de datos

Tablas principales:

- `vendedores`
- `clientes`
- `facturas`
- `recaudos`
- `metas_vendedor`
- `envios_log`
- `control_sincronizacion`
- `configuracion_sistema`

Características:

- Enums nativos de PostgreSQL para estados, canales y flujos.
- Restricciones de integridad para saldos, fechas, valores y pagos sin aplicar.
- RLS habilitado para el rol `megatex_app`, usando `current_vendedor_id()`.
- Vistas `vw_clientes_por_vendedor` y `vw_facturas_por_vendedor`.
- Seed idempotente con 10 vendedores, 25 clientes, 72 facturas, 24 recaudos y 40 metas semanales.
- Configuraciones iniciales: `kill_switch_envios=false` y `ultimo_corte_valido`.

El seed puede ejecutarse varias veces sin duplicar registros:

```powershell
.\.venv\Scripts\python.exe -m app.scripts.seed
```

Script SQL de verificación de casos borde:

```text
app/scripts/verificar_casos_borde.sql
```

Documentación del Módulo 1:

```text
docs/Documentacion_Modulo_1_Megatex.docx
```

## Módulo 2: sincronización SIESA

### Comando principal

```powershell
.\.venv\Scripts\python.exe -m app.scripts.run_sync --input-dir data\ejemplo_sync --dry-run
```

Sincronización real:

```powershell
.\.venv\Scripts\python.exe -m app.scripts.run_sync --input-dir data\ejemplo_sync --fecha-corte 2026-12-30 --report-dir reportes
```

Opciones:

| Opción | Descripción |
| --- | --- |
| `--input-dir` | Directorio con los archivos de entrada. Obligatorio. |
| `--fecha-corte` | Fecha o fecha-hora ISO del corte. Si se omite, usa la fecha/hora UTC actual. |
| `--dry-run` | Carga y valida dentro de una transacción, pero revierte todo. |
| `--tolerancia` | Tolerancia monetaria del cuadre. Por defecto `0.01`. |
| `--report-dir` | Directorio para exportar reporte JSON y CSV de excepciones. |

El comando retorna código `0` si la sincronización es válida y `1` si es inválida.

### Flujo transaccional

1. El conector extrae y normaliza vendedores, clientes, facturas, recaudos y metas.
2. Se reportan filas corruptas, campos inválidos, duplicados y referencias huérfanas.
3. Se cargan los registros válidos mediante upsert por claves naturales.
4. Se valida el cuadre contra la base de datos:
   - `total_facturas_origen` vs. `total_facturas_cargadas`.
   - `saldo_total_origen` vs. `saldo_total_cargado`.
   - Saldo por factura del lote.
5. Si el cuadre falla o existe algún error crítico:
   - Se revierte toda la carga de negocio.
   - Se registra un control con estado `invalida` y `cuadra=false`.
   - No se actualiza `ultimo_corte_valido`.
6. Si el cuadre es válido:
   - Se confirma la carga.
   - Se registra un control con estado `valida`.
   - Se actualiza `ultimo_corte_valido`.
7. Con `--dry-run` no se persisten datos de negocio, control ni configuración.

### Archivos de entrada

Se requiere un archivo por entidad, en CSV o XLSX:

```text
vendedores.csv | vendedores.xlsx
clientes.csv | clientes.xlsx
facturas.csv | facturas.xlsx
recaudos.csv | recaudos.xlsx
metas_vendedor.csv | metas_vendedor.xlsx
```

También se soporta un libro `siesa.xlsx` con una hoja por entidad: `vendedores`, `clientes`, `facturas`, `recaudos` y `metas_vendedor` (o `metas`).

Columnas esperadas (`*` = obligatoria):

| Entidad | Columnas |
| --- | --- |
| `vendedores` | `codigo*`, `nombre*`, `celular`, `email`, `jefe_o_zona`, `activo` |
| `clientes` | `codigo*`, `razon_social*`, `tipo_persona*`, `contacto_cartera`, `celular`, `email`, `vendedor_codigo*`, `autorizacion_whatsapp`, `autorizacion_email`, `es_consumidor_ley_2300`, `fecha_ultima_autorizacion` |
| `facturas` | `numero_factura*`, `cliente_codigo*`, `vendedor_codigo`, `fecha_emision*`, `plazo_negociado_dias`, `fecha_vencimiento`, `valor_total*`, `saldo*`, `notas_credito_aplicadas`, `estado` |
| `recaudos` | `numero_recibo*`, `factura_numero`, `cliente_codigo*`, `vendedor_codigo`, `fecha_pago*`, `fecha_aplicacion`, `valor*`, `es_pago_sin_aplicar` |
| `metas_vendedor` | `vendedor_codigo*`, `anio*`, `mes*`, `semana_iso*`, `meta_recaudo*` |

Formatos aceptados:

- Fechas: `YYYY-MM-DD`, `DD/MM/YYYY`, `YYYY/MM/DD` o `DD-MM-YYYY`.
- Montos: `1500000.50`, `1.500.000,50`, `$ 1.500.000` o `1,500,000.50`.
- Booleanos: `true/false`, `si/no`, `1/0`, `s/n`.
- Códigos: se normalizan a mayúsculas.
- `estado` de factura: `activa`, `en_disputa`, `acuerdo_pago`, `cobro_juridico`, `anulada`, `pagada`.

Reglas de negocio del conector:

- Si `plazo_negociado_dias` viene informado y `fecha_vencimiento` está vacía, la fecha de vencimiento se calcula como `fecha_emision + plazo`.
- Si `estado` viene vacío en una factura existente, se preserva el estado actual (por ejemplo, `en_disputa`, `acuerdo_pago` o `cobro_juridico`). Una factura nueva sin estado queda `activa`.
- Un recaudo con `es_pago_sin_aplicar=true` debe tener `factura_numero` y `fecha_aplicacion` vacíos.
- Si `es_pago_sin_aplicar` está vacío, se infiere `true` cuando no hay `factura_numero`.
- `vendedor_codigo` en facturas y recaudos es opcional; si falta, se deriva del cliente o de la factura.
- Los archivos de entrada representan un snapshot completo del lote; los registros huérfanos se reportan y no se cargan.

### Reportes

Con `--report-dir` se generan:

- `sync_<timestamp>.json`: resultado completo de la sincronización, totales, diferencias y excepciones.
- `sync_<timestamp>_excepciones.csv`: detalle de errores y advertencias.

### Datos de ejemplo

```text
data/ejemplo_sync/
```

El ejemplo contiene 2 vendedores, 3 clientes, 3 facturas, 2 recaudos y 2 metas. Incluye advertencias controladas por cliente sin celular/email y factura sin plazo. No ejecutar sin `--dry-run` sobre la base principal si no se desea cargar datos de demostración.

## Módulo 3: motor de reglas y cumplimiento

El motor es 100% determinista y de solo lectura: no envía correos, WhatsApp, no usa Playwright ni IA. Devuelve candidatos, bloqueados y excepciones tipadas.

Flujos disponibles:

- `cobro_120`: facturas con saldo, antigüedad mayor a 120 días y plazo vencido, agrupadas por cliente y con frecuencia configurable.
- `informe_semanal`: consolidado por vendedor, edades de cartera, recaudo, meta y cumplimiento de la semana ISO.
- `recordatorio_previo`: recordatorios a 5 y 1 día hábil antes del vencimiento, agrupados por vendedor.

El cálculo se detiene si no hay un `ultimo_corte_valido` respaldado por un control válido o si `kill_switch_envios=true`. El compliance aplica autorización por canal, horario Ley 2300, máximo un contacto directo por día y un canal por semana por defecto.

Simulación rápida con los datos del seed (sin envíos reales):

```powershell
.\.venv\Scripts\python.exe -c "from datetime import datetime, timezone; from app.models.enums import FlujoEnvio; from app.rules.engine import run_simulation; r=run_simulation(flow=FlujoEnvio.COBRO_120, fecha_ejecucion=datetime(2026,12,30,15,0,tzinfo=timezone.utc)); print(r.estado.value, len(r.candidatos), len(r.bloqueados), len(r.excepciones)); print(r.mensaje)"
```

El parámetro `fecha_ejecucion` permite simular la hora de contacto dentro de la ventana permitida sin esperar la hora real.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Las pruebas crean automáticamente la base `megatex_test`, ejecutan las migraciones de Alembic y limpian las tablas entre pruebas. Para usar otra base:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://usuario:clave@localhost:5432/mi_base_test"
.\.venv\Scripts\python.exe -m pytest -q
```

Cobertura actual:

- Normalización de CSV/XLSX, montos, fechas, booleanos y advertencias.
- Detección de duplicados, filas corruptas y referencias huérfanas.
- Validación de cuadre por totales y por factura.
- Sincronización exitosa, idempotencia, preservación de estados especiales y rollback.
- Control inválido y protección de `ultimo_corte_valido`.
- `--dry-run` sin persistencia.
- Exportación de reportes JSON/CSV.
- CLI con códigos de salida.
- Stub de API SIESA no implementado.
- Calendario Colombia, festivos, Ley 2300 y overrides de configuración.
- Corte válido, elegibilidad de facturas, exclusiones y agrupación por cliente.
- Compliance por autorización, horario, frecuencia diaria, canal semanal y doble canal.
- Informe semanal por edades, recaudo y meta; recordatorios a 5 y 1 día hábil.
- Simulación de los flujos A, B y C con kill switch y corte inválido.

## Estructura del proyecto

```text
app/
  core/                 Configuración de la aplicación
  db/                   Motor, sesión y base declarativa
  models/               Modelos SQLAlchemy y enums
  ingestion/
    interfaces.py       Contratos, schemas Pydantic y lógica común de extracción
    validator.py        Validación de cuadre, duplicados y referencias
    sync_service.py     Carga transaccional, control y configuración
    reports.py          Exportación JSON/CSV
    connectors/
      csv_connector.py  Conector CSV/XLSX
      siesa_api_stub.py Stub de integración futura con SIESA
  rules/
    types.py            Modelos y excepciones tipadas
    calendar_co.py      Calendario Colombia y horarios Ley 2300
    eligibility.py      Corte válido y elegibilidad del Flujo A
    compliance.py       Autorización, frecuencia y horario
    flows.py            Cálculos de los Flujos A, B y C
    engine.py           Orquestador de simulación
  scripts/
    seed.py             Seed idempotente del Módulo 1
    run_sync.py         CLI de sincronización
alembic/                Migraciones de base de datos
data/ejemplo_sync/      Snapshot de demostración
tests/ingestion/        Pruebas del Módulo 2
tests/rules/            Pruebas del Módulo 3
docs/                   Documentación técnica
```

## Solución de problemas

- **`alembic current` no muestra `0002_rls_vendedor`:** ejecutar `alembic upgrade head`.
- **Error de conexión:** verificar `docker compose ps` y que `DATABASE_URL` apunte al puerto correcto.
- **pgAdmin 9.18 se cierra con `access violation writing 0x0000000000000000`:** actualizar a pgAdmin 9.19+ o configurar `GSS encmode = disable`.
- **La sincronización sale inválida:** revisar las excepciones impresas por la CLI o el reporte CSV generado con `--report-dir`.
