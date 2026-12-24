"""Isolated test bank. No persistent application state, network or real customers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from soc import bank, bank_stats, language, mobile


API = "/api/mobile"


@pytest.fixture(scope="module")
def folder():
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        bank.ensure(base)
        yield base


@pytest.fixture
def app(folder):
    path = folder / "mobile.sqlite3"
    if path.exists():
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                DROP TRIGGER IF EXISTS fail_transfer;
                DELETE FROM holds; DELETE FROM sessions; DELETE FROM attempts;
                DELETE FROM events; UPDATE wallets SET delta=0;
            """)
    application = FastAPI()
    mobile.attach(application, SimpleNamespace(path=folder / "cases.sqlite3"))
    return application


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def profiles(client):
    return client.get(API + "/profiles").json()["profiles"]


def login(client, index=0):
    p = profiles(client)[index]
    response = client.post(API + "/login", json=dict(login=p["login"], pin=p["pin"]))
    assert response.status_code == 200
    return response


def me(client):
    return client.get(API + "/me").json()


def payment(state, amount=12345):
    return dict(from_account=state["accounts"][0]["account"],
                to_account=state["recipients"][0]["account"], amount=amount)


def reserve(client, state, amount=12345):
    result = client.post(API + "/preview", json=payment(state, amount))
    assert result.status_code == 200
    return result.json()


def confirm(client, token):
    return client.post(API + "/confirm", json={"token": token})


def test_demo_login_salted_pins_cookie_rotation_and_logout(client, folder):
    assert not mobile.active(folder) and mobile.audit(folder, "bank") == []
    assert me(client) == {"authenticated": False}
    choices = profiles(client)
    assert len(choices) >= 2
    assert all(len(p["pin"]) == 4 and p["pin"].isdigit() for p in choices)
    response = login(client)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/mobile" in cookie
    first = response.json()
    assert first == me(client) and first["authenticated"] and "pin" not in first
    assert [a["currency"] for a in first["accounts"]] == ["KZT", "USD"]
    assert all("balance" not in r and "pin" not in r for r in first["recipients"])
    raw_cookie = next(iter(client.cookies.values()))
    with closing(sqlite3.connect(folder / "mobile.sqlite3")) as db:
        salts = list(db.execute("SELECT salt, verifier FROM identities"))
        assert len({s for s, _ in salts}) == len(choices)
        assert all(len(s) == 16 and len(v) == 32 for s, v in salts)
        assert db.execute("SELECT sid FROM sessions").fetchone()[0] != raw_cookie.encode()
    switched = login(client, 1).json()
    assert switched["client"] != first["client"]
    assert next(iter(client.cookies.values())) != raw_cookie
    assert client.post(API + "/logout", json={}).json() == {"authenticated": False}
    assert not client.cookies and not me(client)["authenticated"]
    assert [e["kind"] for e in mobile.audit(folder, "bank")] == ["logout", "login", "logout", "login"]


