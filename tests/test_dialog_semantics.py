"""Conversational answers checked against raw synthetic records, without a model."""
import asyncio
from contextlib import closing
import sqlite3
from tempfile import TemporaryDirectory

import pytest

from soc import bank
from soc.dialog_agent import Investigation
from soc.dialog_model import Engine


@pytest.fixture(scope="module")
def source():
    with TemporaryDirectory() as folder:
        cat = bank.catalog(folder,"bank")
        with closing(sqlite3.connect(cat.path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            yield cat,db


def conversation(source,*questions):
    cat,_ = source

    async def run():
        history,state=[],{}
        for text in questions:
            agent = Investigation(cat,history,state,Engine("rules",False),lambda item:None)
            turn = await agent.run(text,None)
            history.append(turn)
            state=agent.state
            assert not turn["generated"]
        return history

    return asyncio.run(run())


def primary(turn):
    assert turn["primary"],(turn["question"],turn["answer"])
    return next(c for c in turn["checks"] if c["id"]==turn["primary"])


def count(turn):
    values,=primary(turn)["rows"]
    return values["value"]


# Check the receipt against the original operation rather than querying the
# preassembled access_path table used by the conversational investigator.
EVENTS = """ FROM access_log a LEFT JOIN receipts r ON r.event=a.event
    AND r.document=a.document AND r.recipient=a.recipient AND r.accepted_at>=a.at """
GAPS = EVENTS+" WHERE r.receipt IS NULL "


def test_branch_follow_ups_keep_the_same_receipt_condition(source):
    _,db=source
    all_gaps,first,second,comparison=conversation(
        source,"Сколько операций без квитанции?","А в Алматы?","А в Астане?","Сравни с Алматы")
    by_city = dict(db.execute("SELECT a.branch,count(*)"+GAPS+"GROUP BY a.branch"))
    assert count(all_gaps)==sum(by_city.values())
    assert count(first)==by_city["Алматы"]
    assert count(second)==by_city["Астана"]
    assert {r["branch"]:r["value"] for r in primary(comparison)["rows"]}=={
        b:by_city[b] for b in ("Алматы","Астана")}


def test_paging_then_ordinal_then_employee_then_return_to_first_question(source):
    _,db=source
    question="Покажи последние 3 операции без квитанции в Алматы"
    first,second,detail,employee,recall,again=conversation(
        source,question,"Покажи ещё","Разбери вторую","Сколько операций этого сотрудника?",
        "С чего мы начали?","Вернись к первому вопросу")
    events=db.execute("SELECT a.event,a.actor"+GAPS+"AND a.branch='Алматы' ORDER BY a.at DESC LIMIT 6").fetchall()
    assert [r["event"] for t in (first,second) for r in primary(t)["rows"]]==[x[0] for x in events]
    event,actor=events[4]
    assert detail["graph"]["event"]==event and detail["graph"]["actor"]==actor
    assert count(employee)==db.execute("SELECT count(*) FROM access_log WHERE actor=?",(actor,)).fetchone()[0]
    assert question in recall["answer"]
    assert primary(first)["rows"]==primary(again)["rows"]


def test_actor_follows_an_event_and_switches_between_complementary_receipt_filters(source):
    _,db=source
    item,all_rows,missing,confirmed=conversation(
        source,"Разбери E-144000","Сколько операций этого сотрудника?",
        "И сколько из них без квитанции?","А с квитанцией?")
    actor,doc,receipt=db.execute("SELECT a.actor,a.document,r.receipt"+EVENTS+"WHERE a.event='E-144000'").fetchone()
    assert tuple(item["graph"][k] for k in ("actor","document","receipt"))==(actor,doc,receipt)
    expected=db.execute("SELECT count(*),sum(r.receipt IS NULL),count(r.receipt)"+EVENTS+
                        "WHERE a.actor=?",(actor,)).fetchone()
    assert (count(all_rows),count(missing),count(confirmed))==expected


def test_day_breakdown_and_explicit_reset(source):
    _,db=source
    first,daily,reset,all_rows=conversation(
        source,"Сколько операций без квитанции в Астане?","Разбей по дням",
        "Забудь фильтры","Сколько операций по банку?")
    expected=dict(db.execute("SELECT date(substr(a.at,1,10)),count(*)"+GAPS+
                             "AND a.branch='Астана' GROUP BY substr(a.at,1,10)"))
    assert count(first)==sum(expected.values())
    assert {r["day"]:r["value"] for r in primary(daily)["rows"]}==expected
    assert not reset["context"]
    assert count(all_rows)==db.execute("SELECT count(*) FROM access_log").fetchone()[0]


def test_fixed_day_branch_action_and_gap_are_all_applied(source):
    _,db=source
    turn,=conversation(source,"Сколько выгрузок без квитанции в Алматы за 24 декабря?")
    assert count(turn)==db.execute("SELECT count(*)"+GAPS+
        "AND a.action='Выгрузка' AND a.branch='Алматы' AND a.at LIKE '2026-12-24T%'").fetchone()[0]


def test_distinct_people_excludes_duplicate_operations(source):
    _,db=source
    turn,city,by_branch,documents=conversation(source,"Сколько уникальных сотрудников сделали выгрузки без квитанции?",
        "А в Алматы?","А по отделениям?","А сколько документов?")
    sample=GAPS+"AND a.action='Выгрузка' "
    people,records,docs=db.execute("SELECT count(DISTINCT a.actor),count(*),count(DISTINCT a.document)"+sample).fetchone()
    employees=dict(db.execute("SELECT a.branch,count(DISTINCT a.actor)"+sample+"GROUP BY a.branch"))
    assert people<records and count(turn)==people
    assert count(city)==employees["Алматы"]
    assert {r["branch"]:r["value"] for r in primary(by_branch)["rows"]}==employees
    assert count(documents)==docs


def test_session_count_is_not_the_number_of_operations_in_those_sessions(source):
    _,db=source
    sessions,=conversation(source,"Сколько сеансов без MFA?")
    operations,=conversation(source,"Сколько операций без второго фактора?")
    expected_sessions=db.execute("SELECT count(*) FROM sessions WHERE mfa='Нет отметки'").fetchone()[0]
    expected_ops=db.execute("""SELECT count(*) FROM access_log a JOIN sessions s ON a.session=s.session
                           WHERE s.mfa='Нет отметки'""").fetchone()[0]
    assert expected_sessions<expected_ops
    assert (count(sessions),count(operations))==(expected_sessions,expected_ops)


def test_export_percentage_keeps_action_and_branch_in_the_denominator(source):
    _,db=source
    turn,=conversation(source,"Какой процент выгрузок был без квитанции в Алматы?")
    numerator,denominator=db.execute("SELECT sum(r.receipt IS NULL),count(*)"+EVENTS+
        "WHERE a.branch='Алматы' AND a.action='Выгрузка'").fetchone()
    assert [c["rows"][0]["value"] for c in turn["checks"][:2]]==[numerator,denominator]
    assert "%" in turn["answer"]


def test_multiple_values_of_one_dimension_are_not_silently_dropped(source):
    for question in ("Сколько операций было у U-0001 и U-0002?",
                     "Сколько было операций за 23 и 24 декабря?","Сколько счетов в KZT и USD?"):
        turn,=conversation(source,question)
        assert turn["kind"]=="clarify" and not turn["checks"]


def test_overview_merges_overlapping_findings_by_event(source):
    _,db=source
    overview,=conversation(source,"Какие операции стоит проверить в первую очередь?")
    assert overview["kind"]=="overview"
    broken="""g.grant_id IS NULL OR g.actor<>a.actor OR g.branch<>d.branch
        OR g.resource<>d.resource OR g.action<>a.action OR a.at<g.valid_from
        OR a.at>=g.valid_until OR (g.revoked_at IS NOT NULL AND a.at>=g.revoked_at)"""
    joins=EVENTS+"""JOIN documents d ON a.document=d.document
        LEFT JOIN entitlements g ON g.grant_id=a.grant_id """
    unique,rights,gaps=db.execute(f"""SELECT sum(({broken}) OR r.receipt IS NULL),
        sum({broken}),sum(r.receipt IS NULL)"""+joins).fetchone()
    assert unique<rights+gaps
    assert primary(overview)["total"]==unique
    assert sum(r["value"] for r in primary(overview)["rows"])==unique


def test_revoked_rights_respect_grant_scope_before_time_and_zero_results(source):
    _,db=source
    all_rows,branches,almaty=conversation(
        source,"Сколько операций с отозванными правами?","В каких отделениях?","Сколько среди них в Алматы?")
    expected=dict(db.execute("""SELECT a.branch,count(*) FROM access_log a
        JOIN documents d ON d.document=a.document
        JOIN entitlements g ON g.grant_id=a.grant_id AND g.actor=a.actor AND g.action=a.action
        AND g.branch=d.branch AND g.resource=d.resource AND g.valid_from<=a.at
        WHERE g.revoked_at<=a.at GROUP BY a.branch"""))
    assert count(all_rows)==sum(expected.values())
    assert {r["branch"]:r["value"] for r in primary(branches)["rows"]}==expected
    assert count(almaty)==expected.get("Алматы",0)==0


def test_currency_follow_up_preserves_the_client_and_zero_padding(source):
    _,db=source
    dollars,tenge=conversation(source,"Сколько счетов в долларах у C-1?","А в тенге?")
    expected=dict(db.execute("SELECT currency,count(*) FROM accounts WHERE client='C-000001' GROUP BY currency"))
    assert count(dollars)==expected["USD"] and count(tenge)==expected["KZT"]
    for turn in (dollars,tenge):
        assert "C-000001" in turn["context"]


def test_missing_event_does_not_reuse_previous_receipt(source):
    _,db=source
    known,missing=conversation(source,"Разбери E-144000","Разбери E-999999")
    assert known["graph"]["receipt"]
    assert db.execute("SELECT count(*) FROM access_log WHERE event='E-999999'").fetchone()==(0,)
    assert missing["graph"] is None and "E-999999" in missing["answer"]
    assert "E-144000" not in missing["context"]


def test_counterfactual_rights_remain_separate_from_bank_queries(source):
    cat,db=source
    hypothetical,other,restored,bank_total=conversation(source,
        "Почему D842 вернули на проверку после отзыва G7 в 12:00?",
        "А D843?","Что было известно в 12:06?","Сколько операций по банку?")
    def rights(turn,document):
        return next(r["rights"] for r in primary(turn)["rows"] if r["document"]==document)
    assert "G7" not in rights(hypothetical,"D842")
    assert rights(other,"D843")=="B9"
    assert "G7" in rights(restored,"D843")
    assert count(bank_total)==db.execute("SELECT count(*) FROM access_log").fetchone()[0]
    assert not cat.path.with_name("revisions.sqlite3").exists()


def test_ambiguous_name_must_be_resolved_by_office_or_employee_id(source):
    _,db=source
    name="Вера Зорина"
    question="Сколько операций выполнила Вера Зорина?"
    people=dict(db.execute("SELECT actor,branch FROM employees WHERE person=?",(name,)))
    assert len(people)>1
    for response in ("В Алматы","U-0001"):
        clarify,selected=conversation(source,question,response)
        assert clarify["kind"]=="clarify"
        assert {p["actor"] for p in primary(clarify)["rows"]}==set(people)
        assert count(selected)==db.execute("SELECT count(*) FROM access_log WHERE actor='U-0001'").fetchone()[0]
        assert "U-0001" in selected["context"]
    qualified,=conversation(source,"Сколько операций у Веры Зориной в Алматы?")
    assert count(qualified)==count(selected)


def test_expanding_first_branch_keeps_problem_condition_and_allows_more_examples(source):
    _,db=source
    ranking,detail,examples=conversation(source,"Где больше всего отклонений?",
                                       "Разбери первое отделение","Покажи 5 таких операций")
    top=primary(ranking)["rows"][0]
    assert primary(detail)["total"]==primary(examples)["total"]==top["value"]
    shown=primary(examples)["rows"]
    assert len(shown)==5
    assert all(r["branch"]==top["branch"] and (r["decision"]!="allowed" or not r["receipt"]) for r in shown)
    assert top["value"]<db.execute("SELECT count(*) FROM access_log WHERE branch=?",(top["branch"],)).fetchone()[0]


def test_zero_count_groups_include_missing_branches_in_available_directory(source):
    _,db=source
    turn,=conversation(source,"В каких городах нет операций с отозванным правом?")
    expected={r[0] for r in db.execute("""SELECT branch FROM branches EXCEPT
        SELECT a.branch FROM access_log a JOIN documents d ON a.document=d.document
        JOIN entitlements g ON a.grant_id=g.grant_id AND g.actor=a.actor AND g.branch=d.branch
            AND g.action=a.action AND g.resource=d.resource
        WHERE g.valid_from<=a.at AND g.revoked_at<=a.at""")}
    assert expected and {r["branch"] for r in primary(turn)["rows"]}==expected
    assert all(r["value"]==0 for r in primary(turn)["rows"])


def test_calendar_days_missing_grant_reference_and_business_customers(source):
    _,db=source
    for question,sql in (
        ("Сколько дней охватывает журнал операций?","SELECT count(DISTINCT substr(at,1,10)) FROM access_log"),
        ("Сколько операций без ссылки на право?","SELECT count(*) FROM access_log WHERE grant_id IS NULL"),
        ("Сколько клиентов сегмента Бизнес?","SELECT count(*) FROM customers WHERE segment='Бизнес'"),
        ("Сколько частных клиентов в Алматы?","SELECT count(*) FROM customers WHERE segment='Частный' AND branch='Алматы'"),
    ):
        answer,=conversation(source,question)
        assert count(answer)==db.execute(sql).fetchone()[0]


def test_share_of_prints_and_share_of_export_gaps_have_different_denominators(source):
    _,db=source
    turn,=conversation(source,"Какой процент от всех операций приходится на печать?")
    n,total=db.execute("SELECT sum(action='Печать'), count(*) FROM access_log").fetchone()
    assert [c["rows"][0]["value"] for c in turn["checks"][:2]]==[n,total]
    assert "%" in turn["answer"]



SORT_REQUEST="отсортируй весь нынешний список по имени по алфавиту по возрастанию"


def test_sort_the_entire_current_list_by_name_before_paging(source):
    from soc.analyst import Ask
    from soc import bank_agent,language
    cat,db=source
    ask=Ask(source="bank",text=SORT_REQUEST,focus="E-144000",base_script="FROM access_path | ORDER BY event DESC | LIMIT 30 OFFSET 60")
    report=bank_agent.answer(cat,ask,None)
    assert report["sort"]["field"]=="person" and report["offset"]==0
    assert not report["checks"] and not report["actions"]
    assert report["next_offset"]==30
    index=report["names"]
    assert index["total"]==bank.EVENTS==sum(g["count"] for g in index["items"])
    for group in index["items"][1::45]:
        assert language.run(cat,report["script"],group["offset"])["rows"][0]["person"]==group["person"]
    sql="SELECT u.person,l.event FROM access_log l JOIN employees u ON l.actor=u.actor ORDER BY u.person,l.event LIMIT 30 OFFSET ?"
    for offset in (0,30,600,72000,143970):
        rows=language.run(cat,report["script"],offset)["rows"]
        assert [(r["person"],r["event"]) for r in rows]==list(db.execute(sql,(offset,)))
    reverse=bank_agent.answer(cat,ask.model_copy(update=dict(text="Теперь наоборот",base_script=report["script"])),None)
    assert reverse["sort"]["desc"]
    assert reverse["rows"][0]["person"]==db.execute("SELECT max(person) FROM employees").fetchone()[0]


def test_sort_preserves_case_script_structure_and_visibility(source):
    from soc import bank_sort,language
    cat,db=source
    script="FROM access_path | WHERE receipt IS NULL AND branch = 'Алматы' | ORDER BY event DESC | LIMIT 5"
    query,_=bank_sort.order_script(cat,script,SORT_REQUEST)
    assert "WHERE receipt IS NULL AND branch = 'Алматы'" in query
    assert all(r["receipt"] is None and r["branch"]=="Алматы" for r in language.run(cat,query)["rows"])
    group,_=bank_sort.order_script(cat,"FROM access_path | GROUP BY branch | ORDER BY count DESC | LIMIT 3","Отсортируй по отделению")
    assert [r["branch"] for r in language.run(cat,group)["rows"]]==sorted(bank.BRANCHES)[:3]
    special="FROM employees | WHERE role = 'O''Brien | LIMIT 2' | SELECT actor, person | LIMIT 12"
    query,_=bank_sort.order_script(cat,special,SORT_REQUEST)
    assert "'O''Brien | LIMIT 2'" in query
    assert not language.run(cat,query)["rows"]
    with pytest.raises(ValueError):
        bank_sort.order_script(bank.catalog(cat.path.parent,"bank:branch"),script,SORT_REQUEST)
    with pytest.raises(ValueError):
        bank_sort.order_script(cat,"FROM employees | SELECT actor | LIMIT 10",SORT_REQUEST)


def test_sort_conversation_keeps_filters_across_pages(source):
    from soc import language
    _,db=source
    first,ordered,page,reverse=conversation(source,"Покажи 5 самых ранних операций без квитанции",SORT_REQUEST,"Покажи ещё","А теперь наоборот")
    assert primary(first)["rows"][0]["event"]==db.execute("SELECT min(a.event)"+GAPS).fetchone()[0]
    assert primary(ordered)["total"]==primary(first)["total"]==1618
    assert primary(page)["spec"]["offset"]==5
    assert primary(reverse)["spec"]["desc"] and primary(reverse)["spec"]["offset"]==0
    checked=language.run(source[0],primary(ordered)["table_script"])
    assert [r["event"] for r in checked["rows"][:10]]==[r["event"] for r in primary(ordered)["rows"]+primary(page)["rows"]]
    assert all(r["receipt"] is None for r in checked["rows"])
    assert primary(reverse)["rows"][0]["person"]>=primary(ordered)["rows"][0]["person"]


def test_row_requests_and_group_order(source):
    last,by_city,sorted_groups=conversation(source,"Покажи последние 3 операции","Сколько операций без квитанции по отделениям?","Упорядочь по отделению по убыванию")
    assert [r["event"] for r in primary(last)["rows"]]==["E-144000","E-143999","E-143998"]
    assert primary(sorted_groups)["spec"]["filters"]==primary(by_city)["spec"]["filters"]
    assert primary(sorted_groups)["rows"]==sorted(primary(by_city)["rows"],key=lambda r:r["branch"],reverse=True)


def test_additional_hypotheses_use_new_evidence(source):
    turns=conversation(source,"Проверь гипотезы по E-144000",*(["Какие ещё версии стоит проверить?"]*4))
    assert len({turn["checks"][-1]["title"] for turn in turns[:4]})==4
    assert "уже сверил" in turns[-1]["answer"]
