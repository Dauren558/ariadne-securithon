import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import pytest

from fabric import Fabric
from soc.catalog import CaseScript, Catalog
from soc.datasets import MAX_BYTES, MAX_ROWS, import_bundle, list_bundles, open_bundle, read_csv_files
from soc.language import run


@pytest.fixture
def db_path():
    with TemporaryDirectory() as root:
        yield Path(root) / "snapshots.db"


def test_import_realistic_data_without_simulated_alert(db_path):
    path = Path(__file__).resolve().parents[1] / "examples" / "office.json"
    payload = json.loads(path.read_text(encoding="utf8"))
    metadata = import_bundle(db_path, payload)
    assert metadata["tables"] == {key:len(rows) for key, rows in payload["tables"].items()}
    catalog = open_bundle(db_path, metadata["id"])
    assert isinstance(catalog, Catalog)
    assert catalog.metadata == metadata
    assert not catalog.verdicts
    assert {t.name for t in catalog.tables} == set(payload["tables"])
    with Fabric(catalog.alerts, catalog.tables) as engine:
        # Independent histories. A missing approval or receipt must not hide the transfer.
        rows = engine.select("""
            SELECT t.tx, p.actor, u.display_name, d.filename, t.recipient, t.sent_at,
                   a.ticket, r.receipt
            FROM transfers t
            LEFT JOIN processes p ON p.run_id=t.run_id
            LEFT JOIN users u ON u.actor=p.actor
            LEFT JOIN documents d ON d.document=t.document
            LEFT JOIN approvals a ON a.actor=p.actor AND a.document=t.document
                AND a.recipient=t.recipient AND a.valid_from<=t.sent_at AND t.sent_at<a.valid_until
            LEFT JOIN receipts r ON r.tx=t.tx AND r.service=t.recipient AND r.document=t.document
            ORDER BY t.sent_at
        """)
        assert [(r["tx"],r["ticket"],r["receipt"]) for r in rows] == [
            ("T-41","A-06","R-10"), ("T-42","A-07","R-11"),
            ("T-43","A-08",None), ("T-44",None,"R-12"),
        ]
        assert rows[1]["display_name"] == rows[3]["display_name"] == "Редактор 01"
    observed = catalog.execute(CaseScript(command="SHOW", table="processes"))["rows"]
    assert observed[0]["scope_id"] == metadata["id"]
    assert all(r["state"] is None and r["collected_at"] is None for r in observed)


def test_snapshot_is_independent_of_input_and_reader_mutation(db_path):
    assert list_bundles(db_path) == []
    data = {"name":"Терминал", "tables":{"shipments":[{"id":1}, {"id":2, "note":"Текст O'Malley"}]}}
    first = import_bundle(db_path,data)
    data["tables"]["shipments"][0]["id"] = 55
    second = import_bundle(db_path,data)
    assert list_bundles(db_path) == [second,first]
    assert first["id"] != second["id"]
    catalog = open_bundle(db_path, first["id"])
    t = catalog.tables[0]
    read = list(t.read(first["id"]))
    assert read[0] == {"id":1, "note":None}
    read[0]["id"] = 4
    assert next(t.read(first["id"]))["id"] == 1
    with pytest.raises(ValueError):
        list(t.read(second["id"]))
    with pytest.raises(KeyError):
        open_bundle(db_path,"absent")


def test_explicit_empty_source_is_different_from_absent(db_path):
    meta = import_bundle(db_path, {"name":"Снимок входов","tables":{"logins":[]}})
    catalog = open_bundle(db_path, meta["id"])
    assert [t.name for t in catalog.tables] == ["logins"]
    assert catalog.execute(CaseScript(command="SHOW",table="logins"))["rows"] == []


@pytest.mark.parametrize("bad", [
    {}, {"shipments":[]}, {"sqlite_master":[{"id":1}]}, {"scopes":[{"id":1}]},
    {"bad.name":[{"id":1}]}, {"rows":[{"scope_id":"provided"}]},
    {"test":[{"bad key":0}]}, {"test": ["test"]}, {"test":[{"nested":[1,2]}]},
    {"test":[{"infinite":float("inf")}]}, {"items":[{"v":2**100}]},
    {"test":[{"id":r} for r in range(10_001)]},
    {"test":[{"col"+str(i):1 for i in range(65)}]},
    {"test":[{"v":"z"*16000}]*525},
])
def test_invalid_import_rejected_before_writing(db_path,bad):
    with pytest.raises(ValueError):
        import_bundle(db_path,{"name":"Неверный формат","tables":bad})
    assert list_bundles(db_path) == []


def test_integrity_error(db_path):
    meta = import_bundle(db_path, {"name":"Статистика","tables":{"counters":[{"value":1}]}})
    con = sqlite3.connect(db_path)
    try:
        with con:
            con.execute("UPDATE bundles SET payload = ?", ('{"counters":[{"value":2}]}',))
    finally:
        con.close()
    with pytest.raises(ValueError, match="изменён"):
        open_bundle(db_path,meta["id"])
    with pytest.raises(ValueError, match="изменён"):
        list_bundles(db_path)


def test_csv_ten_thousand_rows_and_strict_upper_bound(db_path):
    text = "stock_id,bin\n" + "".join(f"{i:05d},{i % 100}\n" for i in range(10_000))
    data = read_csv_files([{"name": "stock.csv", "text": text}])
    info = import_bundle(db_path, data)
    assert info["tables"] == {"stock": 10_000} and MAX_ROWS == 10_000
    cat = open_bundle(db_path, info["id"])
    assert run(cat, "FROM stock | COUNT")["rows"] == [{"count": 10_000}]
    assert run(cat, "FROM stock | WHERE stock_id = '09999' | SELECT bin")["rows"] == [{"bin": "99"}]
    with pytest.raises(ValueError, match="10000"):
        read_csv_files([{"name": "stock.csv", "text": text + "10000,0\n"}])


def test_snapshot_byte_limit_is_utf8_size_not_character_count(db_path):
    assert MAX_BYTES == 8 * 1024 * 1024
    rows = [{"text": "Я" * 16_000}] * 256
    payload = {"name": "Документы", "tables": {"items": rows}}
    info = import_bundle(db_path, payload)
    assert info["tables"] == {"items": 256}
    rows.extend(rows[:10])
    with pytest.raises(ValueError, match="8 МиБ"):
        import_bundle(db_path, payload)
    assert list_bundles(db_path) == [info]
