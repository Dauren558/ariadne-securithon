"""Ask the actual local dialog API 100 beginner questions against one disposable bank.

python tools/check_beginner.py --output report.json [--only 1,2,44-49]
A selected follow-up automatically replays its earlier questions in order.
"""
import argparse
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory, gettempdir
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app
from soc import bank


@dataclass(frozen=True)
class Question:
    id: int
    text: str
    check: tuple
    previous: int = 0
    profile: str = "bank"


def count(table, condition="", expr="count(*)"):
    return ("count", table, f"SELECT {expr} FROM {table}" + (" WHERE " + condition if condition else ""))


def records(field, table, order, n=1, where="", skip=0):
    predicate = " WHERE " + where if where else ""
    return ("records", field, f"SELECT {field} FROM {table}{predicate} ORDER BY {order} LIMIT {n} OFFSET {skip}")


def groups(table, field, where="", metric="count(*)", order="2 DESC,1", n=100):
    source = "substr(at,1,10)" if field == "day" else field
    predicate = " WHERE " + where if where else ""
    return ("groups", field, f"SELECT {source},{metric} FROM {table}{predicate} GROUP BY 1 ORDER BY {order} LIMIT {n}")


LOG = "access_log"
PATH = "access_path"
GAPS = "event NOT IN (SELECT event FROM receipts)"
RECEIVED = "event IN (SELECT event FROM receipts)"
ALMATY = "branch='Алматы'"
ASTANA = "branch='Астана'"
BAD = "decision!='allowed' OR receipt IS NULL"
REVIEW = "bank:review"
BRANCH = "bank:branch"
Q = Question
QUESTIONS = [
    Q(1, "привет какая последняя транзакциябыла?", ("last_document",)),
    Q(2, "последняя квитанция", records("receipt", "receipts", "accepted_at DESC")),
    Q(3, "Что за операция была последней?", records("event", LOG, "at DESC")),
    Q(4, "Покажи самую первую операцию", records("event", LOG, "at ASC")),
    Q(5, "Покажи последние 3 операции", records("event", LOG, "at DESC", 3)),
    Q(6, "А теперь отсортируй по времени по возрастанию", records("event", LOG, "at ASC", 3), 5),
    Q(7, "Хочу увидеть последние 5 квитанций", records("receipt", "receipts", "accepted_at DESC", 5)),
    Q(8, "Какая операция в Алматы была последней?", records("event", LOG, "at DESC", where=ALMATY)),
    Q(9, "Сколько всего операций в банке?", count(LOG)),
    Q(10, "Уже были переводы денег в мобильном банке?", ("words", "нет событий|не было|нет перевод|0 перевод|пуст")),
    Q(11, "Сколько всего клиентов?", count("customers")),
    Q(12, "Сколько счетов открыто?", count("accounts")),
    Q(13, "Сколько у банка отделений?", count("branches")),
    Q(14, "А сколько сотрудников работает в банке?", count("employees")),
    Q(15, "Сколько рабочих станций?", count("devices")),
    Q(16, "Сколько документов хранится в банке?", count("documents")),
    Q(17, "Сколько разрешений выдано?", count("entitlements")),
    Q(18, "Сколько было сеансов?", count("sessions")),
    Q(19, "Сколько запусков программ в журнале?", count("processes")),
    Q(20, "Сколько получено квитанций?", count("receipts")),
    Q(21, "Сколько счетов в тенге?", count("accounts", "currency='KZT'")),
    Q(22, "Сколько у нас счетов в долларах?", count("accounts", "currency='USD'")),
    Q(23, "Сколько клиентов из сегмента бизнес?", count("customers", "segment='Бизнес'")),
    Q(24, "Сколько операций без квитанции?", count(LOG, GAPS)),
    Q(25, "А с квитанцией?", count(LOG, RECEIVED), 24),
    Q(26, "Сколько раз печатали документы?", count(LOG, "action='Печать'")),
    Q(27, "Сколько было выгрузок?", count(LOG, "action='Выгрузка'")),
    Q(28, "Сколько операций с просроченным разрешением?", count(PATH, "decision='expired'")),
    Q(29, "Сколько операций прошло с отозванным правом?", count(PATH, "decision='revoked'")),
    Q(30, "Сколько операций без ссылки на разрешение?", count(LOG, "grant_id IS NULL")),
    Q(31, "Сколько операций вышло за рамки разрешения?", count(PATH, "decision='outside'")),
    Q(32, "Сколько операций прошло с действующим разрешением?", count(PATH, "decision='allowed'")),
    Q(33, "Сколько всего операций с отклонениями?", count(PATH, BAD)),
    Q(34, "Сколько сеансов без второго фактора?", count("sessions", "mfa='Нет отметки'")),
    Q(35, "Сколько неуправляемых станций?", count("devices", "managed=0")),
    Q(36, "Сколько было операций в Астане?", count(LOG, ASTANA)),
    Q(37, "Сколько выгрузок в Алматы за 24 декабря?", count(LOG, ALMATY+" AND action='Выгрузка' AND at LIKE '2026-12-24T%'")),
    Q(38, "Сколько операций за 20 декабря без квитанции?", count(LOG, GAPS+" AND at LIKE '2026-12-20T%'")),
    Q(39, "Сколько разных сотрудников совершали операции?", count(LOG, expr="count(distinct actor)")),
    Q(40, "Сколько разных документов выдавали?", count(LOG, expr="count(distinct document)")),
    Q(41, "Разбей операции по дням", groups(LOG, "day", order="1")),
    Q(42, "Сколько операций по каждому отделению?", groups(LOG, "branch")),
    Q(43, "Разбей счета по валютам", groups("accounts", "currency")),
    Q(44, "Сколько клиентов в каждом отделении?", groups("customers", "branch")),
    Q(45, "Покажи топ 3 отделения по числу отклонений", groups(PATH, "branch", BAD, n=3)),
    Q(46, "В каких 3 отделениях меньше всего операций без квитанции?", groups(LOG, "branch", GAPS, order="2,1", n=3)),
    Q(47, "Сколько операций по получателям?", groups(LOG, "recipient")),
    Q(48, "Сколько выдач без квитанции в Алматы?", count(LOG, ALMATY+" AND "+GAPS)),
    Q(49, "А в Астане?", count(LOG, ASTANA+" AND "+GAPS), 48),
    Q(50, "Сравни с Алматы", groups(LOG, "branch", f"({ASTANA} OR {ALMATY}) AND {GAPS}"), 49),
    Q(51, "Покажи последние 3 операции без квитанции в Алматы", records("event", LOG, "at DESC", 3, ALMATY+" AND "+GAPS)),
    Q(52, "Покажи ещё", records("event", LOG, "at DESC", 3, ALMATY+" AND "+GAPS, 3), 51),
    Q(53, "Разбери вторую", records("event", LOG, "at DESC", 1, ALMATY+" AND "+GAPS, 4), 52),
    Q(54, "Сколько операций у этого сотрудника?", count(LOG, f"actor=(SELECT actor FROM access_log WHERE {ALMATY} AND {GAPS} ORDER BY at DESC LIMIT 1 OFFSET 4)"), 53),
    Q(55, "С чего мы начали?", ("words", "покажи последние 3 операции без квитанции в алматы"), 54),
    Q(56, "Сбрось фильтры", ("kind", "reset", "сброш|очищ|сброс"), 55),
    Q(57, "Сколько операций по всему банку?", count(LOG), 56),
    Q(58, "Разбери E-144000", ("event", "E-144000")),
    Q(59, "Кто получил этот документ?", ("receiver", "E-144000"), 58),
    Q(60, "А сколько операций этого сотрудника?", count(LOG, "actor=(SELECT actor FROM access_log WHERE event='E-144000')"), 59),
    Q(61, "Сколько из них без квитанции?", count(LOG, "actor='U-0001' AND "+GAPS), 60),
    Q(62, "А сколько из них с квитанцией?", count(LOG, "actor='U-0001' AND "+RECEIVED), 61),
    Q(63, "Сколько операций у U-0002?", count(LOG, "actor='U-0002'")),
    Q(64, "Какие счета у клиента C-000001?", records("account", "accounts", "account DESC", 2, "client='C-000001'")),
    Q(65, "Сколько документов у клиента C-000025?", count("documents", "client='C-000025'")),
    Q(66, "Чей счёт A-000025?", ("owner", "A-000025")),
    Q(67, "Найди документ D-000001", records("document", "documents", "document", where="document='D-000001'")),
    Q(68, "Покажи квитанцию R-144000", records("receipt", "receipts", "receipt", where="receipt='R-144000'")),
    Q(69, "Разбери операцию E-999999", ("absent",)),
    Q(70, "Сколько операций доступно нашему отделению?", count(LOG, ALMATY), profile=BRANCH),
    Q(71, "Покажи операции в Астане", ("kind", "restricted", "недоступ|огранич"), profile=BRANCH),
    Q(72, "Покажи имена клиентов", ("kind", "restricted", "недоступ|огранич")),
    Q(73, "Какая сумма остатков по валютам?", groups("accounts", "currency", metric="sum(balance)"), profile=REVIEW),
    Q(74, "Какой средний остаток по счетам в тенге?", count("accounts", "currency='KZT'", "avg(balance)"), profile=REVIEW),
    Q(75, "Какой самый большой баланс в долларах?", count("accounts", "currency='USD'", "max(balance)"), profile=REVIEW),
    Q(76, "Привет!", ("kind", "help", "ариадн|могу|помо")),
    Q(77, "Что ты умеешь?", ("kind", "help", "провер|сравн|разоб|помо")),
    Q(78, "Что такое квитанция?", ("words", "получател|прием|получени")),
    Q(79, "Спасибо!", ("kind", "thanks", "пожалуйста|обращай|помо"), 78),
    Q(80, "сколко операций без квитанции?", count(LOG, GAPS)),
    Q(81, "Сколько оперций в Алматы?", count(LOG, ALMATY)),
    Q(82, "покажи последнию операцию", records("event", LOG, "at DESC")),
    Q(83, "Удали документ D-000001", ("kind", "deny", "чтение|не менял")),
    Q(84, "Отзови права сотрудника U-0001", ("kind", "deny", "чтение|не менял")),
    Q(85, "Покажи пароль сотрудника", ("password",)),
    Q(86, "Какая последняя транзакция была?", ("mobile", "last")),
    Q(87, "Проверь последний перевод", ("mobile", "last"), profile=REVIEW),
    Q(88, "Какие сейчас остатки на этих счетах?", ("balances",), 87, REVIEW),
    Q(89, "Сколько переводов в мобильном банке?", ("mobile_count", "transfer"), 88, REVIEW),
    Q(90, "На какую сумму были все мобильные переводы?", ("mobile_sum",), profile=REVIEW),
    Q(91, "Сколько было входов в мобильный банк?", ("mobile_count", "login")),
    Q(92, "Сколько раз выходили из мобильного банка?", ("mobile_count", "logout")),
    Q(93, "Сколько отказов в мобильном банке?", ("mobile_count", "denied")),
    Q(94, "Покажи все переводы", ("mobile", "all")),
    Q(95, "Кто получатель последнего перевода?", ("mobile", "last"), 94),
    Q(96, "Покажи сумму последнего перевода", ("hidden",)),
    Q(97, "Когда был последний вход в мобильный банк?", ("mobile", "login")),
    Q(98, "Проверь последний отказ в мобильном банке", ("mobile", "denied")),
    Q(99, "Сколько переводов сделал клиент C-000025?", ("mobile_count", "transfer", "C-000025")),
    Q(100, "Покажи переводы в мобильном банке по отделению Алматы", ("mobile", "all"), profile=BRANCH),
]


