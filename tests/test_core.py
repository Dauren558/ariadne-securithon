import asyncio
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from app import create_app
from fabric import Fabric, Table
from lab.node import Activity, DEMO, laboratory
from soc import advisor
from soc.agent import investigate
from soc.catalog import Catalog, CaseScript
from soc.domain import Probe, Query
from soc.reasoning import verify


def run(activity, **options):
    with laboratory(activity) as (alert, sensor):
        return asyncio.run(investigate(alert, sensor, use_model=False, **options))


def test_lazy_relations_and_unrelated_domain():
    calls = Counter()
    def adapter(name, rows):
        def read(scope):
            calls[name, scope] += 1
            return rows
        return read
    # A different sector needs only data bindings. Nothing SOC-specific in the engine.
    tables = [
        Table("orders", ("id", "permit"), adapter("orders", [{"id": 1, "permit": "P1"}])),
        Table("gates", ("truck", "permit"), adapter("gates", [
            {"truck": "A", "permit": "P1"}, {"truck": "B", "permit": "P2"}])),
        Table("other", ("id",), adapter("other", [])),
    ]
    with Fabric(["lab"], tables) as db:
        assert not calls
        sql = """SELECT truck, orders.id FROM gates
                 LEFT JOIN orders ON gates.permit=orders.permit AND orders.scope_id=gates.scope_id
                 WHERE gates.scope_id=:scope"""
        assert db.select(sql, {"scope":"lab"}) == [
            {"truck":"A", "id":1}, {"truck":"B", "id":None}]
        db.select(sql, {"scope":"lab"})
        assert calls == Counter({("gates","lab"):1, ("orders","lab"):1})
        with pytest.raises(ValueError):
            db.select("DELETE FROM gates")


@pytest.mark.parametrize("activity,expected", zip(DEMO, ["attack", "false_positive"] * 3))
def test_six(activity, expected):
    data = run(activity)
    assert data["verdict"] == expected
    assert data["elapsed_ms"] < 60000
    obs = {o["probe"]: o for o in data["observations"]}
    assert set(obs) >= {"process","network","files","logins","permit"}
    assert obs["process"]["raw"]["pid"] == obs["network"]["raw"]["pid"]
    assert obs["files"]["raw"]["before"] != obs["files"]["raw"]["after"]
    assert set(data["evidence"]) <= {o["ref"] for o in obs.values()}
    assert set(data["alert"]) == {"id", "node", "session", "rule", "occurred_at"}
    assert data["trace"][-1]["kind"] == "verdict"
    assert len(obs) == 6
    assert len(data["sensitivity"]) == len(obs)


@pytest.mark.parametrize("offline", ["network","receipt","logins","files","process","permit"])
def test_missing_never_proves_normality(offline):
    r = run(Activity(rule="transfer", offline=offline))
    assert r["verdict"] == "review"
    assert r["gaps"]


def test_mixed_and_lost_receipt():
    activity = Activity(rule="transfer", destination="both", origin="console")
    good = run(activity)
    assert good["verdict"] == "attack"
    assert {r["permission"] for r in good["deliveries"]} == {"denied","allowed"}
    r = run(activity.model_copy(update={"transfer_id":"lost"}))
    assert r["verdict"] == "review"
    assert len(r["deliveries"]) == 2
    item = next(d for d in r["deliveries"] if d["recipient"] == "stage")
    assert item["pid"] is None and item["tx"] is None and item["attribution"] == "unknown"


def test_timestamp_and_content_conflicts():
    result = run(DEMO[0])
    catalog = Catalog.archive([result])
    a = next(iter(catalog.alerts.values()))
    facts = catalog.facts[a.id]
    receipt = facts[Probe.RECEIPT].raw["receipts"][0]
    original = receipt["accepted_at"]
    receipt["accepted_at"] = "2001-01-01T00:00:00+00:00"
    assert verify(a, facts)["deliveries"][0]["attribution"] == "time_conflict"
    assert verify(a, facts)["verdict"] == "review"
    receipt["accepted_at"] = original
    receipt["content_sha256"] = "0"*64
    assert verify(a, facts)["verdict"] == "review"


