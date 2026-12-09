from backend.analysis import impact, lineage, logic_diff


def _cats(mid):
    return {f["category"] for f in logic_diff.compare(mid)["findings"]}


def test_logic_diff_finds_every_planted_defect():
    assert {"filter_dropped", "lookup_default_changed", "router_not_migrated", "lookup_multiple_match"} <= _cats("TM-O2C-02")
    assert {"scd1_not_preserved", "unknown_member_missing"} <= _cats("TM-O2C-01")
    assert {"aggregation_missing", "null_handling_dropped"} <= _cats("TM-INV-01")
    fgl = logic_diff.compare("TM-FGL-01")
    assert {f["category"] for f in fgl["findings"]} == {"lookup_condition_changed"}      # no false grain finding
    assert fgl["findings"][0]["affected_columns"] == ["balance_usd"]


def test_lookup_default_names_both_constants():
    f = next(x for x in logic_diff.compare("TM-O2C-02")["findings"] if x["category"] == "lookup_default_changed")
    assert "-1" in f["title"] and "0" in f["title"] and f["affected_columns"] == ["customer_key"]


def test_lineage_graph_joins_legacy_and_migrated_evidence():
    sg = lineage.subgraph("gold_sales_order_fact", "both", 3)
    up = {u["id"] for u in sg["upstream"]}
    assert {"uc:silver_sales_order_line", "uc:gold_customer_dim", "infa:m_O2C_W_SALES_ORDER_F", "ora:W_SALES_ORDER_F"} <= up
    down = {d["id"] for d in sg["downstream"]}
    assert {"asset:RPT-O2C-01", "asset:NB-FGL-01", "asset:RPT-FGL-02"} <= down
    assert {"informatica_xml", "parsed_migrated_code", "asset_catalog", "migration_mapping"} <= set(sg["evidence_sources"])
    assert sg["uc_lineage"]["status"] == "unavailable"           # offline: said so, and the parsed graph still answers


def test_column_lineage_reaches_legacy_and_consumers():
    cl = lineage.column_lineage("gold_sales_order_fact", "net_value_usd", "both")
    ups = {u["column"] for u in cl["upstream"]}
    assert "bronze_fx_rates.rate" in ups and "ORA:W_SALES_ORDER_F.NET_AMT_USD" in ups
    assert {"RPT-O2C-01", "NB-FGL-01"} <= {c["asset_id"] for c in cl["consumers"] if c["column_specific"]}


def test_impact_of_a_column_change_is_column_confirmed():
    r = impact.analyze("column", "gold_sales_order_fact.customer_key")
    rep = {x["id"]: x for x in r["reporting"]}
    assert rep["RPT-O2C-03"]["confidence"] == "column"
    assert rep["RPT-O2C-01"]["confidence"] == "other_columns" and rep["RPT-O2C-01"]["severity"] == "low"
    assert rep["RPT-FGL-02"]["confidence"] == "upstream_asset" and rep["RPT-FGL-02"]["cross_project"]


def test_impact_of_a_legacy_transformation_crosses_projects():
    r = impact.analyze("transformation", "m_FGL_W_GL_BALANCE_F.LKP_FX_DAILY")
    assert r["start_columns"] == ["gold_gl_balance.balance_usd"]
    ids = {x["id"] for x in r["notebooks"] + r["reporting"]}
    assert {"NB-FGL-01", "RPT-FGL-01", "RPT-FGL-02"} <= ids
    fx = impact.analyze("column", "bronze_fx_rates.rate")
    assert fx["cross_project"] and {"O2C", "FGL"} <= set(fx["projects"])


def test_unknown_targets_raise_keyerror():
    import pytest
    with pytest.raises(KeyError):
        impact.analyze("column", "gold_sales_order_fact")
    with pytest.raises(KeyError):
        lineage.subgraph("no_such_table")
