"""CaseScript read pipelines over Fabric.

FROM relation [| LEFT JOIN relation ON field = field]*
  [| WHERE predicate [AND predicate]*] [| GROUP BY fields]
  [| SELECT fields | COUNT] [| ORDER BY field [ASC|DESC]] [| LIMIT n [OFFSET n]]

Names resolve against the catalog. Literals are bound parameters, and the
caller selects the allowed scopes before parsing any user input.
"""
from collections import Counter
from math import isfinite
import re
import sqlite3

from fabric import Fabric
from .catalog import Catalog, TEMPLATES


VIEWS = {
    "deliveries": {"receipts", "connections", "processes", "file_changes", "logins", "permissions"},
    "activity": {"alerts", "logins", "processes", "connections", "file_changes"},
}
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*")
MAX_OFFSET = 2**63 - 1
TOKEN = re.compile(
    r"""\s+|'(?:[^']|'')*'|"(?:[^"]|"")*"|[a-zA-Z][a-zA-Z0-9_]*"""
    r"|-?[0-9]+(?:\.[0-9]+)?|!=|<=|>=|[=<>.,*|]"
)


def _views(catalog):
    if any(alert is None for alert in catalog.alerts.values()):
        return {}
    physical = {t.name for t in catalog.tables}
    return {name: TEMPLATES["TRACE " + name] for name, required in VIEWS.items()
            if name not in physical and required <= physical}


def schema(catalog) -> dict[str, list[str]]:
    """Describe physical and computed columns without reading any source."""
    fields = {t.name: ["scope_id", *t.columns] for t in catalog.tables}
    views = _views(catalog)
    if views:
        with Fabric([], catalog.tables) as engine:
            for name, query in views.items():
                description = engine.db.execute(f"SELECT * FROM ({query}) LIMIT 0").description
                fields[name] = [col[0] for col in description]
    return fields


def _tokens(script):
    if not isinstance(script, str) or not script.strip() or len(script) > 4096:
        raise ValueError("Введите запрос длиной от 1 до 4096 символов.")
    pos = 0
    while pos < len(script):
        match = TOKEN.match(script, pos)
        if not match:
            raise ValueError(f"Проверьте символ {pos+1} и парность кавычек.")
        value = match.group()
        pos = match.end()
        if not value.isspace():
            yield value if value.startswith(("'", '"')) else value.lower()


def _literal(token):
    if token.startswith(("'", '"')):
        value = token[1:-1].replace(token[0]*2, token[0])
        if "\x00" not in value:
            return value
    if token in ("false", "true"):
        return token == "true"
    if re.fullmatch(r"-?[0-9]+", token):
        n = int(token)
        if -(2**63) <= n < 2**63:
            return n
    if re.fullmatch(r"-?[0-9]+\.[0-9]+", token):
        n = float(token)
        if isfinite(n):
            return n
    raise ValueError("Ожидается число, true, false или текст в кавычках. Для пустых значений используйте IS NULL.")


def _sql_field(field):
    if field == "count":
        return "COUNT(*)"
    table, column = field.split(".")
    return f'"{table}"."{column}"'


