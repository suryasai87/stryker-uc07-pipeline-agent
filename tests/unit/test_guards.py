import time

import pytest

from backend.agent import confirm, grounding
from backend.agent.redaction import redact, redact_text, register_customer_names
from backend.analysis.sqlguard import SqlRejected, guard
from backend.core.errors import BadRequest, Forbidden


@pytest.mark.parametrize("sql", ["DROP TABLE x", "select 1; select 2", "insert into gold_gl_balance select * from gold_gl_balance",
                                 "select * from other.t", "select * from read_files('/Volumes/x')", "update gold_gl_balance set x = 1",
                                 "select * from system.access.table_lineage", "select * from nope"])
def test_sql_guard_rejects(sql):
    with pytest.raises(SqlRejected):
        guard(sql, {"gold_gl_balance"})


def test_sql_guard_qualifies_and_caps_limit():
    safe, tables = guard("with x as (select * from gold_gl_balance) select * from x limit 5000", {"gold_gl_balance"})
    assert "cat.uc07.gold_gl_balance" in safe and safe.endswith("LIMIT 100") and tables == ["gold_gl_balance"]
    safe, _ = guard("select company_code from gold_gl_balance limit 7", {"gold_gl_balance"})
    assert safe.endswith("LIMIT 7")


def test_grounding_accepts_only_tool_returned_ids():
    grounded = {"gold_sales_order_fact", "tm-o2c-02:row_count", "rpt-o2c-01", "vr-1a2b3c4d"}
    ok = {"answer_markdown": "`gold_sales_order_fact` drifts (TM-O2C-02:row_count, VR-1A2B3C4D); `gold_sales_order_fact.customer_key` "
                             "feeds RPT-O2C-01. Tool `profile_keys` was used.",
          "citations": [{"kind": "asset", "id": "RPT-O2C-01"}],
          "findings": [{"table": "gold_sales_order_fact", "columns": ["customer_key"], "evidence_ref": "TM-O2C-02:row_count"}]}
    assert grounding.validate(ok, grounded) == []
    bad = {"answer_markdown": "Also `gold_gl_balance` and NB-FGL-01 are wrong.", "citations": [{"kind": "table", "id": "silver_customer"}],
           "findings": [{"table": "gold_sales_order_fact", "columns": ["made_up"], "evidence_ref": "VR-FFFFFFFF"}]}
    problems = grounding.validate(bad, grounded)
    joined = " ".join(problems)
    for needle in ("gold_gl_balance", "NB-FGL-01", "silver_customer", "made_up", "VR-FFFFFFFF"):
        assert needle in joined
    assert "only repair round" in grounding.repair_message(problems)


def test_confirmation_token_is_signed_bound_and_expiring():
    tok, claims = confirm.issue({"actor": "a@x.com", "fingerprint": "f1", "idem": "k1"}, ttl_s=60)
    assert confirm.verify(tok, "a@x.com")["fingerprint"] == "f1"
    with pytest.raises(Forbidden):
        confirm.verify(tok, "b@x.com")
    payload, sig = tok.split(".")
    with pytest.raises(BadRequest):
        confirm.verify(payload + "." + sig[:-2] + "AA", "a@x.com")
    old, _ = confirm.issue({"actor": "a@x.com"}, ttl_s=30)
    import json, base64, hmac, hashlib
    body = json.loads(base64.urlsafe_b64decode(old.split(".")[0] + "=="))
    body["exp"] = int(time.time()) - 5
    p = base64.urlsafe_b64encode(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).decode().rstrip("=")
    s = base64.urlsafe_b64encode(hmac.new(confirm._key(), p.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    with pytest.raises(BadRequest):
        confirm.verify(f"{p}.{s}", "a@x.com")


def test_redaction_masks_credentials_always_and_names_for_viewers():
    text = "export PMPASS='Inf0rm@tica#2019'\nexport ORA_CONN=\"o2c_dw/Welcome_2021@ORADWPRD\"\npmcmd -u x -p secret1 wf\nDB_PASSWORD = \"x1\""
    out = redact_text(text, "admin")
    for secret in ("Inf0rm@tica#2019", "Welcome_2021", "secret1", "x1\""):
        assert secret not in out
    register_customer_names(["Klinikum Rheinland"])
    assert redact({"customer_name": "Klinikum Rheinland", "note": "Klinikum Rheinland ordered"}, "viewer") == \
        {"customer_name": "K***", "note": "K*** ordered"}
    assert redact({"customer_name": "Klinikum Rheinland"}, "engineer") == {"customer_name": "Klinikum Rheinland"}