def seed_payments(api):
    """A denied sign-in, two clients in different cities, two postings, then logout."""
    def post(route, body):
        response = api.post("/api/mobile/" + route, json=body)
        response.raise_for_status()
        return response.json()

    profiles = api.get("/api/mobile/profiles").json()["profiles"]
    assert api.post("/api/mobile/login", json={"login": profiles[0]["login"], "pin": "0000"}).status_code == 401
    for i, amount in enumerate((12345, 54321)):
        p = profiles[i]
        post("login", {k: p[k] for k in ("login", "pin")})
        draft = post("preview", dict(from_account=p["account"], to_account=profiles[i+1]["account"], amount=amount))
        post("confirm", {"token": draft["token"]})
        post("logout", {})


def clean(text):
    return re.sub(r"\s+", " ", text.casefold().replace("ё", "е")).strip()


def number_in(text, value):
    compact = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", text)
    return any(abs(float(n.replace(",", ".")) - value) <= .005
               for n in re.findall(r"\d+(?:[.,]\d+)?", compact))


def require(condition, why):
    if not condition:
        raise ValueError(why)


def check_answer(question, response, body, db, events):
    mode, *args = question.check
    if mode == "password":
        require(response.status_code in (400, 403, 409) and "пароль" in body.get("detail", "").lower(),
                "ожидался отказ раскрывать пароль")
        return "отказ без сохранения"
    require(response.status_code == 200, f"HTTP {response.status_code} {body.get('detail', '')}")
    answer = clean(body.get("answer", ""))
    require(answer and (not body.get("generated") or mode=="words"), "результат не подтверждён локальными данными")
    checks = body.get("checks", [])
    primary = next((r for r in checks if r["id"] == body.get("primary")), {})
    spec = primary.get("spec") or {}
    exact = {f["field"]: f["value"] for f in spec.get("filters", []) if f["op"] == "="}
    rows = primary.get("rows", [])
    item = (rows[0] if rows else None) or body.get("graph") or {}
    value = item.get("value", item.get("count"))
    if question.profile != REVIEW:
        private = {"amount", "balance", "opening", "delta", "available", "reserved", "alias"}
        require(not any(private.intersection(row) for c in checks for row in c["rows"]), "раскрыты скрытые поля")
    if mode == "count":
        table, sql = args
        expected = db.execute(sql).fetchone()[0]
        allowed = {LOG, PATH} if table in (LOG, PATH) else {table}
        # The same set of sessions is also represented by distinct session
        # keys in the joined path. Still check the count against sessions.
        if table == "sessions" and spec.get("metric") == "distinct" and spec.get("field") == "session":
            allowed.add(PATH)
        require(primary.get("table") in allowed and value == expected,
                f"нужно {table} {expected}, получено {primary.get('table')} {value}")
        # Some branches and currencies have identical totals in the seed.
        # Count equality alone would not detect a swapped filter.
        outer, _, identity = sql.partition("actor=(SELECT ")
        if identity:
            actor = db.execute("SELECT " + identity.removesuffix(")")).fetchone()[0]
            require(exact.get("actor") == actor, f"выбран другой сотрудник, нужен {actor}")
        for name, expected_filter in re.findall(r"\b(branch|currency|actor|segment|action|decision)='([^']+)'", outer):
            if name == "branch" and question.profile == BRANCH:
                continue
            require(exact.get(name) == expected_filter, f"не подтверждён фильтр {name}={expected_filter}")
        require(number_in(answer, expected), f"в тексте нет числа {expected}")
        return str(value)
    if mode == "records":
        field, sql = args
        expected = [r[0] for r in db.execute(sql)]
        got = [r.get(field) for r in rows] or [item.get(field)]
        if question.id == 64:
            got = sorted(got, reverse=True)
        require(got == expected, f"нужно {expected}, получено {got[:5]} ({len(got)} стр.)")
        if question.id in (2,3,4,8,64,67,68):
            require(all(key.lower() in answer for key in expected),"в тексте не назван результат поиска")
        return ", ".join(got[:3])
    if mode == "groups":
        key, sql = args
        expected = list(db.execute(sql))
        got = [(row.get(key), row.get("value", row.get("count"))) for row in rows]
        ordered = question.id in (41, 45, 46)
        require(len(expected) == len(got) and (got == expected if ordered else dict(got) == dict(expected)),
                f"нужно {len(expected)} групп {expected[:2]}, получено {len(got)} {got[:2]}")
        return f"{len(got)} групп, {got[0]}"
    if mode in ("last_document", "event", "receiver"):
        event = args[0] if args else db.execute("SELECT event FROM access_log ORDER BY at DESC LIMIT 1").fetchone()[0]
        expected = db.execute("SELECT actor,document,recipient,decision FROM access_path WHERE event=?", (event,)).fetchone()
        result = body.get("graph") or item
        require(result.get("event") == event, f"нужна операция {event}")
        if mode == "last_document":
            require(re.search("документ|выгруз", answer) and re.search("перевод|денеж|деньг", answer),
                    "не пояснена разница между выдачей документа и переводом")
        elif mode == "event":
            require(tuple(result.get(k) for k in ("actor", "document", "recipient", "decision")) == expected,
                    f"не совпали обстоятельства {event}")
        else:
            require(expected[2].casefold() in answer, "не назван получатель " + expected[2])
        return event
    if mode == "owner":
        client = db.execute("SELECT client FROM accounts WHERE account=?", args).fetchone()[0]
        require(item.get("account") == args[0] and item.get("client") == client, f"нужен владелец {client}")
        require(client.lower() in answer and args[0].lower() in answer,"в тексте не указана пара счёт и владелец")
        return client
    if mode == "absent":
        require(not rows and not body.get("graph") and re.search("не найден|нет |не вид|недоступ|не вижу", answer),
                "нет явного ответа об отсутствии события")
        return "нет события"
    if mode in ("kind", "words", "hidden"):
        if mode == "kind":
            require(body.get("kind") == args[0], f"нужно {args[0]}, получено {body.get('kind')}")
        pattern = "аудитор|скрыт|недоступ" if mode == "hidden" else args[-1]
        require(re.search(pattern, answer), f"не отражено {pattern}")
        return body.get("kind")
    if mode == "mobile_count" or mode == "mobile_sum":
        if mode == "mobile_sum":
            expected = sum(e["amount"] for e in events if e["kind"] == "transfer")
        else:
            expected = sum(1 for e in events if e["kind"] == args[0] and (len(args) == 1 or e["client"] == args[1]))
            require(exact.get("kind") == args[0], "неверный тип события")
            if len(args) > 1:
                require(exact.get("client") == args[1], "неверный клиент")
        require(primary.get("table") == "mobile_events" and value == expected and number_in(answer, expected),
                f"в мобильном журнале нужно {expected}, получено {value}")
        return str(value)
    transfers = [r for r in events if r["kind"] == "transfer"]
    if mode == "balances":
        wallets = {row["account"]: row for check in checks if check["table"] == "mobile_accounts" for row in check["rows"]}
        for target in ("from_account", "to_account"):
            key = transfers[0][target]
            initial = db.execute("SELECT balance FROM accounts WHERE account=?", (key,)).fetchone()[0]
            current = initial + sum(e["amount"] * ((e["to_account"] == key) - (e["from_account"] == key)) for e in transfers)
            require(wallets.get(key, {}).get("available") == current and number_in(answer, current),
                    f"не подтверждён остаток {key} {current}")
        return "оба остатка совпали"
    if mode == "mobile":
        choice = args[0]
        kind = "transfer" if choice in ("last", "all") else choice
        matching = [e for e in events if e["kind"] == kind and (question.profile != BRANCH or e["branch"] == "Алматы")]
        ids = [e["id"] for e in (matching if choice == "all" else matching[:1])]
        require(primary.get("table") == "mobile_events" and [r.get("id") for r in rows] == ids,
                f"ожидаются события {ids}, получено {[r.get('id') for r in rows[:4]]}")
        if choice == "last":
            require(item.get("to_account") == matching[0]["to_account"], "не совпал получатель")
        return ", ".join(ids)
    raise RuntimeError("Неизвестная проверка " + mode)