def test_preview_reserves_confirmation_posts_both_sides_and_keeps_seed_intact(client, app, folder):
    seed = bank.ensure(folder)
    mtime = seed.stat().st_mtime_ns
    state = login(client).json()
    before = state["accounts"][0]["balance"]
    with TestClient(app) as other:
        target = login(other, 1).json()
        incoming = target["accounts"][0]["balance"]
        preview = reserve(client, state)
        key = preview["token"]
        assert preview["recipient"]["client"] == target["client"] and preview["fee"] == 0
        assert preview["balance_before"] == before and preview["balance_after"] == before - 12345
        held = me(client)["accounts"][0]
        assert held["reserved"] == 12345 and held["balance"] == before
        assert held["available"] == before - 12345
        assert me(other)["accounts"][0]["balance"] == incoming
        assert confirm(other, key).status_code == 409
        assert client.post(API + "/confirm", json={"token": key, "amount": 1}).status_code == 409
        result = confirm(client, key).json()
        event = result["receipt"]
        assert event["kind"] == "transfer" and event["direction"] == "out"
        assert event["amount"] == 12345 and event["currency"] == "KZT"
        assert result["state"]["accounts"][0]["balance"] == before - 12345
        assert result["state"]["accounts"][0]["reserved"] == 0
        assert result["state"]["accounts"][1] == state["accounts"][1]
        received = me(other)
        assert received["accounts"][0]["balance"] == incoming + 12345
        assert received["history"][0]["id"] == event["id"]
        assert received["history"][0]["direction"] == "in"
        assert received["history"][0]["counterparty"] == state["name"]
        assert not any(i["kind"] == "login" and i["client"] != target["client"] for i in received["history"])
        assert confirm(client, key).json()["receipt"] == event
        assert client.post(API + "/cancel", json={"token": key}).status_code == 409
    assert seed.stat().st_mtime_ns == mtime
    with closing(sqlite3.connect(seed.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        assert db.execute("SELECT balance FROM accounts WHERE account=?", (event["from_account"],)).fetchone()[0] == before
    with closing(sqlite3.connect(folder / "mobile.sqlite3")) as db:
        assert db.execute("SELECT sum(delta) FROM wallets").fetchone()[0] == 0
        assert db.execute("SELECT token FROM holds").fetchone()[0] != key.encode()


def test_validation_rejects_foreign_same_usd_and_non_integer_amounts(client, folder):
    assert client.post(API + "/preview", json={}).status_code == 401
    assert confirm(client, "no-session").status_code == 401
    state = login(client).json()
    draft = payment(state)
    for change in [dict(from_account=draft["to_account"]), dict(to_account=draft["from_account"]),
                   dict(from_account=state["accounts"][1]["account"]), dict(to_account="A-999999"),
                   dict(currency="USD"), *[dict(amount=x) for x in (True, 25.5, "1", 0, -5, 1_000_001)]]:
        denied = client.post(API + "/preview", json={**draft, **change})
        assert denied.status_code == 409
    assert me(client)["accounts"] == state["accounts"]
    assert all(item["kind"] != "transfer" for item in mobile.audit(folder, "bank:review"))


def test_login_throttle_wrong_pin_and_reset(client, folder, monkeypatch):
    clock = [1_800_000_000]
    monkeypatch.setattr(mobile, "time", lambda: clock[0])
    p = profiles(client)[0]
    for _ in range(5):
        result = client.post(API + "/login", json={"login": p["login"], "pin": "0000"})
        assert result.status_code == 401 and "0000" not in result.text
    blocked = client.post(API + "/login", json={"login": p["login"], "pin": p["pin"]})
    assert blocked.status_code == 429 and blocked.headers["retry-after"]
    assert not me(client)["authenticated"]
    assert all(row["kind"] == "denied" for row in mobile.audit(folder, "bank"))
    clock[0] += 61
    assert login(client).json()["authenticated"]


def test_hold_cancel_expiry_session_timeout_and_logout_release(client, app, monkeypatch):
    clock = [1_800_000_000]
    monkeypatch.setattr(mobile, "time", lambda: clock[0])
    state = login(client).json()
    key = reserve(client, state)["token"]
    cancelled = client.post(API + "/cancel", json={"token": key}).json()
    assert cancelled["accounts"] == state["accounts"]
    assert confirm(client, key).status_code == 409
    key = reserve(client, state)["token"]
    clock[0] += 120
    assert me(client)["accounts"] == state["accounts"]
    assert confirm(client, key).status_code == 409
    key = reserve(client, state)["token"]
    clock[0] += 1800
    assert not me(client)["authenticated"]
    assert confirm(client, key).status_code == 401
    state = login(client).json()
    key = reserve(client, state)["token"]
    with TestClient(app) as second:
        assert login(second).json()["accounts"][0]["reserved"] == 12345
        client.post(API + "/logout")
        assert me(second)["accounts"] == state["accounts"]
        assert confirm(second, key).status_code == 409


def test_concurrent_reservations_and_confirmations_only_debit_once(client, folder):
    state = login(client).json()
    amount = 900_000
    assert amount < state["accounts"][0]["balance"] < amount * 2
    with ThreadPoolExecutor(max_workers=4) as pool:
        attempts = list(pool.map(lambda _: client.post(API + "/preview", json=payment(state, amount)), range(2)))
        assert sorted(r.status_code for r in attempts) == [200, 409]
        token = next(r.json()["token"] for r in attempts if r.is_success)
        results = list(pool.map(lambda _: confirm(client, token).json(), range(4)))
    assert len({r["receipt"]["id"] for r in results}) == 1
    assert sum(not r["replayed"] for r in results) == 1
    assert me(client)["accounts"][0]["balance"] == state["accounts"][0]["balance"] - amount
    assert len([e for e in mobile.audit(folder, "bank") if e["kind"] == "transfer"]) == 1


def test_ledger_failure_rolls_back_both_balances_and_replay_marker(client, folder):
    state = login(client).json()
    token = reserve(client, state)["token"]
    with closing(sqlite3.connect(folder / "mobile.sqlite3")) as db:
        db.execute("""CREATE TRIGGER fail_transfer BEFORE INSERT ON events WHEN NEW.kind='transfer'
                      BEGIN SELECT raise(ABORT,'test ledger unavailable'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            confirm(client, token)
        assert not db.execute("SELECT 1 FROM wallets WHERE delta<>0").fetchone()
        assert db.execute("SELECT event FROM holds").fetchone()[0] is None
        db.execute("DROP TRIGGER fail_transfer")
    assert not confirm(client, token).json()["replayed"]


def test_projected_tables_are_scoped_without_secrets_or_hidden_money(client, folder):
    state = login(client).json()
    result = confirm(client, reserve(client, state)["token"]).json()
    key = result["receipt"]["id"]
    login(client, 1)
    foreign = mobile.audit(folder, "bank:review")[0]["id"]
    with pytest.raises(ValueError):
        mobile.detail(folder, "bank:branch", foreign)
    assert mobile.detail(folder, "bank:review", key)["amount"] == 12345
    assert mobile.detail(folder, "bank:branch", key)["recipient"] is None
    for profile in bank.PROFILES:
        rows = mobile.audit(folder, profile)
        schema = mobile.schema(profile)
        assert all(set(e) == set(schema["mobile_events"]) for e in rows)
        if profile != "bank:review":
            assert "amount" not in schema["mobile_events"] and "balance" not in schema["mobile_accounts"]
            assert all("12345" not in r["description"] for r in rows)
        with closing(bank._connect(bank.ensure(folder))) as db:
            where = " WHERE branch='Алматы'" if profile == "bank:branch" else ""
            db.execute(f"CREATE TEMP VIEW accounts AS SELECT '{profile}' AS scope_id,* FROM main.accounts{where}")
            counts = mobile.install(db, folder, profile)
            db.execute("PRAGMA query_only=ON")
            assert counts["mobile_events"] == len(rows)
            assert counts["mobile_accounts"] == (4 if profile == "bank:branch" else 8)
            for name, fields in schema.items():
                row = db.execute("SELECT * FROM temp." + name + " LIMIT 1").fetchone()
                assert row.keys() == ["scope_id", *fields]
            if profile == "bank:review":
                account = db.execute("SELECT * FROM mobile_accounts WHERE account=?",
                                     (result["receipt"]["from_account"],)).fetchone()
                assert account["balance"] == state["accounts"][0]["balance"] - 12345
                assert account["delta"] == -12345 and account["available"] == account["balance"]
            assert db.execute("SELECT name FROM sqlite_temp_master WHERE name IN ('sessions','holds','identities')").fetchall() == []


def test_recent_window_keeps_older_receipts_addressable(client, folder):
    state = login(client).json()
    old = state["history"][0]["id"]
    for _ in range(81):
        client.post(API + "/preview", json=payment(state, -1))
    recent = mobile.audit(folder, "bank")
    assert len(recent) == 80 and all(e["id"] != old for e in recent)
    assert mobile.detail(folder, "bank", old)["kind"] == "login"
    assert len(me(client)["history"]) == 80


def test_app_receipt_to_analyst_and_casescript_live_balance(app, folder):
    from app import create_app

    with TestClient(create_app(folder / "integrated.sqlite3", use_model=False),
                    headers={"X-Episteme": "local"}) as local:
        state = login(local).json()
        account = state["accounts"][0]
        token = reserve(local, state, 30215)["token"]
        cat = bank.catalog(folder, "bank:review")
        script = ("FROM mobile_accounts | LEFT JOIN accounts ON mobile_accounts.account = accounts.account "
                  f"| WHERE mobile_accounts.account = '{account['account']}' "
                  "| SELECT accounts.balance, mobile_accounts.balance, delta, reserved, available")
        original = account["balance"]
        assert language.run(cat, script)["rows"] == [{
            "accounts.balance": original, "mobile_accounts.balance": original,
            "delta": 0, "reserved": 30215, "available": original - 30215}]
        receipt = confirm(local, token).json()["receipt"]
        event_id = receipt["id"]
        # Reusing a catalog must still see subsequent committed deltas.
        assert language.run(cat, script)["rows"] == [{
            "accounts.balance": original, "mobile_accounts.balance": original - 30215,
            "delta": -30215, "reserved": 0, "available": original - 30215}]
        detail = local.get("/api/bank/bank:review/activity/" + event_id).json()
        assert detail["amount"] == 30215 and detail["id"] == event_id
        assert detail == local.get("/api/bank/bank:review/activity").json()[0]
        assert "amount" not in local.get("/api/bank/bank/activity/" + event_id).json()
        transfers = bank_stats.measure(cat, dict(
            table="mobile_events", metric="sum", field="amount", group=["currency"],
            filters=[dict(field="kind", op="=", value="transfer")]))
        assert transfers["rows"] == [{"currency": "KZT", "value": 30215}]
        analyst = bank.catalog(folder, "bank")
        for query in ["FROM mobile_events | SELECT amount", "FROM mobile_accounts | SELECT balance"]:
            with pytest.raises(ValueError):
                language.run(analyst, query)
        assert local.post(API + "/preview", json=payment(state), headers={"X-Episteme": ""}).status_code == 403


def test_mobile_receipt_dialog_refetches_balances_and_redacts_money(app, folder, monkeypatch):
    from app import create_app

    monkeypatch.delenv("ARIADNE_OPERATOR_PASSWORD", raising=False)
    with TestClient(create_app(folder / "mobile-dialog.sqlite3", use_model=False),
                    headers={"X-Episteme": "local"}) as local:
        def ask(text, profile, previous=None):
            body = dict(text=text, provider="rules", profile=profile)
            if previous:
                body.update(thread=previous["thread"], after=previous["seq"])
            response = local.post("/api/dialog/ask", json=body)
            assert response.status_code == 200, response.text
            turn = response.json()
            assert turn["kind"] == "mobile" and not turn["generated"]
            return turn

        def primary(turn):
            return next(r for r in turn["checks"] if r["id"] == turn["primary"])

        state = login(local).json()
        amount = 45678
        event = confirm(local, reserve(local, state, amount)["token"]).json()["receipt"]
        question = "Проверь перевод " + event["id"]
        review = ask(question, "bank:review")
        checked, = primary(review)["rows"]
        assert primary(review)["table"] == "mobile_events"
        assert checked["id"] == event["id"] and checked["amount"] == amount
        assert event["id"] in review["answer"] and str(amount) in "".join(review["answer"].split())
        assert {check["table"] for check in review["checks"]} >= {"accounts", "mobile_accounts"}

        # A later payment changes both account balances, but the conversation
        # must stay anchored to the original receipt and refresh its evidence.
        more = 222
        confirm(local, reserve(local, state, more)["token"]).raise_for_status()
        follow = ask("Какие сейчас остатки на этих счетах?", "bank:review", review)
        assert follow["thread"] == review["thread"] and follow["seq"] == 2
        assert primary(follow)["rows"][0]["id"] == event["id"]
        balances = {row["account"]: row for check in follow["checks"]
                    if check["table"] == "mobile_accounts" for row in check["rows"]}
        assert set(balances) == {event["from_account"], event["to_account"]}
        for key, sign in (("from_account", -1), ("to_account", 1)):
            row = balances[event[key]]
            assert row["delta"] == sign * (amount + more)
            assert row["available"] == row["balance"] == row["opening"] + row["delta"]
            assert str(row["available"]) in "".join(follow["answer"].split())

        ordinary = ask(question, "bank")
        assert ordinary["thread"] != review["thread"]
        assert primary(ordinary)["rows"][0]["id"] == event["id"]
        assert str(amount) not in "".join(ordinary["answer"].split())
        private = {"balance", "opening", "delta", "reserved", "available", "amount"}
        assert all(not private.intersection(row) for check in ordinary["checks"] for row in check["rows"])
        assert all("₸" not in item["detail"] for item in ordinary["hypotheses"])
        total = ask("Сколько переводов в мобильном банке?", "bank", ordinary)
        assert primary(total)["table"] == "mobile_events"
        assert primary(total)["rows"] == [{"value": 2}]



def test_novice_dialog_distinguishes_money_from_files_and_filters_by_direction(app, folder, monkeypatch):
    from app import create_app

    monkeypatch.delenv("ARIADNE_OPERATOR_PASSWORD", raising=False)
    with TestClient(create_app(folder / "beginner.sqlite3", use_model=False),
                    headers={"X-Episteme": "local"}) as local:
        def ask(text, previous=None, profile="bank"):
            data=dict(text=text, provider="rules", profile=profile)
            if previous:
                data.update(thread=previous["thread"], after=previous["seq"])
            result=local.post("/api/dialog/ask",json=data)
            assert result.status_code==200,result.text
            return result.json()

        def primary(turn):
            return next(r for r in turn["checks"] if r["id"]==turn["primary"])

        question="привет какая последняя транзакциябыла?"
        first=ask(question)
        assert "E-144000" in first["answer"] and "документ" in first["answer"]
        receipt=ask("последняя квитанция",first)
        assert "R-144000" in receipt["answer"] and "18:00:02" in receipt["answer"]
        assert primary(receipt)["spec"]["order"]=="accepted_at"
        assert "Архив" in ask("Кто получил документ?",receipt)["answer"]
        state=login(local).json()
        assert "E-144000" in ask(question)["answer"]
        invalid=local.post(API+"/preview",json=payment(state,0))
        assert invalid.status_code>=400
        live=confirm(local,reserve(local,state,1250)["token"]).json()["receipt"]
        translated=ask(question)
        assert live["id"] in translated["answer"] and "UTC+5" in translated["answer"]
        assert primary(ask("Кто сегодня входил в клиентский банк?"))["rows"][0]["kind"]=="login"
        assert live["target_branch"]=="Астана"
        for text,expected in [
            ("Сколько переводов в Астану в мобильном банке?",1),
            ("Сколько переводов в Астане в мобильном банке?",0),
            ("Сколько переводов из Астаны в мобильном банке?",0),
            ("Сколько переводов получил клиент C-000026?",1),
            ("Сколько переводов отправил клиент C-000026?",0),
            ("Сколько переводов на счёт A-000026?",1),
            ("Сколько переводов со счёта A-000026?",0),
            ("Сколько переводов на счёт A-000059?",0),
            ("Сколько отказов во входе в мобильный банк?",0),
            ("Сколько отказов при переводе в мобильном банке?",1),
        ]:
            assert primary(ask(text))["rows"]==[{"value":expected}],text
        assert "списания" in ask("Сколько переводов по счёту A-000026?")["answer"]
        blocked=ask("Сколько переводов в Астану?",profile="bank:branch")
        assert blocked["kind"]=="restricted" and not blocked["checks"] and "недоступны" in blocked["answer"]
        assert "аудитору" in ask("Сколько денег перевели в мобильном банке?")["answer"]
        assert primary(ask("Сколько денег перевели в мобильном банке?",profile="bank:review"))["rows"]==[{"value":1250}]
