"""Typed, single-table measurements over the bank's profile-scoped read views."""
from contextlib import closing
from math import isfinite
import sqlite3
from time import perf_counter

from .bank import BankCatalog, PROFILES, TITLES, LIVE_TITLES
from .language import MAX_OFFSET


_KEYS = {"table", "filters", "group", "metric", "field", "order", "desc", "limit", "offset"}
_OPS = {"=", "!=", ">", "<", ">=", "<=", "contains", "is null", "is not null"}
_METRICS = {"count", "distinct", "sum", "avg", "min", "max", "rows"}
_NUMERIC = {"balance", "managed", "pid", "has_receipt", "has_problem", "amount", "delta", "opening", "available", "reserved"}
# Preserve the local calendar as written by the source (+05:00), not UTC.
_TIME = {"day": 'substr("at", 1, 10)', "hour": 'substr("at", 12, 2)'}
_EXTRA = {
    "mobile_events": {"denial": """CASE WHEN "kind"='denied' THEN
        CASE WHEN "description" IN ('Проверьте учебный логин и PIN.', 'Слишком много попыток. Повторите вход через минуту.')
        THEN 'login' ELSE 'transfer' END END"""},
    "access_log": _TIME,
    "access_path": {
        **_TIME,
        "has_receipt": 'CASE WHEN "receipt" IS NULL THEN 0 ELSE 1 END',
        "has_problem": """CASE WHEN "decision" != 'allowed' OR "receipt" IS NULL THEN 1 ELSE 0 END""",
    },
}


def _field(value, fields):
    if not isinstance(value, str) or value not in fields:
        raise ValueError("Поля нет в выбранной таблице или оно недоступно этому профилю.")
    return value


def _filter(item, fields):
    if not isinstance(item, dict) or set(item) - {"field", "op", "value"}:
        raise ValueError("В фильтре нужны поле, условие и значение.")
    field = _field(item.get("field"), fields)
    op = item.get("op")
    if not isinstance(op, str) or op.strip().lower() not in _OPS:
        raise ValueError("Неизвестное условие фильтра.")
    op = op.strip().lower()
    value = item.get("value")
    if value is None:
        if "value" in item and op in ("=", "!="):
            op = "is null" if op == "=" else "is not null"
        if op not in ("is null", "is not null"):
            raise ValueError("Укажите значение фильтра или выберите проверку на пустое поле.")
    elif op in ("is null", "is not null"):
        raise ValueError("Для проверки пустого поля значение не требуется.")
    elif field in _NUMERIC:
        if op == "contains":
            raise ValueError("Поиск части текста доступен только в текстовых полях.")
        if not (type(value) is int and -(2**63) <= value < 2**63
                or type(value) is float and isfinite(value)):
            raise ValueError(f"Для поля {field} укажите конечное число.")
    elif not isinstance(value, str) or len(value) > 1024 or "\0" in value:
        raise ValueError(f"Для поля {field} укажите текст до 1024 символов.")
    return dict(field=field, op=op, value=value)


def _normalize(cat, spec):
    if not isinstance(cat, BankCatalog) or cat.origin not in PROFILES:
        raise ValueError("Выберите доступный профиль учебного банка.")
    if not isinstance(spec, dict) or set(spec) - _KEYS:
        raise ValueError("Проверьте параметры расчёта. Разрешена только одна таблица.")
    table = spec.get("table")
    if not isinstance(table, str) or (table not in TITLES and table not in LIVE_TITLES) or table not in cat.fields:
        raise ValueError("Выберите таблицу, доступную в этом профиле банка.")
    fields = {name: f'"{name}"' for name in cat.fields[table]}
    fields.update(_EXTRA.get(table, {}))
    filters = spec.get("filters", [])
    if not isinstance(filters, list) or len(filters) > 16:
        raise ValueError("Укажите не более 16 фильтров списком.")
    filters = [_filter(item, fields) for item in filters]
    group = spec.get("group", [])
    if not isinstance(group, list) or len(group) > 2:
        raise ValueError("Выберите не более двух полей для группировки.")
    group = [_field(name, fields) for name in group]
    if len(set(group)) != len(group):
        raise ValueError("Поля группировки не должны повторяться.")
    metric, field = spec.get("metric", "count"), spec.get("field")
    if not isinstance(metric, str) or metric not in _METRICS:
        raise ValueError("Выберите поддерживаемый способ расчёта.")
    if metric == "rows" and group:
        raise ValueError("Для просмотра отдельных строк уберите группировку.")
    if metric in ("count", "rows"):
        if field not in (None, ""):
            raise ValueError("Для просмотра или подсчёта строк оставьте поле расчёта пустым.")
        field = None
    else:
        field = _field(field, fields)
        if metric in ("sum", "avg") and field not in _NUMERIC:
            raise ValueError("Для суммы или среднего выберите числовое поле.")
        if field in {"balance","available","opening","delta","reserved"} and metric != "distinct" and "currency" not in group:
            if not any(f["field"] == "currency" and f["op"] == "=" for f in filters):
                raise ValueError("Выберите одну валюту фильтром currency или сгруппируйте по currency.")
    order = spec.get("order")
    if order in ("", None):
        order = cat.fields[table][0] if metric == "rows" else "value"
    if metric == "rows":
        _field(order, fields)
    elif not isinstance(order, str) or order not in [*group, "value"]:
        raise ValueError("Выберите поле результата для сортировки.")
    desc = spec.get("desc", metric != "rows")
    limit, offset = spec.get("limit", 50), spec.get("offset", 0)
    if type(desc) is not bool:
        raise ValueError("Для сортировки по убыванию укажите true или false.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Размер страницы должен быть целым числом от 1 до 100.")
    if type(offset) is not int or not 0 <= offset <= MAX_OFFSET:
        raise ValueError("Смещение должно быть неотрицательным целым числом до 2⁶³ − 1.")
    return dict(table=table, filters=filters, group=group, metric=metric, field=field,
                order=order, desc=desc, limit=limit, offset=offset), fields


