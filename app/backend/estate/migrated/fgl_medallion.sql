-- =====================================================================================================
-- PL-FGL-01  fgl_medallion  (Databricks SQL, migrated 2026-12 from Informatica folder FIN_DW)
-- Replaces: wf_FGL_GL_BALANCE (m_FGL_W_GL_BALANCE_F)
-- Owner: Finance Data Engineering. Source: SAP ECC BKPF/BSEG bronze (JOB-ING-01), FX rates (JOB-FX-01).
-- =====================================================================================================

-- silver_gl_line: signed accounting lines in local currency
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.silver_gl_line AS
SELECT
  bukrs        AS company_code,
  belnr        AS document_number,
  gjahr        AS fiscal_year,
  buzei        AS line_item,
  budat        AS posting_date,
  monat        AS fiscal_period,
  hkont        AS gl_account,
  shkzg        AS dc_indicator,
  CASE WHEN shkzg = 'H' THEN -dmbtr ELSE dmbtr END AS amount_lc,
  waers_lc     AS local_currency,
  kunnr        AS customer_number
FROM {{catalog}}.{{schema}}.bronze_sap_bseg;

-- gold_gl_balance: monthly balance per company code and account, local currency and USD
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.gold_gl_balance AS
SELECT
  g.company_code,
  g.fiscal_year,
  g.fiscal_period,
  g.gl_account,
  ROUND(SUM(g.amount_lc), 2) AS balance_lc,
  ROUND(SUM(g.amount_lc * CASE WHEN g.local_currency = 'USD' THEN 1 ELSE fx.rate END), 2) AS balance_usd,
  COUNT(*) AS line_count
FROM {{catalog}}.{{schema}}.silver_gl_line g
LEFT JOIN {{catalog}}.{{schema}}.bronze_fx_rates fx
  ON fx.from_currency = g.local_currency
 AND fx.to_currency = 'USD'
 AND fx.rate_type = 'EOM'
 AND fx.valid_date = LAST_DAY(g.posting_date)
GROUP BY g.company_code, g.fiscal_year, g.fiscal_period, g.gl_account;
