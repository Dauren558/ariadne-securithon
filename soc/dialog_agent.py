"""Bounded conversational investigator. Persist outputs and queries, never model scratch work."""
import asyncio
import json
import re
from time import perf_counter
from types import SimpleNamespace

from . import bank, bank_agent, bank_stats, bank_sort, conversation, revisions
from .dialog_model import PLAN, WRITE, Step, Reply, ProbeChoice, safe_reply
from .dialog_intent import DEFAULT, LABELS, DECISIONS, clean, describe, resolve, eq, typed_spec
from .domain import now
from . import mobile_analysis

TERMS = {"mfa":"Второй фактор входа подтверждает, что вход прошёл дополнительную проверку. Отсутствие отметки в этом снимке ещё не означает, что проверку обошли.",
         "квитанц":"Квитанцию создаёт получатель. По ней можно сверить документ, адресата и время. Если её нет, мы знаем об отправке, а получение остаётся под вопросом.",
         "отклонен":"Здесь отклонением считаю операцию без подтверждения получения или с проблемой указанного разрешения. Одна операция считается один раз, даже когда оба условия совпали.",
         "разрешен":"У разрешения есть владелец, тип документа, действие и срок. Я сверяю их на момент операции, а при расхождении ищу другие подходящие основания.",
         "банк":"Это учебный банк. В нём есть журнал выдачи документов, сотрудники, разрешения, сеансы, станции и квитанции. Реальных денег и клиентских данных здесь нет."}
SAMPLES=["Где больше всего отклонений?","Сколько операций без квитанции?","Разбери E-144000"]
METRIC={"count":"Количество","distinct":"Разных значений","sum":"Сумма","avg":"Среднее","max":"Максимум","min":"Минимум"}


def fmt(v):
    if v is None:
        return "нет данных"
    if type(v) in (int,float):
        return f"{round(v,2):,}".replace(","," ").replace(".",",")
    return DECISIONS.get(str(v),str(v))


def describe_row(row):
    return " · ".join(fmt(v) for k,v in row.items() if k!="value")


def human_summary(r):
    spec=r["spec"]
    name=bank.title(spec["table"])
    if name=="Путь доступа":name="Операции"
    note=" · ".join(describe(spec))
    sub=(" Фильтр — "+note+".") if note else ""
    rows=r["rows"]
    if not rows or (not r["total"] and spec["metric"]=="rows"):
        return "В выбранном профиле совпадений нет."+sub
    metric=spec["metric"]
    if metric=="rows":
        if spec["table"]=="accounts" and len(rows)<=4 and r["total"]==len(rows):
            return " ".join(f"Счёт {item['account']} ({item['currency']}) принадлежит клиенту {item['client']}, отделение {item['branch']}."
                            for item in rows)
        if len(rows)==1 and (spec["limit"]==1 or r["total"]==1):
            item=rows[0]
            def stamp(key):
                t=item[key]
                return t[8:10]+"."+t[5:7]+" в "+t[11:19]+" (UTC+5)"
            if spec["table"]=="documents":
                return f"{item['document']} · {item['resource']}. Клиент {item['client']}, счёт {item['account']}, отделение {item['branch']}."
            if spec["table"]=="receipts":
                return (f"Квитанция {item['receipt']} от {stamp('accepted_at')}. "
                        f"Получатель «{item['recipient']}» подтвердил документ {item['document']} по операции {item['event']}."+sub)
            if spec["table"]==DEFAULT:
                who=item.get("person") or item["actor"]
                return (f"{item['event']} · {stamp('at')}. {who}, {item['branch']} · {item['action']} документа {item['document']}. "
                        +("Квитанция "+item["receipt"]+"." if item["receipt"] else "Квитанции нет.")+sub)
            if spec["table"]=="sessions":
                return f"Сеанс {item['session']} от {stamp('started_at')}. Сотрудник {item['actor']}, станция {item['node']}."+sub
        return f"Всего записей — {fmt(r['total'])}. В ответе строки {spec['offset']+1}–{spec['offset']+len(rows)}."+sub
    value=fmt(rows[0]["value"])
    if spec["group"]:
        names=" и ".join(LABELS.get(k,k).lower() for k in spec["group"])
        peak=max(rows,key=lambda item:item["value"] if isinstance(item["value"],(float,int)) else 0)
        top=("Больше всего" if len(rows)>1 and rows[0]["value"]!=rows[-1]["value"] else "Первая группа")
        if spec["order"]=="value" and not spec["desc"]:top="Меньше всего"
        if top!="Больше всего":peak=rows[0]
        if metric=="count":
            tied=[row for row in rows if row["value"]==peak["value"]]
            if len(tied)>1 and spec["order"]=="value":
                sample=", ".join(map(describe_row,tied[:3]))
                more=" и ещё "+str(len(tied)-3) if len(tied)>3 else ""
                lead=f"Одинаковый результат у {len(tied)} групп в ответе — по {fmt(peak['value'])} ({sample}{more})."
            else:
                if spec["order"]!="value":top,peak="Первая группа",rows[0]
                lead=f"{top} — {describe_row(peak)} ({fmt(peak['value'])})."
            lead+=f" Всего в выборке {fmt(r['total'])}."
        else:
            lead=f"{METRIC[metric]} по полю «{LABELS.get(spec['field'],spec['field'])}». "+". ".join(
                f"{describe_row(row)} — {fmt(row['value'])}" for row in rows[:3])+"."
        if r["truncated"]:
            lead+=f" Показаны первые {len(rows)} групп."
        return lead+sub
    if metric=="count":
        return f"{name} — {value}."+sub
    return f"{METRIC[metric]} · {LABELS.get(spec['field'],spec['field'])} — {value}."+sub


