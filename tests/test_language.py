"""CaseScript integration tests. No host inspection or external services."""
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

import pytest

from fabric import Table
from soc.catalog import Catalog
from soc.datasets import _BundleCatalog
from soc.domain import Alert, Observation, Probe
from soc.language import run, schema


class Sensor:
    """Local deterministic read adapter with the same interface as a live sensor."""

    def __init__(self):
        self.calls = []

    def read(self, q):
        self.calls.append(q.probe)
        if q.probe == Probe.LOGINS:
            raise ConnectionError()
        raw = {
            Probe.PROCESS: dict(program="worker.py", name="python.exe", pid=72),
            Probe.NETWORK: dict(links=[dict(pid=72, tx="T3", service="vault")]),
        }[q.probe]
        return Observation(query=q, source="test", state="ok", summary="Снимок", raw=raw)


def _live():
    alert = Alert(id="a"*12, rule="transfer", node="lab-01", session="c"*12,
                  occurred_at="2026-01-01T12:00:00+00:00")
    return Catalog.live(alert, Sensor())


def test_reads_only_requested_tables_and_binds_arguments():
    cat = _live()
    assert len(schema(cat)) == 12
    assert not cat.sensor.calls
    r = run(cat, "FROM processes | WHERE program = 'worker.py' AND pid > 12 "
                 "| SELECT name, pid | ORDER BY pid DESC | LIMIT 10")
    assert r["rows"] == [{"name": "python.exe", "pid": 72}]
    assert r["columns"] == ["name", "pid"]
    assert r["params"] == {"p1":"worker.py", "p2":12, "limit":10}
    assert "worker.py" not in r["sql"]
    assert r["tables"] == ["processes"] and cat.sensor.calls == [Probe.PROCESS]
    missing = run(cat, "FROM logins | COUNT")
    assert missing["rows"] == [{"count": 0}]
    assert missing["missing"] == [{"case_id":"a"*12,"source":"logins","state":"unknown"}]


def test_archive_deliveries_and_activity():
    cat = _live()
    run(cat, "FROM processes | LEFT JOIN connections ON processes.pid = connections.pid")
    alert = next(iter(cat.alerts.values()))
    records = list(cat.facts[alert.id].values())
    q = records[0].query.model_copy(update={"probe":Probe.RECEIPT})
    records.append(Observation(query=q, source="test", state="ok", summary="Квитанции", raw={
        "receipts":[dict(receipt="R1", tx="T3", service="vault"),
                    dict(receipt="R2", tx=None, service="stage")]}))
    history = Catalog.archive([dict(alert=alert.model_dump(), verdict="review",
        observations=[dict(o.model_dump(), ref=o.ref) for o in records])])
    assert "attribution" in schema(history)["deliveries"]
    r = run(history, "FROM deliveries | WHERE pid IS NULL | SELECT receipt, recipient, pid")
    assert r["rows"] == [{"receipt":"R2", "recipient":"stage", "pid":None}]
    assert {item["source"] for item in r["missing"]} == {"permissions","logins","file_changes"}
    assert run(history, "FROM activity | SELECT program, verdict")["rows"] == [
        {"program":"worker.py","verdict":"review"}]


def test_join_is_scoped_and_preserves_missing_rows():
    cat = Catalog({"one":None, "two":None}, {})
    cat.tables = [
        Table("gates", ("permit", "truck"), lambda scope: [{"permit":7,"truck":scope}]),
        Table("orders", ("permit", "vendor"),
              lambda scope: [{"permit":7,"vendor":"A"}] if scope == "one" else []),
    ]
    assert set(schema(cat)) == {"gates","orders"}
    q = "FROM gates | LEFT JOIN orders ON gates.permit = orders.permit"
    r = run(cat, q + " | SELECT truck, vendor | ORDER BY truck")
    assert r["rows"] == [{"truck":"one","vendor":"A"},{"truck":"two","vendor":None}]
    assert run(cat, q + " | WHERE orders.vendor IS NULL | SELECT truck")["rows"] == [{"truck":"two"}]
    assert run(cat, q + " | WHERE orders.vendor IS NOT NULL | COUNT")["rows"] == [{"count":1}]
    assert {"orders.permit","gates.permit"} <= set(run(cat, q)["columns"])
    with pytest.raises(ValueError, match="Уточните таблицу"):
        run(cat, q + " | SELECT permit")


