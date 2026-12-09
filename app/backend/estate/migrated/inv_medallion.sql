-- =====================================================================================================
-- PL-INV-01  inv_medallion  (Databricks SQL, migrated 2026-12 from Informatica folder INV_DW)
-- Replaces: wf_INV_DAILY_ONHAND (m_INV_W_INVENTORY_DAILY_F)
-- Owner: Supply Chain Data Engineering. Source: SAP ECC MCHB / MARA bronze (JOB-ING-01).
-- =====================================================================================================

-- silver_batch_stock: batch stock enriched with the material type
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.silver_batch_stock AS
SELECT
  s.werks          AS plant_code,
  s.matnr          AS material_number,
  s.lgort          AS storage_location,
  s.charg          AS batch_number,
  s.clabs          AS unrestricted_qty,
  s.cspem          AS blocked_qty,
  s.cinsm          AS qi_qty,
  m.mtart          AS material_type,
  s.snapshot_date  AS snapshot_date
FROM {{catalog}}.{{schema}}.bronze_sap_mchb s
JOIN {{catalog}}.{{schema}}.bronze_sap_mara m
  ON m.matnr = s.matnr;

-- gold_inventory_daily: daily on-hand per plant / material / storage location
CREATE OR REPLACE TABLE {{catalog}}.{{schema}}.gold_inventory_daily AS
SELECT
  snapshot_date,
  plant_code,
  material_number,
  storage_location,
  unrestricted_qty,
  blocked_qty,
  qi_qty,
  unrestricted_qty + qi_qty AS nettable_qty
FROM {{catalog}}.{{schema}}.silver_batch_stock
WHERE storage_location <> '9000'
  AND material_type IN ('FERT', 'HAWA');
