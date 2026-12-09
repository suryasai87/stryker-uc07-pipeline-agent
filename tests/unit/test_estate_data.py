from backend.estate import data as d


def test_every_generated_table_has_1_to_100_rows():
    for t in d.all_static_tables():
        assert 1 <= len(t.rows) <= 100, t.name
        assert all(len(r) == len(t.columns) for r in t.rows), t.name
        assert t.comment and all(c.comment for c in t.columns), t.name


def test_generation_is_deterministic():
    a = [(t.name, t.rows) for t in d.all_static_tables()]
    b = [(t.name, t.rows) for t in d.all_static_tables()]
    assert a == b


def test_planted_scenarios_exist():
    assert sum(1 for h in d.ORDER_HEADERS if h[6] == "C") == 4                          # cancelled orders
    assert sum(1 for i in d.ORDER_ITEMS if i[6] == "Z1") == 2                            # rejected lines
    keys = [(i[0], i[1]) for i in d.ORDER_ITEMS]
    assert len(keys) - len(set(keys)) == 2                                               # CDC replays
    assert sum(1 for r in d.BATCH_STOCK if r[4] is None) == 4                            # null unrestricted stock
    assert {h[3] for h in d.ORDER_HEADERS} & set(d.ONE_TIME_CUSTOMERS)                   # unmatched customers
    assert len(d.CUSTOMER_UPDATES) == 3                                                  # CDC customer versions
    assert any(i[2] is None for i in d.ORDER_ITEMS)                                      # null material (router)


def test_legacy_logic_matches_the_mapping_rules():
    kna1 = d._bronze_kna1().rows
    cust = d.legacy_customer_dim(kna1)
    assert cust[0][0] == -1 and len({c[1] for c in cust}) == len(cust)                   # unknown member + unique key
    fact, err = d.legacy_sales_order_fact(d.ORDER_HEADERS, d.ORDER_ITEMS, cust)
    assert len(err) == 1 and err[0][4] == "MATERIAL_MISSING"
    assert len({(f[1], f[2]) for f in fact}) == len(fact)                                # grain holds in legacy
    assert any(f[4] == -1 for f in fact)                                                 # unmatched -> -1
    inv = d.legacy_inventory_daily(d.BATCH_STOCK)
    assert len({(r[0], r[1], r[2], r[3]) for r in inv}) == len(inv)
    assert all(r[4] is not None for r in inv)                                            # NVL(...,0)
    gl = d.legacy_gl_balance(d.GL_LINES)
    assert len({(r[0], r[1], r[2], r[3]) for r in gl}) == len(gl)
