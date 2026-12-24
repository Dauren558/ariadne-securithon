from tempfile import TemporaryDirectory
from pathlib import Path
from fastapi.testclient import TestClient
from app import create_app


def test_server_assigns_one_scope_for_all_analyst_views(monkeypatch):
    monkeypatch.setenv("ARIADNE_BANK_PROFILE","bank")
    monkeypatch.setenv("ARIADNE_OPERATOR_PASSWORD","exam-only-analyst")
    with TemporaryDirectory() as folder, TestClient(create_app(Path(folder)/"cases.sqlite3",use_model=False),
            headers={"X-Episteme":"local"}) as c:
        assert c.get("/api/dialog/list?profile=bank").status_code==401
        assert c.post("/api/operator/login",json={"password":"exam-only-analyst"}).json()["profile"]=="bank"
        assert c.get("/api/operator/status").json()["profile"]=="bank"
        assert c.get("/api/dialog/list?profile=bank").status_code==200
        for path in ("dialog/list?profile=bank:review","dialog/brief?profile=bank:review",
                     "bank/bank:review/activity","bank/bank:review/activity/M-000002",
                     "studio/catalog/bank:review","studio/history?source=bank:review",
                     "bank/bank:review/benchmark"):
            assert c.get("/api/"+path).status_code==403,path
        for path in ("ask","stream"):
            assert c.post("/api/dialog/"+path,json={"profile":"bank:review","text":"Сколько денег?"}).status_code==403
        assert c.post("/api/studio/ask",json={"source":"bank:review","text":"FROM accounts"}).status_code==403
