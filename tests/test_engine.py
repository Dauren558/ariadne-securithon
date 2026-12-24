"""Fabric snapshot budgets, isolation and lazy reads independent of the UI."""
from collections import Counter
import sqlite3

import pytest

from fabric import Fabric, Table


def test_direct_count_materializes_only_required_snapshot_once_per_scope():
    reads = Counter()

    def table(name):
        def read(scope):
            reads[scope, name] += 1
            return ({"id": i} for i in range(10_000))
        return Table(name, ("id",), read, snapshot=True)

    with Fabric(["one", "two"], [table("items"), table("other")]) as db:
        assert not reads
        assert db.select("SELECT COUNT(*) AS n FROM items") == [{"n": 20_000}]
        assert db.pending == {"other"}
        assert db.select("SELECT scope_id FROM items WHERE id=9999 ORDER BY scope_id") == [
            {"scope_id": "one"}, {"scope_id": "two"}]
        assert reads == Counter({("one", "items"): 1, ("two", "items"): 1})
        with pytest.raises(sqlite3.OperationalError):
            db.db.execute("DELETE FROM items")


def test_standard_sensors_remain_bounded_and_never_return_a_partial_count():
    table = Table("sensor", ("id",), lambda scope: ({"id": i} for i in range(201)))
    with Fabric(["lab"], [table]) as db:
        with pytest.raises(sqlite3.OperationalError):
            db.select("SELECT COUNT(*) FROM sensor")
        assert not db.cache


def test_oversized_snapshot_rolls_back_and_restores_read_only_mode():
    table = Table("items", ("id",), lambda scope: ({"id": i} for i in range(10_001)),
                  snapshot=True)
    with Fabric(["lab"], [table]) as db:
        for _ in range(2):
            with pytest.raises(ValueError, match="row limit"):
                db.select("SELECT COUNT(*) FROM items")
            assert db.db.execute("PRAGMA query_only").fetchone()[0] == 1
            assert db.pending == {"items"} and not db.cache


def test_indexed_lookup_keeps_integer_and_string_keys_distinct():
    table = Table("data", ("key",), lambda s: [{"key": 1}, {"key": "1"}, {"key": "01"}],
                  snapshot=True)
    with Fabric(["one"], [table]) as db:
        for value in (1, "1", "01"):
            rows = db.select("SELECT key FROM data WHERE key=:needle", {"needle": value},
                             sources={"data"}, indexes={("data", "key")})
            assert rows == [{"key": value}]
        assert db.indexes == {("data", "key")}
