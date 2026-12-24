import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from fabric import Table
from soc.catalog import Catalog
from soc.datasets import import_bundle, open_bundle
from soc.language import run
from soc.relations import profile


def snapshot(tables):
    with TemporaryDirectory() as root:
        path = Path(root) / "source.db"
        meta = import_bundle(path, {"name": "Снимок", "tables": tables})
        return open_bundle(path, meta["id"])


def forbidden(scope):
    raise AssertionError("Attempt to read a live sensor or computed view")


def test_office_first_lead_and_every_script_are_reproducible():
    path = Path(__file__).resolve().parents[1] / "examples" / "office.json"
    tables = json.loads(path.read_text(encoding="utf8"))["tables"]
    catalog = snapshot(tables)
    catalog.reconciled = True
    catalog.tables.append(Table("journal", ("tx",), forbidden))
    result = profile(catalog)
    assert {t["name"]: t["rows"] for t in result["tables"]} == {
        name: len(rows) for name, rows in tables.items()}
    assert not result["truncated"]
    tx = result["links"][0]
    assert (tx["left"], tx["right"], tx["field"], tx["kind"]) == (
        "transfers", "receipts", "tx", "1:1")
    assert (tx["matched"], tx["unmatched"], tx["orphan_rows"]) == (3, 1, [3])
    rows = run(catalog, tx["query"])["rows"]
    assert rows[0]["transfers.tx"] == "T-43" and rows[0]["receipts.tx"] is None
    for link in result["links"]:
        assert link["field"] != "bytes"
        left = tables[link["left"]]
        assert link["matched"] + link["unmatched"] == len(left)
        assert len(run(catalog, link["query"])["rows"]) >= len(left)
        assert len(run(catalog, link["orphan_query"])["rows"]) == link["unmatched"]


def test_distinct_values_and_row_counts_differ_with_duplicates_and_missing_keys():
    cat = snapshot({
        "invoices": [{"sku": value, "line": i} for i, value in
                     enumerate(["AA", "AA", "BB", "CC", "CC", None, "", "  "], 1)] + [{"line": 9}],
        "warehouse": [{"sku": "AA"}, {"sku": "BB"}, {"sku": "aa"}]})
    result = profile(cat)
    field = result["tables"][0]["fields"][0]
    assert field == dict(name="sku", distinct=3, missing=4, missing_ratio=4/9, unique=False)
    assert result["tables"][1]["fields"][0]["unique"]
    link, = result["links"]
    assert link["kind"] == "N:1"
    assert (link["matched"], link["unmatched"], link["missing"]) == (3, 6, 4)
    assert link["right_unmatched"] == 1
    assert (link["distinct_matched"], link["distinct_unmatched"]) == (2, 1)
    assert link["orphan_rows"] == [4, 5, 6, 7, 8, 9]
    assert {r["line"] for r in run(cat, link["orphan_query"])["rows"]} == {4, 5, 6, 7, 8, 9}


@pytest.mark.parametrize(("a", "b", "kind", "pairs"), [
    ([1, 2, 3], [1, 2], "1:1", 3),
    ([1, 2, 3], [1, 1, 2], "1:N", 4),
    ([1, 1, 2, 3], [1, 2], "N:1", 4),
    ([1, 1, 2, 3], [1, 1, 2], "N:M", 6),
])
def test_cardinality_does_not_inflate_match_counts(a, b, kind, pairs):
    cat = snapshot({"b": [{"order_no": v} for v in b], "a": [{"order_no": v} for v in a]})
    link, = profile(cat)["links"]
    assert (link["left"], link["right"], link["kind"]) == ("a", "b", kind)
    assert link["matched"] == len(a) - 1 and link["unmatched"] == 1
    assert len(run(cat, link["query"])["rows"]) == pairs


def test_reject_noisy_pairs_and_metadata_but_keep_original_journal():
    rows = [dict(source=str(i), ref=str(i), state=str(i), collected_at=str(i),
                 group_name=i % 2, category="fixed", status=i, weight=None, valid=i % 2 == 0,
                 created_at=f"2025-10-{i+1:02d}", invoice_id=i) for i in range(20)]
    cat = snapshot({"journal": rows, "sales": rows, "logins": []})
    cat.reconciled = False
    result = profile(cat)
    link, = result["links"]
    assert link["field"] == "invoice_id" and link["left"] == "journal"
    assert len(run(cat, link["query"])["rows"]) == len(rows)
    fields = {f["name"]: f for f in result["tables"][0]["fields"]}
    assert not {"ref", "source", "scope_id", "state", "collected_at"} & fields.keys()
    assert fields["weight"]["missing_ratio"] == 1 and not fields["weight"]["unique"]
    assert result["tables"][-1]["rows"] == 0
    assert all(f["distinct"] == f["missing"] == 0 for f in result["tables"][-1]["fields"])


def test_case_and_types_are_preserved_and_queries_do_not_embed_cell_text():
    secret = "ABC' | FROM elsewhere"
    cat = snapshot({
        "select": [{"join": v} for v in ("001", "A", secret, 2, 0)],
        "where": [{"join": v} for v in (1, "a", secret, 2.0, 0)],
    })
    link, = profile(cat)["links"]
    assert link["distinct_matched"] == 3 and link["orphan_rows"] == [1, 2]
    assert secret not in json.dumps(link)
    assert {r["select.join"] for r in run(cat, link["orphan_query"])["rows"]} == {"001", "A"}


def test_non_snapshot_sources_are_rejected_before_reading():
    cat = Catalog({"local": None}, {"local": {}})
    cat.tables = [Table("sensor", ("value",), forbidden)]
    with pytest.raises(ValueError, match="снимок"):
        profile(cat)


def test_identical_blank_keys_cannot_be_reproduced_as_absent_by_plain_sql_join():
    rows = [{"number": 10, "sku": "abc"}, {"number": 11, "sku": "  "}]
    cat = snapshot({"orders": rows, "stock": rows})
    result = profile(cat)
    assert result["tables"][0]["fields"][1]["missing"] == 1
    assert [link["field"] for link in result["links"]] == ["number"]


def test_wide_snapshot_has_a_bounded_deterministic_list_of_suggestions():
    cat = snapshot({f"item_{i}": [{"key": 10}, {"key": 20}] for i in range(20)})
    result = profile(cat)
    assert len(result["links"]) == 128 and result["truncated"]
    assert profile(cat) == result
