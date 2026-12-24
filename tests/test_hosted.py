import asyncio
import json
import httpx
from fastapi.testclient import TestClient

from api.index import app
from soc import advisor, console, intent
from lab.node import DEMO
from soc.domain import Alert, now


def test_web_demo(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("ARIADNE_OPERATOR_PASSWORD",raising=False)
    def visitor():
        return TestClient(app,base_url="https://test.vercel.app",headers={"X-Episteme":"local"})
    with visitor() as c, visitor() as other:
        assert not c.get("/api/dialog/providers").json()["enabled"]
        assert c.get("/api/studio/catalog/service").status_code==409
        for path in ("lab/events","alerts","studio/sources"):
            assert c.post("/api/"+path,json={}).status_code==403
        assert c.post("/api/lab/run",json={"rule":"transfer"},headers={"origin":"https://other.vercel.app"}).status_code==403
        cases=[c.post("/api/lab/run",json=x.model_dump(mode="json")).json() for x in DEMO]
        assert [r["verdict"] for r in cases]==["attack","false_positive"]*3
        assert c.post("/api/lab/run",json={"rule":"transfer","destination":"stage","offline":"receipt"}).json()["verdict"]=="review"
        assert len(c.get("/api/cases").json())==7 and other.get("/api/cases").json()==[]
        details=c.get("/api/mobile/profiles").json()["profiles"][0]
        assert c.post("/api/mobile/login",json={k:details[k] for k in ("login","pin")}).status_code==200
        assert c.get("/api/mobile/me").json()["authenticated"]
        assert not other.get("/api/mobile/me").json()["authenticated"]
        assert "mobile_events" in c.get("/api/studio/catalog/bank").json()["tables"]
        assert "mobile_events" not in other.get("/api/studio/catalog/bank").json()["tables"]


def test_cloud_planner(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY","test-only")
    for module in (advisor,intent,console):
        monkeypatch.setattr(module,"CLOUD",True)
    outputs=iter([{"check":"receipt","alternative":"operator_error"},
                  {"command":"SHOW receipts"}, {"table":"receipts","filters":[],"limit":4}])
    async def mock(client,url,json=None,headers=None):
        assert url=="https://api.anthropic.com/v1/messages"
        assert headers["x-api-key"]=="test-only"
        assert "secret-host" not in str(json) and "test-only" not in str(json)
        assert json["output_config"]["format"]["schema"]["additionalProperties"] is False
        return httpx.Response(200,request=httpx.Request("POST",url),json=response())
    def response():
        return {"content":[{"type":"text","text":json.dumps(next(outputs))}]}
    monkeypatch.setattr(httpx.AsyncClient,"post",mock)
    a=Alert(id="a"*12,node="secret-host",session="b"*12,rule="transfer",occurred_at=now())
    assert asyncio.run(advisor.propose(a,{})).check=="receipt"
    assert asyncio.run(console.classify("Покажи квитанции"))=="SHOW receipts"
    assert asyncio.run(intent.complete(intent.Plan,"system","question")).limit==4
