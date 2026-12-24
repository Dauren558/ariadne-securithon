"""No application, model or network is needed to exercise the investigation loop."""
import asyncio
from copy import deepcopy
import json

import pytest

from soc import adaptive, intent, language
from soc.datasets import _BundleCatalog, _metadata


def catalog(data):
    return _BundleCatalog(_metadata("test","Снимок",None,data),data)


def explore(data,q="Исследуй связи",model=False):
    return asyncio.run(adaptive.explore(catalog(data),q,model))


def example():
    return dict(staff=[dict(pass_key=f"EMP-{i}") for i in [16,37,25,49]],
                events=[dict(badge=f"EMP-{i}",location=f"room-{n}")
                        for n,i in enumerate([16,16,37,25,49,51])])


def test_follow_up_probes_derive_from_first_gap_and_repeated_key():
    records = example()
    original = deepcopy(records)
    report = explore(records)
    assert report["script"]=="INVESTIGATE" and report["tone"]=="warn"
    assert records==original
    assert report["table"]=="adaptive_report" and report["columns"]
    assert [t["seq"] for t in report["trace"]]==list(range(1,len(report["trace"])+1))
    assert all({"seq","step","at","elapsed_ms"}<=set(t) for t in report["trace"])
    assert len(report["alternatives"])==len(report["checks"])<=adaptive.MAX_CHECKS
    first,follow,*rest = report["checks"]
    assert first["rows"]==[{"count":1}] and "events.badge = staff.pass_key" in first["script"]
    assert follow["rows"]==[{"badge":"EMP-51"}]
    assert any("WHERE badge = 'EMP-16'" in c["script"] and len(c["rows"])==2 for c in rest)
    assert any("sample" in step.get("follow_up",[]) for step in report["trace"])
    cat = catalog(records)
    for check in report["checks"]:
        assert {"id","title","table","goal","outcome","rows","script","truncated","missing","via"}<=check.keys()
        assert language.run(cat,check["script"])["rows"][:5]==check["rows"]
    json.dumps(report,allow_nan=False)


def test_condition_removed_changes_investigation_path():
    records = example()
    records["events"].pop()
    records["events"].pop(0)
    report = explore(records)
    assert len(report["checks"])==2
    assert all(c["rows"]==[{"count":0}] for c in report["checks"])
    assert not any(t.get("follow_up") for t in report["trace"])
    assert report["tone"]=="neutral"


def test_question_changes_probe_order_and_follow_up_has_original_rows():
    report = explore(example(),"Проверь дубли")
    first,second=report["checks"][:2]
    assert "GROUP BY badge" in first["script"]
    assert {r["location"] for r in second["rows"]}=={"room-0","room-1"}


def test_empty_reference_is_not_misrepresented_as_missing_external_record():
    records = example()
    records["events"][-1]["badge"]=None
    report = explore(records)
    assert "пустых ключей — 1" in report["checks"][0]["outcome"]
    assert report["alternatives"][1]["result"]=="Опровергнуто"
    assert report["checks"][1]["rows"]==[{"badge":None}]


def test_competing_fields_prompt_an_actual_alternative_lookup():
    keys = ["CD-45","CD-31","CD-12","CD-96"]
    report = explore({"holders":[{"badge":k} for k in keys],
                      "events":[{"owner":k,"reviewer":r} for k,r in zip(keys,keys[::-1])]},
                     "Сравни альтернативные ключи")
    assert "несколько ключей" in report["summary"]
    assert any("по другому полю" in step["outcome"] for step in report["checks"])
    assert {"owner","reviewer"} <= {step["field"] for step in report["checks"]}
    assert "не гарантируют" in report["checks"][1]["outcome"]


def test_temporal_inversion_beyond_first_page_is_verified_in_casescript():
    times = {"orders":[dict(tag=f"OD-{i}",sent_at="2026-07-03T10:00:00+03:00") for i in range(320)],
             "claims":[dict(order_no=f"OD-{i}",received_at="2026-07-03T07:01:00Z") for i in range(320)]}
    times["claims"][-1]["received_at"]="2026-07-03T06:59:00Z"
    report=explore(times,"Сопоставь время")
    first=report["checks"][0]
    assert "OD-319" in first["script"] and first["rows"][0]["tag"]=="OD-319"
    assert report["alternatives"][0]["result"]=="Подтверждено"
    assert "раньше" in first["outcome"]


def test_evidence_identifies_the_wrong_end_even_when_many_jobs_start_together():
    jobs = [dict(job_id=f"job-{i}",started_at="2026-12-24T12:00:00Z",ended_at="2026-12-24T12:10:00Z")
            for i in range(500)]
    jobs[-1]["ended_at"]="2026-12-24T11:49:00Z"
    report=explore({"jobs":jobs})
    assert report["checks"][0]["rows"]==[jobs[-1]]


@pytest.mark.parametrize("end,expected",[
    ("2026-07-03T07:01:00Z","Опровергнуто"),
    ("2026-07-03T06:59:00Z","Подтверждено"),
    ("2026-07-03T06:59:00","Неизвестно"), (None,"Неизвестно"), ("n/a","Неизвестно"),
])
def test_time_comparison_uses_the_timezone_and_respects_missing_input(end,expected):
    report = explore({"jobs":[{"started_at":"2026-07-03T10:00:00+03:00","finished_at":end}]})
    assert report["alternatives"][0]["result"]==expected


def test_no_links_or_actionable_evidence_is_not_a_clean_verdict():
    report=explore({"foreign":[{"x":"yes"},{"x":"no"}],"different":[{"y":True},{"y":False}]})
    assert not report["checks"] and report["tone"]=="neutral"
    assert "Недостаточно" in report["title"]
    with pytest.raises(ValueError,match="снимок"):
        asyncio.run(adaptive.explore(object(),"Проверь",False))


def test_upper_bound_on_checks_preserves_unexplored_leads():
    records={f"t{i}":[{"person":f"A-{j}"} for j in range(5)] for i in range(8)}
    report=explore(records)
    assert len(report["checks"])==adaptive.MAX_CHECKS
    assert report["truncated"] and report["leads"]
    assert all(l["script"] not in {c["script"] for c in report["checks"]} for l in report["leads"])


def test_local_stub_may_select_only_a_supplied_probe_and_receives_no_data(monkeypatch):
    calls = []
    async def nominate(question,options,flags):
        calls.append((question,options,flags))
        return intent.Choice(check=2,hypothesis="repeated_use")
    monkeypatch.setattr(intent,"nominate",nominate)
    report=explore(example(),"Проверь личный номер EMP-51",model=True)
    assert len(calls)==1 and "EMP-" not in repr(calls)
    assert "GROUP BY" in report["checks"][1]["script"]
    assert report["via"]==report["checks"][1]["via"]==adaptive.MODEL


def test_invalid_nomination_uses_the_existing_queue(monkeypatch):
    async def unrelated(*args):
        return intent.Choice(check=101,hypothesis="scope")
    monkeypatch.setattr(intent,"nominate",unrelated)
    actual=explore(example(),model=True)
    expected=explore(example())
    assert actual["checks"]==expected["checks"]
    assert actual["via"]=="CaseScript"
    assert any("недоступен" in s["step"] for s in actual["trace"])
