"""Immutable, local JSON table snapshots. Import never contacts external sources."""
from contextlib import closing, contextmanager
import hashlib
import csv
import io
import json
import math
from pathlib import Path
import re
import secrets
import sqlite3
from threading import RLock
from weakref import finalize

from fabric import Fabric, Table
from fabric.engine import MAX_SNAPSHOT_ROWS
from .catalog import BINDINGS, COMMON, Catalog
from .domain import now


MAX_BYTES = 8 * 1024 * 1024
MAX_TABLES = 32
MAX_ROWS = MAX_SNAPSHOT_ROWS
MAX_COLUMNS = 64
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}")
RESERVED = {"scopes", "read_adapter", "json_each", "json_tree", "scope_id"}
DEFAULTS = {
    binding.name: (*binding.fields.split(), *COMMON)
    for binding in BINDINGS.values()
}
DEFAULTS["alerts"] = ("node", "session", "rule", "occurred_at", "verdict")
DEFAULTS["coverage"] = (*COMMON, "table_name", "error")
SCHEMA = """CREATE TABLE IF NOT EXISTS bundles (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL,
    payload TEXT NOT NULL, checksum TEXT NOT NULL
)"""


def _identifier(name):
    if (not isinstance(name, str) or not IDENTIFIER.fullmatch(name)
            or name.startswith("sqlite_") or name in RESERVED):
        raise ValueError("Названия таблиц и полей должны начинаться со строчной латинской "
                         "буквы и содержать только a–z, 0–9 и _. Имя scope_id зарезервировано.")


def _validate_cell(value):
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int) and -(2**63) <= value < 2**63:
        return
    if isinstance(value, float) and math.isfinite(value):
        return
    if isinstance(value, str) and len(value) <= 16_384 and "\x00" not in value:
        return
    raise ValueError("Ячейка должна содержать текст до 16 384 символов, конечное число, "
                     "логическое значение или null. Вложенные таблицы не поддерживаются.")


def _columns(tables):
    if not isinstance(tables, dict) or not 1 <= len(tables) <= MAX_TABLES:
        raise ValueError("Передайте от 1 до 32 таблиц в поле tables.")
    schemas = {}
    for name, rows in tables.items():
        _identifier(name)
        if not isinstance(rows, list) or len(rows) > MAX_ROWS:
            raise ValueError(f"В таблице {name} нужен список максимум из {MAX_ROWS} строк.")
        columns = {}
        for row in rows:
            if not isinstance(row, dict) or not row:
                raise ValueError(f"Каждая строка {name} должна содержать именованные поля.")
            for key, value in row.items():
                _identifier(key)
                columns[key] = None
                if len(columns) > MAX_COLUMNS:
                    raise ValueError(f"В таблице {name} может быть до 64 разных полей.")
                _validate_cell(value)
        # Known sources have a stable schema. A missing value is NULL, never a default decision.
        for key in DEFAULTS.get(name, ()):
            columns[key] = None
        if not columns:
            raise ValueError(f"Для новой таблицы {name} нужна хотя бы одна строка с полями.")
        schemas[name] = tuple(columns)
    return schemas


def _checksum(key, name, created, body):
    header = json.dumps([key, name, created], ensure_ascii=False)
    return hashlib.sha256((header + "\n" + body).encode("utf8")).hexdigest()


def _encode(tables):
    """Stop as soon as the byte cap is reached, even for repeated in-memory values."""
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    output = bytearray()
    for part in encoder.iterencode(tables):
        output.extend(part.encode("utf8"))
        if len(output) > MAX_BYTES:
            raise ValueError("Объём данных в снимке превышает 8 МиБ.")
    return output.decode("utf8")


def _metadata(key, name, created, tables):
    return dict(id=key, name=name, created_at=created,
                tables={name: len(rows) for name, rows in tables.items()})


def _verified(row):
    key, name, created, body, checksum = row
    if not secrets.compare_digest(_checksum(key, name, created, body), checksum):
        raise ValueError("Снимок изменён после импорта. Проверьте исходный файл.")
    tables = json.loads(body)
    return _metadata(key, name, created, tables), tables