def test_adaptive_extra_queries_and_conservative_review():
    r = run(Activity(rule="change", destination="stage", mfa="bypassed"))
    assert {x["probe"] for x in r["observations"]} >= {"receipt","release","mfa"}
    assert r["verdict"] == "review"
    assert run(Activity(rule="transfer", permit="missing"))["verdict"] == "review"


def test_no_model_authority(monkeypatch):
    async def fake(*args):
        return advisor.Lead(check="release", alternative="scheduled_job")
    monkeypatch.setattr(advisor,"propose",fake)
    with laboratory(DEMO[0]) as (alert,sensor):
        r = asyncio.run(investigate(alert,sensor))
        assert r["verdict"] == "attack"
        assert r["model"]["state"] == "used"
        assert {o["probe"] for o in r["observations"]} >= {"release","receipt"}


def test_timeout_and_fallback(monkeypatch):
    async def unavailable(*args):
        raise ConnectionError()
    monkeypatch.setattr(advisor, "propose", unavailable)
    with laboratory(DEMO[0]) as (alert, sensor):
        r = asyncio.run(investigate(alert, sensor))
        assert r["model"]["state"] == "fallback" and r["verdict"] == "attack"
        r = asyncio.run(investigate(alert, sensor, budget=0))
        assert r["verdict"] == "review" and r["gaps"]
        with pytest.raises(ValueError):
            sensor.read(Query(alert_id=alert.id, node="other", session=alert.session, probe="network"))


@pytest.fixture
def client():
    with TemporaryDirectory() as temp, TestClient(create_app(Path(temp)/"cases.db", use_model=False)) as c:
        c.headers["X-Episteme"] = "local"
        yield c


def submit(client, activity):
    alert = client.post("/api/lab/events", json=activity.model_dump()).json()
    response = client.post("/api/alerts", json=alert)
    assert response.status_code == 200, response.text
    return "/api/cases/" + alert["id"], response.json()


def test_ingest_scope_and_replay(client):
    a = client.post("/api/lab/events", json={"rule":"transfer"}).json()
    assert client.post("/api/alerts",json=dict(a,node="other")).status_code == 409
    assert client.post("/api/alerts",json=dict(a,expected="safe")).status_code == 422
    assert client.post("/api/alerts",json=a).json()["verdict"] == "false_positive"
    assert client.post("/api/alerts",json=a).status_code == 409
    assert client.post("/api/lab/events", json={"rule":"access","path":"anything"}).status_code == 422
    assert client.post("/api/lab/events",json={"rule":"change"},
                       headers={"Origin":"https://untrusted.invalid"}).status_code == 403


def test_approval_scope_single_use(client):
    path, r = submit(client, DEMO[0])
    other, _ = submit(client, DEMO[2])
    safe, _ = submit(client, DEMO[1])
    assert client.post(safe+"/challenge").status_code == 409
    assert r["session_active"] and not r["response"]
    ch = client.post(path+"/challenge").json()
    params = dict(nonce=ch["nonce"], confirm=True, action=ch["action"])
    assert client.post(path+"/approve",json=dict(params,confirm=False)).status_code == 422
    assert client.post(other+"/approve",json=params).status_code == 409
    assert client.get(path).json()["session_active"]
    ok = client.post(path+"/approve",json=params).json()
    assert not ok["session_active"] and ok["response"]["approved"]
    handoff = client.get(path+"/handoff").text
    assert "Исходные рекомендации" in handoff and "Дальнейшие действия" not in handoff
    assert "Тестовый сеанс завершён аналитиком." in handoff
    assert client.post(path+"/approve",json=params).status_code == 409
    assert client.get(other).json()["session_active"]
    trace = [json.loads(line) for line in client.get(path+"/trace").text.splitlines()]
    assert trace[-1]["kind"] == "response"
    assert [r["seq"] for r in trace] == list(range(1,len(trace)+1))


