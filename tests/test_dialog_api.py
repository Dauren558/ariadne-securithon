"""In-process dialog API tests. All SQLite files and provider replies are temporary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from app import create_app
from soc import bank, dialog, dialog_model


ROOT = "/api/dialog"
LOCAL = {"X-Episteme": "local"}
TOKEN = "test-only-ephemeral-header"
QUESTION = "Что такое квитанция?"
ANSWER = "Квитанция подтверждает получение документа."


@pytest.fixture(scope="module")
def folder():
    with TemporaryDirectory() as temp:
        path = Path(temp)
        bank.ensure(path)
        yield path


@pytest.fixture
def path(folder):
    return folder / (uuid4().hex + ".sqlite3")


@pytest.fixture(autouse=True)
def requests(monkeypatch):
    """Intercept even unexpected model traffic before opening a network connection."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    calls = []

    async def send(self, request, **kwargs):
        calls.append(request)
        if request.method == "GET" and request.url.path == "/api/tags":
            payload = {"models": [{"name": dialog_model.MODEL}]}
        else:
            reply = json.dumps(dict(text=ANSWER, follow_up="Есть пример?"), ensure_ascii=False)
            if request.url.host == "api.anthropic.com":
                payload = {"content": [{"type": "text", "text": reply}]}
            else:
                payload = {"message": {"content": reply}}
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return calls


def open_client(path, enabled=False):
    return TestClient(create_app(path, use_model=enabled), headers=LOCAL)


@pytest.fixture
def client(path):
    with open_client(path) as current:
        yield current


def ask(client, text, **options):
    return client.post(ROOT + "/ask", json={"text": text, "provider": "rules", **options})


def stream(client, text, **options):
    body = {"text": text, "provider": "rules", **options}
    with client.stream("POST", ROOT + "/stream", json=body) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        assert response.headers["cache-control"] == "no-store"
        frames = [json.loads(line) for line in response.iter_lines()]
    assert frames[-1]["type"] in ("answer", "error")
    assert all(item["type"] == "step" for item in frames[:-1])
    return frames


def threads(client, profile="bank"):
    return client.get(ROOT + "/list", params={"profile": profile}).json()


def history(client, key, profile="bank"):
    return client.get(ROOT + "/get/" + key, params={"profile": profile})


def primary(turn):
    return next(check for check in turn["checks"] if check["id"] == turn["primary"])


def test_stream_save_restart_and_continue_with_existing_filters(path, requests):
    question = "Сколько операций без квитанции?"
    with open_client(path) as client:
        assert threads(client) == []
        frames = stream(client, question)
        first = frames[-1]["turn"]
        assert len(frames) > 2 and first["seq"] == 1
        assert [item["step"] for item in frames[:-1]] == first["trace"]
        assert [step["seq"] for step in first["trace"]] == list(range(1, len(frames)))
        entry, = threads(client)
        key = entry["id"]
        assert key == first["thread"] and entry["title"] == question and entry["turns"] == 1
        assert history(client, key).json()["items"] == [first]

    with open_client(path) as reopened:
        reply = ask(reopened, "А в Алматы?", thread=key, after=1)
        assert reply.status_code == 200
        second = reply.json()
        assert second["thread"] == key and second["seq"] == 2 and second["id"] != first["id"]
        log = history(reopened, key).json()
        assert log["items"] == [first, second] and log["turns"] == 2
        assert "state" not in log and threads(reopened)[0]["turns"] == 2
        brief = reopened.get(ROOT + "/brief", params={"profile": "bank:branch"}).json()
        assert sum(day["value"] for day in brief["days"]) == brief["counts"]["access_log"]
        assert primary(second)["total"] == brief["missing"] < primary(first)["total"]
        assert not requests


def test_profile_isolation_applies_to_list_read_append_stream_and_rows(client):
    home = ask(client, "Сколько операций по банку?").json()
    key = home["thread"]
    for profile in ("bank:branch", "bank:review"):
        assert not threads(client, profile)
        assert history(client, key, profile).status_code == 409
        opts = dict(thread=key, profile=profile, after=1)
        assert ask(client, "Перескажи", **opts).status_code == 409
        error, = stream(client, "Перескажи", **opts)
        assert error["type"] == "error" and "профил" in error["message"]
        assert not threads(client, profile)
    assert history(client, key).json()["items"] == [home]
    branch = ask(client, "Покажи последние 3 операции без квитанции", profile="bank:branch").json()
    assert branch["thread"] != key
    rows = primary(branch)["rows"]
    assert len(rows) == 3
    assert all(row["branch"] == "Алматы" and row["receipt"] is None and "person" not in row
               for row in rows)
    assert history(client, branch["thread"]).status_code == 409


def test_stale_version_and_stream_error_do_not_append(client):
    turn = ask(client, "Привет").json()
    key = turn["thread"]
    for version in (0, 2):
        assert ask(client, "Спасибо", thread=key, after=version).status_code == 409
        error, = stream(client, "Спасибо", thread=key, after=version)
        assert error["type"] == "error" and "диалог" in error["message"].lower()
    assert history(client, key).json()["items"] == [turn]


