"""Agent loop invariants with a scripted fake model and an in-memory run store (no Lakebase, no serving endpoint)."""
import json
import uuid

import pytest

from backend.agent import runner


class Store:
    def __init__(self, run):
        self.run = run

    def append(self, run_id, step, refs=None):
        step = dict(step)
        step["seq"] = len(self.run["steps"]) + 1
        self.run["steps"].append(step)
        return step["seq"]

    def update(self, run_id, **f):
        self.run.update(f)


def _call(name, args, cid=None):
    return {"id": cid or f"call_{uuid.uuid4().hex[:6]}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def _setup(monkeypatch, script, steps=None):
    run = {"run_id": str(uuid.uuid4()), "actor": "e@x.com", "view_role": "engineer", "prompt": "why does gold_inventory_daily drift?",
           "status": "running", "attempts": 1, "steps": steps or [], "repair_used": False, "usage": {}}
    store = Store(run)
    monkeypatch.setattr(runner, "_claim", lambda rid: dict(run))
    monkeypatch.setattr(runner, "_append", store.append)
    monkeypatch.setattr(runner, "_update", store.update)
    monkeypatch.setattr(runner, "_cancel_requested", lambda rid: False)
    seen = []

    def fake_chat(messages, tools=None, max_tokens=0, **kw):
        seen.append([dict(m) for m in messages])
        msg = script.pop(0)
        return {"message": msg, "usage": {"prompt_tokens": 10}, "latency_ms": 5, "model": "fake"}
    monkeypatch.setattr(runner.llm, "chat", fake_chat)
    return run, seen


GOOD = {"answer_markdown": "`gold_inventory_daily` lost the aggregation of `m_INV_W_INVENTORY_DAILY_F` (TM-INV-01).",
        "citations": [{"kind": "mapping", "id": "TM-INV-01"}],
        "findings": [{"title": "Aggregation missing", "severity": "high", "category": "grain", "table": "gold_inventory_daily",
                      "columns": ["unrestricted_qty"], "evidence_ref": "TM-INV-01:aggregation_missing:1", "description": "rows at batch grain",
                      "root_cause": "no GROUP BY", "recommended_action": "add GROUP BY"}],
        "follow_up_prompts": ["Profile the grain?"]}


def test_grounded_answer_after_a_real_tool_call(monkeypatch):
    script = [{"content": "I will compare the logic.", "tool_calls": [_call("compare_legacy_vs_migrated", {"mapping_id": "TM-INV-01"})]},
              {"content": "", "tool_calls": [_call("final_answer", GOOD)]}]
    run, seen = _setup(monkeypatch, script)
    runner.execute(run["run_id"])
    assert run["status"] == "completed" and run["grounded"] is True and not run["repair_used"]
    kinds = [s["kind"] for s in run["steps"]]
    assert kinds == ["plan", "llm", "tool", "llm", "answer"]
    tool = run["steps"][2]
    assert tool["ok"] and tool["result"]["write_performed"] is False
    assert seen[1][-1]["role"] == "tool"                  # the tool result went back to the model as data


def test_ungrounded_answer_gets_exactly_one_repair_round(monkeypatch):
    bad = dict(GOOD, answer_markdown="`gold_gl_balance` and NB-FGL-01 are broken.", citations=[{"kind": "asset", "id": "NB-FGL-01"}])
    script = [{"content": "", "tool_calls": [_call("final_answer", bad)]}, {"content": "", "tool_calls": [_call("final_answer", bad)]}]
    run, seen = _setup(monkeypatch, script)
    runner.execute(run["run_id"])
    assert run["status"] == "failed" and run["grounded"] is False
    assert [s["kind"] for s in run["steps"]] == ["plan", "llm", "repair", "llm", "rejected"]
    assert "REJECTED" in seen[1][-1]["content"]           # the repair feedback reached the model


def test_repair_round_can_succeed(monkeypatch):
    bad = dict(GOOD, answer_markdown="Also `silver_customer` is wrong.")
    script = [{"content": "", "tool_calls": [_call("final_answer", bad)]},
              {"content": "", "tool_calls": [_call("compare_legacy_vs_migrated", {"mapping_id": "TM-INV-01"})]},
              {"content": "", "tool_calls": [_call("final_answer", GOOD)]}]
    run, _ = _setup(monkeypatch, script)
    runner.execute(run["run_id"])
    assert run["status"] == "completed" and run["repair_used"] is True


def test_schema_violations_are_rejected(monkeypatch):
    extra = dict(GOOD, total_price=12)                    # extra fields are forbidden
    script = [{"content": "", "tool_calls": [_call("final_answer", extra)]}, {"content": "", "tool_calls": [_call("final_answer", extra)]}]
    run, _ = _setup(monkeypatch, script)
    runner.execute(run["run_id"])
    assert run["status"] == "failed" and any("schema" in p for p in run["steps"][-1]["problems"])


def test_budget_and_bad_arguments_return_guidance(monkeypatch):
    from backend.agent import tools
    ctx = tools.RunContext(run_id="r", actor="a", role="engineer", max_tool_calls=1)
    r = tools.execute(ctx, "compare_legacy_vs_migrated", {"mapping_id": "TM-NOPE-9"})
    assert not r["ok"] and json.loads(r["content"])["retryable"] is True and "search_estate" in json.loads(r["content"])["guidance"]
    r2 = tools.execute(ctx, "describe_table", {"table": "gold_gl_balance"})
    assert json.loads(r2["content"])["error"] == "tool budget exhausted"
    rs = tools.execute(tools.RunContext(run_id="r", actor="a", role="engineer"), "run_sql", {"sql": "DELETE FROM gold_gl_balance", "purpose": "x"})
    assert not rs["ok"] and "read-only" in json.loads(rs["content"])["guidance"]


def test_recovery_rebuilds_the_transcript_and_does_not_rerun_tools(monkeypatch):
    first = [{"content": "check", "tool_calls": [_call("compare_legacy_vs_migrated", {"mapping_id": "TM-INV-01"}, "c1")]}]
    run, _ = _setup(monkeypatch, first + [{"content": "", "tool_calls": [_call("final_answer", GOOD)]}])
    runner.execute(run["run_id"])
    persisted = [s for s in run["steps"] if s["kind"] in ("llm", "tool")][:2]   # pretend the app died after the tool step
    run2, seen = _setup(monkeypatch, [{"content": "", "tool_calls": [_call("final_answer", GOOD)]}], steps=persisted)
    runner.execute(run2["run_id"])
    assert run2["status"] == "completed"
    assert [m["role"] for m in seen[0]] == ["system", "user", "assistant", "tool"]      # rebuilt from the steps
    assert sum(1 for s in run2["steps"] if s["kind"] == "tool") == 1                    # the tool was not re-run
    assert any(s["kind"] == "resume" for s in run2["steps"])


def test_create_requires_uuid():
    with pytest.raises(Exception):
        runner.create("not-a-uuid", "a@x.com", "engineer", "hi", None)


def test_every_artifact_type_is_analysable_by_the_tool():
    from backend.agent import tools
    from backend.analysis import estate_repo
    for art in estate_repo.load_estate().artifacts:
        ctx = tools.RunContext(run_id="r", actor="a", role="engineer")
        r = tools.execute(ctx, "analyze_legacy_artifact", {"artifact_id": art["artifact_id"]})
        assert r["ok"], (art["artifact_id"], r["display"])
        assert art["artifact_id"].lower() in r["refs"]


def test_ids_inside_tool_output_are_grounded_but_invented_ones_are_not():
    from backend.agent import grounding, tools
    ctx = tools.RunContext(run_id="r", actor="a", role="engineer")
    tools.execute(ctx, "compare_legacy_vs_migrated", {"mapping_id": "TM-O2C-02"})
    assert "lkp_customer_wid" in ctx.grounded          # a port name quoted in a legacy expression the tool returned
    ok = {"answer_markdown": "Legacy `IIF(ISNULL(LKP_CUSTOMER_WID), -1, ...)` in `m_O2C_W_SALES_ORDER_F`.", "citations": [], "findings": []}
    assert grounding.validate(ok, ctx.grounded) == []
    bad = {"answer_markdown": "Also LKP_MATERIAL_TEXT and NB-ZZZ-09 are wrong.", "citations": [], "findings": []}
    assert len(grounding.validate(bad, ctx.grounded)) == 2
