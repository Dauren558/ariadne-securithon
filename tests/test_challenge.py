import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from fabric import Table
from soc import reconcile
from soc.catalog import Catalog
from soc.challenge import evaluate
from soc.datasets import import_bundle, open_bundle


@pytest.fixture
def office():
    path = Path(__file__).resolve().parents[1] / "examples" / "office.json"
    return json.loads(path.read_text(encoding="utf8"))["tables"]


def bundle(tables):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "data.db"
        meta = import_bundle(path, {"name": "Офис", "tables": tables})
        cat = open_bundle(path, meta["id"])
    cat.reconciled = reconcile.compatible(cat)
    if cat.reconciled:
        cat.tables.append(reconcile.view(cat))
    return cat


def cells(cat):
    scope = next(iter(cat.alerts))
    return {(f"{t.name}:{i}", k): v for t in cat.tables if t.name in reconcile.REQUIRED
            for i, row in enumerate(t.read(scope), 1) for k, v in row.items()}


def test_one_observed_cell_per_independent_run_and_no_mutation(office, monkeypatch):
    cat = bundle(office)
    saved = cells(cat)
    audit = reconcile.audit
    original = audit(cat)
    diffs = []

    def observe(copy):
        assert copy is not cat
        values = cells(copy)
        assert values.keys() == saved.keys()
        diffs.append({key: value for key, value in values.items() if value != saved[key]})
        return audit(copy)

    monkeypatch.setattr(reconcile, "audit", observe)
    result = evaluate(cat, "T-44")
    assert result["tx"] == "T-44" and result["original"] == "late_delivery"
    assert diffs == [{}] + [{(t["ref"], t["field"]): None} for t in result["trials"]]
    assert cells(cat) == saved and audit(cat) == original
    target = next(row for row in original if row["tx"] == "T-44")
    tests = {(t["ref"], t["field"]): t for t in result["trials"]}
    assert len(tests) == len(result["trials"])
    for key in [("receipts:3", "receipt"), ("approvals:2", "valid_until"),
                ("processes:2", "run_id"), ("processes:2", "pid"),
                ("documents:2", "bytes"), ("transfers:4", "sent_at")]:
        assert tests[key]["changed"] and tests[key]["after"] == "review"
    control = tests["documents:2", "filename"]
    assert not control["changed"] and control["after"] == "late_delivery"
    for t in result["trials"]:
        assert t["before"] == result["original"]
        assert t["ref"] in target["refs"] and t["ref"].startswith(t["table"] + ":")
        assert t["changed"] == (t["before"] != t["after"])
        assert "Скрыли" in t["explanation"]


def test_allowed_transfer_and_optional_fingerprint(office):
    office["documents"][0]["content_sha256"] = "a" * 64
    office["receipts"][0]["content_sha256"] = "a" * 64
    cat = bundle(office)
    result = evaluate(cat, "T-41")
    assert result["original"] == "allowed"
    trial, = [t for t in result["trials"] if t["field"] == "content_sha256"]
    assert trial["ref"] == "receipts:1" and trial["after"] == "review"
    assert "a" * 64 not in json.dumps(result)
    assert evaluate(cat, "T-41") == result


def test_absence_of_receipt_never_creates_receipt_or_delivery(office):
    office["receipts"] = []
    result = evaluate(bundle(office), "T-43")
    assert result["original"] == "unconfirmed" and result["trials"]
    for item in result["trials"]:
        assert item["table"] != "receipts"
        assert item["after"] in ("review", "unconfirmed")


def test_missing_or_blank_values_are_not_masked(office):
    office["documents"][1].update(bytes=None, filename="  ")
    office["approvals"][1]["valid_until"] = None
    result = evaluate(bundle(office), "T-44")
    assert result["original"] == "review"
    assert not {"bytes", "filename", "valid_until"} & {t["field"] for t in result["trials"]}


def test_only_selected_grant_under_consecutive_permissions(office):
    office["approvals"].append(dict(office["approvals"][1], ticket="A-90",
                                    valid_from="2026-12-24T10:00:00+05:00",
                                    valid_until="2026-12-24T11:00:00+05:00"))
    result = evaluate(bundle(office), "T-44")
    assert result["original"] == "allowed"
    assert {t["ref"] for t in result["trials"] if t["table"] == "approvals"} == {"approvals:4"}


@pytest.mark.parametrize("name", ["transfers", "receipts"])
def test_repeated_transaction_id_never_chooses_a_row(office, name):
    office[name].append(dict(office[name][-1]))
    with pytest.raises(ValueError, match="неоднозначен"):
        evaluate(bundle(office), "T-44")


def test_integer_ids_and_ambiguous_text_representation(office):
    office["transfers"][-1]["tx"] = office["receipts"][-1]["tx"] = 0
    assert evaluate(bundle(office), "0")["original"] == "late_delivery"
    office["transfers"][0]["tx"] = "0"
    with pytest.raises(ValueError, match="неоднозначен"):
        evaluate(bundle(office), "0")


def test_refuse_missing_transfer_or_report_outside_audit_limit(office):
    office["transfers"].pop()
    cat = bundle(office)
    for tx in ("T-44", "no-such-id", "", None, " "):
        with pytest.raises(ValueError):
            evaluate(cat, tx)
    office["receipts"] = [dict(office["receipts"][0], tx=f"other-{i}", receipt=i)
                          for i in range(200)]
    with pytest.raises(ValueError, match="журнале"):
        evaluate(bundle(office), "T-41")


def test_read_only_required_sources_and_reject_unreconciled_catalog(office):
    def forbidden(scope):
        raise AssertionError("Access to a derived or unrelated table")
    cat = bundle(office)
    cat.tables = [t if t.name in reconcile.REQUIRED else Table(t.name, t.columns, forbidden)
                  for t in cat.tables]
    assert evaluate(cat, "T-42")["original"] == "allowed"
    cat.reconciled = False
    with pytest.raises(ValueError, match="сверкой"):
        evaluate(cat, "T-42")
    other = Catalog({"local": None}, {"local": {}})
    other.reconciled = True
    with pytest.raises(ValueError):
        evaluate(other, "T-42")