def test_groups_and_strings_in_custom_tables():
    cat = _BundleCatalog({"id":"bundle"}, {"traffic":[
        {"id":1,"service":"Архив", "label":"O'Brien | AND clock"},
        {"id":2,"service":"Архив", "label":"документ"},
        {"id":3,"service":"Клиент", "label":"123"},
    ]})
    groups = run(cat, "from traffic | group by service | order by count desc")
    assert groups["rows"] == [{"service":"Архив", "count":2},{"service":"Клиент","count":1}]
    r = run(cat, "FROM traffic | WHERE label = 'O''Brien | AND clock' AND service CONTAINS 'архи' "
                 "| SELECT id")
    assert r["rows"] == [{"id":1}]
    r = run(cat, 'FROM traffic | WHERE id != 3 AND id >= -1.5 AND service != "test" '
                 '| ORDER BY id DESC | LIMIT 1')
    assert r["truncated"] and r["rows"][0]["id"] == 2
    q = run(cat, "FROM traffic | WHERE label CONTAINS 'x''; DROP TABLE traffic; --' | COUNT")
    assert q["rows"] == [{"count":0}] and "DROP" not in q["sql"]
    assert run(cat, "FROM traffic | COUNT")["rows"] == [{"count":3}]


@pytest.mark.parametrize("text", [
    "", "SELECT * FROM processes", "FROM scopes", "FROM sqlite_master",
    "FROM unknown", "FROM processes | WHERE pid = 1 OR 1 = 1",
    "FROM processes | WHERE pid IS 3", "FROM processes | WHERE pid = 'unterminated",
    "FROM processes; DROP TABLE alerts", "FROM processes | SELECT sqlite_version()",
    "FROM processes | SELECT pid, pid", "FROM processes | SELECT password",
    "FROM processes | ORDER BY nonexistent", "FROM processes | LIMIT 0",
    "FROM processes | LIMIT 201", "FROM processes | WHERE name = NULL",
    "FROM processes | WHERE pid = 999999999999999999999999",
    "FROM processes | LEFT JOIN connections ON processes.pid = processes.pid",
    "FROM processes | GROUP BY pid | SELECT name", "FROM processes | COUNT | SELECT name",
    "FROM processes | WHERE pid < 20 -- comment", "FROM processes | LIMIT 1 | COUNT",
    "FROM processes | WHERE pid = (SELECT 1)", "FROM processes |",
])
def test_invalid_input_rejected_before_adapter_io(text):
    cat = _live()
    with pytest.raises(ValueError, match="[а-яА-Я]"):
        run(cat, text)
    assert not cat.sensor.calls


@pytest.mark.parametrize("tail", [
    "| OFFSET 2", "| LIMIT 20 OFFSET", "| LIMIT 20 OFFSET -1",
    "| LIMIT 20 OFFSET 0.5", "| LIMIT 20 OFFSET 9223372036854775808",
    "| LIMIT 20 OFFSET 1 | OFFSET 2", "| LIMIT 20 OFFSET 2 | COUNT",
])
def test_invalid_offset_rejected_before_io(tail):
    cat = _live()
    with pytest.raises(ValueError):
        run(cat, "FROM processes " + tail)
    assert not cat.sensor.calls


@pytest.mark.parametrize("bad", [True, 1.2, -1, "3", 2**63])
def test_invalid_page_override_rejected_before_io(bad):
    cat = _live()
    with pytest.raises(ValueError, match="OFFSET"):
        run(cat, "FROM processes", offset=bad)
    assert not cat.sensor.calls


def test_pages_with_ties_external_override_and_empty_tail():
    cat = _BundleCatalog({"id": "s"}, {"stock": [
        {"rowid": 1000-i, "zone": i % 3} for i in range(401)]})
    script = "FROM stock | SELECT rowid | ORDER BY zone | LIMIT 200"
    first = run(cat, script)
    second = run(cat, script + " OFFSET 200")
    last = run(cat, script + " | OFFSET 400")
    assert (first["prev_offset"], first["offset"], first["next_offset"]) == (None, 0, 200)
    assert (second["prev_offset"], second["offset"], second["next_offset"]) == (0, 200, 400)
    assert (last["prev_offset"], last["offset"], last["next_offset"]) == (200, 400, None)
    assert first["truncated"] and second["truncated"] and not last["truncated"]
    assert [r["rowid"] for r in first["rows"] + second["rows"] + last["rows"]] == [
        1000-i for i in sorted(range(401), key=lambda i: i % 3)]
    assert run(cat, script + " OFFSET 20", offset=400) == last
    assert run(cat, script + " OFFSET 20", offset=0)["rows"] == first["rows"]
    assert run(cat, script, offset=401)["rows"] == []
    assert run(cat, "FROM stock | COUNT | LIMIT 1 OFFSET 1")["rows"] == []


