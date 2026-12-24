"""Read → select a discriminating check → verify → record sources. No shell tool."""
import asyncio
from datetime import datetime
import operator
import re
from time import monotonic
from typing import Literal

from pydantic import Field

from . import language, intent, discovery, paths, conversation, bank, bank_agent
from .domain import Model, now
from .advisor import MODEL
from .catalog import BINDINGS
from .domain import LABEL
from .reasoning import verify


class Ask(Model):
    source: str = Field(min_length=1,max_length=50)
    text: str = Field(min_length=1,max_length=3000)
    mode: Literal["ask","investigate","query"] = "ask"
    parent: str | None = Field(None, pattern="^[0-9a-f]{20}$")
    preview: bool = False
    offset: int | None = Field(None, ge=0, le=language.MAX_OFFSET)
    focus: str | None = Field(None, pattern=r"^E-[0-9]{6}$")
    base_script: str | None = Field(None,max_length=4096)


def rank(row):
    return {"late_delivery":0, "review":1, "unconfirmed":2, "allowed":3}.get(row.get("finding"),4)


def _clock_filter(records,field,bound):
    """CaseScript compares ISO strings. Verify that ordering matches wall time first."""
    error = "Для сравнения по часам нужен снимок одного дня с единым часовым поясом и временем событий."
    stamps = [r.get(field) for r in records["rows"]]
    if field=="accepted_at":
        stamps = [s for s in stamps if s is not None]
    if not stamps or records["truncated"]:
        raise ValueError(error)
    try:
        times = [datetime.fromisoformat(s) for s in stamps]
    except (ValueError,TypeError):
        raise ValueError(error) from None
    if any(not t.tzinfo for t in times) or len({(t.date(),t.utcoffset()) for t in times})!=1:
        raise ValueError(error)
    op,hour,minute,second = bound
    point = times[0].replace(hour=hour,minute=minute,second=second,microsecond=0)
    key = point.isoformat()
    compare = {"<":operator.lt, ">":operator.gt, ">=":operator.ge}[op]
    # Preserve the source notation for an equal instant, including UTC "Z".
    for stamp,t in zip(stamps,times):
        if t == point:
            key = stamp
            break
    if any(compare(stamp,key)!=compare(t,point) for stamp,t in zip(stamps,times)):
        raise ValueError(error)
    return intent.Filter(field=field,op=op,value=key)


def ground(cat,q,plan):
    """Use explicit object names as keys. These values never go to an external model."""
    bound = intent.time_constraint(q)
    if cat.origin=="service" and not bound:
        return plan
    records = language.run(cat,"FROM "+plan.table+" | LIMIT 200")
    raw = records["rows"]
    values = {f.field:f for f in plan.filters}
    inherited_gap = any(f.field=="state" and f.op=="!=" and f.value in ("ok","risk") for f in plan.filters)
    if plan.table=="coverage" and not hasattr(cat,"metadata") and (inherited_gap or re.search(
            "не хват|пропуск|пробел|не собран|недоступ",q,re.I)):
        # Both unknown and not_collected are gaps. Risk is still a successful read.
        values["state"]=intent.Filter(field="state",op="!=",value="ok")
        values["state_risk"]=intent.Filter(field="state",op="!=",value="risk")
    if bound:
        field = intent.time_field(plan.table,q,records["columns"])
        values[field] = _clock_filter(records,field,bound)
    for field in ("actor","recipient","node","program","filename","display_name","service","department"):
        if field not in records["columns"]:
            continue
        candidates={r.get(field) for r in raw if isinstance(r.get(field),str) and 3<=len(r[field])<=120}
        if field=="node":
            candidates.update(a.node for a in cat.alerts.values() if a is not None)
        matches=[v for v in candidates if re.search(r"(?<![\w.-])"+re.escape(v)+r"(?![\w-])",q,re.I)]
        if len(matches)>1:
            raise ValueError("Укажите одно значение для поля "+field+" или используйте группировку.")
        if matches:
            op="!=" if re.search(r"\bкроме\s+"+re.escape(matches[0])+r"(?![\w-])",q,re.I) else "="
            values[field]=intent.Filter(field=field,op=op,value=matches[0])
        elif field=="node" and (node:=re.search(r"\b(?:узле|узла|хосте|хоста)\s+([a-z0-9][a-z0-9.-]*[\w-])\b",q,re.I)):
            values[field]=intent.Filter(field=field,op="=",value=node[1])
    if cat.reconciled and plan.table=="journal" and not values.get("filename"):
        words=re.findall(r"\b[а-яё]{4,}\b",q.casefold())
        for word in words:
            if any(isinstance(r.get("filename"),str) and r["filename"].casefold().startswith(word+"-") for r in raw):
                values["filename"]=intent.Filter(field="filename",op="CONTAINS",value=word+"-")
                break
    if len(values)>5:
        raise ValueError("Уточните вопрос. Можно совместить до пяти условий.")
    return plan.model_copy(update=dict(filters=list(values.values())))