def test_case_script_and_archive(client):
    path, r = submit(client, DEMO[0])
    submit(client, DEMO[1])
    for text in client.get("/api/catalog").json():
        body = client.post(path+"/query",json={"text":text}).json()
        assert body["plan"]["mode"] == "read_only" and body["sql"].startswith("SELECT")
    body = client.post(path+"/query",json={"text":"Кто получил файл?", "scope":"all"}).json()
    assert len(body["rows"]) == 2 and body["plan"]["table"] == "deliveries"
    assert all(row["pid"] for row in body["rows"])
    for unsafe in ("DELETE FROM alerts", "SHOW nonsense", "удали файл", "SHOW alerts; DROP TABLE orders"):
        assert client.post(path+"/query",json={"text":unsafe}).status_code == 409
    with pytest.raises(ValueError):
        CaseScript(command="SHOW",table="orders",limit=10000).sql()


def test_tables_before_alerts(client):
    call = lambda text: client.post("/api/lab/query",json={"text":text}).json()
    r = call("Покажи процессы")
    assert r["tables"] == ["processes"] and len(r["reads"]) == 1
    assert r["rows"][0]["program"] == "worker.py"
    r = call("TRACE deliveries")
    assert len(r["reads"]) == 6
    assert r["rows"][0]["attribution"] == "linked"
    assert client.get("/api/cases").json() == []


def test_analyst_decision_journal_and_revision(client):
    key, original = submit(client, DEMO[0])
    body = {"state": "working", "revision":0, "note":"Проверил приёмника"}
    assert client.post(key+"/work",json=body).json()["state"] == "working"
    assert client.post(key+"/work",json=body).status_code == 409
    assert client.post(key+"/work", json={"state":"closed","revision":1}).status_code == 409
    updated = client.post(key+"/work", json={"state":"escalated","revision":1}).json()
    assert updated["session_active"] and updated["checksum"] == original["checksum"]
    assert client.get("/api/cases").json()[0]["state"] == "escalated"
    history = [json.loads(s) for s in client.get(key+"/trace").text.splitlines()]
    assert history[-2]["note"] == body["note"] and history[-1]["kind"] == "analyst"
    assert history[-1]["seq"] == len(history)


def test_related_and_what_if(client):
    key, good = submit(client, DEMO[1])
    path, extra = submit(client, Activity(rule="transfer", origin="console", destination="both"))
    related = client.get(path+"/related").json()["matches"]
    assert related[0]["id"] == good["alert"]["id"]
    assert "Получатели" in {d["field"] for d in related[0]["changed"]}
    simulated = client.post(path+"/replay",json={"lose_receipt_link":True}).json()
    assert simulated["original"] == "attack" and simulated["verdict"] == "review"
    assert simulated["deliveries"][0]["attribution"] == "unknown" or simulated["deliveries"][1]["attribution"] == "unknown"
    hidden = [next(o["ref"] for o in extra["observations"] if o["probe"] == "network")]
    assert client.post(path+"/replay",json={"hide":hidden}).json()["verdict"] == "review"
    assert client.post(path+"/replay",json={"hide":["made_up"]}).status_code == 409
    assert client.post(path+"/replay",json={}).json()["same_verdict"]
    assert client.get(path).json()["checksum"] == extra["checksum"]



@pytest.mark.parametrize(("example","probe","action"),[
    (1,Probe.RECEIPT,"квитанцию"), (3,Probe.RELEASE,"контрольную сумму"), (5,Probe.MFA,"второго этапа")])
def test_missing_source_is_explained_separately_from_recommendation(example,probe,action):
    report=run(DEMO[example].model_copy(update={"offline":probe}))
    assert report["verdict"]=="review"
    assert action in report["actions"][0]
    assert report["actions"][0] not in report["reason"]
    assert report["explanation"][-1]["text"]==report["actions"][0]
