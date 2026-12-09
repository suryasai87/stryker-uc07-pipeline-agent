-- =====================================================================================================
-- PL-O2C-01  o2c_medallion  (Databricks SQL, migrated 2026-11 from Informatica folder O2C_DW)
-- Replaces: wf_O2C_CUSTOMER_DIM (m_O2C_W_CUSTOMER_D) and wf_O2C_SALES_ORDER_FACT (m_O2C_W_SALES_ORDER_F)
-- Owner: Commercial Data Engineering. Source: SAP ECC CDC bronze (JOB-ING-01), FX rates (JOB-FX-01).
-- =====================================================================================================

-- silver_customer: cleansed customer master (one row per CDC change)
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.silver_customer AS
SELECT
  TRIM(kunnr)               AS customer_number,
  INITCAP(name1)            AS customer_name,
  UPPER(land1)              AS country_code,
  COALESCE(regio, 'NA')     AS region_code,
  ktokd                     AS account_group,
  vkorg                     AS sales_org,
  CAST(_ingest_ts AS TIMESTAMP) AS valid_from
FROM {{catalog}}.{{schema}}.bronze_sap_kna1
WHERE loevm IS NULL;

-- silver_sales_order_line: order items joined to their header
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.silver_sales_order_line AS
SELECT
  h.vbeln                   AS order_number,
  i.posnr                   AS line_number,
  h.auart                   AS order_type,
  h.erdat                   AS order_date,
  TRIM(h.kunnr)             AS customer_number,
  i.matnr                   AS material_number,
  i.werks                   AS plant_code,
  i.kwmeng                  AS quantity,
  i.netwr                   AS net_value,
  h.waerk                   AS currency_code,
  h.abstk                   AS rejection_status,
  i.abgru                   AS rejection_reason,
  i._ingest_ts              AS ingested_at
FROM {{catalog}}.{{schema}}.bronze_sap_vbap i
JOIN {{catalog}}.{{schema}}.bronze_sap_vbak h
  ON h.vbeln = i.vbeln;

-- gold_customer_dim: conformed customer dimension
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.gold_customer_dim AS
SELECT
  ROW_NUMBER() OVER (ORDER BY customer_number, valid_from) AS customer_key,
  customer_number,
  customer_name,
  country_code,
  region_code,
  account_group,
  sales_org,
  valid_from
FROM {{catalog}}.{{schema}}.silver_customer;

-- gold_sales_order_fact: one row per order line with USD amounts
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.gold_sales_order_fact AS
SELECT
  ROW_NUMBER() OVER (ORDER BY l.order_number, l.line_number) AS order_line_key,
  l.order_number,
  l.line_number,
  l.order_date,
  COALESCE(c.customer_key, 0)                                 AS customer_key,
  l.customer_number,
  l.material_number,
  l.plant_code,
  CASE WHEN l.order_type = 'ZRE' THEN -l.quantity  ELSE l.quantity  END AS quantity,
  CASE WHEN l.order_type = 'ZRE' THEN -l.net_value ELSE l.net_value END AS net_value_doc,
  l.currency_code,
  ROUND(CASE WHEN l.order_type = 'ZRE' THEN -l.net_value ELSE l.net_value END
        * CASE WHEN l.currency_code = 'USD' THEN 1 ELSE fx.rate END, 2) AS net_value_usd,
  l.order_type,
  CASE WHEN l.order_type = 'ZRE' THEN 'Y' ELSE 'N' END          AS is_return
FROM {{catalog}}.{{schema}}.silver_sales_order_line l
LEFT JOIN {{catalog}}.{{schema}}.gold_customer_dim c
  ON c.customer_number = l.customer_number
LEFT JOIN {{catalog}}.{{schema}}.bronze_fx_rates fx
  ON fx.from_currency = l.currency_code
 AND fx.to_currency = 'USD'
 AND fx.rate_type = 'M'
 AND fx.valid_date = l.order_date;