def leads(tables, cat, table, rows):
    if not rows:
        return []
    first = min(rows,key=rank) if cat.reconciled else rows[0]
    if len(cat.alerts)>1 and first.get("scope_id") not in cat.alerts:
        return []
    options = []
    def propose(target,field,value,title,goal,weight):
        if target not in tables or field not in tables[target] or value is None or value=="":
            return
        try:
            val = intent.literal(value)
        except ValueError:
            return
        script = "FROM " + target + " | WHERE " + field + " = " + val
        if field!="scope_id" and len(cat.alerts)>1 and first.get("scope_id") and "scope_id" in tables[target]:
            script += " AND scope_id = " + intent.literal(first["scope_id"])
        if any(s["script"]==script for s in options):
            return
        options.append(dict(script=script,title=title,goal=goal,weight=weight,table=target,field=field))
    if cat.reconciled:
        propose("journal","document",first.get("document"),"Другие выдачи документа",
                "Отделить повторную выдачу от первой",9)
        propose("receipts","tx",first.get("tx"),"Проверить приём у получателя",
                "Сопоставить запись об отправке с квитанцией",10 if not first.get("receipt") else 7)
        propose("approvals","ticket",first.get("ticket"),"Перепроверить срок заявки",
                "Установить точную границу разрешения",9 if first.get("permission")=="expired" else 5)
        propose("processes","run_id",first.get("run_id"),"Найти запуск программы",
                "Исключить совпадение PID на разных машинах",6)
        propose("users","actor",first.get("actor"),"Уточнить владельца учётной записи",
                "Связать действие с подразделением",4)
        if table != "journal":
            for key in ("tx","run_id","actor","ticket","receipt","document"):
                if first.get(key):
                    propose("journal",key,first[key],"Проверить путь и права","Сверить получателя и разрешение",12)
                    break
    if cat.origin=="archive" or cat.origin.startswith("case:"):
        for target,label in [("coverage","Проверить пропуски"),("deliveries","Сверить приём и права"),
                             ("activity","Восстановить активность")]:
            if target!=table:
                propose(target,"scope_id",first.get("scope_id"),label,"Сопоставить наблюдения одного дела",7)
    keys = ["run_id","tx","document","ticket","actor","session","request_id","user_id","event_id","host_id"]
    if cat.origin=="service":
        keys.extend(["pid","node"])
    keys += [k for k in first if k.endswith("_id") and k not in keys and k!="scope_id"]
    for field in keys:
        for target in tables:
            if target!=table and target!="journal" and len(options)<12:
                propose(target,field,first.get(field),f"Найти связи в {target}",
                        f"Сопоставить записи по полю {field}",3)
    options.sort(key=lambda item:-item["weight"])
    return [dict(id=i,**o) for i,o in enumerate(options[:8],1)]


