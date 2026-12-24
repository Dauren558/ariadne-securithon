import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from fabric import Fabric
from soc.datasets import import_bundle, open_bundle
from soc.reconcile import COLUMNS, audit, compatible, view


@pytest.fixture
def office():
    return json.loads((Path(__file__).resolve().parents[1] / "examples" / "office.json").read_text("utf8"))["tables"]


@pytest.fixture
def load():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "office.db"
        def bundle(tables):
            meta = import_bundle(path, {"name":"Документы", "tables":tables})
            return open_bundle(path, meta["id"])
        yield bundle


def results(load, tables):
    return {item["tx"]:item for item in audit(load(tables))}


def test_office_rules_and_provenance(load, office):
    del office["users"]
    catalog = load(office)
    assert compatible(catalog)
    rows = audit(catalog)
    assert all(set(item) == set(COLUMNS) and item["refs"] for item in rows)
    result = {r["tx"]:r for r in rows}
    assert result["T-41"]["finding"] == result["T-42"]["finding"] == "allowed"
    assert result["T-41"]["node"] == "office-01"
    assert result["T-43"]["node"] == "desk-02"  # same PID, different run
    assert result["T-43"]["finding"] == "unconfirmed"
    assert result["T-43"]["attribution"] == "missing"
    late = result["T-44"]
    assert (late["finding"], late["permission"], late["attribution"]) == (
        "late_delivery","expired","linked")
    assert set(late["refs"]) == {"transfers:4","receipts:3","approvals:2","documents:2","processes:2"}


def test_lazy_journal_and_sql(load, office):
    catalog = load(office)
    journal = view(catalog)
    catalog.tables.append(journal)
    with Fabric(catalog.alerts, catalog.tables) as db:
        rows = db.select("""SELECT j.tx,u.display_name,j.refs FROM journal j
                            JOIN users u ON j.actor=u.actor WHERE j.finding='late_delivery'""")
    assert len(rows) == 1 and rows[0]["tx"] == "T-44"
    assert "transfers:4" in rows[0]["refs"] and rows[0]["display_name"] == "Редактор 01"
    with pytest.raises(ValueError):
        list(journal.read("other"))


def test_incompatible_schema(load, office):
    del office["documents"]
    c = load(office)
    assert not compatible(c)
    with pytest.raises(ValueError):
        audit(c)


def test_timezone_and_half_open_intervals(load, office):
    office["approvals"][1].update(valid_from="2026-12-24T04:47:03Z",
        valid_until="2026-12-24T01:06:16-04:00")
    result = results(load,office)
    assert result["T-42"]["permission"] == "allowed"
    assert result["T-44"]["permission"] == "expired"
    office["approvals"][1]["valid_from"] = "2026-12-24T04:49:03+00:00"
    early = results(load,office)["T-42"]
    assert early["permission"] == "early" and early["finding"] == "review"


@pytest.mark.parametrize("table,index,key,value,expected", [
    ("processes",1,"started_at","2026-12-24T09:55:00+05:00","conflict"),
    ("transfers",1,"sent_at","2026-12-24T09:47:03","unknown"),
    ("receipts",1,"accepted_at","2026-12-24T04:47:02Z","conflict"),
    ("receipts",1,"accepted_at","broken","unknown"),
    ("receipts",1,"document","D-21","conflict"),
    ("receipts",1,"service","another","conflict"),
    ("receipts",1,"bytes",99,"conflict"),
    ("receipts",1,"bytes",None,"unknown"),
])
def test_bad_evidence_cannot_authorize_delivery(load,office,table,index,key,value,expected):
    office[table][index][key] = value
    r = results(load,office)["T-42"]
    assert r["attribution"] == expected and r["finding"] == "review"


@pytest.mark.parametrize("change", [
    {"actor":"other"}, {"document":"D-23"}, {"recipient":"archive"}, {"decision":"denied"},
    {"valid_from":"2026-12-24T15:00:00+05:00"}, {"valid_until":None},
])
def test_unknown_permission(load,office,change):
    office["approvals"][1].update(change)
    r = results(load,office)["T-42"]
    assert r["permission"] == "unknown" and r["finding"] == "review"


def test_overlapping_grants(load, office):
    office["approvals"].append(dict(office["approvals"][1],ticket="A-09"))
    r = results(load,office)["T-42"]
    assert r["permission"] == "unknown" and r["ticket"] is None
    assert {"approvals:2","approvals:4"} <= set(r["refs"])


def test_consecutive_grants(load,office):
    office["approvals"].append(dict(office["approvals"][1],ticket="A-09",
        valid_from="2026-12-24T10:00:00+05:00",valid_until="2026-12-24T11:00:00+05:00"))
    result = results(load,office)
    assert result["T-42"]["ticket"] == "A-07"
    assert result["T-44"]["ticket"] == "A-09"
    assert result["T-44"]["finding"] == "allowed"


def test_ambiguous_transfer_and_unrelated_receipt(load, office):
    office["transfers"].append(dict(office["transfers"][1], run_id="P-83"))
    office["receipts"].append(dict(office["receipts"][1],tx="T-45",receipt="R-13"))
    rows = audit(load(office))
    repeated = [r for r in rows if r["tx"] == "T-42"]
    assert all(r["attribution"] == "conflict" and r["finding"] == "review" for r in repeated)
    assert next(r for r in repeated if r["receipt"]=="R-11")["actor"] is None
    orphan = next(r for r in rows if r["receipt"]=="R-13")
    assert orphan["permission"] == "unknown" and orphan["finding"] == "review"
    assert orphan["actor"] is None and "receipts:4" in orphan["refs"]


def test_multiple_receipts_are_preserved(load, office):
    office["receipts"].append(dict(office["receipts"][0],receipt="R-22"))
    found = [r for r in audit(load(office)) if r["tx"] == "T-41"]
    assert {r["receipt"] for r in found} == {"R-10","R-22"}
    assert all(r["attribution"]=="conflict" for r in found)
    assert all({"receipts:1", "receipts:4"} <= set(r["refs"]) for r in found)


def test_empty_receipts(load, office):
    office["receipts"] = []
    rows = audit(load(office))
    assert len(rows) == 4 and all(r["finding"] == "unconfirmed" for r in rows)


def test_receipts_have_priority_at_row_limit(load, office):
    office["receipts"] = [dict(office["receipts"][0],tx=f"other-{n}",receipt=f"other-{n}") for n in range(200)]
    rows = audit(load(office))
    assert len(rows) == 200 and all(r["finding"]=="review" for r in rows)
    assert len({r["receipt"] for r in rows}) == 200
