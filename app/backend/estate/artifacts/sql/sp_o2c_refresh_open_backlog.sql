/* =====================================================================================================
   O2C_DW.SP_REFRESH_OPEN_BACKLOG
   Nightly refresh of the open order backlog aggregate (called by run_o2c_nightly.sh after
   wf_O2C_SALES_ORDER_FACT). Oracle 19c, schema O2C_DW.  Author: O2C DW team, rev 2021-03-12.
   ===================================================================================================== */
CREATE OR REPLACE PROCEDURE O2C_DW.SP_REFRESH_OPEN_BACKLOG (p_snapshot_dt IN DATE) AS
BEGIN
  DELETE FROM O2C_DW.W_OPEN_BACKLOG_A WHERE SNAPSHOT_DT = p_snapshot_dt;

  INSERT INTO O2C_DW.W_OPEN_BACKLOG_A
    (SNAPSHOT_DT, CUSTOMER_WID, SALES_ORG, OPEN_LINE_CNT, OPEN_QTY, OPEN_AMT_USD)
  SELECT p_snapshot_dt,
         f.CUSTOMER_WID,
         NVL(c.SALES_ORG, 'NA'),
         COUNT(*),
         SUM(f.ORDER_QTY),
         SUM(f.NET_AMT_USD)
    FROM O2C_DW.W_SALES_ORDER_F f
    JOIN O2C_DW.W_CUSTOMER_D c
      ON c.CUSTOMER_WID = f.CUSTOMER_WID
   WHERE f.RETURN_FLG = 'N'
     AND f.ORDER_DT <= p_snapshot_dt
   GROUP BY f.CUSTOMER_WID, NVL(c.SALES_ORG, 'NA');

  UPDATE O2C_DW.W_ETL_RUN_LOG
     SET LAST_SUCCESS_DT = SYSDATE
   WHERE PROCESS_NAME = 'SP_REFRESH_OPEN_BACKLOG';

  COMMIT;
EXCEPTION
  WHEN OTHERS THEN
    ROLLBACK;
    RAISE;
END SP_REFRESH_OPEN_BACKLOG;
/
