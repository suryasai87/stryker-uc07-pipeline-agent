from backend import datamodel, tickets
from backend.analysis import estate_repo
from backend.core.identity import Actor
from backend.core.migrations import REQUIRED_INDEXES, SEED_TICKETS, ddl


def _payload():
    data, _src = datamodel.payload()
    return data


def test_every_table_is_in_exactly_one_domain(monkeypatch):
    data = _payload()
    ids = [t["table"] for s in data["schemas"] for t in s["tables"]] + [f"{data['lakebase']['schema']}.{t['name']}" for t in data["lakebase"]["tables"]]
    placed = [t for d in data["domains"] for t in d["tables"]]
    assert sorted(placed) == sorted(ids) and len(placed) == len(set(placed))


def test_relationship_endpoints_exist():
    data = _payload()
    cols = {t["table"]: {c["name"] for c in t["columns"]} for s in data["schemas"] for t in s["tables"]}
    cols |= {f"{data['lakebase']['schema']}.{t['name']}": {c["name"] for c in t["columns"]} for t in data["lakebase"]["tables"]}
    for r in data["relationships"]:
        for end in (r["from"], r["to"]):
            if ".(" in end:
                table, rest = end.split(".(")
                names = rest.rstrip(")").split(",")
            else:
                table, name = end.rsplit(".", 1)
                names = [name]
            assert table in cols, end
            assert set(names) <= cols[table], end
    assert len(data["architecture"]["nodes"]) >= 10 and data["architecture"]["edges"]


def test_ddl_has_the_write_boundary_indexes_and_seeds_are_small():
    text = " ".join(ddl("s"))
    for idx in REQUIRED_INDEXES:
        assert idx in text
    assert "WHERE status NOT IN ('VERIFIED','REJECTED')" in text
    assert 1 <= len(SEED_TICKETS) <= 100


def test_role_gated_ticket_actions():
    eng, stw, view = (Actor("e@x.com", ["engineer"]), Actor("s@x.com", ["steward"]), Actor("v@x.com", []))
    assert tickets.allowed_actions("OPEN", view) == []
    assert "triage_approve" not in tickets.allowed_actions("OPEN", eng) and "comment" in tickets.allowed_actions("OPEN", eng)
    assert {"triage_approve", "triage_override", "triage_reject", "assign"} <= set(tickets.allowed_actions("OPEN", stw))
    assert tickets.allowed_actions("TRIAGED", eng) == ["start", "comment"]
    assert "verify" in tickets.allowed_actions("RESOLVED", stw) and "verify" not in tickets.allowed_actions("RESOLVED", eng)


def test_fingerprint_and_related_checks():
    f1 = tickets._fingerprint("gold_x", "duplicate_key", ["b", "a"], "TM-1")
    assert f1 == tickets._fingerprint("gold_x", "duplicate_key", ["A", "B"], "TM-1") and len(f1) == 20
    assert tickets._related_checks("TM-O2C-02", "lookup_default", ["customer_key"], "x") == ["TM-O2C-02:column_diff:customer_key"]
    assert tickets._related_checks(None, "other", [], "TM-O2C-02:row_count") == ["TM-O2C-02:row_count"]
    assert tickets._related_checks("TM-O2C-02", "duplicate_key", [], "VR-1") == ["TM-O2C-02:key_unique_migrated"]
    assert estate_repo.load_estate().mapping_for_table("gold_inventory_daily")["mapping_id"] == "TM-INV-01"
