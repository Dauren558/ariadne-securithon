"""Synthetic customer sessions and transfers. The source bank stays read-only."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Lock
from time import time

from fastapi import HTTPException, Request, Response

from . import bank
from .domain import now


# Public demo credentials only. Names are display names for the four test logins.
_DEMO = {
    "C-000025": ("Айдана Нурова", "aidana", "1428"),
    "C-000026": ("Арман Сеитов", "arman", "3916"),
    "C-000027": ("Алия Толеу", "aliya", "8254"),
    "C-000037": ("Тимур Ахметов", "timur", "5302"),
}
_COOKIE = "ariadne_demo"
_PATH = "/api/mobile"
_SESSION = 1800
_RESERVE = 120
_LOCK = Lock()
_SCHEMA = """
CREATE TABLE IF NOT EXISTS identities(
    client TEXT PRIMARY KEY, salt BLOB NOT NULL, verifier BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS wallets(
    account TEXT PRIMARY KEY, client TEXT NOT NULL REFERENCES identities(client),
    delta INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(
    sid BLOB PRIMARY KEY, client TEXT NOT NULL REFERENCES identities(client), expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(peer BLOB, client TEXT, at REAL);
CREATE TABLE IF NOT EXISTS events(
    seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
    status TEXT NOT NULL, client TEXT, branch TEXT, from_account TEXT, to_account TEXT,
    recipient TEXT, target_branch TEXT, currency TEXT, description TEXT NOT NULL, amount INTEGER);
CREATE INDEX IF NOT EXISTS event_client ON events(client,seq);
CREATE INDEX IF NOT EXISTS event_recipient ON events(recipient,seq);
CREATE TABLE IF NOT EXISTS holds(
    token BLOB PRIMARY KEY, sid BLOB NOT NULL REFERENCES sessions(sid) ON DELETE CASCADE,
    src TEXT NOT NULL REFERENCES wallets(account), dst TEXT NOT NULL REFERENCES wallets(account),
    amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 1000000), expires REAL NOT NULL,
    event INTEGER UNIQUE REFERENCES events(seq), CHECK(src != dst));
CREATE INDEX IF NOT EXISTS pending_wallet ON holds(src,expires) WHERE event IS NULL;
"""
_EVENT = ("id", "at", "kind", "status", "client", "branch", "from_account",
          "to_account", "recipient", "target_branch", "currency", "description")
_WALLET = ("account", "client", "branch", "currency")


def _path(folder):
    return Path(folder) / "mobile.sqlite3"


def _stamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _hash(value):
    return hashlib.sha256(value.encode()).digest()


def _pin(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 600_000)


@lru_cache(maxsize=8)
def _people(folder):
    """Resolve real account IDs, currencies, branches and opening balances from the seed."""
    cat = bank.catalog(folder, "bank:review")
    people = {}
    with closing(cat.connection()) as db:
        for client, (name, login, pin) in _DEMO.items():
            rows = [dict(row) for row in db.execute("""
                SELECT a.account,a.currency,a.balance,a.branch FROM temp.accounts a
                JOIN temp.customers c ON a.client=c.client AND a.branch=c.branch
                WHERE c.client=? ORDER BY a.currency""", (client,))]
            if [r["currency"] for r in rows] != ["KZT", "USD"]:
                raise ValueError("Не удалось сверить учебные счета клиента с банковской базой.")
            people[client] = dict(client=client, name=name, branch=rows[0]["branch"],
                                  login=login, pin=pin, account=rows[0]["account"], accounts=rows)
    return people


def _connect(folder, write=False):
    db = sqlite3.connect(_path(folder).resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro"),
                         uri=True, timeout=6)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA foreign_keys=ON")
    if not write:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
    return db


def _initialize(folder, people):
    with _LOCK, closing(_connect(folder, True)) as db, db:
        if db.execute("PRAGMA user_version").fetchone()[0] == 1:
            return
        db.executescript(_SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        for p in people.values():
            salt = secrets.token_bytes(16)
            db.execute("INSERT OR IGNORE INTO identities VALUES (?,?,?)",
                       (p["client"], salt, _pin(p["pin"], salt)))
            db.executemany("INSERT OR IGNORE INTO wallets(account,client) VALUES (?,?)",
                           ((a["account"], p["client"]) for a in p["accounts"]))
        db.execute("PRAGMA user_version=1")


@contextmanager
def _write(folder):
    people = _people(folder)
    _initialize(folder, people)
    with closing(_connect(folder, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        ts = time()  # Includes the time spent waiting for any preceding writer.
        db.execute("DELETE FROM sessions WHERE expires<=?", (ts,))
        db.execute("DELETE FROM holds WHERE expires<=? AND event IS NULL", (ts,))
        db.execute("DELETE FROM attempts WHERE at<=?", (ts - 60,))
        yield db, people, ts


def schema(profile):
    if profile not in bank.PROFILES:
        raise ValueError("Неизвестный профиль просмотра банка.")
    reviewer = profile == "bank:review"
    return dict(mobile_events=_EVENT + (("amount",) if reviewer else ()),
                mobile_accounts=_WALLET + (("opening", "delta", "balance", "reserved", "available")
                                            if reviewer else ()))


def active(folder):
    if not _path(folder).is_file():
        return False
    with closing(_connect(folder)) as db:
        return bool(db.execute("PRAGMA user_version").fetchone()[0] and
                    db.execute("SELECT 1 FROM events LIMIT 1").fetchone())


def _events(db, profile, *, key=None, client=None, limit=None):
    fields = schema(profile)["mobile_events"]
    cols = []
    for name in fields:
        if name == "id":
            cols.append("printf('M-%06d',seq) AS id")
        elif profile == "bank:branch" and name in ("recipient", "to_account", "target_branch"):
            cols.append(f"CASE WHEN target_branch='Алматы' THEN {name} END AS {name}")
        else:
            cols.append(name)
    sql = "SELECT " + ",".join(cols) + " FROM events WHERE 1"
    args = []
    if profile == "bank:branch":
        sql += " AND branch='Алматы'"
    if key is not None:
        sql += " AND seq=?"
        args.append(key)
    if client is not None:
        sql += " AND (client=? OR (kind='transfer' AND recipient=?))"
        args.extend((client, client))
    sql += " ORDER BY seq DESC"
    if limit is not None:
        sql += " LIMIT ?"
        args.append(limit)
    return [dict(r) for r in db.execute(sql, args)]


def audit(folder, profile):
    schema(profile)
    if not active(folder):
        return []
    with closing(_connect(folder)) as db:
        return _events(db, profile, limit=80)


def detail(folder, profile, id):
    schema(profile)
    if isinstance(id, str) and re.fullmatch(r"M-[0-9]{6,18}", id) and active(folder):
        with closing(_connect(folder)) as db:
            rows = _events(db, profile, key=int(id[2:]))
            if rows and rows[0]["id"] == id:
                return rows[0]
    raise ValueError("Событие недоступно в этом профиле.")


def _changes(db, ts):
    return {r["account"]: (r["delta"], r["reserved"]) for r in db.execute("""
        SELECT w.account,w.delta,coalesce((SELECT sum(h.amount) FROM holds h
          JOIN sessions s ON h.sid=s.sid WHERE h.src=w.account AND h.event IS NULL
          AND h.expires>? AND s.expires>?),0) AS reserved FROM wallets w""", (ts, ts))}


def install(db, folder, profile):
    """Project only allowed rows into an existing BankCatalog connection.

    Called after temp.accounts exists, before query_only. No credentials, sessions
    or confirmation tokens are attached to the analyst's database.
    """
    fields = schema(profile)
    events, changes = [], {}
    if active(folder):
        with closing(_connect(folder)) as mobile:
            events = _events(mobile, profile)
            changes = _changes(mobile, time())
    names = fields["mobile_events"]
    db.execute("CREATE TEMP TABLE mobile_events(scope_id," + ",".join(names) + ")")
    db.executemany("INSERT INTO mobile_events VALUES (" + ",".join("?" for _ in range(len(names)+1)) + ")",
                   ((profile, *(row[k] for k in names)) for row in events))
    reviewer = profile == "bank:review"
    extra = ",delta INTEGER,reserved INTEGER" if reviewer else ""
    db.execute("CREATE TEMP TABLE _wallet_changes(account TEXT PRIMARY KEY" + extra + ")")
    if reviewer:
        db.executemany("INSERT INTO _wallet_changes VALUES (?,?,?)",
                       ((k, *values) for k, values in changes.items()))
        balances = """,a.balance AS opening,d.delta,a.balance+d.delta AS balance,
                      d.reserved,a.balance+d.delta-d.reserved AS available"""
    else:
        db.executemany("INSERT INTO _wallet_changes VALUES (?)", ((k,) for k in changes))
        balances = ""
    db.execute(f"""CREATE TEMP VIEW mobile_accounts AS
        SELECT a.scope_id,a.account,a.client,a.branch,a.currency{balances}
        FROM temp.accounts a JOIN _wallet_changes d ON d.account=a.account""")
    return dict(mobile_events=len(events),
                mobile_accounts=db.execute("SELECT COUNT(*) FROM mobile_accounts").fetchone()[0])


def _log(db, kind, person, description, target=None, amount=None):
    p, other = person or {}, target or {}
    return db.execute("""INSERT INTO events(at,kind,status,client,branch,from_account,to_account,
        recipient,target_branch,currency,description,amount) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (now(), kind, "denied" if kind == "denied" else "ok", p.get("client"), p.get("branch"),
         p.get("account") if target else None, other.get("account"), other.get("client"),
         other.get("branch"), "KZT" if target else None, description, amount)).lastrowid


def _deny(db, person, reason, code=409):
    # Called only before any debit or credit. Preserve the rejected attempt.
    _log(db, "denied", person, reason)
    db.commit()
    raise HTTPException(code, reason, headers={"Retry-After": "60"} if code == 429 else None)


def _session(db, request, ts):
    cookie = request.cookies.get(_COOKIE, "")
    return db.execute("SELECT * FROM sessions WHERE sid=? AND expires>?", (_hash(cookie), ts)).fetchone()


def _history(row, client, people):
    incoming = row["recipient"] == client
    transfer = row["kind"] == "transfer"
    other = row["client"] if incoming else row["recipient"]
    return {**row, "direction": ("in" if incoming else "out") if transfer else None,
            "counterparty": people[other]["name"] if transfer else None}


def _public(person):
    return {k: person[k] for k in ("client", "name", "branch", "account")}


def _accounts(db, person, ts):
    changes = _changes(db, ts)
    accounts = []
    for row in person["accounts"]:
        delta, reserved = changes[row["account"]]
        balance = row["balance"] + delta
        accounts.append(dict(account=row["account"], currency=row["currency"], balance=balance,
                             reserved=reserved, available=balance - reserved))
    return accounts


def _state(db, session, people, ts):
    if not session:
        return {"authenticated": False}
    client = session["client"]
    person = people[client]
    history = _events(db, "bank:review", client=client, limit=80)
    return dict(authenticated=True, client=client, name=person["name"], branch=person["branch"],
                login=person["login"], expires_at=_stamp(session["expires"]),
                accounts=_accounts(db, person, ts),
                recipients=[_public(p) for p in people.values() if p["client"] != client],
                history=[_history(row, client, people) for row in history])


def _sign_out(db, session, people):
    if session:
        db.execute("DELETE FROM sessions WHERE sid=?", (session["sid"],))
        _log(db, "logout", people[session["client"]], "Выход из мобильного банка")


def attach(app, store):
    folder = store.path.parent

    @app.get(_PATH + "/profiles")
    def profiles():
        return {"profiles": [dict(_public(p), login=p["login"], pin=p["pin"])
                             for p in _people(folder).values()]}

    @app.get(_PATH + "/me")
    def me(request: Request):
        if not request.cookies.get(_COOKIE) or not active(folder):
            return {"authenticated": False}
        people = _people(folder)
        with closing(_connect(folder)) as db:
            ts = time()
            return _state(db, _session(db, request, ts), people, ts)

    @app.post(_PATH + "/login")
    def login(body: dict, request: Request, response: Response):
        login, pin = body.get("login"), body.get("pin")
        peer = _hash(request.client.host if request.client else "local")
        with _write(folder) as (db, people, ts):
            person = next((p for p in people.values() if p["login"] == login), None)
            client = person["client"] if person else None
            count = db.execute("SELECT count(*) FROM attempts WHERE peer=? OR client=?",
                               (peer, client)).fetchone()[0]
            if count >= 5:
                _deny(db, person, "Слишком много попыток. Повторите вход через минуту.", 429)
            record = db.execute("SELECT * FROM identities WHERE client=?", (client,)).fetchone()
            if (set(body) != {"login", "pin"} or not record or not isinstance(pin, str)
                    or not re.fullmatch("[0-9]{4}", pin)
                    or not secrets.compare_digest(_pin(pin, record["salt"]), record["verifier"])):
                db.execute("INSERT INTO attempts VALUES (?,?,?)", (peer, client, ts))
                _deny(db, person, "Проверьте учебный логин и PIN.", 401)
            db.execute("DELETE FROM attempts WHERE client=? AND peer=?", (client, peer))
            _sign_out(db, _session(db, request, ts), people)
            token = secrets.token_urlsafe(32)
            sid, expires = _hash(token), ts + _SESSION
            db.execute("INSERT INTO sessions VALUES (?,?,?)", (sid, client, expires))
            _log(db, "login", person, "Вход в мобильный банк")
            response.set_cookie(_COOKIE, token, max_age=_SESSION, path=_PATH, httponly=True,
                                secure=request.url.scheme == "https", samesite="strict")
            return _state(db, {"client": client, "expires": expires}, people, ts)

    @app.post(_PATH + "/logout")
    def logout(request: Request, response: Response):
        if request.cookies.get(_COOKIE) and active(folder):
            with _write(folder) as (db, people, ts):
                _sign_out(db, _session(db, request, ts), people)
        response.delete_cookie(_COOKIE, path=_PATH, httponly=True, samesite="strict",
                               secure=request.url.scheme == "https")
        return {"authenticated": False}

    @app.post(_PATH + "/preview")
    def preview(body: dict, request: Request):
        if not request.cookies.get(_COOKIE):
            raise HTTPException(401, "Войдите в учебный банк.")
        with _write(folder) as (db, people, ts):
            session = _session(db, request, ts)
            if not session:
                raise HTTPException(401, "Войдите в учебный банк.")
            sender = people[session["client"]]
            src, dst, amount = body.get("from_account"), body.get("to_account"), body.get("amount")
            target = next((p for p in people.values() if p["account"] == dst), None)
            if set(body) != {"from_account", "to_account", "amount"} or src != sender["account"]:
                _deny(db, sender, "Для перевода выберите свой счёт в тенге.")
            if not target or target == sender:
                _deny(db, sender, "Выберите счёт другого учебного клиента в тенге.")
            if type(amount) is not int or not 1 <= amount <= 1_000_000:
                _deny(db, sender, "Введите целое число от 1 до 1 000 000 тенге.")
            account = _accounts(db, sender, ts)[0]
            if amount > account["available"]:
                _deny(db, sender, "Недостаточно доступных средств с учётом резерва.")
            token = secrets.token_urlsafe(32)
            expires = min(ts + _RESERVE, session["expires"])
            db.execute("INSERT INTO holds(token,sid,src,dst,amount,expires) VALUES (?,?,?,?,?,?)",
                       (_hash(token), session["sid"], src, dst, amount, expires))
            return dict(token=token, amount=amount, currency="KZT", expires_at=_stamp(expires),
                        from_account=src, to_account=dst, recipient=_public(target), fee=0,
                        balance_before=account["balance"], balance_after=account["balance"]-amount)

    def resolve_token(body, request, cancel):
        if not request.cookies.get(_COOKIE):
            raise HTTPException(401, "Войдите в учебный банк.")
        with _write(folder) as (db, people, ts):
            session = _session(db, request, ts)
            if not session:
                raise HTTPException(401, "Войдите в учебный банк.")
            sender = people[session["client"]]
            token = body.get("token")
            if set(body) != {"token"} or not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
                _deny(db, sender, "Подтверждение должно содержать только код резерва.")
            hold = db.execute("SELECT * FROM holds WHERE token=? AND sid=?",
                              (_hash(token), session["sid"])).fetchone()
            if not hold:
                _deny(db, sender, "Код не подходит или резерв истёк. Проверьте перевод заново.")
            seq = hold["event"]
            if cancel:
                if seq:
                    _deny(db, sender, "Подтверждённый перевод нельзя отменить в этом окне.")
                db.execute("DELETE FROM holds WHERE token=?", (hold["token"],))
                return _state(db, session, people, ts)
            if not seq:
                target = next(p for p in people.values() if p["account"] == hold["dst"])
                amount = hold["amount"]
                if hold["src"] != sender["account"] or amount > _accounts(db, sender, ts)[0]["balance"]:
                    _deny(db, sender, "Перевод больше недоступен. Обновите данные счёта.")
                # Debit, credit, journal and replay marker share one IMMEDIATE transaction.
                db.execute("UPDATE wallets SET delta=delta-? WHERE account=?", (amount, hold["src"]))
                db.execute("UPDATE wallets SET delta=delta+? WHERE account=?", (amount, hold["dst"]))
                seq = _log(db, "transfer", sender, "Перевод между учебными счетами", target, amount)
                db.execute("UPDATE holds SET event=? WHERE token=?", (seq, hold["token"]))
            event = _events(db, "bank:review", key=seq)[0]
            return dict(receipt=_history(event, session["client"], people), replayed=bool(hold["event"]),
                        state=_state(db, session, people, ts))

    @app.post(_PATH + "/confirm")
    def confirm(body: dict, request: Request):
        return resolve_token(body, request, False)

    @app.post(_PATH + "/cancel")
    def cancel(body: dict, request: Request):
        return resolve_token(body, request, True)
