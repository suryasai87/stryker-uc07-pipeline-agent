#!/bin/ksh
# =====================================================================================================
# run_o2c_nightly.sh  -  O2C nightly batch (cron: 02:00 America/Detroit, host infa-prod-01)
#   1. wf_O2C_CUSTOMER_DIM       (folder O2C_DW)  -> W_CUSTOMER_D
#   2. wf_O2C_SALES_ORDER_FACT   (folder O2C_DW)  -> W_SALES_ORDER_F, W_SALES_ORDER_ERR
#   3. SP_REFRESH_OPEN_BACKLOG   (sqlplus)        -> W_OPEN_BACKLOG_A
#   4. archive the SAP staging flat files
# 0 2 * * * /opt/infa/scripts/run_o2c_nightly.sh >> /var/log/infa/o2c_nightly.log 2>&1
# =====================================================================================================
set -e
export INFA_DOMAIN=DOM_STRYKER_PROD
export INFA_SERVICE=IS_STRYKER_PROD
export PMUSER=infa_batch
export PMPASS='Inf0rm@tica#2019'
export ORA_CONN="o2c_dw/Welcome_2021@ORADWPRD"
SNAP_DT=$(date +%Y-%m-%d)
INBOUND=/data/inbound/sap/o2c
ARCHIVE=/data/archive/sap/o2c/$(date +%Y%m%d)

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

log "starting wf_O2C_CUSTOMER_DIM"
pmcmd startworkflow -sv $INFA_SERVICE -d $INFA_DOMAIN -u $PMUSER -p $PMPASS -f O2C_DW -wait wf_O2C_CUSTOMER_DIM

log "starting wf_O2C_SALES_ORDER_FACT"
pmcmd startworkflow -sv $INFA_SERVICE -d $INFA_DOMAIN -u $PMUSER -p $PMPASS -f O2C_DW \
  -paramfile /opt/infa/params/o2c_sales.par -wait wf_O2C_SALES_ORDER_FACT

log "refreshing open backlog"
sqlplus -s $ORA_CONN <<SQL
WHENEVER SQLERROR EXIT FAILURE
EXEC O2C_DW.SP_REFRESH_OPEN_BACKLOG(TO_DATE('$SNAP_DT','YYYY-MM-DD'));
EXIT
SQL

log "archiving staging files"
mkdir -p $ARCHIVE
mv $INBOUND/KNA1_*.dat $INBOUND/VBAK_*.dat $INBOUND/VBAP_*.dat $ARCHIVE/
gzip $ARCHIVE/*.dat
log "done"
