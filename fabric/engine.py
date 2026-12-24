"""Lazy SQLite views for sensors and indexed in-memory copies for snapshots.

This module knows nothing about processes, cases, agents or business domains.
The adapter owns I/O, the engine owns table schemas, scopes and the read budget.
"""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
import json
import re
import sqlite3
from time import monotonic

MAX_SNAPSHOT_ROWS = 10_000
MAX_ADAPTER_ROWS = 200
MAX_KEY_INDEXES = 64


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[str, ...]
    read: Callable[[str], Iterable[dict]]
    snapshot: bool = False

    def __post_init__(self):
        names = (self.name, *self.columns)
        if not all(re.fullmatch("[a-z][a-z0-9_]*", x) for x in names):
            raise ValueError("Invalid table identifier")
        if not self.columns or "scope_id" in self.columns or len(set(self.columns)) != len(self.columns):
            raise ValueError("Invalid column list")


class Fabric:
    """One consistent snapshot per (table, scope) per execution. No disk database."""

    def __init__(self, scopes: Iterable[str], tables: Iterable[Table], *, shared=False):
        self.cache = {}
        self.tables = {}
        self.scopes = tuple(scopes)
        self.pending = set()
        self.indexes = set()
        # Shared engines belong to an immutable catalog guarded by its own lock.
        self.db = sqlite3.connect(":memory:", check_same_thread=not shared)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA temp_store = MEMORY")
        self.db.execute("CREATE TABLE scopes (id TEXT PRIMARY KEY)")
        self.db.executemany("INSERT INTO scopes VALUES (?)", [(s,) for s in self.scopes])
        self.db.create_function("read_adapter", 2, self._read)
        for table in tables:
            if table.name in self.tables:
                raise ValueError("Duplicate adapter")
            self.tables[table.name] = table
            if table.snapshot:
                self.pending.add(table.name)
            columns = ", ".join(
                f"""json_extract(j.value, '$.{col}') AS "{col}" """ for col in table.columns
            )
            # The caller restricts scopes before constructing the engine. A SQL
            # optimizer can materialize the right side of a LEFT JOIN in full.
            self.db.execute(f"""
                CREATE TEMP VIEW "{table.name}" AS
                SELECT s.id AS scope_id, {columns}
                FROM scopes s CROSS JOIN json_each(read_adapter('{table.name}', s.id)) AS j
            """)
        self.db.commit()
        self.db.execute("PRAGMA query_only = ON")

    @staticmethod
    def _rows(table, scope):
        limit = MAX_SNAPSHOT_ROWS if table.snapshot else MAX_ADAPTER_ROWS
        for i, row in enumerate(table.read(scope), 1):
            if i > limit:
                raise ValueError("Adapter row limit exceeded")
            yield row

    def _read(self, name, scope):
        key = name, scope
        if key not in self.cache:
            table = self.tables[name]
            collected = [{k: row.get(k) for k in table.columns} for row in self._rows(table, scope)]
            self.cache[key] = json.dumps(collected, ensure_ascii=False)
        return self.cache[key]

    def _dependencies(self, sql, params):
        """For trusted SQL outside CaseScript, ask SQLite which views it reads."""
        names = set()

        def track(action, table, column, database, trigger):
            if action == sqlite3.SQLITE_READ:
                names.add(table)
                # COUNT(*) can read the view's dependencies but no column of
                # the view itself. SQLite supplies its name in the last slot.
                names.add(trigger)
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(track)
        try:
            self.db.execute("EXPLAIN " + sql, params).close()
        finally:
            self.db.set_authorizer(None)
        return names

    def _materialize(self, table):
        # Untyped columns retain SQLite's JSON scalar comparison semantics.
        names = ", ".join(f'"{c}"' for c in table.columns)
        self.db.execute(f'DROP VIEW "{table.name}"')
        self.db.execute(f'CREATE TEMP TABLE "{table.name}" ("scope_id", {names})')
        placeholders = ",".join("?" for _ in range(len(table.columns) + 1))
        for scope in self.scopes:
            values = ((scope, *(row.get(c) for c in table.columns))
                      for row in self._rows(table, scope))
            self.db.executemany(f'INSERT INTO "{table.name}" VALUES ({placeholders})', values)

    def _prepare(self, sources, indexes):
        load = self.pending.intersection(sources)
        # Index only keys used for equality and joins. All identifiers here
        # must already be members of the validated schema, never SQL fragments.
        needed = {(t, c) for t, c in indexes if t in sources and t in self.tables
                  and self.tables[t].snapshot and c in self.tables[t].columns} - self.indexes
        keys = sorted(needed)[:MAX_KEY_INDEXES - len(self.indexes)]
        if not load and not keys:
            return
        self.db.execute("PRAGMA query_only = OFF")
        try:
            with self.db:
                self.db.execute("BEGIN")
                for name in sorted(load):
                    self._materialize(self.tables[name])
                for i, (table, col) in enumerate(keys, len(self.indexes)):
                    self.db.execute(f'CREATE INDEX "_key{i}" ON "{table}" ("{col}", "scope_id")')
        finally:
            self.db.execute("PRAGMA query_only = ON")
        self.pending.difference_update(load)
        self.indexes.update(keys)
        for name in load:
            for scope in self.scopes:
                self.cache[name, scope] = None

    def select(self, template, params=None, *, sources=None, indexes=()):
        """Internal trusted templates only. No raw SQL is accepted by the HTTP API."""
        if not re.match(r"^\s*SELECT\s", template, re.I):
            raise ValueError("Only catalog reads are supported")
        if sources is None:
            sources = self._dependencies(template, params or {}) if self.pending else ()
        if self.pending or indexes:
            self._prepare(sources, indexes)
        stop = monotonic() + 4
        self.db.set_progress_handler(lambda: int(monotonic() > stop), 1000)
        try:
            return [dict(r) for r in self.db.execute(template, params or {}).fetchmany(201)]
        finally:
            self.db.set_progress_handler(None, 0)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()
