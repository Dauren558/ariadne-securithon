"""Exercise only the isolated training database and an in-process FastAPI client."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from soc import revisions


@pytest.fixture
def lab():
    with TemporaryDirectory() as folder:
        app = FastAPI()
        path = Path(folder)/"revisions.sqlite3"
        revisions.attach(app,SimpleNamespace(path=path.with_name("cases.sqlite3")))
        with TestClient(app) as client:
            yield client,path


def preview(client,base=1,action="revoke",**params):
    result = client.post("/api/revisions/preview",json=dict(base_version=base,action=action,**params))
    assert result.status_code==200,result.text
    return result.json()


def confirm(client,copy):
    result = client.post("/api/revisions/commit",json=dict(**copy["proposal"],confirm=True))
    assert result.status_code==200,result.text
    return result.json()


def by_doc(view):
    return {row["document"]:row for row in view["cases"]}


def test_initial_snapshot_and_preview_are_read_only_and_reproducible(lab):
    client,path = lab
    before = client.get("/api/revisions").json()
    assert before==revisions.snapshot(path)
    assert before["version"]==1 and before["known_at"]=="12:06"
    assert all(c["verdict"]=="false_positive" for c in before["cases"])
    copy = preview(client,effective_at="12:00")
    assert copy==revisions.preview(path,dict(base_version=1,action="revoke",effective_at="12:00"))
    assert copy["preview"] and copy["head_version"]==1 and copy["version"]==2
    assert copy["effective_at"]=="12:00" and copy["known_at"]=="12:09"
    assert not path.exists() and not path.with_name("cases.sqlite3").exists()
    assert revisions.snapshot(path)==before
    copy["cases"][0]["rights"].clear()
    assert revisions.snapshot(path)==before


def test_one_correction_four_distinct_effects_and_no_execution_for_unrelated_case(lab,monkeypatch):
    client,path=lab
    calls=[]
    evaluate = revisions._assess
    def record(fact,*args):
        calls.append(fact[0])
        return evaluate(fact,*args)
    monkeypatch.setattr(revisions,"_assess",record)
    copy = preview(client)
    assert calls==["D841","D842","D843"]
    current = confirm(client,copy)
    assert calls==["D841","D842","D843"]*2
    assert current["trace"]==copy["trace"] and current["cases"]==copy["cases"]
    assert [r["seq"] for r in current["trace"]]==list(range(1,len(current["trace"])+1))
    assert all(r["document"]!="D844" and r["at"]=="12:09" for r in current["trace"])
    a,b,c,d=current["cases"]
    assert [r["effect"] for r in current["cases"]]==["unchanged","reopened","basis_changed","untouched"]
    assert a["received_at"]=="11:58" and a["surviving"]==["G7"]
    assert b["rights"]==[] and b["lost"]==["G7"] and b["claim"]=="not_authorized"
    assert b["verdict"]=="review" and b["severity"]=="high" and b["receipt"]=="R17"
    assert c["rights"]==c["surviving"]==["B9"] and c["lost"]==["G7"] and c["status"]=="closed"
    assert [group["right"] for group in c["supports"]]==["B9"]
    assert "B9-v1" in c["supports"][0]["required"]
    assert not d["checked"] and d["registry_version"]==d["decision_version"]==1
    assert d["rights"]==["Q2"] and d["known_at"]=="12:06"
    assert current["counts"]==dict(checked=3,untouched=1,reopened=1,basis_changed=1,unchanged=1,closed=3,review=1)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM decisions").fetchone()==(7,)
        assert db.execute("SELECT COUNT(*) FROM decisions WHERE document='D844'").fetchone()==(1,)
    assert not path.with_name("cases.sqlite3").exists()


@pytest.mark.parametrize("effective,second,third",[
    ("11:58",[],["B9"]),("12:03",[],["B9"]),("12:04",["G7"],["B9"]),
    ("12:05",["G7"],["G7","B9"])
])
def test_revocation_boundaries_are_exclusive_at_receipt(lab,effective,second,third):
    copy = preview(lab[0],effective_at=effective)
    a,b,c,d=copy["cases"]
    assert a["rights"]==([] if effective=="11:58" else ["G7"])
    assert b["rights"]==second and c["rights"]==third
    assert d["effect"]=="untouched"


def test_new_right_revisits_a_previous_empty_result_and_preserves_history(lab):
    client,path=lab
    initial=client.get("/api/revisions").json()
    second=confirm(client,preview(client))
    watch=by_doc(second)["D842"]["watch"]
    assert watch==dict(document="D842",recipient="X",action="receive",at="12:03")
    assert not by_doc(second)["D842"]["supports"]
    stored=path.read_bytes()
    late=preview(client,2,"grant",effective_at="12:02")
    assert path.read_bytes()==stored
    third=confirm(client,late)
    assert third["known_at"]=="12:12" and third["grant_at"]=="12:02"
    assert [c["document"] for c in third["cases"] if c["checked"]]==["D842"]
    record=by_doc(third)["D842"]
    assert record["effect"]=="closed" and record["added"]==["C8"] and record["rights"]==["C8"]
    assert all("C8" not in c["rights"] for c in third["cases"] if c["document"]!="D842")
    assert [h["version"] for h in third["history"]]==[1,2,3]
    assert revisions.snapshot(path,known_at="12:08")==initial
    assert by_doc(revisions.snapshot(path,known_at="12:09"))["D842"]["status"]=="review"
    assert client.get("/api/revisions?known_at=12:11").json()==revisions.snapshot(path,known_at="12:11")
    past=client.get("/api/revisions?version=2").json()
    assert past["cases"]==second["cases"] and past["trace"]==second["trace"]
    assert past["head_version"]==3 and len(past["history"])==3
    assert revisions.snapshot(path)["cases"]==third["cases"]


def test_right_starting_after_the_receipt_cannot_close_the_case(lab):
    client,_ = lab
    confirm(client,preview(client))
    not_yet=preview(client,2,"grant",effective_at="12:04")
    assert by_doc(not_yet)["D842"]["status"]=="review"
    at_receipt=preview(client,2,"grant",effective_at="12:03")
    assert by_doc(at_receipt)["D842"]["rights"]==["C8"]


def test_incomplete_registry_cannot_justify_a_closure_or_prove_absence(lab):
    client,_ = lab
    partial=confirm(client,preview(client,complete=False))
    assert all(c["claim"]=="unknown" and c["status"]=="review" and not c["supports"]
               for c in partial["cases"] if c["checked"])
    assert by_doc(partial)["D843"]["rights"]==["B9"]
    assert by_doc(partial)["D844"]["status"]=="closed"
    updated=confirm(client,preview(client,2,complete=True))
    assert [c["document"] for c in updated["cases"] if c["status"]=="review"]==["D842"]


def test_reset_is_an_append_not_a_deletion(lab):
    client,path=lab
    old=confirm(client,preview(client))
    confirm(client,preview(client,2,"grant"))
    restored=confirm(client,preview(client,3,"reset"))
    assert restored["version"]==4 and restored["counts"]["closed"]==4
    assert restored["revoked_at"] is restored["grant_at"] is None
    assert revisions.snapshot(path,version=2)["cases"]==old["cases"]
    assert by_doc(restored)["D844"]["decision_version"]==1


def test_same_request_is_idempotent_even_after_another_event(lab):
    client,path=lab
    copy=preview(client,event_id="registry-502")
    confirm(client,copy)
    assert confirm(client,copy)["duplicate"]
    confirm(client,preview(client,2,"grant"))
    replay=confirm(client,copy)
    assert replay["duplicate"] and replay["committed_version"]==2 and replay["version"]==3
    assert len(revisions.snapshot(path)["history"])==3
    reused=client.post("/api/revisions/preview",json=dict(base_version=3,action="grant",event_id="registry-502"))
    assert reused.status_code==409


def test_confirmation_binds_the_displayed_change_and_current_version(lab):
    client,path=lab
    first=preview(client)
    other=preview(client,effective_at="12:04")
    url="/api/revisions/commit"
    for patch in ({"confirm":False},{"effective_at":"11:57"},{"complete":False},{"event_id":"new-id"}):
        payload={**first["proposal"],"confirm":True,**patch}
        assert client.post(url,json=payload).status_code==409
    assert client.post(url,json=first["proposal"]).status_code==422
    assert client.post(url,json={**first["proposal"],"confirm":1}).status_code==422
    assert revisions.snapshot(path)["version"]==1
    confirm(client,other)
    stale=client.post(url,json={**first["proposal"],"confirm":True})
    assert stale.status_code==409 and "изменилась" in stale.json()["detail"]
    assert revisions.snapshot(path)["version"]==2


def test_concurrent_confirmations_only_one_advances_the_history(lab):
    client,path=lab
    copies=[preview(client,effective_at=t) for t in ("11:59","12:04")]
    def send(copy):
        return client.post("/api/revisions/commit",json={**copy["proposal"],"confirm":True}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes=sorted(pool.map(send,copies))
    assert codes==[200,409]
    assert len(revisions.snapshot(path)["history"])==2


def test_history_is_reproducible_from_saved_events_alone(lab):
    client,path=lab
    confirm(client,preview(client,complete=False))
    confirm(client,preview(client,2,"grant"))
    confirm(client,preview(client,3,"revoke",effective_at="12:04"))
    head=revisions.snapshot(path)
    replay=revisions._initial()
    for event in head["history"][1:]:
        change={k:event[k] for k in ("event_id","action","effective_at","complete","base_version")}
        replay=revisions._calculate(replay,change)
    assert replay["cases"]==head["cases"] and replay["trace"]==head["trace"]
    json.dumps(head,ensure_ascii=False,allow_nan=False)


def test_invalid_time_cannot_be_silently_substituted(lab):
    client,_=lab
    for clock in ("12:05","25:00","12:00:00","9:0"):
        assert client.get("/api/revisions",params={"known_at":clock}).status_code==409
    assert client.get("/api/revisions?version=2").status_code==409
    assert client.get("/api/revisions?version=1&known_at=12:06").status_code==409
    future=client.post("/api/revisions/preview",json=dict(base_version=1,action="revoke",effective_at="12:10"))
    assert future.status_code==409


def test_conversation_can_chain_two_hypotheses_without_producing_a_commit(lab):
    _,path=lab
    result=revisions.simulate(path,[dict(action="revoke",effective_at="12:00"),
                                    dict(action="grant",effective_at="12:02")])
    assert result["preview"] and result["head_version"]==1 and result["version"]==3
    assert len(result["history"])==1 and not path.exists()
    assert "proposal" not in result and "token" not in json.dumps(result)
    first,second=result["steps"]
    assert first["base_version"]==1 and second["base_version"]==2
    assert by_doc(first)["D842"]["effect"]=="reopened"
    assert by_doc(second)["D842"]["effect"]=="closed"
    assert by_doc(result)["D842"]["rights"]==["C8"]
    assert by_doc(result)["D843"]["rights"]==["B9"]
    assert result["cases"]==second["cases"] and result["trace"]==second["trace"]
    assert revisions.snapshot(path)["version"]==1


def test_conversation_starts_at_the_latest_saved_version_and_never_mutates_it(lab):
    client,path=lab
    confirm(client,preview(client))
    before=path.read_bytes()
    result=revisions.simulate(path,[dict(action="grant",effective_at="12:02")])
    assert result["base_version"]==2 and result["head_version"]==2
    assert by_doc(result)["D842"]["status"]=="closed"
    assert by_doc(revisions.snapshot(path))["D842"]["status"]=="review"
    for invalid in ([],[{"action":"grant"}]*3,[None],[{"action":"grant"},{"action":"other"}]):
        with pytest.raises(ValueError):
            revisions.simulate(path,invalid)
    assert path.read_bytes()==before