def test_native_backend_receives_only_the_validated_bound_query():
    cat = _live()
    calls = []

    def compiled(sql, params):
        calls.append((sql, params))
        return [{"pid": i} for i in range(201)]

    cat.execute_compiled = compiled
    with pytest.raises(ValueError):
        run(cat, "FROM processes | WHERE missing = 'x'")
    assert not calls
    result = run(cat, "FROM processes | WHERE program = 'sensitive' | SELECT pid | LIMIT 200 OFFSET 100")
    (sql, params), = calls
    assert sql.startswith("SELECT") and "sensitive" not in sql and "OFFSET :offset" in sql
    assert params == {"p1": "sensitive", "limit": 200, "offset": 100}
    assert not cat.sensor.calls
    assert len(result["rows"]) == 200 and result["next_offset"] == 300


def test_full_10k_snapshot_indexed_lookup_join_count_and_last_page():
    cat = _BundleCatalog({"id": "bench"}, {
        "orders": [{"order_id": i, "sku": f"K{i:05d}", "zone": i % 5} for i in range(10_000)],
        "goods": [{"sku": f"K{i:05d}", "label": f"item{i}"} for i in reversed(range(10_000))],
        "unused": [{"id": 0}],
    })
    timings = {}

    def measure(label, query):
        start = perf_counter()
        answer = run(cat, query)
        timings[label] = round((perf_counter() - start) * 1000, 2)
        return answer

    key = "FROM orders | WHERE order_id = 9999 | SELECT sku"
    lookup = measure("cold_key", key)
    assert lookup["rows"] == [{"sku": "K09999"}] and lookup == measure("warm_key", key)
    assert measure("count", "FROM orders | COUNT")["rows"] == [{"count": 10_000}]
    assert run(cat, "FROM orders | GROUP BY zone")["rows"] == [
        {"zone": i, "count": 2000} for i in range(5)]
    join = "FROM orders | LEFT JOIN goods ON orders.sku = goods.sku"
    total = measure("cold_join", join + " | COUNT")
    assert total["rows"] == [{"count": 10_000}] and total == measure("warm_join", join + " | COUNT")
    page = measure("last_page", join + " | SELECT order_id, label | LIMIT 200 OFFSET 9800")
    assert page["rows"] == [{"order_id": i, "label": f"item{i}"} for i in range(9800, 10_000)]
    assert not page["truncated"] and page["next_offset"] is None
    with cat.query_engine() as engine:
        assert engine.pending == {"unused"}
        for result in [lookup, total]:
            plan = engine.db.execute("EXPLAIN QUERY PLAN " + result["sql"], result["params"])
            assert any("SEARCH" in row["detail"] and "_key" in row["detail"] for row in plan)
    print("CaseScript 2 x 10,000 rows, ms", timings)


def test_one_to_many_count_and_orphan_rows_beyond_page_one():
    cat = _BundleCatalog({"id": "test"}, {
        "orders": [{"sku": i} for i in range(600)],
        "shipments": [{"sku": i // 2} for i in range(600)],
    })
    join = "FROM orders | LEFT JOIN shipments ON orders.sku = shipments.sku"
    assert run(cat, join + " | COUNT")["rows"] == [{"count": 900}]
    gaps = join + " | WHERE shipments.sku IS NULL"
    assert run(cat, gaps + " | COUNT")["rows"] == [{"count": 300}]
    result = run(cat, gaps + " | SELECT orders.sku | LIMIT 200 OFFSET 200")
    assert result["rows"] == [{"sku": i} for i in range(500, 600)]


def test_one_snapshot_supports_parallel_readers_without_page_or_scope_leaks():
    cat = _BundleCatalog({"id": "test"}, {"accounts": [{"id": i} for i in range(1000)]})
    query = "FROM accounts | SELECT id | LIMIT 100"
    with ThreadPoolExecutor(max_workers=4) as pool:
        pages = list(pool.map(lambda n: run(cat, query, offset=n), range(0, 1000, 100)))
    assert [row["id"] for page in pages for row in page["rows"]] == list(range(1000))