def revision_result(path,text,state):
    q=clean(text)
    doc=re.search(r"\bd84[1-4]\b",q)
    previous=state.get("revision") or {}
    document=doc[0].upper() if doc else previous.get("document")
    ver=re.search(r"верси[ияиьюе]+\s*(\d+)",q)
    known=re.search(r"(?:знали|было известно|на момент|по состоянию на|знал|известно|знали на).*?(\d\d:\d\d)",q)
    time=re.search(r"(\d\d:\d\d)",q)
    c8=re.search(r"c8.*?(\d\d:\d\d)",q)
    complete=False if re.search("неполн|не полн|разрыв|пробел в реестр",q) else True if "полн" in q else previous.get("complete",True)
    if not document and "b9" in q:document="D843"
    if not document and "c8" in q:document="D842"
    if ver or known or re.search("сохраненн|фактическ|исходн|до отзыва|без моделир",q):
        base=revisions.snapshot(path,version=int(ver[1]) if ver else 1 if "исходн" in q or "до отзыва" in q else None,
                                known_at=known[1] if known else None)
        changes=[]
    else:
        changes=list(previous.get("changes",[]))
        revoke=bool(re.search("отзыв|отозв|отмен|лишил|если.*g7|без g7",q))
        if revoke or (time and not c8 and "c8" not in q):
            at=time[1] if time and (not c8 or c8.start()>time.start()) else "12:00"
            changes=[dict(action="revoke",effective_at=at,complete=complete)]+[s for s in changes if s["action"]=="grant"]
        if "c8" in q and not re.search("без c8|убрать c8",q):
            changes=[s for s in changes if s["action"]!="grant"]+[dict(
                action="grant",effective_at=c8[1] if c8 else "12:02",complete=complete)]
        elif re.search("без c8|убрать c8",q):
            changes=[s for s in changes if s["action"]!="grant"]
        if not changes and ("неполн" in q or "если" in q):
            changes=[dict(action="revoke",effective_at="12:00",complete=complete)]
        changes=[{**s,"complete":complete} for s in changes]
        base=(revisions.simulate(path,changes) if changes else
              revisions.snapshot(path,version=previous.get("version")))
    cases=base["cases"]
    selected=next((r for r in cases if r["document"]==document),None)
    label=("Пробный пересчёт. История не менялась." if changes else
           f"Сохранённая версия {base['version']}. На {base['known_at']} это были доступные сведения.")
    answer=(selected["reason"] if selected else base["summary"])+" "+label
    if not selected:
        reopened=[c["document"] for c in cases if c["effect"]=="reopened"]
        changed=[c["document"] for c in cases if c["effect"]=="basis_changed"]
        if changed:answer+=" Изменилось только основание — "+", ".join(changed)+"."
        if reopened and reopened[0] not in answer:answer+=" Вернулось на проверку — "+", ".join(reopened)+"."
    columns=["document","received_at","receipt","rights","status"]
    rows=[{k:" + ".join(c[k]) or "—" if k=="rights" else c[k] for k in columns} for c in cases]
    return (dict(document=document,changes=changes,version=None if changes else base["version"],complete=base["complete"]),
            answer,selected,dict(title="Основания на момент получения",columns=columns,rows=rows,table="decisions",
            total=len(rows),params={"известно":base["known_at"],"отзыв":base["revoked_at"],"полнота":base["complete"]},
            script="",sql="",truncated=False,ms=0),base)


