\pset pager off
\echo '=== Conteo general ==='
SELECT 'vendedores' AS tabla, count(*) AS filas FROM vendedores
UNION ALL SELECT 'clientes', count(*) FROM clientes
UNION ALL SELECT 'facturas', count(*) FROM facturas
UNION ALL SELECT 'recaudos', count(*) FROM recaudos
UNION ALL SELECT 'metas_vendedor', count(*) FROM metas_vendedor
UNION ALL SELECT 'envios_log', count(*) FROM envios_log
UNION ALL SELECT 'control_sincronizacion', count(*) FROM control_sincronizacion
UNION ALL SELECT 'configuracion_sistema', count(*) FROM configuracion_sistema;

\echo '=== Resumen de casos borde ==='
WITH base AS (
    SELECT f.*, (CURRENT_DATE - f.fecha_emision) AS dias_emision
    FROM facturas f
)
SELECT
    count(*) FILTER (
        WHERE estado = 'activa' AND saldo > 0
          AND dias_emision BETWEEN 0 AND 30
    ) AS al_dia_0_30,
    count(*) FILTER (
        WHERE estado = 'activa' AND saldo > 0
          AND dias_emision BETWEEN 31 AND 60
    ) AS al_dia_31_60,
    count(*) FILTER (
        WHERE estado = 'activa' AND saldo > 0
          AND dias_emision BETWEEN 61 AND 120
    ) AS al_dia_61_120,
    count(*) FILTER (
        WHERE estado = 'activa' AND saldo > 0 AND dias_emision > 120
          AND plazo_negociado_dias IS NOT NULL
          AND fecha_vencimiento < CURRENT_DATE
    ) AS elegibles_cobro_120,
    count(*) FILTER (
        WHERE estado = 'activa' AND saldo > 0 AND dias_emision > 120
          AND fecha_vencimiento >= CURRENT_DATE
    ) AS no_elegibles_plazo_vigente,
    count(*) FILTER (
        WHERE estado = 'activa' AND saldo > 0
          AND plazo_negociado_dias IS NULL
    ) AS sin_plazo,
    count(*) FILTER (WHERE estado = 'en_disputa') AS en_disputa,
    count(*) FILTER (WHERE estado = 'acuerdo_pago') AS acuerdo_pago,
    count(*) FILTER (WHERE estado = 'cobro_juridico') AS cobro_juridico,
    count(*) FILTER (WHERE estado = 'anulada') AS anuladas,
    count(*) FILTER (WHERE estado = 'pagada') AS pagadas
FROM base;

\echo '=== Facturas elegibles (>120 dias, plazo vencido, activas) ==='
SELECT
    f.numero_factura,
    c.codigo AS cliente,
    (CURRENT_DATE - f.fecha_emision) AS dias_emision,
    f.plazo_negociado_dias AS plazo,
    f.fecha_vencimiento,
    f.saldo
FROM facturas f
JOIN clientes c ON c.id = f.cliente_id
WHERE f.estado = 'activa'
  AND f.saldo > 0
  AND f.fecha_emision < CURRENT_DATE - 120
  AND f.plazo_negociado_dias IS NOT NULL
  AND f.fecha_vencimiento < CURRENT_DATE
ORDER BY dias_emision DESC, f.numero_factura;

\echo '=== >120 dias con plazo aun vigente (NO elegibles) ==='
SELECT
    f.numero_factura,
    c.codigo AS cliente,
    (CURRENT_DATE - f.fecha_emision) AS dias_emision,
    f.plazo_negociado_dias AS plazo,
    f.fecha_vencimiento,
    (f.fecha_vencimiento - CURRENT_DATE) AS dias_restantes,
    f.saldo
FROM facturas f
JOIN clientes c ON c.id = f.cliente_id
WHERE f.estado = 'activa'
  AND f.saldo > 0
  AND f.fecha_emision < CURRENT_DATE - 120
  AND f.fecha_vencimiento >= CURRENT_DATE
