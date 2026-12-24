from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from app import create_app


@pytest.fixture
def client():
    with TemporaryDirectory() as temp, TestClient(create_app(Path(temp)/"cases.db",use_model=False)) as test:
        test.headers["X-Episteme"]="local"
        yield test


def ask(client,text,source="office",mode="query"):
    response=client.post("/api/studio/ask",json=dict(source=source,text=text,mode=mode))
    assert response.status_code==200,response.text
    return response.json()


def test_follow_each_matching_row(client):
    data=ask(client,"""FROM journal | ORDER BY sent_at
FOLLOW tx -> receipts.tx IF permission = 'expired'
FOLLOW actor -> users.actor IF receipt IS NULL""")
    assert len(data["chain"])==2
    assert {r["row"] for r in data["chain"]}=={3,4}
    by_name={x["table"]:x for x in data["checks"]}
    assert by_name["receipts"]["rows"][0]["receipt"]=="R-12"
    assert by_name["users"]["rows"][0]["department"]=="Производство"
    assert not data["broken"]


def test_follow_cached_and_absent(client):
    data=ask(client,"FROM transfers\nFOLLOW tx -> receipts.tx\nFOLLOW run_id -> processes.run_id")
    assert len(data["checks"])==7 and len(data["chain"])==8
    assert len(data["broken"])==1
    assert "Строка 3" in data["broken"][0]


@pytest.mark.parametrize("query",[
    "FROM transfers\nFOLLOW tx -> receipts.empty",
    "FROM transfers | COUNT\nFOLLOW count -> receipts.tx",
    "FROM transfers\nFOLLOW tx -> receipts.tx IF actor IS NULL",
    "FROM transfers\nFOLLOW tx -> receipts.tx IF tx =",
    "FROM transfers\nFOLLOW bad -> users.actor",
    "FROM transfers"+"\nFOLLOW tx -> receipts.tx"*7
])
def test_reject_bad_program(client,query):
    response=client.post("/api/studio/ask",json={"text":query,"source":"office","mode":"query"})
    assert response.status_code==409


def test_office_scoped_pivots(client):
    result=ask(client,"FROM journal | ORDER BY sent_at")
    assert 'T-43' in result["pivots"][2][0]["script"]
    assert 'T-44' not in str(result["pivots"][2])
    assert client.get("/api/studio/test/office?tx=T-44").json()["original"]=="late_delivery"
    assert len(client.get("/api/studio/relations/office").json()["tables"])==6


def test_non_security_source(client):
    payload={"name":"Поставки","tables":{"goods":[{"sku":"X","box":1},{"sku":"Z","box":2}],"orders":[{"sku":"X","owner":"office"}]}}
    source="bundle:"+client.post("/api/studio/sources",json=payload).json()["id"]
    r=ask(client,"Проверь все таблицы",source,mode="investigate")
    assert r["rows"][0]["without_pair"]==1
    assert r["checks"][0]["rows"][0]["goods.sku"]=="Z"
    r=ask(client,"FROM goods",source,mode="investigate")
    assert r["checks"][0]["rows"][0]["owner"]=="office"
    assert r["checks"][0]["via"]=="Правила"
    r=ask(client,"FROM goods\nFOLLOW sku -> orders.sku",source)
    assert len(r["broken"])==1
    assert r["checks"][1]["rows"]==[]


def test_only_proven_deliveries(client):
    r=ask(client,"Кто получил файл?",mode="ask")
    assert len(r["rows"])==3
    assert all(r["attribution"]=="linked" for r in r["rows"])


def test_multi_csv(client):
    source=client.post("/api/studio/sources",json={"csv":[
        {"name":"shifts.csv","text":"\ufeffbadge;team\n0001;docs\n0002;staff"},
        {"name":"visits.csv","text":'badge,comment\n0001,"Склад, смена 1"'}]})
    assert source.status_code==200
    key="bundle:"+source.json()["id"]
    report=ask(client,"AUDIT LINKS",key)
    assert report["rows"][0]["without_pair"]==1
    assert report["checks"][0]["rows"][0]["shifts.badge"]=="0002"
    assert ask(client,"FROM visits",key)["rows"][0]["comment"]=="Склад, смена 1"


@pytest.mark.parametrize("content",["", "name,name\nabc,d","a,b\nabc","a,b\nx,y,z"])
def test_csv_reject_invalid(client,content):
    response=client.post("/api/studio/sources",json={"csv":[{"name":"staff.csv","text":content}]})
    assert response.status_code==409