def explain(table,rows,checks,cat):
    if not rows:
        return "Совпадений не найдено","Проверьте источник, поля и условия запроса. Пустая выборка сама по себе не доказывает отсутствие события.","neutral",[]
    if "count" in rows[0] and len(rows[0])==1:
        return f"Найдено записей — {rows[0]['count']}","Подсчёт по выбранному источнику с учётом фильтров.","neutral",[]
    if cat.reconciled and table=="journal" and "finding" in rows[0] and "explanation" in rows[0]:
        focus=min(rows,key=rank)
        late=sum(r["finding"]=="late_delivery" for r in rows)
        expired=sum(r.get("permission")=="expired" for r in rows)
        gaps=sum(r["finding"]=="unconfirmed" for r in rows)
        unclear=sum(r["finding"]=="review" for r in rows)
        title={"late_delivery":"Отправка после окончания доступа","review":"Есть вопросы к данным",
               "unconfirmed":"Получение не подтверждено","allowed":"Выдача по действующему разрешению"}[focus["finding"]]
        line=focus["explanation"]
        if gaps == len(rows) and all(r.get("tx") for r in rows):
            ids = ", ".join(str(r["tx"]) for r in rows[:5])
            if len(rows) > 5:
                ids += f" и ещё {len(rows)-5}"
            title = f"Без квитанции — {ids}"
            if len(rows) == 1 and focus.get("filename") and focus.get("recipient"):
                line = (f'В журнале есть отправка файла «{focus["filename"]}» в {focus["recipient"]}. '
                        "Получение не подтверждено. Проверьте журнал получателя.")
        if late and all(focus.get(k) for k in ["valid_until","sent_at","filename","recipient","ticket","actor","receipt"]):
            lag = (datetime.fromisoformat(focus["sent_at"])-datetime.fromisoformat(focus["valid_until"])).total_seconds()
            diff = f"{int(lag//60)} мин {int(lag%60)} с"
            line=(f'{focus["actor"]} отправил «{focus["filename"]}» в {focus["recipient"]} через {diff} '
                  f'после окончания действия {focus["ticket"]}. Приём подтверждает квитанция {focus["receipt"]}.')
        if focus.get("permission")=="expired" and focus["finding"]!="late_delivery":
            line += " По журналу отправки срок разрешения уже истёк."
        if len(rows)>1:
            line += f" Всего записей — {len(rows)}."
            if "permission" in focus:
                line += f" После окончания разрешения отправлено — {expired}, из них приём подтверждён — {late}."
            line += f" Без квитанции — {gaps}, требуют сверки — {unclear}."
        alternatives = []
        if late:
            alternatives.append(dict(title="Заявка ещё действовала",result="Опровергнуто",reason="Срок закончился до отправки. Для неё нужно отдельное основание."))
            alternatives.append(dict(title="Программа только пыталась отправить",result="Опровергнуто",reason="Есть согласованная с передачей запись получателя."))
            alternatives.append(dict(title="Умышленная передача",result="Неизвестно",reason="Время и адресат установлены. Для вывода о намерении нужны журнал задания и объяснение владельца."))
        elif gaps:
            alternatives.append(dict(title="Файл мог быть принят",result="Неизвестно",reason="Проверьте независимый журнал получателя и пропуски в экспорте квитанций."))
        else:
            alternatives.append(dict(title="Проверка других каналов",result="Неизвестно",reason="Снимок охватывает только переданные таблицы."))
        return title,line,("danger" if late else "warn" if gaps or unclear else "good"),alternatives
    if cat.origin=="service" and table in ("processes","metrics") and rows[0].get("memory_mb") is not None:
        r=rows[0]
        return "Состояние сервиса",f'Процесс {r.get("pid","")} занимает {r["memory_mb"]} МБ. Потоков — {r.get("thread_count","—")}. Снимок сделан во время запроса.',"neutral",[]
    if cat.origin=="service" and table=="files" and rows[0].get("size_bytes") is not None:
        return f"Файлов проекта — {len(rows)}",f"Первый в выборке — {rows[0].get('path')}, размер {rows[0]['size_bytes']} байт. Собраны только метаданные.","neutral",[]
    if cat.origin=="service" and table=="connections" and rows[0].get("status"):
        return "Локальные подключения", f"Записей сокетов сервиса — {len(rows)}. Установленных соединений — {sum(r['status']=='ESTABLISHED' for r in rows)}.","neutral",[]
    if cat.origin.startswith("case:") or cat.origin=="archive":
        if table=="deliveries" and "attribution" in rows[0]:
            good=[r for r in rows if r.get("attribution")=="linked"]
            names=", ".join(sorted({str(r.get("recipient")) for r in good if r.get("recipient")}))
            return f"Подтверждено путей — {len(good)} из {len(rows)}",("Получатели с подтверждённым путём — "+names+"." if names else "Не хватает сведений для восстановления пути.")+" Сверены журнал приёма, программа и данные отправки.","neutral",[]
        if table=="alerts" and "verdict" in rows[0]:
            return f"Срабатываний — {len(rows)}",f"Подтверждённых атак — {sum(r['verdict']=='attack' for r in rows)}, ложных — {sum(r['verdict']=='false_positive' for r in rows)}, на проверке — {sum(r['verdict']=='review' for r in rows)}.","neutral",[]
        if table=="coverage" and "state" in rows[0]:
            return "Полнота наблюдений",f"Не собирались — {sum(r['state']=='not_collected' for r in rows)}. Недоступны — {sum(r['state']=='unknown' for r in rows)}. Пропуски не подтверждают отсутствие событий.","neutral",[]
    if (cat.reconciled and table=="transfers" and "transfers.tx" in rows[0]
            and "receipts.tx" in rows[0] and all(r.get("receipts.tx") is None for r in rows)):
        return "Нет парной квитанции",f"По передаче {rows[0]['transfers.tx']} не найдено совпадение в журнале получателя. Факт получения остаётся открытым.","warn",[]
    title=f"Строк в выборке — {len(rows)}"
    keys = [k for k in rows[0] if k not in ("scope_id","ref","source","collected_at","state") and rows[0][k] is not None]
    words={"actor":"Учётная запись","display_name":"Имя","department":"Отдел","program":"Программа",
           "node":"Узел","filename":"Файл","document":"Документ","recipient":"Получатель","service":"Служба",
           "tx":"Передача","receipt":"Квитанция","run_id":"Запуск","sent_at":"Время отправки","pid":"PID",
           "ticket":"Заявка","file":"Файл","bytes":"Байт","thread_id":"Поток","cpu_seconds":"ЦП, с"}
    text = " · ".join(f"{words.get(k,k)} — {str(rows[0][k])[:80]}" for k in keys[:4])
    if len(rows)>1:
        text="Первая запись · "+text
    if checks:
        text+=f". Выполнено дополнительных проверок — {len(checks)}."
    return title,text,"neutral",[]