def _db(path: Path, *, write=False):
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, timeout=3)
    else:
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def read_csv_files(files):
    """Parse uploaded CSV text in memory. File names only identify tables."""
    if not isinstance(files,list) or not 1<=len(files)<=MAX_TABLES:
        raise ValueError("Нужно от 1 до 32 CSV-файлов.")
    tables={}
    for item in files:
        if not isinstance(item,dict) or not isinstance(item.get("name"),str) or not isinstance(item.get("text"),str):
            raise ValueError("Нужны имя и текст каждого CSV-файла.")
        name=item["name"].removesuffix(".csv").lower()
        _identifier(name)
        if name in tables:
            raise ValueError("Имя таблицы повторяется — "+name)
        text=item["text"].lstrip("\ufeff")
        if not text or "\ufffd" in text:
            raise ValueError("Сохраните непустой CSV в кодировке UTF-8.")
        header_line=text.split("\n",1)[0]
        sep=max(",;\t",key=header_line.count)
        table=tables[name]=[]
        try:
            reader=csv.reader(io.StringIO(text,newline=""),delimiter=sep,strict=True)
            keys=[col.strip().lower() for col in next(reader)]
            if not keys or len(keys)!=len(set(keys)):
                raise ValueError("В CSV необходим заголовок с уникальными именами полей.")
            for key in keys:
                _identifier(key)
            for row in reader:
                if not row:
                    continue
                if len(row)!=len(keys):
                    raise ValueError(f"{name} · строка {reader.line_num} не совпадает с заголовком.")
                if len(table)>=MAX_ROWS:
                    raise ValueError(f"В таблице {name} больше {MAX_ROWS} строк. Сократите снимок.")
                record={}
                for key,value in zip(keys,row):
                    # Never guess the type of identifiers or discard leading zeroes.
                    if key in {"bytes","pid","ppid","local_port","peer_port","size_bytes","failed_before"} and re.fullmatch(r"0|[1-9][0-9]{0,15}",value):
                        value=int(value)
                    record[key]=None if value=="" else value
                table.append(record)
        except (csv.Error,StopIteration) as error:
            raise ValueError("Проверьте заголовок, кавычки и разделители в "+name+".") from error
    label=", ".join(tables)
    return {"name":label[:115],"tables":tables}


def import_bundle(path: Path, payload: dict) -> dict:
    """Insert a new snapshot. Re-importing the same data always creates another ID."""
    if not isinstance(payload, dict) or set(payload) != {"name", "tables"}:
        raise ValueError("Снимок должен содержать только поля name и tables.")
    name = payload["name"]
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 120
            or not name.isprintable()):
        raise ValueError("Укажите название снимка длиной от 1 до 120 символов.")
    name = name.strip()
    tables = payload["tables"]
    _columns(tables)
    body = _encode(tables)
    key = secrets.token_hex(12)
    created = now()
    with closing(_db(path, write=True)) as db, db:
        db.execute(SCHEMA)
        db.execute("INSERT INTO bundles(id,name,created_at,payload,checksum) VALUES(?,?,?,?,?)",
                   (key, name, created, body, _checksum(key, name, created, body)))
    return _metadata(key, name, created, tables)


def list_bundles(path: Path) -> list[dict]:
    if not path.exists() or not path.stat().st_size:
        return []
    with closing(_db(path)) as db:
        rows = db.execute("SELECT id,name,created_at,payload,checksum FROM bundles "
                          "ORDER BY created_at DESC, rowid DESC")
        return [_verified(row)[0] for row in rows]


class _BundleCatalog(Catalog):
    """A Fabric scope without a simulated alert, synthetic observations or verdict."""

    def __init__(self, metadata, tables):
        key = metadata["id"]
        self.metadata = metadata
        self._query_lock = RLock()
        self._engine = None
        # Fabric iterates keys of Catalog.alerts as scope IDs.
        super().__init__({key: None}, {key: {}})
        self.tables = []
        for name, columns in _columns(tables).items():
            def read(scope, rows=tables[name], keys=columns):
                if scope != key:
                    raise ValueError("Снимок не содержит указанной области данных.")
                for row in rows:
                    yield {k: row.get(k) for k in keys}

            self.tables.append(Table(name, columns, read, snapshot=True))

    @contextmanager
    def query_engine(self):
        """Reuse indexes for one immutable catalog, never across snapshots."""
        if not all(t.snapshot for t in self.tables):
            # A computed relation can capture the catalog and may change between runs.
            with Fabric(self.alerts, self.tables) as engine:
                yield engine
            return
        with self._query_lock:
            if self._engine is None:
                self._engine = Fabric(self.alerts, self.tables, shared=True)
                finalize(self, self._engine.db.close)
            yield self._engine

    def _coverage(self, scope):
        # No inferred coverage. Only show an explicit record supplied by the source.
        for table in self.tables:
            if table.name == "coverage":
                yield from table.read(scope)


def open_bundle(path: Path, id: str) -> Catalog:
    if not path.exists() or not path.stat().st_size:
        raise KeyError("Снимок не найден")
    with closing(_db(path)) as db:
        row = db.execute("SELECT id,name,created_at,payload,checksum FROM bundles WHERE id=?",
                         (id,)).fetchone()
    if row is None:
        raise KeyError("Снимок не найден")
    metadata, tables = _verified(row)
    return _BundleCatalog(metadata, tables)