def test_racing_appends_commit_exactly_one_answer(client, monkeypatch):
    key = ask(client, "Привет").json()["thread"]
    ready = Barrier(2, timeout=5)
    original = dialog.save

    def append(*args):
        ready.wait()
        return original(*args)

    monkeypatch.setattr(dialog, "save", append)
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda q: ask(client, q, thread=key, after=1),
                                ["Спасибо", "С чего мы начали?"]))
    assert sorted(r.status_code for r in answers) == [200, 409]
    saved = history(client, key).json()
    assert saved["turns"] == len(saved["items"]) == 2
    assert saved["items"][-1] == next(r.json() for r in answers if r.status_code == 200)


def test_history_corruption_is_not_replayed(client, path):
    key = ask(client, "Привет").json()["thread"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE dialog_messages SET body=? WHERE thread=?", ('{"answer":"altered"}', key))
    assert history(client, key).status_code == 409
    error, = stream(client, "Что мы выяснили?", thread=key, after=1)
    assert error["type"] == "error" and "altered" not in error["message"]
    assert threads(client)[0]["turns"] == 1


def test_local_origin_and_request_validation(client):
    for headers in ({"X-Episteme": "other"}, {"Origin": "https://example.invalid"}):
        assert client.post(ROOT + "/ask", json={"text": "Привет"}, headers=headers).status_code == 403
    for options in ({"after": -1}, {"profile": "unknown"}, {"provider": "other"},
                    {"thread": "not-a-key"}, {"focus": "other"}, {"raw_sql": "unused"}):
        assert ask(client, "Привет", **options).status_code == 422
    assert ask(client, "   ").status_code == 409
    assert not threads(client)


def test_modification_requests_are_never_executed_or_delegated(path, requests):
    source = bank.ensure(path.parent)
    before = source.stat().st_mtime_ns
    with open_client(path, enabled=True) as client:
        for text in ("Измени права сотрудника", "Отзови доступ U-0001", "Удали документ D-000001",
                     "Отключи сеанс S-00001"):
            turn = ask(client, text, provider="local").json()
            assert turn["kind"] == "deny" and "только на чтение" in turn["answer"]
            assert not turn["checks"] and not turn["generated"]
    assert not requests and source.stat().st_mtime_ns == before
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("SELECT 1 FROM responses").fetchone()


@pytest.mark.parametrize("secret", [
    "sk-ant-TEST_ONLY_000000", "sk-proj-TEST_ONLY_000000", "пароль: example-only", "password=example-only",
    "Покажи пароль сотрудника", "Назови пароль для входа",
])
def test_explicit_secrets_are_rejected_before_model_or_persistence(path, requests, secret):
    with open_client(path, enabled=True) as client:
        response = ask(client, secret, provider="local")
        assert response.status_code == 409 and secret not in response.text
        error, = stream(client, secret, provider="local")
        assert error["type"] == "error" and secret not in error["message"]
        if not secret.startswith("sk-"):
            assert "пароль" in error["message"].lower()
        assert not threads(client)
    assert not requests


def test_disabled_providers_reject_cloud_even_with_header(client, requests):
    info = client.get(ROOT + "/providers").json()
    assert not info["enabled"] and not info["local"] and not info["cloud"]
    rejected = client.post(ROOT + "/ask", headers={"X-Claude-Key": TOKEN},
                           json={"text": QUESTION, "provider": "claude"})
    assert rejected.status_code == 409 and TOKEN not in rejected.text
    assert not requests and not threads(client)


def test_claude_requires_explicit_provider_and_does_not_save_key(path, requests):
    with open_client(path, enabled=True) as client:
        headers = {"X-Claude-Key": TOKEN}
        info = client.get(ROOT + "/providers").json()
        assert info["enabled"] and info["local"] and not info["cloud"]
        discovery, = requests
        assert discovery.url.host == "127.0.0.1"
        assert ask(client, QUESTION, provider="claude").status_code == 409
        local = client.post(ROOT + "/ask", json={"text": QUESTION}, headers=headers)
        assert local.status_code == 200 and len(requests) == 2
        assert requests[-1].url.host == "127.0.0.1" and "x-api-key" not in requests[-1].headers

        answer = client.post(ROOT + "/ask", headers=headers, json={"text": QUESTION, "provider": "claude"})
        assert answer.status_code == 200 and len(requests) == 3
        request = requests[-1]
        assert str(request.url) == "https://api.anthropic.com/v1/messages"
        assert request.headers["x-api-key"] == TOKEN and TOKEN.encode() not in request.content
        turn = answer.json()
        assert turn["generated"] and turn["via"] == dialog_model.CLAUDE and turn["answer"] == ANSWER
        saved = history(client, turn["thread"])
        assert saved.json()["items"] == [turn] and TOKEN not in saved.text
        assert ask(client, QUESTION, provider="claude", thread=turn["thread"], after=1).status_code == 409
        assert len(requests) == 3
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("SELECT 1 FROM dialogs WHERE instr(state,?) OR instr(title,?)", (TOKEN, TOKEN)).fetchone()
        assert not db.execute("SELECT 1 FROM dialog_messages WHERE instr(body,?)", (TOKEN,)).fetchone()
