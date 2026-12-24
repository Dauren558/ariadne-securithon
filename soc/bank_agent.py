"""Bounded, evidence-first investigation of operations in the synthetic bank."""
import re
from time import monotonic

from . import bank, conversation, intent, language
from .bank_sort import name_index,order_script,sort_requested
from .domain import now

KEYS = {"U":"actor", "E":"event", "G":"grant_id", "WS":"node", "P":"run_id",
        "D":"document","R":"receipt","A":"account","C":"client","S":"session"}
REASONS = {"allowed":"Разрешение действовало", "expired":"Срок разрешения истёк",
           "revoked":"Разрешение отозвали", "outside":"Действие вне разрешения",
           "no_grant":"В операции нет разрешения"}
LOOKUP = {"employees":"actor", "devices":"node", "sessions":"session", "processes":"run_id",
          "access_log":"event","documents":"document", "entitlements":"grant_id","receipts":"event",
          "accounts":"account","customers":"client","branches":"branch"}


def _plan(q,parent):
    text=q.text.strip()
    if re.match(r"^FROM\b",text,re.I) or q.mode=="query":
        return text,False
    if intent.FORBIDDEN.search(text):
        raise ValueError("Здесь доступны только чтение и проверка операций. Доступы не менялись.")
    cleaned=conversation.clean(text)
    where=[]
    for prefix,n in re.findall(r"\b(WS|[UEGPDRACS])[-‐‑–](\d{1,6})\b",text.upper()):
        size={"U":4,"G":4,"WS":4,"P":5,"S":5}.get(prefix,6)
        where.append(f"{KEYS[prefix]} = '{prefix}-{n.zfill(size)}'")
    for branch in bank.BRANCHES:
        if branch.lower() in cleaned:
            where.append("branch = "+intent.literal(branch))
            break
    for expr,clause in [
        ("просроч|после истеч|истек|срок законч|после оконча","decision = 'expired'"),
        ("отозва|отзыва","decision = 'revoked'"),
        ("без разреш|без прав|нет разреш|нет прав","decision = 'no_grant'"),
        ("вне (прав|разреш)|не соответ","decision = 'outside'"),
        ("наруш|подозрит|аномал|рискован|проблемн","decision != 'allowed'"),
        ("разрешенные|по правилам|штатные","decision = 'allowed'")]:
        if re.search(expr,cleaned):
            where.append(clause)
            break
    if re.search(r"без квит|без подтвер|нет квит|не получ|не подтвержд",cleaned):
        where.append("receipt IS NULL")
    if re.search("без mfa|без второго",cleaned):
        where.append("mfa = 'Нет отметки'")
    if "неуправля" in cleaned:
        where.append("managed = 0")
    count=bool(re.search("сколько|посчитай|количеств",cleaned))
    group=next((key for expr,key in [("по (филиал|отделен)","branch"),("по сотрудник","actor"),
             ("по получател","recipient"),("по (итог|статус|решени)","decision")] if re.search(expr,cleaned)),None)
    if count and not group and not re.search("операц|действи|событи|событ|выгруз|печат|без квит|нет квит|нет прав|по(дозрит|луч)|без разреш|просроч",cleaned):
        entity=next((name for pattern,name in [
            ("клиент","customers"),("счет","accounts"),("сотрудник","employees"),("отделени|филиал","branches"),
            ("документ","documents"),("квитанц","receipts"),("разрешени","entitlements"),("сеанс","sessions"),
            ("станц|компьютер|устройств","devices"),("запуск|программ|процесс","processes")] if re.search(pattern,cleaned)),None)
        if entity and all(condition.split()[0] in (*LOOKUP.values(),"branch") for condition in where):
            return "FROM "+entity+(" | WHERE "+" AND ".join(where) if where else "")+" | COUNT",True
    if not count and not group and re.search("^(а |только |еще )",cleaned) and parent and where:
        old=parent.get("script","")
        if old.endswith(" | COUNT") and old.startswith("FROM ") and "JOIN" not in old:
            count=True
            target=old.split()[1]
            if " | WHERE " in old:
                retained=[term for term in old.split(" | WHERE ")[1].split(" | ")[0].split(" AND ")
                          if not any(term.split()[0]==c.split()[0] for c in where)]
                where=retained+where
            return "FROM "+target+" | WHERE "+" AND ".join(where)+" | COUNT",True
    if re.search("этого сотруд|того же сотруд|его операц|ее операц|та же учет",cleaned) and q.focus and not re.search(r"\bu-\d+",cleaned):
        return None,True
    if not where and not count and not group:
        focus=q.focus or (parent or {}).get("selected")
        if focus and not re.search(r"все операции|весь журнал|последние операции",cleaned):
            where.append("event = "+intent.literal(focus))
    base="FROM access_path"+(" | WHERE "+" AND ".join(where) if where else "")
    if group:
        return base+" | GROUP BY "+group+" | ORDER BY count DESC | LIMIT 30",True
    if count:
        return base+" | COUNT",True
    return base+" | ORDER BY event DESC | LIMIT 30",True


def _hm(time):
    return time[11:16] if time else "—"