def negative(result,table,cat,script):
    if result["rows"]:
        if cat.reconciled and table=="journal" and any(r.get("attribution")=="conflict" for r in result["rows"]):
            return "Противоречие","Источники расходятся. Откройте исходные записи для сверки.","warn",[]
        return "Опровергнуто","Найден контрпример в выбранных данных. Проверьте первую строку результата.","danger",[]
    # An empty table is not a coverage attestation. Verify only within a frozen archive.
    if cat.origin!="archive" and not cat.origin.startswith("case:") or not cat.alerts or result["missing"]:
        return "Неизвестно","Совпадений нет. Непрерывность источников не подтверждена.","warn",[]
    if table in ("deliveries","activity"):
        return "Неизвестно","Нет совпадений. Связи могли потеряться между разными журналами.","warn",[]
    if re.search(r"\bWHERE\b",script,re.I):
        rows=language.run(cat,"FROM "+table+" | LIMIT 200")
        if rows.get("truncated") or not rows["rows"] or any(v is None for r in rows["rows"] for v in r.values()):
            return "Неизвестно","Часть полей не заполнена или объём превышает предел проверки.","warn",[]
    return "Подтверждено в архиве","Среди собранных записей выбранных дел нет совпадений. Вывод ограничен этими снимками.","good",[]