class Investigation:
    def __init__(self,cat,history,state,engine,emit):
        self.cat,self.history,self.state,self.engine,self.emit=cat,history,dict(state),engine,emit
        self.start=perf_counter()
        self.state["profile"]=cat.origin
        self.steps,self.checks,self.hypotheses=[],[],[]
        self.answer=""
        self.follow=[]
        self.primary=None
        self.kind=""
        self.warning=""
        self.action=""
        self.question=""
        self.graph=None
        self.generated=False

    def note(self,step,**fields):
        item=dict(seq=len(self.steps)+1,at=now(),elapsed_ms=round((perf_counter()-self.start)*1000,1),step=step,**fields)
        self.steps.append(item)
        self.emit({"type":"step","step":item})

    def fact(self,r,title,goal="",primary=False):
        item={**r,"id":len(self.checks)+1,"title":title,"goal":goal}
        self.checks.append(item)
        if primary or self.primary is None:self.primary=item["id"]
        self.note(title,ref=item["id"],rows=len(item["rows"]),total=item.get("total"),ms=item.get("ms",0),
                  table=item.get("table"),goal=goal,script=item.get("script",""),spec=item.get("spec"))
        return item

    async def measure(self,spec,title="Проверил выборку",goal="",primary=False):
        if len(self.checks)>=12:raise ValueError("Достигнут предел проверок. Уточните один объект.")
        r=await asyncio.to_thread(bank_stats.measure,self.cat,spec)
        return self.fact(r,title,goal,primary)

    def hypothesis(self,title,status,detail,*refs):
        item=dict(title=title,status=status,detail=detail,refs=list(refs))
        self.hypotheses.append(item)
        self.note(title,status=status,detail=detail,refs=list(refs))

    def remember(self,result):
        spec=result["spec"]
        self.state.update(spec=spec,sample=[{k:v for k,v in row.items() if k in {"event","actor","branch","document",
            "session","recipient","decision","grant_id","client","account","value","day","hour"} or k in spec["group"]}
            for row in result["rows"][:12]],truncated=result["truncated"],revision=None,event=None,object={})
        if result["rows"] and spec["metric"]=="rows" and spec["table"]==DEFAULT and result["total"]==1:
            self.set_event(result["rows"][0])

    def set_event(self,item):
        self.state.update(event=item["event"],object={k:item[k] for k in ("actor","document","branch","session","event")},
                          revision=None)
        self.graph=item

    async def inspect(self,event):
        self.note("Сверяю операцию с независимыми источниками",event=event)
        topic,_=await conversation.classify(self.question,False)
        control=SimpleNamespace(text=event,mode="ask",focus=event,preview=False,offset=None)
        report=await asyncio.to_thread(bank_agent.answer,self.cat,control,None,topic)
        for check in report["checks"]:
            r=dict(table=check["table"],rows=check["rows"],columns=list(check["rows"][0]) if check["rows"] else [],
                   truncated=check["truncated"],script=check["script"],outcome=check.get("outcome",""))
            self.fact(r,check["title"],check["goal"])
        if not report["rows"]:
            self.answer=f"{event} не видна в этом профиле. Проверьте номер и область доступа."
            self.state.update(event=None,object={},spec=None,sample=[],revision=None)
            return
        item=report["rows"][0]
        self.set_event(item)
        self.state.update(spec=None,sample=[],truncated=False)
        first=self.fact({k:report[k] for k in ("rows","columns","table","sql","params","script","truncated")},
                        "Карточка "+event,primary=True)
        self.hypothesis("Указанное право покрывало действие",
            "yes" if item["decision"]=="allowed" else "unknown" if item["decision"]=="no_grant" else "no",
            bank_agent.REASONS[item["decision"]]+".",first["id"])
        for alt in report["alternatives"]:
            key="entitlements" if "основание" in alt["title"] else "receipts"
            refs=[r["id"] for r in self.checks if r["table"]==key]
            self.hypothesis(alt["title"],{"Подтверждено":"yes","Не подтверждено":"no"}.get(alt["result"],"unknown"),
                            alt["reason"],*refs)
        self.answer=report["summary"]
        self.action=report["actions"][0] if report["actions"] else ""
        if item["decision"]!="allowed" or not item["receipt"] or "раньше" in clean(self.question):
            focus="has_receipt" if not item["receipt"] else "decision"
            value=0 if focus=="has_receipt" else item["decision"]
            more=await self.measure(typed_spec(DEFAULT,[eq("actor",item["actor"]),eq("event",item["event"],"!="),
                                      eq(focus,value)]),"Другие случаи у сотрудника",
                                    "Узнать, встречалось ли это ещё у той же учётной записи.")
            n=more["total"]
            self.hypothesis("У этой учётной записи были похожие операции","yes" if n else "no",
                         (f"Похожих записей помимо этой — {n}." if n else "В этом снимке других совпадений нет."),more["id"])
            if "раньше" in clean(self.question) or "похож" in clean(self.question):
                self.answer+=" Других операций с тем же признаком у сотрудника — "+fmt(n)+"."
        q=clean(self.question)
        if topic=="delivery":
            self.answer=(f"Получение подтвердил «{item['recipient']}» в {item['accepted_at'][11:19]}. "
                         f"Квитанция {item['receipt']} относится к документу {item['document']}." if item["receipt"] else
                         f"Адресат в журнале — «{item['recipient']}». Нет квитанции по {event}, поэтому фактическое получение подтвердить нельзя.")
        elif topic=="next":
            self.answer=self.action+" "+bank_agent.REASONS[item["decision"]]+"."
            self.action=""
        elif topic=="time":
            self.answer=f"Операция {event} записана {item['at'][:10]} в {item['at'][11:19]} по времени банка (UTC+5)."
        elif topic=="who":
            self.answer=f"Учётная запись {item['actor']}, сеанс {item['session']}, рабочая станция {item['node']}. "+self.answer
        elif topic=="login" or "mfa" in q:
            self.answer=TERMS["mfa"]+f" Для сеанса {item['session']} второй фактор — «{item['mfa']}»."
        if re.search("почему|расслед|гипотез|верси[ияю]|объяснени|провер[ья]|причин|возможн|подозрит|другое объясн",q):
            await self.extend_event(item)
        self.follow=["Сколько операций этого сотрудника?","Кто получил документ?","Какие ещё версии стоит проверить?"]

    async def extend_event(self,item):
        candidates={
            "session":("Другие действия в этом сеансе","session","Проверить, встречалась ли проблема в том же сеансе."),
            "same_document":("Повторная выдача документа","document","Проверить, были ли у этого документа другие операции с той же проблемой."),
            "same_recipient":("Другие операции получателя","recipient","Проверить, был ли такой же признак у других сотрудников для этого получателя."),
            "station":("Другие события станции","node","Проверить другие сеансы на этой рабочей станции.")}
        prior=self.state.get("probes",{})
        used=prior.get("checks",[]) if prior.get("event")==item["event"] else []
        requested=next((k for exp,k in [("сеанс|сесси","session"),("станци|устройств","station"),
                       ("получател|адресат","same_recipient"),("документ","same_document")]
                       if re.search(exp,clean(self.question))),None)
        unused={k:v for k,v in candidates.items() if k not in used}
        if not requested and not unused:
            self.note("Дополнительные проверки этой операции уже проведены",event=item["event"],checks=used)
            self.answer+="\n\nЯ уже сверил сеанс, устройство, документ и другие операции получателя. Чтобы проверить причину, понадобится журнал решений сервиса доступа."
            return
        key=requested or ("same_recipient" if not item["receipt"] else "session")
        if not requested and key not in unused:key=next(iter(unused))
        if not requested and self.engine.available and len(unused)>1:
            self.note("Выбираю проверку по найденным фактам",via=self.engine.name)
            choice=await self.engine.complete(ProbeChoice,
                "Выбери одну независимую проверку, чтобы проверить альтернативное объяснение. Верни только ключ.",
                dict(question=self.question,decision=item["decision"],received=bool(item["receipt"]),
                     findings=[h["status"] for h in self.hypotheses],options={k:v[2] for k,v in unused.items()}),9)
            if choice and choice.check in unused:key=choice.check
        title,col,goal=candidates[key]
        filters=[eq(col,item[col]),eq("event",item["event"],"!=")]
        if key=="same_recipient":filters.append(eq("actor",item["actor"],"!="))
        elif key=="station":filters.append(eq("session",item["session"],"!="))
        if item["decision"]!="allowed":filters.append(eq("decision",item["decision"]))
        elif not item["receipt"]:filters.append(eq("has_receipt",0))
        target=await self.measure(typed_spec(DEFAULT,filters,metric="rows",limit=5),title,goal)
        n=target["total"]
        self.state["probes"]=dict(event=item["event"],checks=list(dict.fromkeys([*used,key])))
        detail=f"Других совпадений в снимке — {fmt(n)}." if n else "Других совпадений в снимке нет."
        self.hypothesis(title,"yes" if n else "no",detail,target["id"])
        self.answer+="\n\n"+title+". "+detail
        if item["decision"]!="allowed":
            self.answer+=" Возможно, сервис проверил другое основание или использовал устаревший реестр. Для выбора между версиями нужна запись решения самого сервиса."
        elif not item["receipt"]:
            self.answer+=" Возможны задержка журнала или несостоявшаяся доставка. Их различит независимая запись приёмника."
        elif not self.action:
            self.answer+=" Совпадение не устанавливает причину."

    async def overview(self,branch=None):
        common=[eq("branch",branch)] if branch else []
        base=await self.measure(typed_spec(DEFAULT,common,["decision"]),"Разрешения на момент операций",
                                "Отделить проблему права от отсутствия квитанции.")
        if not base["total"]:
            self.answer="В этом профиле нет строк для обзора. Проверьте область доступа."
            return
        bad=base["total"]-sum(r["value"] for r in base["rows"] if r["decision"]=="allowed")
        gaps=await self.measure(typed_spec(DEFAULT,common+[eq("has_receipt",0)]),
                           "Квитанции получателей","Проверить полноту подтверждений независимо от прав.")
        combined=await self.measure(typed_spec(DEFAULT,common+[eq("has_problem",1)],["branch" if not branch else "day"]),
                               "Отклонения без двойного счёта","Посчитать операцию один раз, даже если совпали оба признака.",True)
        n=combined["total"]
        self.remember(combined)
        self.answer=(f"В журнале {fmt(base['total'])} операций. Проверить стоит {fmt(n)} "
                     f"({fmt(100*n/base['total'])} %). У {fmt(bad)} есть расхождение по указанному праву, "
                     f"у {fmt(gaps['total'])} нет квитанции.")
        overlap=bad+gaps["total"]-n
        self.hypothesis("Обе проблемы встречаются в одной операции","yes" if overlap else "no",
                        f"Пересечение — {fmt(overlap)}. В итоге такие операции учтены один раз.",1,2,3)
        if n and not branch:
            den=await self.measure(typed_spec(DEFAULT,[],["branch"]),"Объём по отделениям",
                "Проверить, можно ли объяснить лидерство большой нагрузкой.")
            sizes={r["branch"]:r["value"] for r in den["rows"]}
            peak=max(combined["rows"],key=lambda r:r["value"]/sizes[r["branch"]])
            b=peak["branch"]
            pct=100*peak["value"]/sizes[b]
            self.answer+=f" Самая высокая доля у отделения «{b}» — {fmt(pct)} %. Это повод проверить журнал, а не доказательство атаки."
            self.hypothesis("Разницу объясняет только объём работы","no" if len(set(sizes.values()))==1 and
                 len(set(r["value"] for r in combined["rows"]))>1 else "unknown",
                 f"В отделении «{b}» {fmt(peak['value'])} из {fmt(sizes[b])} операций требуют сверки.",3,4)
        self.follow=["Покажи первые 5 таких операций","Сколько без квитанции?","Разбей по дням"]

    async def identify_employee(self,plan):
        name=plan["person"]
        spec=plan["spec"]
        scope=[f for f in spec["filters"] if f["field"] in ("branch","actor")]
        people=await self.measure(typed_spec("employees",scope+[eq("person",name,"=" if " " in name else "contains")],
                                             metric="rows",limit=12),
                                  "Сверил имя с реестром сотрудников","Отделить тёзок по номеру сотрудника.",True)
        if people["total"]!=1:
            self.kind="clarify"
            self.state.update(pending_employee=plan,spec=None,event=None,sample=[],object={},revision=None)
            if not people["rows"]:
                self.answer="В выбранной области такого сотрудника нет. Проверьте отделение или укажите номер U-XXXX."
                return False
            choices=[f"{r['actor']} ({r['branch']})" for r in people["rows"][:6]]
            self.answer=(f"По имени «{name}» подходят несколько сотрудников ({people['total']}). "
                         "Уточните отделение или номер сотрудника. "+", ".join(choices)+".")
            self.follow=[r["actor"] for r in people["rows"][:3]]
            return False
        actor=people["rows"][0]["actor"]
        spec["filters"]=[f for f in spec["filters"] if f["field"]!="actor"]+[eq("actor",actor)]
        return True

    async def empty_branches(self,spec):
        # A GROUP BY never returns an absent group. Use the permitted directory
        # as the universe, including branches with no matching events.
        base=[f for f in spec["filters"] if f["field"]=="branch"]
        offices=await self.measure(typed_spec("branches",base,metric="rows",limit=100),
                                   "Получил список доступных отделений")
        matches=await self.measure(typed_spec(DEFAULT,spec["filters"],["branch"],limit=100),
                                   "Проверил наличие таких операций в каждом отделении")
        if offices["truncated"] or matches["truncated"]:
            self.answer="Не удалось проверить весь список отделений. Уточните область поиска."
            return
        seen={r["branch"] for r in matches["rows"]}
        rows=[dict(branch=r["branch"],value=0) for r in offices["rows"] if r["branch"] not in seen]
        self.fact(dict(table="branches",rows=rows,columns=["branch","value"],total=len(rows),truncated=False),
                  "Отделения без совпадений","Из доступных отделений исключены те, где были такие операции.",True)
        self.remember(matches)
        self.state["sample"]=rows[:12]
        self.answer=(f"В журнале нет таких операций в {len(rows)} отделениях из {len(offices['rows'])}. "+
                     ", ".join(r["branch"] for r in rows)+"." if rows else
                     "Такие операции есть во всех доступных отделениях." if offices["rows"] else
                     "В этой области нет доступных отделений.")

    async def aggregate(self,plan):
        if plan.get("person") and not await self.identify_employee(plan):
            return
        spec=plan["spec"]
        if plan.get("sort"):
            available=[*spec["group"],"value"] if spec["group"] else self.cat.fields[spec["table"]]
            try:
                key,desc=bank_sort.choose(self.question,spec["order"],spec["desc"],available)
            except ValueError as err:
                self.answer=str(err)
                return
            if key not in available:
                self.answer="В этой выборке нет столбца «"+bank_sort.TITLES.get(key,key)+"». Доступны для сортировки — "+", ".join(bank_sort.TITLES.get(k,k) for k in available[:8])+"."
                return
            spec.update(order=key,desc=desc,offset=0)
            self.note("Сортирую всю выборку с сохранением фильтров",field=key,desc=desc)
        if plan.get("empty_branches"):
            await self.empty_branches(spec)
            return
        if plan.get("ratio") and spec["table"]==DEFAULT and spec["metric"]=="count":
            basefilters=[f for f in spec["filters"] if f["field"] not in {"decision","has_receipt","has_problem","mfa","managed"}]
            if basefilters==spec["filters"] or re.search(r"(?:из|от|среди) всех операций",clean(self.question)):
                basefilters=[f for f in basefilters if f["field"]!="action"]
            if basefilters==spec["filters"]:
                self.answer="Долю каких операций посчитать — без квитанции, с истёкшим разрешением или со всеми отклонениями?"
                self.follow=["Доля операций без квитанции","Доля просроченных операций"]
                return
            selected=await self.measure(spec,"Число совпадений",primary=True)
            if spec["group"]:
                total_rows=[]
                for row in selected["rows"][:10]:
                    den=await self.measure(typed_spec(DEFAULT,basefilters+[eq(k,row[k]) for k in spec["group"]]),
                                           "Общее число операций · "+describe_row(row))
                    total_rows.append({**{k:row[k] for k in spec["group"]},"matches":row["value"],
                        "total":den["total"],"value":round(100*row["value"]/den["total"],2) if den["total"] else None})
                if not total_rows:
                    self.answer="Для расчёта долей нет подходящих записей."
                    return
                self.fact(dict(table=DEFAULT,rows=total_rows,columns=list(total_rows[0]),unit="%",truncated=selected["truncated"] or len(selected["rows"])>10),
                          "Доля внутри каждой показанной группы","Число совпадений разделено на размер группы.",True)
                self.answer="Доля совпадений в показанных группах. "+" · ".join(
                    f"{' '.join(str(row[k]) for k in spec['group'])} — {fmt(row['value'])} %" for row in total_rows[:3])+"."
            else:
                den=await self.measure(typed_spec(DEFAULT,basefilters),"Все операции в выбранной области")
                n,d=selected["total"],den["total"]
                self.answer=f"{fmt(n)} из {fmt(d)} операций, или {fmt(100*n/d)} %." if d else "Нет операций для расчёта доли."
            self.remember(selected)
        else:
            selected=await self.measure(spec,"Данные · "+bank.title(spec["table"]),primary=True)
            if spec["metric"]=="rows":
                selected["table_script"]=bank_sort.table_script(self.cat,selected["spec"])
            self.remember(selected)
            self.answer=human_summary(selected)
            if spec["metric"]=="rows" and (spec["limit"]==1 or selected["total"]==1) and selected["rows"] and spec["table"] in (DEFAULT,"receipts") and not plan.get("sort") and not plan.get("drill"):
                item=selected["rows"][0]
                if spec["table"]==DEFAULT:self.set_event(item)
                else:
                    self.state.update(event=item["event"],object={"document":item["document"],"receipt":item["receipt"]})
                self.follow=["Разбери "+item["event"],"Кто получил документ?","Проверь разрешение"]
                if not re.search("разбер|расслед",clean(self.question)):return
            if plan.get("sort"):
                self.answer="Сортировка всей выборки — "+bank_sort.label(key,desc)+". "+self.answer
            if not plan.get("drill") and selected["rows"] and selected["rows"][0].get("event") and re.search("разбер|расслед",clean(self.question)):
                await self.inspect(selected["rows"][0]["event"])
                return
        if spec["table"]==DEFAULT:
            self.follow=(["Разбери первую операцию","Покажи ещё"] if spec["metric"]=="rows" and selected["rows"] else
                         ["Покажи первые 5 таких операций","А по отделениям?","Разбей по дням"])
        elif spec["table"]!="branches":
            self.follow=["А в Алматы?","Разбей по отделениям"]
        if not selected.get("truncated"):
            self.follow=[s for s in self.follow if s!="Покажи ещё"]

    async def compare(self,plan):
        rows=[]
        for b in plan["branches"]:
            spec={**plan["spec"],"filters":plan["spec"]["filters"]+[eq("branch",b)],"group":[],"order":"value"}
            if spec["metric"]=="rows":spec.update(metric="count",field="")
            data=await self.measure(spec,"Проверил отделение · "+b)
            rows.append(dict(branch=b,value=data["rows"][0]["value"]))
        self.fact(dict(table=spec["table"],rows=rows,columns=["branch","value"],truncated=False),
                  "Сравнение отделений","Применены одинаковые условия.",True)
        self.remember(data)
        self.answer=". ".join(f"{r['branch']} — {fmt(r['value'])}" for r in rows)+"."
        if all(type(r["value"]) in (float,int) for r in rows):
            d=abs(rows[0]["value"]-rows[1]["value"])
            self.answer+=(" Разница — "+fmt(d)+"." if d else " Результаты совпадают.")
        self.follow=["Покажи по всем отделениям","Что мы выяснили?"]

    def revision(self):
        mem,self.answer,selected,r,base=revision_result(self.cat.path.with_name("revisions.sqlite3"),self.question,self.state)
        self.state.update(revision=mem,spec=None,sample=[],event=None,object={})
        self.fact(r,"Права на момент приёма","Сверены квитанция и все действующие основания.",True)
        if selected:
            self.action=selected["next_action"]
            self.hypothesis("На момент приёма существовало основание",
                "yes" if selected["rights"] else "no" if selected["complete"] else "unknown",selected["reason"],1)
        for step in base["trace"]:
            if step.get("document") in (None,mem.get("document")):
                self.note(step["step"],detail=step.get("detail"),refs=step.get("refs"))
        self.follow=["А если отозвать G7 в 12:04?","Почему D843 осталось закрытым?","Что знали в 12:06?"]

    def material(self):
        def compact(r):
            rows=[]
            for row in r["rows"][:6]:
                rows.append({k:v for k,v in row.items() if v is not None and k not in
                             {"scope_id","balance","alias","person","pid","valid_from","managed","run_id","accepted_at"}})
            return dict(source=r["table"],title=r["title"],total=r.get("total"),partial=r.get("truncated") or len(r["rows"])>6,
                        filters=describe(r.get("spec",{})),rows=rows)
        return dict(profile=bank.PROFILES[self.cat.origin],recent=[
            dict(question=t["question"][:380],answer=t["answer"][:460]) for t in self.history[-5:]],
            context={k:self.state.get(k) for k in ("event","spec","object")},question=self.question,
            verified_answer=self.answer,checks=[compact(r) for r in self.checks[-5:]],hypotheses=self.hypotheses)

    async def ask_model(self,planning):
        timeout=min(15,39-(perf_counter()-self.start))
        if timeout<1 or not self.engine.available:return None
        self.note("Выбираю следующую проверку" if planning else "Готовлю объяснение",via=self.engine.name)
        payload=self.material()
        if planning:
            schema={k:list(v) for k,v in self.cat.fields.items()}
            schema["access_path"]+=["day","hour","has_receipt","has_problem"]
            schema["access_log"]+=["day","hour"]
            payload.update(schema=schema)
            return await self.engine.complete(Step,PLAN,payload,timeout)
        response=await self.engine.complete(Reply,WRITE,payload,timeout)
        if response and safe_reply(response.text,payload):
            return response
        if response:
            self.note("Объяснение модели не прошло сверку чисел. Сохранён ответ по источникам.")
        return None

    async def free(self,general=False):
        """Offer the model a new bounded query after each result. Repetitions stop the loop."""
        seen=set()
        if not general:
            for _ in range(3):
                step=await self.ask_model(True)
                if not step or step.action=="answer":break
                if step.action=="clarify":
                    if not self.checks:
                        self.answer=step.purpose[:350] if step.purpose and "?" in step.purpose else "Уточните, пожалуйста, что сравнить и за какой период."
                        return
                    break
                if step.action=="inspect":
                    event=next((f.value for f in step.filters if f.field=="event"),None) or self.state.get("event")
                    if event and re.fullmatch(r"E-\d{6}",event) and event in json.dumps(self.material(),ensure_ascii=False):
                        await self.inspect(event)
                    break
                spec=step.model_dump(exclude={"action","purpose"})
                spec["limit"]=max(1,min(30,step.limit))
                if step.metric in ("rows","count"):spec["field"]=""
                if step.metric!="rows" and step.order not in (*step.group,"value"):spec["order"]="value"
                if step.metric=="rows":spec["group"]=[]
                for f in spec["filters"]:
                    if f["op"].startswith("is "):f["value"]=None
                    elif f["field"] in {"has_receipt","has_problem","managed","pid","balance"} and f["value"].isdigit() and len(f["value"])<18:
                        f["value"]=int(f["value"])
                token=json.dumps(spec,sort_keys=True)
                if token in seen:break
                seen.add(token)
                try:
                    data=await self.measure(spec,"Проверка · "+bank.title(step.table),step.purpose[:220],True)
                except ValueError:
                    self.note("Отклонил неподходящий запрос к схеме")
                    break
                self.remember(data)
                self.answer=human_summary(data)
        glossary=next((v for k,v in TERMS.items() if k in clean(self.question)),"")
        if not self.answer:
            self.answer=glossary
        previous=self.history[-1] if self.history else {}
        if not self.checks and not general and not self.answer and self.kind=="explain" and previous:
            self.answer=previous["answer"]
        if not self.checks and not self.answer and not general:
            self.answer="Я не смог уверенно выбрать данные. Уточните, о какой операции, группе или показателе идёт речь."
            self.follow=SAMPLES
            return
        reply=await self.ask_model(False) if not self.checks else None
        if reply:
            self.answer=reply.text.strip()
            self.generated=True
            if reply.follow_up.strip():self.follow=[reply.follow_up[:130]]
        if not self.answer:
            self.answer="Мне не хватает информации для ответа на этот вопрос. Могу сверить операцию, сравнить отделения или проверить выданные права."
            self.follow=SAMPLES

    async def run(self,text,focus):
        self.question=text.strip()
        self.note("Открыл контекст диалога",turns=len(self.history),profile=self.cat.origin)
        plan=resolve(text,self.state,focus) or {"kind":"free"}
        if not focus and plan["kind"] not in ("deny","reset","first","recall","help","thanks","restricted"):
            plan=mobile_analysis.resolve(text,self.state,plan) or plan
        if plan["kind"] not in ("mobile","brief","first","recall","help","thanks"):
            self.state.pop("mobile_event",None)
        self.state.pop("pending_employee",None)
        if plan["kind"]=="resolve_actor":
            r=await self.measure(typed_spec(DEFAULT,[eq("event",plan["event"])],metric="rows",limit=1),"Уточнил сотрудника")
            if r["rows"]:
                self.set_event(r["rows"][0])
                plan=resolve(text,self.state) or {"kind":"free"}
            else:plan=dict(kind="clarify",message="Операция недоступна в выбранном профиле.")
        if plan["kind"]=="reuse":
            first=self.history[0] if self.history else None
            plan=resolve(first["question"],{"profile":self.cat.origin},first.get("focus")) if first else None
            plan=plan or dict(kind="clarify",message="Уточните, к какому объекту вернуться.")
        kind=self.kind=plan["kind"]
        if kind=="deny":self.answer="Чат работает только на чтение. Я не менял права, сеансы или данные. Можно проверить последствия изменения на копии в «Пересмотре»."
        elif kind=="restricted":self.answer=plan["what"]+" недоступны выбранному профилю. Ограничение доступа не говорит об отсутствии записи."
        elif kind=="reset":
            self.state={"profile":self.cat.origin}
            self.answer="Активные фильтры и объект сброшены. Переписка осталась в истории."
        elif kind=="first":
            self.answer="Вы начали с вопроса «"+self.history[0]["question"]+"»." if self.history else "Это первый вопрос в диалоге."
        elif kind=="recall":
            recent=[t for t in self.history if t["kind"] not in ("first","thanks","recall","help")][-4:]
            self.answer=("\n\n".join(f"{t['question']}\n{t['answer'][:310]}" for t in recent)
                         if recent else "В этом диалоге пока нет результатов проверок.")
        elif kind=="help":
            self.answer="Я Ариадна. Могу проверить, кто получил документ, найти расхождения в правах или сравнить отделения. Помню вопросы и фильтры этого диалога. С чего начнём?"
            self.follow=SAMPLES
        elif kind=="thanks":self.answer="Пожалуйста! Продолжим с того же места, когда понадобится."
        elif kind=="clarify":self.answer=plan["message"]
        elif kind=="brief":
            prev=self.history[-1]
            if prev.get("graph"):
                g=prev["graph"]
                self.answer=(f"{g['event']}. {bank_agent.REASONS[g['decision']]}. "+
                             ("Получение подтверждено." if g["receipt"] else "Получение не подтверждено.")+" "+prev.get("action",""))
            else:self.answer=prev["answer"].split("\n")[0][:450]
        elif kind=="mobile":await mobile_analysis.investigate(self,plan)
        elif kind=="inspect":await self.inspect(plan["event"])
        elif kind=="measure":
            try:await self.aggregate(plan)
            except ValueError:
                self.note("Условия требуют другой таблицы")
                await self.free()
        elif kind=="compare":await self.compare(plan)
        elif kind=="overview":await self.overview(plan.get("branch"))
        elif kind=="revision":await asyncio.to_thread(self.revision)
        elif kind=="explain":
            # Re-read the active slice before explaining its figures.
            if self.state.get("spec"):
                await self.aggregate({"spec":self.state["spec"]})
            self.answer+=" Я применил сохранённые условия к журналу. Точный запрос и результат доступны в проверках."
        else:await self.free(kind=="general")
        # Facts about authorizations and computed quantities are never rephrased by a model.
        if self.engine.failure:self.warning=self.engine.failure+" Использованы доступные локальные данные."
        if not self.answer:self.answer="Уточните, что именно нужно проверить."
        self.state["last_answer"]=self.answer[:600]
        self.note("Ответ готов",checks=len(self.checks),hypotheses=len(self.hypotheses))
        tags=describe(self.state.get("spec") or {})
        if self.state.get("event"):
            obj=self.state["object"]
            tags=[self.state["event"],obj.get("actor") or "Квитанция "+obj["receipt"]]
        if self.state.get("mobile_event"):tags=[self.state["mobile_event"],"Мобильный банк"]
        if self.state.get("revision"):tags=[self.state["revision"].get("document") or "Реестр прав"]
        return dict(question=text,focus=focus,answer=self.answer,action=self.action,kind=self.kind,
            via=self.engine.name if self.engine.used else "По данным банка",generated=self.generated,
            checks=self.checks,hypotheses=self.hypotheses,primary=self.primary,graph=self.graph,
            revision=self.state.get("revision"),trace=self.steps,context=tags,followups=list(dict.fromkeys(self.follow))[:3],
            elapsed_ms=round((perf_counter()-self.start)*1000,1),warning=self.warning)
