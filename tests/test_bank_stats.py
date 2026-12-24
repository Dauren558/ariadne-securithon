"""End-to-end measurements using only a freshly seeded temporary synthetic bank."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from soc import bank, language
from soc.bank_stats import measure


@pytest.fixture(scope="module")
def profiles():
    with TemporaryDirectory() as tmp:
        path = bank.ensure(Path(tmp))
        yield {p: bank.BankCatalog(path, p) for p in bank.PROFILES}


def filt(field, op, value=None):
    return dict(field=field, op=op, value=value)


def compare_script(cat, result):
    assert result["script"]
    checked = language.run(cat, result["script"])
    assert checked["truncated"] == result["truncated"]
    assert checked["rows"] == [
        {("count" if key == "value" else key): value for key, value in row.items()}
        for row in result["rows"]
    ]


@pytest.mark.parametrize("profile", bank.PROFILES)
def test_all_tables_respect_scope_and_hidden_columns(profiles, profile):
    cat = profiles[profile]
    for name in bank.TITLES:
        result = measure(cat, dict(table=name, metric="rows", limit=2, field=""))
        assert result["total"] == cat.counts[name]
        assert result["spec"]["field"] is None
        assert not bank.hidden(profile).intersection(result["columns"])
        assert "scope_id" not in result["columns"]
        assert all(list(row) == result["columns"] for row in result["rows"])
        if name not in ("access_log", "access_path"):
            compare_script(cat, result)
        if profile == "bank:branch":
            assert all(row["branch"] == "Алматы" for row in result["rows"])
            empty = measure(cat, dict(table=name, filters=[filt("branch", "=", "Астана")]))
            assert empty["rows"] == [{"value": 0}] and empty["total"] == 0


def test_profile_columns_are_checked_in_every_position(profiles):
    cat = profiles["bank:branch"]
    for spec in [
        dict(table="employees", group=["person"]),
        dict(table="employees", metric="rows", order="person"),
        dict(table="customers", filters=[filt("alias", "is not null")]),
        dict(table="accounts", metric="sum", field="balance", group=["currency"]),
        dict(table="access_path", metric="distinct", field="person"),
    ]:
        with pytest.raises(ValueError, match="профил"):
            measure(cat, spec)
    with pytest.raises(ValueError, match="профил"):
        measure(profiles["bank"], dict(table="accounts", filters=[filt("balance", ">", 0)]))


@pytest.mark.parametrize("table", ["access_path", "access_log"])
def test_day_and_hour_are_in_the_bank_local_timezone(profiles, table):
    cat = profiles["bank"]
    result = measure(cat, dict(table=table, metric="rows", filters=[filt("event", "=", "E-127800")]))
    row, = result["rows"]
    assert row["at"] == "2026-12-24T00:00:00+05:00"
    assert (row["day"], row["hour"]) == ("2026-12-24", "00")
    assert not result["script"]
    hour = measure(cat, dict(table=table, filters=[
        filt("day", "=", "2026-12-24"), filt("hour", "=", "00")]))
    assert hour["rows"] == [{"value": 900}] and hour["script"] == ""


def test_problem_flags_count_each_operation_once_and_match_source(profiles):
    cat = profiles["bank"]
    with closing(cat.connection()) as db:
        expected = db.execute("""
            SELECT COUNT(*), COUNT(receipt),
                   SUM(CASE WHEN decision != 'allowed' OR receipt IS NULL THEN 1 ELSE 0 END)
            FROM temp.access_path
        """).fetchone()
    for metric, field, value in [
        ("sum", "has_problem", expected[2]), ("sum", "has_receipt", expected[1]),
        ("distinct", "receipt", expected[1]), ("distinct", "actor", bank.EMPLOYEES),
        ("avg", "has_problem", expected[2] / expected[0]),
    ]:
        result = measure(cat, dict(table="access_path", metric=metric, field=field))
        assert result["rows"] == [{"value": value}]
        assert result["total"] == expected[0] and not result["script"]
    both = measure(cat, dict(table="access_path", filters=[
        filt("has_problem", "=", 1), filt("has_receipt", "=", 0)]))
    assert both["total"] == expected[0] - expected[1]
    grouped = measure(cat, dict(table="access_path", group=["has_receipt", "has_problem"]))
    assert grouped["columns"] == ["has_receipt", "has_problem", "value"]
    assert sum(r["value"] for r in grouped["rows"]) == expected[0]


@pytest.mark.parametrize("metric", ["sum", "avg", "min", "max"])
def test_money_measures_require_one_currency_per_group(profiles, metric):
    cat = profiles["bank:review"]
    request = dict(table="accounts", metric=metric, field="balance")
    for clause in ({}, dict(group=["branch"]), dict(filters=[filt("currency", "!=", "USD")])):
        with pytest.raises(ValueError, match="валют"):
            measure(cat, {**request, **clause})
    groups = measure(cat, dict(request, group=["currency"], order="currency", desc=False))
    assert groups["total"] == 72_000
    assert [row["currency"] for row in groups["rows"]] == ["KZT", "USD"]
    with closing(cat.connection()) as db:
        for row in groups["rows"]:
            currency = row["currency"]
            expected = db.execute(f"SELECT {metric}(balance) FROM accounts WHERE currency=?",
                                  (currency,)).fetchone()[0]
            single = measure(cat, dict(request, filters=[filt("currency", "=", currency)]))
            assert single["total"] == 36_000
            assert row["value"] == expected == single["rows"][0]["value"]


def test_cross_reference_clients_by_values_without_join(profiles):
    cat = profiles["bank"]
    client = measure(cat, dict(table="customers", metric="rows", limit=1))["rows"][0]["client"]
    accounts = measure(cat, dict(table="accounts", metric="rows", filters=[filt("client", "=", client)]))
    assert accounts["total"] == 2
    assert {row["currency"] for row in accounts["rows"]} == {"KZT", "USD"}
    assert "JOIN" not in accounts["sql"]
    compare_script(cat, accounts)


def test_russian_contains_literals_and_parameterization(profiles):
    cat = profiles["bank"]
    text = "вЕра зоРиНа"
    result = measure(cat, dict(table="employees", metric="rows", filters=[filt("person", "contains", text)]))
    assert result["rows"][0]["person"] == "Вера Зорина"
    assert text not in result["sql"] and text in result["params"].values()
    compare_script(cat, result)
    literal = "O'Brien' OR 1=1 | COUNT --"
    escaped = measure(cat, dict(table="employees", filters=[filt("person", "=", literal)]))
    assert escaped["total"] == 0 and literal not in escaped["sql"]
    compare_script(cat, escaped)


def test_pagination_total_precedes_grouping_and_null_normalization(profiles):
    cat = profiles["bank"]
    request = dict(table="access_path", metric="count", field=None, filters=[
        filt("receipt", "=", None)], group=["branch"], order="branch", desc=False, limit=5)
    saved = deepcopy(request)
    pages = [measure(cat, dict(request, offset=i)) for i in (0, 5, 10, 15)]
    assert saved == request and [p["truncated"] for p in pages] == [True, True, False, False]
    assert [r["branch"] for p in pages for r in p["rows"]] == sorted(bank.BRANCHES)
    expected = cat.counts["access_log"] - cat.counts["receipts"]
    assert sum(r["value"] for p in pages for r in p["rows"]) == expected
    for page in pages:
        assert page["total"] == expected and page["columns"] == ["branch", "value"]
        assert page["spec"]["filters"][0]["op"] == "is null"
        compare_script(cat, page)
    skipped = measure(cat, dict(table="accounts", offset=1))
    assert skipped["total"] == 72_000 and skipped["rows"] == []


def test_numeric_comparisons_and_nonempty_text_aggregates(profiles):
    cat = profiles["bank"]
    spec = dict(table="processes", filters=[filt("pid", ">=", 1001), filt("pid", "<", 1010),
                                           filt("pid", "!=", 1005), filt("pid", ">", 1001),
                                           filt("pid", "<=", 1008), filt("node", "is not null")])
    compare_script(cat, measure(cat, spec))
    end = measure(cat, dict(table="access_log", metric="max", field="at"))
    assert end["rows"] == [{"value": "2026-12-24T18:00:00+05:00"}]
    assert not end["script"]


def test_non_unique_sort_keys_have_stable_pages_but_no_inexact_script(profiles):
    cat = profiles["bank"]
    req = dict(table="receipts", metric="rows", order="branch", limit=3)
    a = measure(cat, req)
    b = measure(cat, dict(req, offset=3))
    assert a["script"] == b["script"] == ""
    assert a["rows"] + b["rows"] == measure(cat, dict(req, limit=6))["rows"]
    compare_script(cat, measure(cat, dict(table="access_log", group=["branch"], limit=4)))


@pytest.mark.parametrize("change", [
    {"table": "main.accounts"}, {"table": "info"}, {"table": []}, {"table": "access_path; --"},
    {"join": "customers"}, {"sql": "SELECT 1"}, {"metric": "sum(x)"}, {"metric": []},
    {"metric": "rows", "group": ["branch"]}, {"metric": "distinct"},
    {"metric": "sum", "field": "branch"}, {"metric": "avg", "field": "event"},
    {"field": "event"}, {"group": ["branch", "branch"]}, {"group": ["actor", "node", "branch"]},
    {"group": "actor"}, {"order": "actor"}, {"order": "value DESC; --"}, {"group": ["scope_id"]},
    {"filters": [{"field": "actor", "op": "=", "value": "a", "sql": "other"}]},
    {"filters": [filt("actor", "like", "%")]}, {"filters": [filt("actor", "=", 1)]},
    {"filters": [filt("actor", ">", None)]}, {"filters": [filt("actor", "is null", "abc")]},
    {"filters": [filt("pid", "contains", "1")]}, {"filters": [filt("pid", "=", True)]},
    {"filters": [filt("pid", "=", float("nan"))]}, {"filters": [filt("pid", "=", 2**63)]},
    {"filters": [filt("has_receipt", "=", "1")]}, {"filters": [filt("actor", "is null")] * 17},
    {"offset": -1}, {"limit": 101}, {"limit": 0}, {"limit": True}, {"desc": "yes"},
])
def test_untrusted_plan_rejected_before_connection(profiles, monkeypatch, change):
    cat = profiles["bank"]
    monkeypatch.setattr(cat, "connection", lambda: pytest.fail("unexpected I/O"))
    with pytest.raises(ValueError, match="[а-яА-Я]"):
        measure(cat, {"table": "access_path", **change})