async def investigate(cat,q,parent,model):
    tables = language.schema(cat)
    started=monotonic()
    trace=[]
    def note(step,**fields):
        trace.append(dict(seq=len(trace)+1,at=now(),elapsed_ms=round((monotonic()-started)*1000,1),step=step,**fields))
    question=q.text.strip()
    if not question:
        raise ValueError("Введите вопрос или запрос.")
    if cat.origin in bank.PROFILES:
        topic,chosen="recap",False
        if (not q.preview and q.mode!="query" and not bank_agent.sort_requested(question) and not re.match(r"^(FROM|сколько|посчитай|покажи|найди|выведи)\b",question,re.I)
                and not intent.FORBIDDEN.search(question)):
            topic,chosen=await conversation.classify(question,model)
        return await asyncio.to_thread(bank_agent.answer,cat,q,parent,topic,chosen)
    if (question.upper()=="AUDIT LINKS" or (q.mode!="query" and re.fullmatch(
        r"(проверь|сверь|исследуй|проанализируй|расследуй|найди) (все |возможные )?(таблицы|связи|пропуски в таблицах|записи без пары|связи между таблицами)[.?!]?",question,re.I))):
        return await asyncio.to_thread(discovery.inspect,cat)
    note("Открыт каталог",source=q.source, tables=list(tables))
    if q.mode!="query" and not re.match(r"^(FROM|VERIFY)\b",question,re.I) and intent.FORBIDDEN.search(question):
        raise ValueError("Аналитик может только читать данные. Действия подтверждаются в карточке дела.")
    if hasattr(cat, "metadata") and (question.upper()=="INVESTIGATE" or
            (not cat.reconciled and q.mode!="query" and not re.match(r"^(FROM|VERIFY)\b",question,re.I)
             and (conversation.is_explanation(question) or re.search("аномал|гипотез|странн|исследуй|расследуй|подозрит|найди связ",question,re.I)))):
        from .adaptive import explore
        return await explore(cat,question,model)
    if cat.origin.startswith("case:") and (question.upper()=="REVIEW CASE" or
            q.mode!="query" and conversation.review_case_text(question)):
        key=next(iter(cat.alerts))
        topic,chosen=await conversation.classify(question,model and not q.preview)
        note("Определена тема вопроса",topic=topic,via=MODEL if chosen else "Контекст дела")
        verdict=await asyncio.to_thread(verify,cat.alerts[key],cat.facts[key])
        result=language.run(cat,"FROM activity")
        checks=[]
        for probe,obs in cat.facts[key].items():
            table=BINDINGS[probe].name
            step=language.run(cat,"FROM "+table)
            outcome=obs.summary
            checks.append(dict(id=len(checks)+1,table=table,title=LABEL[probe],goal="Проверка по сохранённым наблюдениям",
                               field="ref",ref=obs.ref,rows=step["rows"],outcome=outcome,via="CaseScript",script="FROM "+table))
            note(LABEL[probe],ref=obs.ref,state=obs.state,rows=len(step["rows"]),script="FROM "+table)
        same=cat.verdicts[key]==verdict["verdict"]
        title={"attack":"Атака подтверждена","review":"Нужен специалист","false_positive":"Ложное срабатывание"}[verdict["verdict"]]
        if not same:
            title="Решение расходится с архивом"
        note(title,evidence=verdict["evidence"],same=same)
        return dict(**result,table="activity",title=title,**conversation.describe(cat,verdict,question,topic),tone=verdict["verdict"],script="REVIEW CASE",
                    proof=False,via=MODEL+" + проверка фактов" if chosen else "Проверка фактов",actions=verdict["actions"],checks=checks,leads=[],trace=trace,
                    plan=None,alternatives=[])
    proof = bool(re.match(r"^VERIFY\s+NO\s+FROM\b",question,re.I))
    direct=bool(re.match(r"^FROM\s",question,re.I)) or proof or q.mode=="query"
    plan=None
    if direct:
        script = re.sub(r"^VERIFY\s+NO\s+", "",question, flags=re.I) if proof else question
        if proof and re.search(r"\|\s*(GROUP|COUNT|LIMIT|SELECT|LEFT|ORDER)\b",script,re.I):
            raise ValueError("VERIFY NO допускает только FROM и WHERE. Уберите ограничение выборки и группировку.")
        via="CaseScript"
    else:
        try:
            if conversation.is_explanation(question) and not re.search("покажи|посчитай|сколько|выведи",question,re.I):
                name="journal" if cat.reconciled else "metrics" if cat.origin=="service" else "alerts" if cat.origin=="archive" else next(iter(tables))
                if parent and parent.get("table") in tables:
                    name=parent["table"]
                plan=intent.Plan(table=name)
                via="Контекст источника"
            else:
                plan,via=await intent.interpret(question,tables,parent,model)
        except ValueError as e:
            if cat.origin.startswith("case:") and "выбрать таблицу" in str(e):
                summary=await investigate(cat,q.model_copy(update={"text":"REVIEW CASE"}),parent,False)
                summary["summary"]="Не смог определить, о какой детали вы спрашиваете. Вот что известно по текущему делу. "+summary["summary"]
                return summary
            if "выбрать таблицу" not in str(e):
                raise
            if hasattr(cat,"metadata") and not cat.reconciled:
                from .adaptive import explore
                return await explore(cat,question,model)
            name="journal" if cat.reconciled else "metrics" if cat.origin=="service" else "alerts"
            plan=intent.Plan(table=name)
            via="Обзор источника"
        plan=await asyncio.to_thread(ground,cat,question,plan)
        script=intent.render(plan,tables)
    note("Составлен запрос",via=via,script=script)
    linked=bool(re.search(r"\n\s*FOLLOW\b",script,re.I))
    checks,chain,broken=[],[],[]
    if linked:
        if proof:
            raise ValueError("Проверку отсутствия выполняйте отдельно от FOLLOW.")
        result,checks,chain,broken,hits=await asyncio.to_thread(paths.follow,cat,script)
        for item in checks:
            note(item["title"],script=item["script"],via=item["via"],rows=len(item["rows"]))
        note("Сверены переходы",paths=chain,gaps=broken)
    else:
        if proof and q.offset:
            raise ValueError("Для проверки отсутствия нужна полная выборка без смещения.")
        result=await asyncio.to_thread(language.run,cat,script,q.offset)
    base=re.match(r"^\s*FROM\s+([a-z][a-z0-9_]*)",script,re.I)
    table=base[1].lower() if base else ""
    rows=result["rows"]
    note("Прочитаны данные",rows=len(rows),tables=result["tables"],missing=result.get("missing",[]))
    deep=not linked and (q.mode=="investigate" or (not direct and re.search("расслед|проверь|выясни|почему|объясни|докажи|разбери",question,re.I))) and not q.preview
    options=leads(tables,cat,table,rows) if not proof else []
    if deep and rows and hasattr(cat,"metadata") and not cat.reconciled and not proof:
        profile=await asyncio.to_thread(discovery.relations.profile,cat)
        for link in profile["links"]:
            if table not in (link["left"],link["right"]):
                continue
            other=link["right"] if table==link["left"] else link["left"]
            key=link["field"]
            value=rows[0].get(key)
            if value is None or not str(value).strip() or len(str(value))>120:
                continue
            try:
                use=intent.literal(value)
            except ValueError:
                continue
            probe=f"FROM {other} | WHERE {key} = {use}"
            if not any(o["script"]==probe for o in options):
                options.append(dict(id=len(options)+1,table=other,field=key,script=probe,
                                    title=f"Возможная связь с {other}",goal=f"Сверить ключ {key} по пересечению значений",weight=2))
            if len(options)>=8:
                break
    if deep and options:
        flags = dict(count=len(rows),gaps=len(result["missing"]))
        if cat.reconciled and table=="journal":
            flags.update(late=sum(r.get("finding")=="late_delivery" for r in rows),unconfirmed=sum(r.get("finding")=="unconfirmed" for r in rows))
        choice=None
        if model:
            try:
                candidates=[{k:x[k] for k in ("id","table","field","title","goal")} for x in options]
                choice=await intent.nominate("Проверка связей" if direct else question,candidates,flags)
                options.sort(key=lambda o:o["id"]!=choice.check)
                note("Выбрана встречная проверка",via=MODEL,hypothesis=choice.hypothesis,choice=choice.check)
            except Exception:
                note("Модель недоступна для выбора проверки",via="Правила")
        done=set()
        for option in options:
            if len(checks)>=3 or monotonic()-started>35:
                break
            if option["table"] in done or option["script"]==script:
                continue
            done.add(option["table"])
            step=await asyncio.to_thread(language.run,cat,option["script"]+" | LIMIT 20")
            checks.append(dict(**option,rows=step["rows"],outcome=discovery.finding(cat,option,step),
                               truncated=step.get("truncated",False),missing=step.get("missing",[]),
                               via=MODEL if choice and option["id"]==choice.check else "Правила"))
            note(option["title"],goal=option["goal"],script=option["script"]+" | LIMIT 20",rows=len(step["rows"]),via=checks[-1]["via"])
            if option["table"]=="journal" and step["rows"] and table!="journal":
                options.extend(o for o in leads(tables,cat,"journal",step["rows"]) if o["table"] not in done)
    title,summary,tone,alternatives = negative(result,table,cat,script) if proof else explain(table,rows,checks,cat)
    if via=="Обзор источника":
        summary="Не удалось уточнить предмет вопроса. Вот обзор открытых данных. "+summary
    if linked:
        summary+=f" Переходов с найденными записями — {hits} из {len(chain)}. Пробелов — {len(broken)}."
    if plan and plan.group:
        title=f"Групп в выборке — {len(rows)}"
        summary="Количество строк в каждой группе показано в столбце «Количество»."
        if plan.group=="document" and re.search("повтор",question,re.I):
            repeated=[str(r["document"]) for r in rows if r.get("document") and r["count"]>1]
            title=f"Документов с несколькими записями — {len(repeated)}"
            summary="Повторные записи · "+", ".join(repeated) if repeated else "В этой выборке повторных записей нет."
    if result.get("truncated"):
        summary+=" Выборка ограничена. Уточните условия или выполните COUNT."
    if result.get("missing"):
        summary+=" Часть источников недоступна."
    note("Сверен результат",title=title)
    pivots=[leads(tables,cat,table,[row])[:3] for row in rows] if not proof and len(rows)<=200 else []
    return dict(**result,table=table,title=title,summary=summary,tone=tone,alternatives=alternatives,pivots=pivots,
                script=script,proof=proof,via=via,checks=checks,chain=chain,broken=broken,leads=options[:6],trace=trace,
                plan=plan.model_dump() if plan else None)
