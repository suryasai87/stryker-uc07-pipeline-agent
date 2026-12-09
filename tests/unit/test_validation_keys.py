from backend.analysis import keys, validation


def test_suite_is_generated_from_the_mappings():
    s = validation.suite("TM-O2C-02")
    ids = {c["check_id"] for c in s["checks"]}
    assert {"TM-O2C-02:row_count", "TM-O2C-02:key_unique_migrated", "TM-O2C-02:key_coverage", "TM-O2C-02:null_profile",
            "TM-O2C-02:numeric_totals", "TM-O2C-02:column_diff:customer_key", "TM-O2C-02:referential:customer_key"} <= ids
    assert s["keys"] == ["order_number", "line_number"]
    assert all("cat.uc07." in c["sql"] for c in s["checks"])
    cd = next(c for c in s["checks"] if c["check_id"] == "TM-O2C-02:column_diff:customer_key")
    assert "= -1" in cd["sql"]                       # surrogate keys compared on unknown-member semantics


def _eval(check_id, row):
    s = validation.suite(check_id.split(":")[0])
    c = dict(next(x for x in s["checks"] if x["check_id"] == check_id))
    validation._evaluate(c, row, s)
    return c


def test_evaluate_count_uniqueness_coverage_and_diffs():
    c = _eval("TM-O2C-02:row_count", {"legacy_rows": 48, "migrated_rows": 75})
    assert c["status"] == "fail" and c["metrics"]["difference"] == 27 and "+27" in c["discrepancy"]
    assert _eval("TM-O2C-02:row_count", {"legacy_rows": 5, "migrated_rows": 5})["status"] == "pass"
    assert _eval("TM-O2C-02:key_unique_migrated", {"rows": 75, "distinct_keys": 60})["metrics"]["duplicate_rows"] == 15
    assert _eval("TM-O2C-02:key_coverage", {"missing_in_migrated": 0, "extra_in_migrated": 12})["status"] == "fail"
    s = validation.suite("TM-O2C-02")
    cd = next(x for x in s["checks"] if x["check_id"] == "TM-O2C-02:column_diff:customer_key")
    c = _eval("TM-O2C-02:column_diff:customer_key", {"matched_pairs": 62, f"x_{cd['index']}": 5})
    assert c["status"] == "fail" and "5 of 62" in c["discrepancy"]
    r = _eval("TM-O2C-02:referential:customer_key", {"migrated_orphans": 5, "legacy_orphans": 0})
    assert r["status"] == "fail"


def test_declared_grain_and_duplicate_explanations():
    assert keys.declared_grain("gold_inventory_daily")[0] == ["snapshot_date", "plant_code", "material_number", "storage_location"]
    assert keys.declared_grain("silver_customer")[0] == ["customer_number"]
    assert keys.declared_grain("bronze_sap_vbap")[0] == ["vbeln", "posnr", "_ingest_ts"]
    assert "CDC versions" in keys._explain("silver_customer", ["customer_number"], [{"column": "valid_from"}], 3)
    assert "aggregation" in keys._explain("gold_inventory_daily", ["k"], [{"column": "unrestricted_qty"}, {"column": "qi_qty"}], 10)
    assert "fans out" in keys._explain("gold_sales_order_fact", ["k"], [{"column": "customer_key"}], 11)
