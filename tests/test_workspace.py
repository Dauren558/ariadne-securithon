"""Regression coverage for the screenshot, scoped bank and adaptive investigation."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from app import create_app
from lab.node import DEMO
from soc import conversation, intent


@pytest.fixture(scope="module")
def client():
    with TemporaryDirectory() as temp, TestClient(create_app(Path(temp)/"cases.sqlite3",use_model=False)) as c:
        c.headers["X-Episteme"]="local"
        yield c


def ask(client,text,source="bank",**extra):
    r=client.post("/api/studio/ask",json=dict(source=source,text=text,**extra))
    assert r.status_code==200,r.text
    return r.json()


@pytest.fixture(scope="module")
def opened(client):
    event=client.post("/api/lab/events",json=DEMO[3].model_dump()).json()
    report=client.post("/api/alerts",json=event).json()
    assert report["verdict"]=="false_positive"
    return "case:"+event["id"]


@pytest.mark.parametrize("mode",["ask","investigate"])
@pytest.mark.parametrize("text",["обьясни вообще сто происходит ничего не понимаю",
                                 "чо происходит","объясни простыми словами","что случилось?"])
def test_open_case_does_not_require_a_table(client,opened,text,mode):
    r=ask(client,text,opened,mode=mode)
    assert r["script"]=="REVIEW CASE" and r["topic"]=="recap"
    assert all(s in r["summary"] for s in ("app-02","workspace.dat","по расписанию","CHG-","svc.deploy"))
    assert r["story"] and r["followups"] and r["actions"]
    assert len(r["trace"])>=len(r["checks"])
    assert {ref for s in r["story"] for ref in s["refs"]}<={c["ref"] for c in r["checks"]}


def test_follow_up_explanations_are_grounded(client,opened):
    base=ask(client,"Что произошло?",opened)
    for question,expected in [("Кто запустил программу?","svc.deploy"),("Что такое PID?","номер"),
            ("Как сверили файл?","Контрольная сумма"),("А когда?","Время"),
            ("Что делать дальше?",base["actions"][0]),("Кто согласовал заявку?","нет имени"),
            ("А раньше такое было?","более ранних тревог"),("Проверили вход?","о втором факторе")]:
        r=ask(client,question,opened,parent=base["id"])
        assert expected in r["summary"]
        assert r["source"]==opened
        assert r["parent"]==base["id"]
    assert ask(client,"Покажи процессы",opened)["table"]=="processes"
    assert ask(client,"FROM logins",opened)["table"]=="logins"


def test_unfamiliar_question_is_scoped_and_no_commands(client,opened):
    r=ask(client,"крокодил в тумане",opened)
    assert r["topic"]=="unknown" and "app-02" in r["summary"]
    forbidden=client.post("/api/studio/ask",json=dict(source=opened,text="отключи узел"))
    assert forbidden.status_code==409
    assert client.get("/api/cases/"+opened.split(":")[1]).json().get("response") is None


def test_model_cannot_supply_an_answer_or_change_facts(monkeypatch,client,opened):
    import asyncio
    async def complete(shape,system,prompt,*args):
        assert shape is conversation.Topic
        assert "CHG-" not in prompt and "svc.deploy" not in prompt
        return shape(topic="who")
    monkeypatch.setattr(intent,"complete",complete)
    assert asyncio.run(conversation.classify("Под чьим именем?",True))==("who",True)


def test_bank_scope_and_totals(client):
    data=client.get("/api/studio/catalog/bank").json()
    assert data["total"]==499994 and data["counts"]["access_path"]==144000
    assert data["counts"]["employees"]==1200 and "balance" not in data["tables"]["accounts"]
    subset=client.get("/api/studio/catalog/bank:branch").json()
    assert subset["branch"]=="Алматы" and subset["counts"]["access_path"]==12000
    assert all("person" not in fields for fields in subset["tables"].values())
    r=ask(client,"FROM access_path | GROUP BY branch","bank:branch")
    assert r["rows"]==[{"branch":"Алматы","count":12000}]
    assert not ask(client,"E-143999","bank:branch")["rows"]
    for query in ("FROM accounts | SELECT balance", "FROM employees | WHERE person = 'sample'",
                  "FROM access_log | LEFT JOIN employees ON access_log.actor = employees.actor | SELECT employees.person",
                  "FROM customers | GROUP BY alias","FROM assembled","FROM main.accounts","DROP TABLE devices"):
        r=client.post("/api/studio/ask",json=dict(source="bank:branch",mode="query",text=query))
        assert r.status_code==409
    assert "balance" in ask(client,"FROM accounts | LIMIT 1","bank:review")["rows"][0]
    assert "person" not in ask(client,"E-144000","bank:branch")["rows"][0]


def test_question_on_selected_operation_and_alternate_grant(client):
    r=ask(client,"обьясни вообще сто происходит ничего не понимаю",focus="E-144000")
    assert len(r["rows"])==1 and r["selected"]=="E-144000"
    assert all(term in r["summary"] for term in ["G-1201","17:54","G-0001","R-144000","E-142800"])
    assert "атак" not in r["title"].lower() and r["tone"]=="warn"
    assert r["alternatives"][0]["result"]=="Возможно"
    assert {c["table"] for c in r["checks"]}=={"entitlements","receipts","access_path"}
    assert r["stats"] and all(row["plan"] for row in r["stats"])
    assert ask(client,"Кто это сделал?",parent=r["id"])["checks"][-1]["table"]=="processes"
    assert client.get("/api/studio/history/"+r["id"]).json()==r
    cross=client.post("/api/studio/ask",json=dict(source="bank:branch",text="Объясни",parent=r["id"]))
    assert cross.status_code==409


@pytest.mark.parametrize("event,decision",[
    ("E-144000","expired"),("E-143999","revoked"),("E-143998","allowed"),
    ("E-143994","no_grant"),("E-143992","outside")])
def test_permission_is_evaluated_at_operation_time(client,event,decision):
    r=ask(client,event)
    assert r["rows"][0]["decision"]==decision
    assert all(c.get("outcome") for c in r["checks"])


def test_missing_receipt_is_not_non_delivery(client):
    r=ask(client,"E-143997")
    assert r["rows"][0]["decision"]=="allowed"
    assert r["rows"][0]["receipt"] is None
    assert r["tone"]=="warn" and "не подтверждено" in r["summary"]
    assert "Не установлено" in [x["result"] for x in r["alternatives"]]


def test_bank_pages_and_follow_up_count(client):
    query="FROM access_path | ORDER BY event DESC | LIMIT 30"
    a=ask(client,query,preview=True)
    b=ask(client,query,offset=a["next_offset"],preview=True)
    assert a["offset"]==b["prev_offset"]==0 and b["offset"]==30
    assert b["rows"][0]["event"]=="E-143970"
    assert ask(client,"Сколько операций этого сотрудника?",focus="E-144000")["rows"]==[{"count":120}]
    count=ask(client,"Сколько клиентов?")
    assert count["rows"]==[{"count":36000}]
    assert ask(client,"А в Алматы?",parent=count["id"])["rows"]==[{"count":3000}]


def test_measurement_verifies_equal_results(client):
    r=client.get("/api/bank/bank/benchmark").json()
    assert r["equal"] and r["repeats"]==5 and r["matches"]==120
    assert len(r["runs"])==2 and all(len(sample)==5 for sample in r["runs"])
    assert "SCAN" in r["plans"][0][0] and "ix_log_actor" in r["plans"][1][0]
    assert client.get("/api/bank/bank:branch/benchmark?actor=U-0002").status_code==409


def test_unknown_schema_invokes_value_based_probes(client):
    data={"people":[{"card_code":f"ABC-{i}"} for i in range(8)],
          "doors":[{"tag":f"ABC-{i}"} for i in range(9)]}
    ref=client.post("/api/studio/sources",json=dict(name="Пропуска",tables=data)).json()
    r=ask(client,"обьясни вообще сто происходит ничего не понимаю","bundle:"+ref["id"])
    assert r["script"]=="INVESTIGATE" and r["table"]=="adaptive_report"
    assert any("doors.tag = people.card_code" in c["script"] for c in r["checks"])
    assert any("ABC-8" in str(c["rows"]) for c in r["checks"])
    assert any(t.get("follow_up") for t in r["trace"])
    assert ask(client,"INVESTIGATE","transit")["tone"]=="warn"


def test_unfamiliar_fields_map_to_matching_drilldown(client):
    data=client.get("/api/studio/relations/transit").json()
    link=next(l for l in data["links"] if l["field"]=="badge")
    assert link["right_field"]=="staff_token"
    assert link["unmatched"]==1
    r=ask(client,link["orphan_query"],"transit",mode="query")
    assert len(r["rows"])==1 and "BZ-51" in r["rows"][0].values()
    r=ask(client,"INVESTIGATE","transit")
    assert "BZ-51" in r["summary"] and "V-53" in r["summary"]
