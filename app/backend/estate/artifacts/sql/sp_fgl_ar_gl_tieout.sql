/* =====================================================================================================
   FIN_DW.SP_AR_GL_TIEOUT
   Month-end tie-out of O2C net revenue (W_SALES_ORDER_F, USD) to GL revenue accounts
   (W_GL_BALANCE_F, USD). Rows outside tolerance feed the Revenue tie-out exceptions report.
   Oracle 19c, schema FIN_DW (reads O2C_DW through a grant).  Author: Finance DW team, rev 2022-09-30.
   ===================================================================================================== */
CREATE OR REPLACE PROCEDURE FIN_DW.SP_AR_GL_TIEOUT (p_fiscal_year IN NUMBER, p_fiscal_period IN NUMBER) AS
BEGIN
  DELETE FROM FIN_DW.W_AR_GL_TIEOUT_A
   WHERE FISCAL_YEAR = p_fiscal_year AND FISCAL_PERIOD = p_fiscal_period;

  INSERT INTO FIN_DW.W_AR_GL_TIEOUT_A
    (FISCAL_YEAR, FISCAL_PERIOD, O2C_NET_REV_USD, GL_NET_REV_USD, DIFF_USD, TIEOUT_STATUS)
  SELECT o.FISCAL_YEAR,
         o.FISCAL_PERIOD,
         o.NET_REV_USD,
         -g.GL_REV_USD,
         o.NET_REV_USD + g.GL_REV_USD,
         CASE WHEN ABS(o.NET_REV_USD + g.GL_REV_USD) <= 500 THEN 'TIED' ELSE 'EXCEPTION' END
    FROM (SELECT EXTRACT(YEAR FROM f.ORDER_DT) AS FISCAL_YEAR,
                 EXTRACT(MONTH FROM f.ORDER_DT) AS FISCAL_PERIOD,
                 SUM(f.NET_AMT_USD) AS NET_REV_USD
            FROM O2C_DW.W_SALES_ORDER_F f
           GROUP BY EXTRACT(YEAR FROM f.ORDER_DT), EXTRACT(MONTH FROM f.ORDER_DT)) o
    JOIN (SELECT b.FISCAL_YEAR, b.FISCAL_PERIOD, SUM(b.BAL_AMT_USD) AS GL_REV_USD
            FROM FIN_DW.W_GL_BALANCE_F b
           WHERE b.GL_ACCOUNT IN ('400000', '400100', '410000')
           GROUP BY b.FISCAL_YEAR, b.FISCAL_PERIOD) g
      ON g.FISCAL_YEAR = o.FISCAL_YEAR
     AND g.FISCAL_PERIOD = o.FISCAL_PERIOD
   WHERE o.FISCAL_YEAR = p_fiscal_year
     AND o.FISCAL_PERIOD = p_fiscal_period;

  COMMIT;
END SP_AR_GL_TIEOUT;
/
