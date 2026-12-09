from backend.analysis import estate_repo, informatica, scripts, sqlscript
from backend.analysis.informatica import expression_refs


def _xml(name):
    return (estate_repo.ESTATE_DIR / "artifacts" / "informatica" / name).read_text()


def test_expression_refs_ignore_functions_literals_and_keywords():
    assert expression_refs("IIF(ISNULL(LKP_CUSTOMER_WID), -1, LKP_CUSTOMER_WID)") == ["LKP_CUSTOMER_WID"]
    assert expression_refs("ABSTK != 'C' AND ISNULL(ABGRU)") == ["ABSTK", "ABGRU"]
    assert expression_refs("TO_DATE($$SNAPSHOT_DT, 'YYYY-MM-DD')") == ["$$SNAPSHOT_DT"]


def test_sales_order_mapping_graph_and_field_lineage():
    p = informatica.parse(_xml("wf_O2C_SALES_ORDER_FACT.xml"), "ART-INFA-002")
    assert p["folder"] == "O2C_DW" and p["stats"]["by_type"]["Lookup Procedure"] == 2
    m = p["mappings"][0]
    fl = m["field_lineage"]["W_SALES_ORDER_F"]
    wid = fl["fields"]["CUSTOMER_WID"]
    assert "LOOKUP:W_CUSTOMER_D.CUSTOMER_WID" in wid["sources"] and "STG_VBAK.KUNNR" in wid["sources"]
    assert any("IIF(ISNULL(LKP_CUSTOMER_WID), -1" in c["expression"] for c in wid["chain"])
    assert "SEQUENCE:SEQ_ORDER_LINE_WID.NEXTVAL" in fl["fields"]["ORDER_LINE_WID"]["sources"]
    assert {r["transformation"] for r in fl["row_path"]} >= {"FIL_VALID_ORDERS", "RTR_VALIDATE_LINE", "SQ_VBAK_VBAP"}
    kinds = {lg["transformation"]: lg["kind"] for lg in m["logic"]}
    assert kinds["FIL_VALID_ORDERS"] == "filter" and kinds["RTR_VALIDATE_LINE"] == "router"
    assert p["workflows"][0]["name"] == "wf_O2C_SALES_ORDER_FACT"


def test_inventory_aggregator_and_null_handling_lineage():
    m = informatica.parse(_xml("wf_INV_DAILY_ONHAND.xml"))["mappings"][0]
    agg = next(lg for lg in m["logic"] if lg["kind"] == "aggregate")
    assert agg["details"]["group_by"] == ["WERKS", "MATNR", "LGORT", "SNAPSHOT_DT"]
    f = m["field_lineage"]["W_INVENTORY_DAILY_F"]["fields"]["NETTABLE_QTY"]
    assert set(f["sources"]) == {"STG_MCHB.CLABS", "STG_MCHB.CINSM"}


def test_every_xml_parses_and_rejects_non_powermart():
    for n in ("wf_O2C_CUSTOMER_DIM.xml", "wf_FGL_GL_BALANCE.xml"):
        assert informatica.parse(_xml(n))["mappings"]
    import pytest
    with pytest.raises(ValueError):
        informatica.parse("<ROOT/>")


def test_oracle_procedures_resolve_column_sources():
    text = (estate_repo.ESTATE_DIR / "artifacts" / "sql" / "sp_fgl_ar_gl_tieout.sql").read_text()
    p = sqlscript.analyze(text, "oracle")
    assert p["procedure"]["name"] == "FIN_DW.SP_AR_GL_TIEOUT"
    assert set(p["reads"]) == {"O2C_DW.W_SALES_ORDER_F", "FIN_DW.W_GL_BALANCE_F"}
    ins = next(s for s in p["statements"] if s["operation"] == "INSERT")
    col = next(c for c in ins["columns"] if c["column"] == "O2C_NET_REV_USD")
    assert col["sources"] == ["W_SALES_ORDER_F.NET_AMT_USD"]


def test_migrated_sql_statements_and_row_logic():
    text = estate_repo._render((estate_repo.ESTATE_DIR / "migrated" / "fgl_medallion.sql").read_text())
    p = sqlscript.analyze(text, "databricks")
    st = sqlscript.statement_for_target(p, "gold_gl_balance")
    assert st["operation"] == "CREATE_TABLE_AS"
    assert st["row_logic"]["group_by"] and "LAST_DAY" in st["row_logic"]["joins"][0]["condition"].upper()
    usd = next(c for c in st["columns"] if c["column"] == "balance_usd")
    assert "bronze_fx_rates.rate" in usd["sources"]


def test_shell_and_python_scripts_with_secrets_redacted():
    sh = scripts.analyze_shell((estate_repo.ESTATE_DIR / "artifacts" / "scripts" / "run_o2c_nightly.sh").read_text())
    assert sh["workflows"] == ["wf_O2C_CUSTOMER_DIM", "wf_O2C_SALES_ORDER_FACT"]
    assert sh["procedures"] == ["O2C_DW.SP_REFRESH_OPEN_BACKLOG"] and sh["cron"]["expression"] == "0 2 * * *"
    assert all(e["value"] == "[REDACTED]" for e in sh["exports"] if e["name"] in ("PMPASS", "ORA_CONN"))
    py = scripts.analyze_python((estate_repo.ESTATE_DIR / "artifacts" / "scripts" / "fx_rate_extract.py").read_text())
    assert next(c for c in py["constants"] if c["name"] == "DB_PASSWORD")["value"] == "[REDACTED]"
    assert py["http_calls"][0]["resolved_url"].startswith("https://fx-gateway")