class _Compiler:
    """Parse a bounded read plan. No token becomes an unchecked SQL fragment."""

    def __init__(self, catalog, script):
        self.tokens = iter(_tokens(script))
        self.next = next(self.tokens, "")
        self.views = _views(catalog)
        self.fields = schema(catalog)
        self.sources = []
        self.params = {}
        self.groups = []
        self.indexes = set()
        self.snapshots = {t.name for t in catalog.tables if getattr(t, "snapshot", False)}
        self.stable_keys = getattr(catalog, "stable_keys", {})
        self.aggregate = False
        self.order = None

    def take(self, expected=None):
        token = self.next
        if not token or (expected is not None and token != expected):
            if expected:
                raise ValueError(f"Ожидается {expected.upper()}. Проверьте порядок команд и разделители |.")
            raise ValueError("Запрос обрывается. Проверьте имя поля, условие или значение.")
        self.next = next(self.tokens, "")
        return token

    def accept(self, word):
        if self.next != word:
            return False
        self.take()
        return True

    def advance(self):
        """Consume a pipeline separator and its command."""
        if not self.next:
            return ""
        self.take("|")
        return self.take()

    def relation(self):
        table = self.take()
        if table not in self.fields:
            raise ValueError(f"Неизвестная таблица «{table}». Выберите источник из каталога.")
        if table in self.sources:
            raise ValueError("Таблицу можно присоединить только один раз.")
        self.sources.append(table)
        if table in self.views:
            return f'({self.views[table]}) AS "{table}"'
        return f'"{table}"'

    def field(self, candidates=None):
        name = self.take()
        if not IDENTIFIER.fullmatch(name):
            raise ValueError("Укажите имя поля, например pid или processes.pid.")
        if self.accept("."):
            column = self.take()
            if name not in self.sources or column not in self.fields[name]:
                raise ValueError(f"Поле «{name}.{column}» отсутствует в выбранных таблицах.")
            return name + "." + column
        if name == "count" and self.aggregate:
            return "count"
        tables = [t for t in candidates or self.sources if name in self.fields[t]]
        if not tables:
            raise ValueError(f"Неизвестное поле «{name}». Проверьте схему таблицы.")
        if len(tables) > 1 and name != "scope_id":
            raise ValueError(f"Уточните таблицу для «{name}», например {tables[0]}.{name}.")
        return tables[0] + "." + name

    def field_list(self):
        fields = [self.field()]
        while self.accept(","):
            fields.append(self.field())
        if len(fields) != len(set(fields)):
            raise ValueError("Уберите повторяющиеся поля.")
        return fields

    def join(self):
        if len(self.sources) >= 4:
            raise ValueError("Один запрос может связать не более четырёх таблиц.")
        self.take("join")
        relation = self.relation()
        root, new = self.sources[0], self.sources[-1]
        self.take("on")
        left = self.field(self.sources[:-1])
        self.take("=")
        right = self.field([new])
        # ON must really connect the new relation to an earlier one.
        if left.startswith(new + ".") == right.startswith(new + "."):
            raise ValueError("Укажите поля разных таблиц, например ON processes.pid = connections.pid.")
        key = left if left.startswith(new + ".") else right
        self.indexes.add(tuple(key.split(".")))
        return (f'LEFT JOIN {relation} ON "{new}"."scope_id" = "{root}"."scope_id" '
                f'AND {_sql_field(left)} = {_sql_field(right)}')

    def condition(self):
        field = self.field()
        column = _sql_field(field)
        if self.accept("is"):
            negative = self.accept("not")
            self.take("null")
            return column + (" IS NOT NULL" if negative else " IS NULL")
        op = self.take()
        if op not in ("=", "!=", "<", ">", "<=", ">=", "contains"):
            raise ValueError("Ожидается =, !=, <, >, <=, >=, CONTAINS или IS NULL.")
        value = _literal(self.take())
        if op == "=":
            self.indexes.add(tuple(field.split(".")))
        key = f"p{len(self.params)+1}"
        self.params[key] = value
        if op == "contains":
            if not isinstance(value, str):
                raise ValueError("Для CONTAINS укажите текст в кавычках.")
            return f"instr(casefold({column}), casefold(:{key})) > 0"
        return f"{column} {op} :{key}"

    def projection(self, fields):
        if self.aggregate and not set(fields) <= {*self.groups, "count"}:
            raise ValueError("После группировки можно выбрать только ключи группы и count.")
        short = [f.split(".")[-1] for f in fields]
        uses = Counter(short)
        labels = [f if uses[s] > 1 else s for f, s in zip(fields, short)]
        sql = ", ".join(f'{_sql_field(f)} AS "{key}"' for f, key in zip(fields, labels))
        return sql, labels

    def compile(self, offset=None):
        if offset is not None and (type(offset) is not int or not 0 <= offset <= MAX_OFFSET):
            raise ValueError("OFFSET должен быть неотрицательным целым числом до 2⁶³ − 1.")
        self.take("from")
        body = ["FROM " + self.relation()]
        command = self.advance()
        while command == "left":
            body.append(self.join())
            command = self.advance()
        if command == "where":
            conditions = [self.condition()]
            while self.accept("and"):
                conditions.append(self.condition())
            body.append("WHERE " + " AND ".join(conditions))
            command = self.advance()
        if command == "group":
            self.take("by")
            self.groups = self.field_list()
            self.aggregate = True
            body.append("GROUP BY " + ", ".join(map(_sql_field, self.groups)))
            command = self.advance()
        chosen = None
        if command == "select":
            if not self.accept("*"):
                chosen = self.field_list()
            command = self.advance()
        elif command == "count":
            self.aggregate = True
            command = self.advance()
        if not chosen:
            chosen = [*self.groups, "count"] if self.aggregate else [
                f"{t}.{c}" for t in self.sources for c in self.fields[t]
                if c != "scope_id" or t == self.sources[0]
            ]
        projection, labels = self.projection(chosen)
        order = []
        if command == "order":
            self.take("by")
            field = self.field()
            if self.aggregate and field not in (*self.groups, "count"):
                raise ValueError("Сортируйте по ключу группы или count.")
            direction = self.take().upper() if self.next in ("asc", "desc") else "ASC"
            self.order = (field, direction)
            order.append(_sql_field(field) + " " + direction)
            command = self.advance()
        if self.order and self.stable_keys:
            # A name may occur on hundreds of events. Page boundaries must be
            # identical across the bank grid, its exports and chat evidence.
            ties = self.groups if self.aggregate else [
                name + "." + self.stable_keys[name] for name in self.sources]
            order.extend(_sql_field(k) + " ASC" for k in ties if k != self.order[0])
        if set(self.sources) <= self.snapshots:
            # Stable pages even if later queries have added a covering index.
            # _rowid_ cannot be shadowed by a valid imported identifier.
            if self.aggregate:
                order.extend(map(_sql_field, self.groups))
            else:
                order.extend(f'"{t}"._rowid_' for t in self.sources)
        if order:
            body.append("ORDER BY " + ", ".join(order))
        limit = 50
        if command == "limit":
            n = self.take()
            if not n.isdigit() or not 1 <= int(n) <= 200:
                raise ValueError("LIMIT должен быть целым числом от 1 до 200.")
            limit = int(n)
            # Accept SQL-style LIMIT n OFFSET m and separate pipeline stages.
            command = self.take() if self.next == "offset" else self.advance()
            if command == "offset":
                n = self.take()
                if not n.isdigit() or int(n) > MAX_OFFSET:
                    raise ValueError("OFFSET должен быть неотрицательным целым числом до 2⁶³ − 1.")
                if offset is None:
                    offset = int(n)
                command = self.advance()
        if command:
            raise ValueError(f"Команда «{command}» неизвестна или стоит не на своём месте.")
        # Read one extra row to distinguish an empty tail from a truncated answer.
        self.params["limit"] = limit
        tail = "LIMIT (:limit + 1)"
        if offset is not None:
            self.params["offset"] = offset
            tail += " OFFSET :offset"
        sql = "\n".join(["SELECT " + projection, *body, tail])
        return sql, labels