def _condition(item, fields, params):
    column, op = fields[item["field"]], item["op"]
    if op in ("is null", "is not null"):
        return f"{column} {op.upper()}"
    key = "p" + str(len(params) + 1)
    params[key] = item["value"]
    if op == "contains":
        return f"instr(casefold({column}), casefold(:{key})) > 0"
    return f"{column} {op} :{key}"


def _script(spec, columns):
    """CaseScript calls the aggregate column count. Never substitute another metric."""
    metric = spec["metric"]
    used = {*columns, spec["order"], *(f["field"] for f in spec["filters"])}
    if metric not in ("rows", "count") or used.intersection(_EXTRA.get(spec["table"], {})):
        return ""
    if metric == "rows" and spec["order"] != columns[0]:
        # Equal sort keys are resolved by the primary identifier below.
        # CaseScript supports just one ordering field, so it could show a
        # different set of rows at a page boundary.
        return ""
    parts = ["FROM " + spec["table"]]
    clauses = []
    for f in spec["filters"]:
        clause = f["field"] + " " + f["op"].upper()
        value = f["value"]
        if isinstance(value, str):
            clause += " '" + value.replace("'", "''") + "'"
        elif value is not None:
            if "e" in str(value).lower():
                return ""  # CaseScript has no exponential numeric literal.
            clause += " " + str(value)
        clauses.append(clause)
    if clauses:
        parts.append("WHERE " + " AND ".join(clauses))
    if spec["group"]:
        parts.append("GROUP BY " + ", ".join(spec["group"]))
    parts.append("COUNT" if metric == "count" else "SELECT " + ", ".join(columns))
    order = "count" if spec["order"] == "value" else spec["order"]
    if metric == "rows" or spec["group"]:
        parts.append("ORDER BY " + order + (" DESC" if spec["desc"] else " ASC"))
    parts.append(f"LIMIT {spec['limit']} OFFSET {spec['offset']}")
    script = " | ".join(parts)
    return script if len(script) <= 4096 else ""


def measure(cat: BankCatalog, spec: dict) -> dict:
    """Execute a bounded plan entirely inside one profile, with a pre-group row count."""
    spec, fields = _normalize(cat, spec)
    start = perf_counter()
    table, group, metric = spec["table"], spec["group"], spec["metric"]
    params = {}
    conditions = [_condition(f, fields, params) for f in spec["filters"]]
    # Explicit temp schema prevents falling back to the unscoped backing table.
    source = f' FROM temp."{table}"'
    if conditions:
        source += " WHERE " + " AND ".join(conditions)
    names = list(fields) if metric == "rows" else group
    projection = [f'{fields[name]} AS "{name}"' for name in names]
    columns = names.copy()
    if metric != "rows":
        if metric == "count":
            expr = "COUNT(*)"
        elif metric == "distinct":
            expr = f'COUNT(DISTINCT {fields[spec["field"]]})'
        else:
            expr = f'{metric.upper()}({fields[spec["field"]]})'
        projection.append(expr + ' AS "value"')
        columns.append("value")
    sql = "SELECT " + ", ".join(projection) + source
    if group:
        sql += " GROUP BY " + ", ".join(fields[k] for k in group)
    order = spec["order"]
    sql += f' ORDER BY "{order}" ' + ("DESC" if spec["desc"] else "ASC")
    script = _script(spec, columns)
    ties = [cat.fields[table][0]] if metric == "rows" else group
    for key in ties:
        if key != order:
            sql += f', "{key}" ASC'
    sql += " LIMIT (:limit + 1) OFFSET :offset"
    limit = spec["limit"]
    params.update(limit=limit, offset=spec["offset"])
    try:
        with closing(cat.connection()) as db:
            db.set_progress_handler(lambda: int(perf_counter() - start > 4), 2000)
            plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, params)]
            rows = [dict(row) for row in db.execute(sql, params)]
            if metric == "count" and not group and rows:
                total = rows[0]["value"]
            else:
                total = db.execute("SELECT COUNT(*)" + source, params).fetchone()[0]
    except (sqlite3.Error, UnicodeError) as exc:
        raise ValueError("Не удалось завершить расчёт. Проверьте значения или сузьте фильтры.") from exc
    ms = round((perf_counter() - start) * 1000, 2)
    cat.stats.append(dict(plan=plan, returned=len(rows), ms=ms))
    return dict(table=table, spec=spec, columns=columns, rows=rows[:limit],
                truncated=len(rows) > limit, total=total, sql=sql, params=params,
                ms=ms, script=script)