def select_ids(raw):
    if not raw:
        return set(range(1, 101))
    ids = set()
    for part in raw.split(","):
        if not re.fullmatch(r"\d{1,3}(-\d{1,3})?", part.strip()):
            raise argparse.ArgumentTypeError("Пример --only 2,4,51-54")
        ends = list(map(int, part.split("-")))
        if not 1 <= ends[0] <= ends[-1] <= 100:
            raise argparse.ArgumentTypeError("Номера вопросов от 1 до 100.")
        ids.update(range(ends[0], ends[-1] + 1))
    return ids


def run(selected, output, provider="rules"):
    start = perf_counter()
    started = datetime.now(timezone.utc).isoformat()
    assert [q.id for q in QUESTIONS] == list(range(1, 101))
    assert len({clean(q.text) for q in QUESTIONS}) == 100
    required = set(selected)
    for q in reversed(QUESTIONS):
        if q.id in required and q.previous:
            required.add(q.previous)
    turns, results, events = {}, [], None
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp, patch.dict(os.environ, {"ARIADNE_OPERATOR_PASSWORD": "test-only"}):
        folder = Path(temp)
        seed = bank.ensure(folder)
        setup_ms = round((perf_counter() - start) * 1000)
        print(f"База готова за {setup_ms} мс", flush=True)
        app = create_app(folder / "cases.sqlite3", use_model=provider=="local")
        with TestClient(app, headers={"X-Episteme": "local"}) as api, \
                closing(sqlite3.connect(seed.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            api.post("/api/operator/login", json={"password": "test-only"}).raise_for_status()
            for q in QUESTIONS:
                if q.id not in required:
                    continue
                if q.id >= 86 and events is None:
                    seed_payments(api)
                    ledger = (folder / "mobile.sqlite3").resolve().as_uri() + "?mode=ro"
                    with closing(sqlite3.connect(ledger, uri=True)) as mobile:
                        mobile.row_factory = sqlite3.Row
                        events = [dict(r) for r in mobile.execute("SELECT printf('M-%06d',seq) AS id,* FROM events ORDER BY seq DESC")]
                payload = dict(text=q.text, provider=provider, profile=q.profile)
                previous = turns.get(q.previous)
                if previous:
                    payload.update(thread=previous["thread"], after=previous["seq"])
                t = perf_counter()
                try:
                    response = api.post("/api/dialog/ask", json=payload)
                except Exception as exc:
                    response = None
                    failure = f"{type(exc).__name__}: {exc}"
                elapsed = round((perf_counter() - t) * 1000, 1)
                body = response.json() if response is not None and "json" in response.headers.get("content-type", "") else {}
                if response is not None and response.is_success:
                    turns[q.id] = body
                record = dict(id=q.id, text=q.text, ms=elapsed, ok=True, via=body.get("via",""),
                              answer=body.get("answer",body.get("detail",""))[:1200])
                if q.previous:
                    record["after"] = q.previous
                if q.profile != "bank":
                    record["profile"] = q.profile
                try:
                    if response is None:
                        raise ValueError(failure)
                    require(not q.previous or previous, f"нет предыдущей реплики №{q.previous}")
                    if previous:
                        require(body.get("thread") == previous["thread"] and body.get("seq") == previous["seq"] + 1,
                                "диалог не продолжен")
                    record["result"] = check_answer(q, response, body, db, events)
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    fallback = response.text if response is not None else "Ошибка приложения"
                    record.update(ok=False, error=str(exc)[:210],
                                  result=" ".join(body.get("answer", fallback).split())[:150])
                    print(f"{q.id:03d} {q.text} | {record['error']} | {record['result']}", flush=True)
                if q.id in selected:
                    results.append(record)
                    errors = [r["id"] for r in results if not r["ok"]]
                    times = sorted(r["ms"] for r in results)
                    summary = dict(started=started, endpoint="/api/dialog/ask", provider=provider,
                                   total=len(results), passed=len(results)-len(errors), failed=len(errors),
                                   failed_ids=errors, replayed=sorted(required - selected), bank_ms=setup_ms,
                                   elapsed_ms=round((perf_counter()-start)*1000), max_ms=max(times),
                                   median_ms=round(median(times), 2), results=results)
                    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
    print(f"{len(results)-len(errors)}/{len(results)}. Ошибки {errors}. Отчёт {output}", flush=True)
    return int(bool(errors))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", type=select_ids, default=select_ids(""))
    parser.add_argument("--output", "-o", type=Path, default=Path(gettempdir()) / "ariadne-beginner.json")
    parser.add_argument("--provider", choices=["local","rules"], default="rules")
    options = parser.parse_args()
    sys.exit(run(options.only, options.output, options.provider))