def _fold(value):
    return None if value is None else str(value).casefold()


def run(catalog, script: str, offset: int | None = None) -> dict:
    """Validate before reading. An explicit absolute page offset overrides the script."""
    compiler = _Compiler(catalog, script)
    sql, columns = compiler.compile(offset)
    params = compiler.params
    limit = params["limit"]
    tables = set()
    for name in compiler.sources:
        tables.update(VIEWS[name] if name in compiler.views else [name])
    try:
        if hasattr(catalog, "execute_compiled"):
            rows = catalog.execute_compiled(sql, params)
        else:
            engine = (catalog.query_engine() if hasattr(catalog, "query_engine")
                      else Fabric(catalog.alerts, catalog.tables))
            with engine as db:
                db.db.create_function("casefold", 1, _fold, deterministic=True)
                rows = db.select(sql, params, sources=tables, indexes=compiler.indexes)
    except sqlite3.Error as e:
        raise ValueError("Не удалось прочитать данные. Проверьте источники и сузьте запрос.") from e
    missing = []
    if hasattr(catalog, "_coverage"):
        for scope, alert in catalog.alerts.items():
            if alert is None and type(catalog)._coverage is Catalog._coverage:
                continue
            for row in catalog._coverage(scope):
                source, state = row.get("table_name"), row.get("state")
                if isinstance(source, str) and source in tables and state in ("unknown", "not_collected"):
                    missing.append(dict(case_id=scope, source=source, state=state))
    start = params.get("offset", 0)
    more = len(rows) > limit
    return dict(rows=rows[:limit], sql=sql, params=params, columns=columns,
                limit=limit, offset=start, truncated=more,
                next_offset=start + limit if more else None,
                prev_offset=max(0, start - limit) if start else None,
                tables=sorted(tables), missing=missing)
