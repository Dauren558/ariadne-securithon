"""Reproduce requests served by different warm functions in one browser session."""
from collections import OrderedDict
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient
from api import index
from lab.node import DEMO


def test_cases_and_imports_survive_instance_switches(monkeypatch):
    password="local-check-only-versions"
    monkeypatch.setenv("ARIADNE_OPERATOR_PASSWORD",password)
    monkeypatch.setenv("VERCEL","1")
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN","test-only")
    monkeypatch.delenv("ANTHROPIC_API_KEY",raising=False)
    files={}

    def upload(key,body,**options):
        assert key not in files and options["access"]=="private"
        files[key]=body

    def read(key,**options):
        return SimpleNamespace(body=files[key])

    monkeypatch.setitem(sys.modules,"vercel.blob",SimpleNamespace(
        sync=SimpleNamespace(put_blob=upload,get_blob=read)))
    servers=[OrderedDict() for _ in range(3)]
    def switch(i):
        monkeypatch.setattr(index,"_active",servers[i%3])

    switch(0)
    with TestClient(index.app,base_url="https://demo.vercel.app",headers={"X-Episteme":"local"}) as c:
        assert c.post("/api/operator/login",json={"password":password}).status_code==200
        for i,activity in enumerate(DEMO):
            switch(i)
            res=c.post("/api/lab/run?include_list=true",json=activity.model_dump(mode="json"))
            assert res.headers["x-ariadne-workspace"]=="private"
            assert len(res.json()["cases"])==i+1
            switch(i+1)
            assert len(c.get("/api/cases").json())==i+1

        for i,name in enumerate(("1-check","2-control")):
            path=Path(__file__).resolve().parents[1]/"docs"/"jury-input"/(name+".json")
            src="bundle:"+c.post("/api/studio/sources",json=json.loads(path.read_text("utf8"))).json()["id"]
            switch(i+1)
            assert c.get("/api/studio/catalog/"+src).status_code==200
            data=c.post("/api/studio/ask",json={"source":src,"text":"INVESTIGATE","mode":"investigate"}).json()
            assert ("JURY-407" in data["summary"])==(i==0)
            switch(i)
            assert len(c.get("/api/studio/history?source="+src).json())==1
        assert c.post("/api/operator/logout",json={}).status_code==200
        switch(2)
        assert c.get("/api/cases").status_code==401