ORDER BY dias_restantes;

\echo '=== Facturas sin plazo registrado ==='
SELECT
    f.numero_factura,
    c.codigo AS cliente,
    (CURRENT_DATE - f.fecha_emision) AS dias_emision,
    f.plazo_negociado_dias,
    f.fecha_vencimiento,
    f.estado,
    f.saldo
FROM facturas f
JOIN clientes c ON c.id = f.cliente_id
WHERE f.plazo_negociado_dias IS NULL
ORDER BY f.numero_factura;

\echo '=== Clientes con varias facturas elegibles (agrupacion) ==='
SELECT
    c.codigo,
    c.razon_social,
    count(*) AS facturas_elegibles,
    sum(f.saldo) AS saldo_elegible
FROM facturas f
JOIN clientes c ON c.id = f.cliente_id
WHERE f.estado = 'activa'
  AND f.saldo > 0
  AND f.fecha_emision < CURRENT_DATE - 120
  AND f.plazo_negociado_dias IS NOT NULL
  AND f.fecha_vencimiento < CURRENT_DATE
GROUP BY c.codigo, c.razon_social
HAVING count(*) > 1
ORDER BY facturas_elegibles DESC;

\echo '=== Pago sin aplicar ==='
SELECT
    r.numero_recibo,
    c.codigo AS cliente,
    r.fecha_pago,
    r.valor,
    r.factura_id,
    r.fecha_aplicacion,
    r.es_pago_sin_aplicar
FROM recaudos r
JOIN clientes c ON c.id = r.cliente_id
WHERE r.es_pago_sin_aplicar;

\echo '=== Recaudos y metas por vendedor ==='
SELECT
    v.codigo,
    v.nombre,
    count(DISTINCT r.id) AS recaudos,
    count(DISTINCT m.id) AS metas_semanales
FROM vendedores v
LEFT JOIN recaudos r ON r.vendedor_id = v.id
LEFT JOIN metas_vendedor m ON m.vendedor_id = v.id
GROUP BY v.codigo, v.nombre
ORDER BY v.codigo;

\echo '=== Control de sincronizacion y cuadre ==='
SELECT
    c.fecha_corte,
    c.total_facturas_origen,
    c.total_facturas_cargadas,
    c.saldo_total_origen,
    c.saldo_total_cargado,
    c.cuadra,
    c.estado,
    ((SELECT count(*) FROM facturas) = c.total_facturas_cargadas) AS conteo_cuadra,
    ((SELECT sum(saldo) FROM facturas) = c.saldo_total_cargado) AS saldo_cuadra
FROM control_sincronizacion c;

\echo '=== Configuracion del sistema ==='
SELECT clave, valor FROM configuracion_sistema ORDER BY clave;

\echo '=== Consistencia saldo vs valor - notas - recaudos aplicados ==='
SELECT count(*) AS facturas_con_saldo_inconsistente
FROM facturas f
WHERE f.saldo <> f.valor_total - f.notas_credito_aplicadas
    - COALESCE(
        (SELECT sum(r.valor) FROM recaudos r WHERE r.factura_id = f.id),
        0
    );

\echo '=== RLS y vistas por vendedor ==='
SELECT tablename, policyname, roles, cmd
FROM pg_policies
WHERE tablename IN ('clientes', 'facturas')
ORDER BY tablename;

SET ROLE megatex_app;
SELECT current_user, current_vendedor_id(), count(*) AS facturas_sin_contexto
FROM facturas;

SET app.vendedor_id = '1';
SELECT
    current_user,
    current_vendedor_id() AS vendedor_actual,
    (SELECT count(*) FROM clientes) AS clientes_v001,
    (SELECT count(*) FROM facturas) AS facturas_v001,
    (SELECT count(*) FROM vw_clientes_por_vendedor) AS vista_clientes_v001,
    (SELECT count(*) FROM vw_facturas_por_vendedor) AS vista_facturas_v001;

RESET app.vendedor_id;
RESET ROLE;
