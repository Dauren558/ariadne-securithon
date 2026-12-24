"""End-to-end checks of the offline analyst against isolated snapshots."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from app import create_app
from soc import intent, service
from soc.domain import Alert, Observation, Query
from soc.store import Store


@pytest.fixture
def db_path():
    with TemporaryDirectory() as directory:
        yield Path(directory) / "test-cases.sqlite3"


@pytest.fixture
def client(db_path):
    with TestClient(create_app(db_path, use_model=False)) as local:
        local.headers["X-Episteme"] = "local"
        yield local


def ask(client, text, source="office", **options):
    response = client.post("/api/studio/ask", json=dict(text=text, source=source, **options))
    assert response.status_code == 200, response.text
    return response.json()


def upload(client, tables):
    response = client.post("/api/studio/sources", json={"name": "Тестовый снимок", "tables": tables})
    assert response.status_code == 200, response.text
    return "bundle:" + response.json()["id"]


def test_office_graph_and_receipt_question_after_reconnect(client):
    catalog = client.get("/api/studio/catalog/office").json()
    assert catalog["relations"]["links"]
    assert catalog["relations"] == client.get("/api/studio/relations/office").json()
    for preview in (False, True):
        result = ask(client, "Какие передачи без квитанции?", mode="investigate", preview=preview)
        assert [row["tx"] for row in result["rows"]] == ["T-43"]
        assert "T-43" in result["title"] and "график-печати.pdf" in result["summary"]
    assert len(client.get("/api/studio/history?source=office").json()) == 1


def test_offline_investigation_links_receipt_ticket_and_previous_transfer(client):
    assert not client.get("/api/studio/model").json()["enabled"]
    result = ask(client, "Расследуй T-44")
    row, = result["rows"]
    assert (row["finding"], row["actor"], row["program"]) == ("late_delivery", "editor.01", "print-export")
    assert all(v in result["summary"] for v in ("print-partner", "A-07", "R-12", "6 мин 16 с"))
    checks = {check["table"]: check["rows"] for check in result["checks"]}
    assert {r["tx"] for r in checks["journal"]} == {"T-42", "T-44"}
    assert [r["ticket"] for r in checks["approvals"]] == ["A-07"]
    assert [r["receipt"] for r in checks["receipts"]] == ["R-12"]
    assert any(a["result"] == "Неизвестно" for a in result["alternatives"])
    assert [step["seq"] for step in result["trace"]] == list(range(1, len(result["trace"]) + 1))
    assert client.get("/api/studio/history/" + result["id"]).json() == result


@pytest.mark.parametrize("change,finding,attribution,tone", [
    ("extend", "allowed", "linked", "good"),
    ("missing", "unconfirmed", "missing", "warn"),
    ("size", "review", "conflict", "warn"),
])
def test_same_question_changes_with_evidence(client, change, finding, attribution, tone):
    tables = client.get("/api/studio/sample").json()["tables"]
    ticket = next(r for r in tables["approvals"] if r["ticket"] == "A-07")
    receipt = next(r for r in tables["receipts"] if r["tx"] == "T-44")
    if change == "extend":
        ticket["valid_until"] = "2026-12-24T10:07:00+05:00"
    elif change == "missing":
        tables["receipts"].remove(receipt)
    else:
        receipt["bytes"] += 1
    source = upload(client, tables)
    assert client.get("/api/studio/catalog/" + source).json()["reconciled"]
    result = ask(client, "Расследуй T-44", source)
    row, = result["rows"]
    assert (row["tx"], row["finding"], row["attribution"]) == ("T-44", finding, attribution)
    assert result["tone"] == tone
    assert ask(client, "Расследуй T-44")["rows"][0]["finding"] == "late_delivery"


def test_missing_ticket_is_not_proof_of_expiration(client):
    tables = client.get("/api/studio/sample").json()["tables"]
    tables["approvals"] = [a for a in tables["approvals"] if a["ticket"] != "A-07"]
    source = upload(client, tables)
    result = ask(client, "Расследуй T-44", source)
    row, = result["rows"]
    assert row["receipt"] == "R-12" and row["attribution"] == "linked"
    assert (row["permission"], row["finding"], result["tone"]) == ("unknown", "review", "warn")
    assert not ask(client, "Покажи просроченные передачи", source)["rows"]


def test_preview_does_not_run_checks_or_append_history(client):
    preview = ask(client, "Расследуй T-44", preview=True)
    assert preview["rows"] and not preview["checks"]
    assert client.get("/api/studio/history?source=office").json() == []


def test_follow_up_retains_document_filter_in_saved_question(client):
    first = ask(client, "Покажи отправки D-22")
    assert {r["tx"] for r in first["rows"]} == {"T-42", "T-44"}
    second = ask(client, "А теперь только просроченные", parent=first["id"])
    assert [r["tx"] for r in second["rows"]] == ["T-44"]
    filters = {f["field"]: f["value"] for f in second["plan"]["filters"]}
    assert filters == {"document": "D-22", "permission": "expired"}
    assert second["parent"] == first["id"]
    history = client.get("/api/studio/history?source=office").json()
    assert [r["id"] for r in history] == [second["id"], first["id"]]
    cross = client.post("/api/studio/ask", json=dict(
        source="archive", text="Только просроченные", parent=first["id"]))
    assert cross.status_code == 409
    assert client.get("/api/studio/history?source=archive").json() == []


@pytest.mark.parametrize("question,expected", [
    ("Покажи отправки без квитанции", {"T-43"}),
    ("Покажи неразрешённые передачи", {"T-44"}),
    ("Какие отправки были разрешены?", {"T-41", "T-42", "T-43"}),
    ("Покажи передачи в archive", {"T-41"}),
])
def test_question_filters_are_applied_to_the_reported_records(client, question, expected):
    assert {r["tx"] for r in ask(client, question)["rows"]} == expected


def test_actor_count_and_two_different_processes_with_the_same_pid(client):
    assert ask(client, "Сколько отправок у сотрудника editor.01?")["rows"] == [{"count": 2}]
    processes = ask(client, "Покажи процессы PID 6800")["rows"]
    assert {(p["node"], p["run_id"]) for p in processes} == {("office-01", "P-81"), ("desk-02", "P-83")}


def test_repeated_document_is_identified_without_merging_transfers(client):
    result = ask(client, "Какие документы отправляли повторно?")
    assert "D-22" in result["summary"]
    assert {r["document"] for r in result["rows"] if r["count"] > 1} == {"D-22"}
    assert ask(client, "Сколько отправок?")["rows"] == [{"count": 4}]


def test_custom_snapshot_counts_and_limits_on_absence_claims(client):
    source = upload(client, {"teams": [
        {"agent": "a", "team": "red"}, {"agent": "b", "team": "blue"}, {"agent": "c", "team": "red"}
    ]})
    meta = client.get("/api/studio/catalog/" + source).json()
    assert not meta["reconciled"] and meta["counts"] == {"teams": 3}
    grouped = ask(client, "FROM teams | GROUP BY team | ORDER BY count DESC", source)
    assert grouped["rows"] == [{"team": "red", "count": 2}, {"team": "blue", "count": 1}]
    negative = ask(client, "VERIFY NO FROM teams | WHERE team = 'green'", source)
    assert negative["proof"] and negative["title"] == "Неизвестно"
    found = ask(client, "VERIFY NO FROM teams | WHERE team = 'blue'", source)
    assert found["title"] == "Опровергнуто" and found["rows"][0]["agent"] == "b"


def seed_archive(db_path):
    """Two independent synthetic reports share a session number and PID."""
    store = Store(db_path)
    for i, verdict in enumerate(("attack", "false_positive"), start=1):
        alert = Alert(id=str(i)*12, session="1"*12, node=f"lab-{i}", rule="access",
                      occurred_at="2026-12-24T12:00:00+00:00")
        process = Observation(
            query=Query(alert_id=alert.id, node=alert.node, session=alert.session, probe="process"),
            source="sample", state="ok", summary="Пример", raw={"pid": 123, "program": f"reader_{i}"})
        store.save(dict(alert=alert.model_dump(), verdict=verdict,
                        observations=[dict(**process.model_dump(), ref=process.ref)]))


def test_empty_archive_uncollected_inputs_and_complete_alert_list(client, db_path):
    query = "VERIFY NO FROM alerts | WHERE verdict = 'review'"
    assert ask(client, query, "archive")["title"] == "Неизвестно"
    seed_archive(db_path)
    assert ask(client, query, "archive")["title"] == "Подтверждено в архиве"
    missing = ask(client, "VERIFY NO FROM logins | WHERE actor = 'staff'", "archive")
    assert missing["title"] == "Неизвестно"
    assert {m["case_id"] for m in missing["missing"]} == {"1"*12, "2"*12}
    assert all(m["state"] == "not_collected" for m in missing["missing"])


def test_case_filter_and_investigation_checks_stay_with_selected_report(client, db_path):
    seed_archive(db_path)
    grouped = ask(client, "FROM alerts | GROUP BY verdict", "archive")
    assert {r["verdict"]: r["count"] for r in grouped["rows"]} == {"attack": 1, "false_positive": 1}
    case = ask(client, "FROM activity", "case:" + "2"*12)
    assert [r["program"] for r in case["rows"]] == ["reader_2"]
    one = ask(client, "FROM alerts | WHERE node = 'lab-1'", "archive", mode="investigate")
    linked = [r for c in one["checks"] for r in c["rows"]]
    assert linked and {r["scope_id"] for r in linked} == {"1"*12}


def test_projected_session_is_not_enough_to_link_archive_records(client, db_path):
    seed_archive(db_path)
    result = ask(client, "FROM alerts | WHERE node = 'lab-1' | SELECT session",
                 "archive", mode="investigate")
    assert result["rows"] == [{"session": "1"*12}]
    assert not result["checks"] and not result["leads"]


def test_service_memory_and_largest_file_with_synthetic_readers(client, monkeypatch):
    for reader in ("_connections", "_processes", "_threads"):
        monkeypatch.setattr(service, reader, lambda: [])
    monkeypatch.setattr(service, "_metrics", lambda: [
        dict(pid=821, memory_mb=75.5, thread_count=9, cpu_seconds=1, uptime_seconds=42)
    ])
    monkeypatch.setattr(service, "_files", lambda: [
        dict(path="small.py", size_bytes=3), dict(path="large.py", size_bytes=8)
    ])
    metrics = ask(client, "Сколько памяти занимает процесс?", "service")
    assert metrics["table"] == "metrics"
    assert all(value in metrics["summary"] for value in ("821", "75.5", "9"))
    files = ask(client, "Покажи 1 самый крупный файл", "service")
    assert [row["path"] for row in files["rows"]] == ["large.py"]
    assert files["truncated"]


def test_follow_up_replaces_permission_and_keeps_document(client):
    expired = ask(client, "Покажи просроченные отправки D-22")
    allowed = ask(client, "А теперь только разрешённые отправки", parent=expired["id"])
    assert [r["tx"] for r in expired["rows"]] == ["T-44"]
    assert [r["tx"] for r in allowed["rows"]] == ["T-42"]


@pytest.mark.parametrize("question,txs", [
    ("Покажи последние 2 отправки", ["T-44", "T-43"]),
    ("Покажи первую отправку", ["T-41"]),
    ("Покажи последнюю отправку", ["T-44"]),
    ("Покажи отправки до 10:00", ["T-41", "T-42", "T-43"]),
    ("Покажи отправки до 09:47:03", ["T-41"]),
    ("Покажи отправки после 09:47:03", ["T-43", "T-44"]),
    ("Покажи отправки с 09:47:03", ["T-42", "T-43", "T-44"]),
    ("Покажи отправки в срок", ["T-41", "T-42", "T-43"]),
    ("Кто получил файл после окончания разрешения?", ["T-44"]),
    ("Покажи T-44 по документу D-22", ["T-44"]),
])
def test_order_clocks_and_permission_are_distinct(client, question, txs):
    actual = [r["tx"] for r in ask(client, question)["rows"]]
    if "последние" in question:
        assert actual == txs
    else:
        assert sorted(actual) == txs


@pytest.mark.parametrize("bad_time", [
    "2026-12-25T10:06:16+05:00", "2026-12-24T10:06:16+03:00", "2026-12-24T10:06:16"
])
def test_ambiguous_date_or_timezone_needs_clarification(client, bad_time):
    tables = client.get("/api/studio/sample").json()["tables"]
    tables["transfers"][-1]["sent_at"] = bad_time
    source = upload(client, tables)
    result = client.post("/api/studio/ask", json=dict(source=source, text="Покажи отправки до 10:00"))
    assert result.status_code == 409
    assert "часовым поясом" in result.json()["detail"]


@pytest.mark.parametrize("question", [
    "Покажи передачи до 25:90", "Какие передачи были после 09:00 и до 10:00?",
    "Покажи отправки за 23.12.2026 до 10:00", "Кому отправили D-21 и D-22?",
    "Покажи отправки за последние 2 часа",
])
def test_unexpressible_conditions_require_clarification(client, question):
    result = client.post("/api/studio/ask", json=dict(source="office", text=question))
    assert result.status_code == 409 and result.json()["detail"]
    assert client.get("/api/studio/history?source=office").json() == []


def test_archive_uses_subject_node_and_verdict_instead_of_generic_keywords(client, db_path):
    seed_archive(db_path)
    processes = ask(client, "Расследуй процессы на узле lab-1", "archive")
    assert [r["program"] for r in processes["rows"]] == ["reader_1"]
    assert ask(client, "Сколько процессов на lab-1?", "archive")["rows"] == [{"count": 1}]
    assert ask(client, "Покажи входы после сбоев", "archive")["table"] == "logins"
    review = ask(client, "Покажи срабатывания с вердиктом требуется проверка", "archive")
    assert not review["rows"] and "review" in review["params"].values()
    conflict = client.post("/api/studio/ask", json=dict(
        source="archive", text="Покажи атаки и ложные срабатывания"))
    assert conflict.status_code == 409 and "вердикт" in conflict.json()["detail"]
    linked = ask(client, "Покажи связанные действия", "archive")
    assert {r["program"] for r in linked["rows"]} == {"reader_1", "reader_2"}
    gaps = ask(client, "Каких данных не хватает?", "archive")
    assert len(gaps["rows"]) == 14 and all(r["state"]=="not_collected" for r in gaps["rows"])


def test_expired_permission_and_absent_receipt_are_counted_separately(client):
    tables = client.get("/api/studio/sample").json()["tables"]
    tables["receipts"] = [r for r in tables["receipts"] if r["tx"] != "T-44"]
    source = upload(client, tables)
    all_rows = ask(client, "Покажи передачи", source)
    assert "После окончания разрешения отправлено — 1" in all_rows["summary"]
    assert "из них приём подтверждён — 0" in all_rows["summary"]
    missing = ask(client, "Расследуй T-44", source)
    assert "срок разрешения уже истёк" in missing["summary"]
    assert missing["rows"][0]["finding"] == "unconfirmed"


def test_local_plan_rejects_unrelated_model_fields_and_limit_without_calling_a_model():
    question = "Покажи отправки D-22 пользователю editor.01"
    tables = {"journal": ["tx", "document", "actor", "recipient", "pid", "node"]}
    hint, _ = intent.hints(question, tables, {})
    proposed = intent.Plan(table="journal", limit=22, filters=[
        intent.Filter(field="recipient", op="=", value="editor.01"),
        intent.Filter(field="actor", op="=", value="D-22"),
        intent.Filter(field="pid", op="=", value="22"),
        intent.Filter(field="missing", op="=", value="editor.01")
    ])
    plan, _ = intent._merge_suggestion(hint, proposed, tables, question)
    assert plan == hint
    other = proposed.model_copy(update={"table": ""})
    assert intent._merge_suggestion(hint, other, tables, question)[0] == hint


def test_explicit_field_value_pairs_can_extend_a_plan_without_calling_a_model():
    question = "Покажи teams по полю team со значением blue"
    tables = {"teams": ["team", "department"]}
    hint, _ = intent.hints(question, tables, {})
    f = intent.Filter(field="team", op="=", value="blue")
    plan, _ = intent._merge_suggestion(hint, intent.Plan(table="teams",filters=[f]), tables, question)
    assert plan.filters == [f]