def explain(item):
    person=item.get("person") or item["actor"]
    grant=item["grant_id"]
    why={
        "expired": f"Срок {grant} истёк в {_hm(item['valid_until'])}.",
        "revoked": f"Разрешение {grant} отозвали {str(item['revoked_at'])[:10]}.",
        "outside": f"Разрешение {grant} не покрывает эту операцию.",
        "no_grant":"В журнале нет ссылки на разрешение.",
        "allowed":f"Указанное разрешение {grant} действовало на момент операции."
    }[item["decision"]]
    receipt=(f"Получение подтвердил «{item['recipient']}» ({item['receipt']})." if item["receipt"]
             else "Квитанции нет. Получение не подтверждено.")
    return (f"В {_hm(item['at'])} под учётной записью «{person}» на {item['node']} "
            f"выполнили операцию «{item['action']}» с документом {item['document']}. {why} {receipt}")


def answer(cat,q,parent,topic="recap",chosen=False):
    start=monotonic()
    trace,checks,versions=[],[],[]
    text=conversation.clean(q.text)
    def note(title,**kw):
        trace.append(dict(seq=len(trace)+1,at=now(),elapsed_ms=round((monotonic()-start)*1000,2),step=title,**kw))
    def probe(title,goal,script):
        value=language.run(cat,script)
        rows=value["rows"]
        note(title,goal=goal,script=script,rows=len(rows),ms=cat.stats[-1]["ms"])
        checks.append(dict(id=len(checks)+1,goal=goal,script=script,title=title,table=script.split()[1],
                           rows=rows,missing=[],truncated=value["truncated"],via="CaseScript"))
        return rows
    sorting=None
    if q.mode!="query" and sort_requested(q.text):
        if intent.FORBIDDEN.search(q.text):
            raise ValueError("Здесь доступны только чтение и проверка операций.")
        base=getattr(q,"base_script",None) or (parent or {}).get("script") or "FROM access_path | ORDER BY event DESC | LIMIT 30"
        script,sorting=order_script(cat,base,q.text)
        natural=True
        note("Применил сортировку ко всей выборке до разбиения на страницы",**sorting)
    else:
        script,natural=_plan(q,parent)
    if chosen:
        note("Определена тема уточнения",topic=topic,via=intent.MODEL)
    if script is None:
        row=probe("Сотрудник","Найти учётную запись выбранной операции",
                  "FROM access_log | WHERE event = "+intent.literal(q.focus))
        if not row:
            raise ValueError("Выбранная операция недоступна в этом профиле.")
        revised=q.model_copy(update={"text":re.sub("этого сотрудника|того же сотрудника|его операции|ее операции|та же учетная запись","",conversation.clean(q.text))+" "+row[0]["actor"],"focus":None})
        script,_=_plan(revised,parent)
        if not script:
            script="FROM access_path | WHERE actor = "+intent.literal(row[0]["actor"])+" | ORDER BY event DESC | LIMIT 30"
    result=language.run(cat,script,None if sorting else q.offset)
    table=re.match(r"^\s*FROM\s+([A-Za-z_0-9]+)",script,re.I)[1].lower()
    rows=result["rows"]
    note("Прочитаны данные",script=script,profile=cat.origin,offset=result["offset"],rows=len(rows),ms=cat.stats[-1]["ms"])
    if index:=name_index(cat,script):
        result["names"]=index
        note("Рассчитал позиции имён во всей выборке",names=len(index["items"]),total=index["total"])
    title=bank.title(table)
    tone="info"
    actions=[]
    selected=None
    summary=f"На этой странице {len(rows)} записей."
    if sorting:
        title=sorting["label"]
        summary="Порядок изменён для всей выборки. Условия отбора сохранены."
        result["sort"]=sorting
    elif not rows:
        title="Совпадений нет"
        summary="В доступных этому профилю данных подходящих записей нет. Проверьте номер или сбросьте фильтр."
    elif "count" in rows[0]:
        if len(rows[0])==1:
            title="Найдено записей — "+f"{rows[0]['count']:,}".replace(","," ")
            summary=f"Таблица «{bank.title(table)}». Подсчитаны все совпадения в выбранном профиле."
        else:
            summary="Число операций в каждой группе. Первой показана самая большая группа." if natural else "Показаны результаты группировки."
    elif table=="access_path" and set(cat.fields[table])<=rows[0].keys():
        item=rows[0]
        selected=item["event"]
        decision=item["decision"]
        title=REASONS[decision] if item["receipt"] else REASONS[decision]+" · Нет квитанции"
        tone="good" if decision=="allowed" and item["receipt"] else "warn"
        summary=explain(item)
        if not q.preview:
            actor=intent.literal(item["actor"])
            if decision!="allowed":
                permits=probe("Другие разрешения","Проверить, мог ли сотрудник выполнить это действие по другому разрешению.",
                    f"FROM entitlements | WHERE actor = {actor} | LIMIT 200")
                other=[p["grant_id"] for p in permits if p["grant_id"]!=item["grant_id"]
                       and all(p[k]==item[k] for k in ("branch","action","resource"))
                       and p["valid_from"]<=item["at"]<p["valid_until"]
                       and (not p["revoked_at"] or p["revoked_at"]>item["at"])]
                outcome=("По тем же условиям действовало "+", ".join(other)+". Какое право проверил сервис, в журнале не указано."
                         if other else "Других действующих разрешений с подходящими условиями не найдено.")
                versions.append(dict(title="У сотрудника было другое основание",reason=outcome,result="Возможно" if other else "Не подтверждено"))
                checks[-1]["outcome"]=outcome
                summary+=" "+outcome
                actions.append("Сверьте применённое правило в журнале сервиса доступа." if other else "Запросите основание операции у владельца документа.")
            if not item["receipt"]:
                similar=probe("Квитанции по документу","Возможно, квитанция относится к другой операции.",
                    "FROM receipts | WHERE document = "+intent.literal(item["document"])+" | LIMIT 20")
                outcome=("Есть квитанции по этому документу, но они не подтверждают выбранную операцию." if similar
                         else "По документу в этом профиле нет квитанций.")
                checks[-1]["outcome"]=outcome
                versions.append(dict(title="Документ получен",reason=outcome,result="Не установлено"))
                actions.append("Запросите журнал приёмника за время операции.")
            else:
                receipt=probe("Факт получения","Сверить получателя, документ и время с журналом приёмника.",
                    "FROM receipts | WHERE event = "+intent.literal(selected))
                checks[-1]["outcome"]=f"Квитанция {receipt[0]['receipt']} подтверждает получение."
                versions.append(dict(title="Документ получен",reason=checks[-1]["outcome"],result="Подтверждено"))
            if decision in ("expired","revoked","outside") or topic=="previous" or re.search("раньше|предыдущ|бывало|до этого|повтор", text):
                prev=probe("Сравнение с прошлой операцией","Найти предыдущий доступ того же сотрудника к этому документу.",
                    f"FROM access_path | WHERE actor = {actor} AND document = "+intent.literal(item["document"])+
                    " AND at < "+intent.literal(item["at"])+" | ORDER BY at DESC | LIMIT 1")
                old=prev[0] if prev else None
                outcome=(f"Ранее по тому же документу была операция {old['event']} ({old['at'][8:10]}.{old['at'][5:7]}, {_hm(old['at'])}). {REASONS[old['decision']]}."
                         if old else "Более ранних записей в этом срезе нет.")
                checks[-1]["outcome"]=outcome
                if topic=="previous" or re.search("раньше|предыдущ|бывало|до этого|повтор",text):
                    summary=outcome+" "+summary
                elif old:
                    summary+=" "+outcome
            if item["mfa"]!="Подтверждён" or not item["managed"] or topic=="login":
                probe("Контекст входа","Проверить сеанс при неполных данных о защите рабочего места.",
                      "FROM sessions | WHERE session = "+intent.literal(item["session"]))
                checks[-1]["outcome"]="Второй фактор — "+item["mfa"]+". Станция "+("управляемая." if item["managed"] else "вне управления.")
                summary+=" "+checks[-1]["outcome"]
                if item["mfa"]!="Подтверждён" or not item["managed"]:
                    tone="warn"
                    actions.append("Сверьте журнал входа и регистрацию устройства.")
            if not actions:
                actions.append("По проверенным условиям дополнительная проверка не требуется.")
            if re.search("что (мне )?делать|дальше|рекоменд",conversation.clean(q.text)):
                summary=actions[0]+" "+summary
            if natural and topic in ("who","process","pid"):
                probe("Программа в сеансе","Проверить запись о запуске на той же рабочей станции.",
                      "FROM processes | WHERE run_id = "+intent.literal(item["run_id"]))
                checks[-1]["outcome"]=f"{item['program']} · PID {item['pid']}"
                summary=f"В сеансе {item['session']} работала программа {item['program']} (PID {item['pid']}). "+summary+" Учётная запись сама по себе не доказывает личность оператора."
            if natural and topic=="file":
                probe("Сведения о документе","Определить тип документа и связанный счёт.",
                      "FROM documents | WHERE document = "+intent.literal(item["document"]))
                checks[-1]["outcome"]=f"{item['resource']} · {item['account']}"
                summary=f"{item['resource']}. Документ относится к счёту {item['account']}. "+summary
            if natural and topic=="network":
                summary="В снимке нет журнала сетевых соединений. Можно проверить адресата и квитанцию. "+summary
            if natural and topic=="unknown" and not re.search(r"операци|доступ|проверь|филиал|подозрит|прав|документ|сотрудник|[a-z]+-\d+",text):
                summary="Не удалось определить конкретную деталь вопроса. Вот что видно по "+selected+". "+summary
    note(title,checks=len(checks),alternatives=versions)
    return dict(**result,table=table,title=title,summary=summary,tone=tone,selected=selected,
                actions=actions,checks=checks,trace=trace,script=script,via=intent.MODEL+" + проверка фактов" if chosen else "Проверка фактов" if natural else "CaseScript",
                alternatives=versions,stats=cat.stats,proof=False,leads=[],plan=None)
