"""Questions a new analyst can ask without a language model."""
from fastapi.testclient import TestClient
from app import create_app
from tempfile import TemporaryDirectory
from pathlib import Path


def test_reasoning_is_auditable():
    with TemporaryDirectory() as folder, TestClient(create_app(Path(folder)/"cases.sqlite3",use_model=False),
                    headers={"X-Episteme":"local"}) as client:
        event=client.post("/api/lab/events",json={"rule":"transfer","origin":"console",
                          "permit":"denied","destination":"stage"}).json()
        report=client.post("/api/alerts",json=event).json()
        assert report["verdict"]=="attack"
        reads=[s for s in report["trace"] if s["kind"]=="read"]
        assert all(s["leading_after"] and s["alternatives"] for s in reads)
        assert reads[-1]["leading_after"] == report["hypotheses"][0]["title"]
        normal=client.post("/api/lab/events",json={"rule":"transfer"}).json()
        safe=client.post("/api/alerts",json=normal).json()
        assert safe["verdict"]=="false_positive"
        assert any(s["leading_after"]!=s["leading_before"] for s in safe["trace"] if s["kind"]=="read")
        def ask(q,target=event):
            r=client.post("/api/studio/ask",json=dict(text=q,source="case:"+target["id"],mode="ask"))
            assert r.status_code==200, r.text[:300]
            return r.json()["summary"]
        assert "До проверки лидировала" in ask("Почему ты изменил версию?",normal)
        assert "не менялась" in ask("Почему ты изменил версию?")
        assert "Основание" in ask("Что проверить дальше?")
        note=client.get("/api/cases/"+event["id"]+"/handoff")
        assert note.status_code==200 and report["checksum"] in note.text and report["reason"] in note.text
        assert report["actions"][0] in note.text and "Подтверждённого завершения" in note.text
        assert "личность" in ask("Точно ли это был взлом?")
        assert "На копии" in ask("Может, ты ошибся?")
        assert "Другая версия" in ask("Какие ещё были гипотезы?")
        assert "Правила отдельно" in ask("Как ИИ определяет, был ли взлом?")
        assert client.get("/api/cases/"+event["id"]).json()["checksum"]==report["checksum"]
