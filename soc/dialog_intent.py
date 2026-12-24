"""Resolve explicit objects, elliptical follow-ups and common bank questions."""
from copy import deepcopy
import re
from . import bank,bank_agent,bank_sort

LABELS={"actor":"Сотрудник","person":"Имя","branch":"Отделение","event":"Операция","account":"Счёт",
        "recipient":"Получатель","session":"Сеанс","decision":"Разрешение","grant_id":"Допуск",
        "action":"Действие","mfa":"Второй фактор","managed":"Управление станцией","client":"Клиент",
        "document":"Документ","has_problem":"Отклонения","has_receipt":"Квитанция","program":"Программа",
        "role":"Должность","run_id":"Запуск","node":"Станция","currency":"Валюта","resource":"Тип документа",
        "day":"День","hour":"Час","at":"Время","receipt":"Квитанция","segment":"Сегмент",
        "target_branch":"Отделение получателя","from_account":"Со счёта","to_account":"На счёт","kind":"Событие","denial":"Тип отказа","amount":"Сумма","balance":"Остаток","platform":"Система","pid":"PID","alias":"Имя клиента"}
DECISIONS={"allowed":"право действовало","expired":"срок истёк","revoked":"право отозвано",
           "no_grant":"нет ссылки на право","outside":"вне условий"}
BRANCH_FORMS=("алмат|алма-ат","астан","караганд","атырау","павлодар","шымкент|чимкент","актау",
              "тараз","семе[йея]","костана","актобе","уральск")
GROUPS=[("отделени|филиал|город","branch"),("сотрудник|пользовател|работник|оператор","actor"),
        ("дням|датам|суткам|день|дату|дни","day"),("час","hour"),("получател|адресат","recipient"),
        ("тип.?.? документ|вид.?.? документ","resource"),("документ|выписк","document"),
        ("статус|решени|разрешени|итог","decision"),("програм|прилож","program"),("действи","action"),
        ("станци|устройств|узл","node"),("клиент","client"),("сеанс","session"),("валют","currency"),
        ("должност","role"),("сегмент","segment")]
OBJECTS=[("операц|выгруз|отправ|доступ|действи|распечат|инцидент|журнал|событи","access_path"),
         ("клиент","customers"),("счет|остатк|баланс","accounts"),("сотрудник|работник|персонал","employees"),
         ("отделен|филиал","branches"),("документ|выписк","documents"),("квитанц","receipts"),
         ("разрешени|прав[ао]","entitlements"),("сеанс|сесси","sessions"),
         ("станци|компьютер|устройств","devices"),("запуск|процесс","processes")]
DEFAULT="access_path"


def clean(text):
    # A merged auxiliary verb is common on phone keyboards.
    text=re.sub(r"(транзакци[яиюй]|квитанци[яиюй]|операци[яиюй]|перевод)(был[аои]?|сегодня|вчера)\b",r"\1 \2",text,flags=re.I)
    text=re.sub(r"\bтран[сз]акц", "транзакц",text,flags=re.I)
    for typo,word in ((r"\bпоследнию\b","последнюю"),(r"\bпоследния\b","последняя"),
                      (r"\bсколко\b","сколько"),(r"\bоперц","операц")):
        text=re.sub(typo,word,text,flags=re.I)
    return re.sub(r"\s+"," ",text.lower().replace("ё","е").replace("‑","-").replace("–","-")).strip(" ?!.,\n")


def eq(k,v,op="="):
    return dict(field=k,op=op,value=v)


def find_ids(q):
    results={}
    for p,n in re.findall(r"\b(WS|[UEGPDRACS])\s*-\s*(\d{1,6})\b",q.upper()):
        size={"U":4,"G":4,"WS":4,"P":5,"S":5}.get(p,6)
        results[bank_agent.KEYS[p]]=f"{p}-{n.zfill(size)}"
    return results


def describe(spec):
    tags=[]
    for f in spec.get("filters",[]):
        k,v=f["field"],f.get("value")
        s=str(v)
        if k=="kind":
            s={"transfer":"Переводы","login":"Входы","logout":"Выходы","denied":"Отказы"}.get(v,s)
        elif k=="denial":
            s="при входе" if v=="login" else "при переводе"
        elif k=="has_receipt":
            s="с квитанцией" if v else "без квитанции"
        elif k=="has_problem":
            s="с отклонениями" if v else "без отклонений"
        elif k=="decision":
            s="вне указанного права" if f["op"]=="!=" and v=="allowed" else DECISIONS.get(s,s)
        elif k=="managed":
            s="управляемые станции" if v else "вне управления"
        elif k=="mfa":
            s="MFA · "+s
        elif k not in ("branch","actor","client","event","account","document","node","recipient","action","currency"):
            s=LABELS.get(k,k)+" "+f["op"]+" "+s
        tags.append(s)
    return tags


def branch_names(q):
    matches=[(m.start(),b) for pattern,b in zip(BRANCH_FORMS,bank.BRANCHES)
             if (m:=re.search(r"\b(?:"+pattern+")",q))]
    return [b for _,b in sorted(matches)]


def employee_name(q):
    """Resolve inflected names against the synthetic roster, never to an ID by guess."""
    words=q.split()
    def forms(name):
        n=clean(name)
        if n.endswith("а"):
            return {n,n[:-1]+"ы",n[:-1]+"у",n[:-1]+"ой"}
        if n.endswith("я"):
            return {n,n[:-1]+"и",n[:-1]+"ю",n[:-1]+"ей"}
        return {n}
    first={form:n for n in bank.FIRST for form in forms(n)}
    last={form:n for n in bank.LAST for form in forms(n)}
    for a,b in zip(words,words[1:]):
        if a in first and b in last:
            return first[a]+" "+last[b]
        if b in first and a in last:
            return first[b]+" "+last[a]
    return next((last[w] for w in words if w in last and len(w)>2),"")


def problem_filters(q):
    result=[]
    if re.search("нет квитан|без (?:подтвержд|квитан|чека|отметки о приеме)|не подтвержден|не получ|не пришл|пропал.?.? квитан|отсутству.?.? квитан|не хватает квитан",q):
        result.append(eq("has_receipt",0))
    elif re.search("с квитан|есть квитан|получение подтверждено|подтвержденн.?.? получ",q):
        result.append(eq("has_receipt",1))
    if re.search("не имели действующ|без действующ|не было действующ",q):
        result.append(eq("decision","allowed","!="))
        return result
    for pattern,decision in [
        ("просроч|истек|истеч|после срока|после окончани|закончился срок|вышел срок","expired"),
        ("отозв|отзыва|отзывом","revoked"),("без прав|без разреш|нет ссылк|без ссылк|нет разреш|без основания","no_grant"),
        ("вне услов|вне разреш|вне прав|за рамк|за предел\\w* (?:прав|разрешен)","outside"),("по правилам|разрешенн|действующ\\w* (?:прав|разрешен|допуск)|действовал","allowed")]:
        if re.search(pattern,q):
            result.append(eq("decision",decision))
            break
    else:
        if re.search("наруш|не было прав|недействител",q):
            result.append(eq("decision","allowed","!="))
        elif re.search(r"аномал|отклонен|рискован|странн|проблемн|подозрит|сомнительн|не так|что проверить",q) and not result:
            result.append(eq("has_problem",1))
    if re.search("без (mfa|второго|двухфактор)|нет отметки mfa|не прошли mfa",q):
        result.append(eq("mfa","Нет отметки"))
    if re.search("неуправля|вне управлен",q):
        result.append(eq("managed",0))
    return result


def typed_spec(table,filters=(),group=(),metric="count",field="",limit=12,offset=0,desc=True):
    return dict(table=table,filters=list(filters),group=list(group),metric=metric,field=field,
                order=("event" if table in (DEFAULT,"access_log") else "") if metric=="rows" else "value",
                desc=desc,limit=limit,offset=offset)


def resolve(text,state,focus=None):
    q=clean(text)
    match=lambda pattern: re.search(pattern,q)
    if match(r"\b(заблокируй|удали|останови|отключи|выполни команду|подтверди отзыв|измени права|отзови|выдай доступ|разреши доступ|drop|delete|insert|update|alter|exec|pragma)\b"):
        return dict(kind="deny")
    if match("первый вопрос|что я спросил (?:в |про )?сначала|с чего (мы )?начали"):
        return dict(kind="first")
    if match("о чем (?:мы|я)|что мы (?:узнали|обсудили|выяснили|проверили)|что я спрашивал|подведи итог|резюме разговора|напомни контекст|что ты помнишь"):
        return dict(kind="recall")
    if match("^(здравствуй(?:те)?|привет|здаров|добрый (день|вечер)|хай|салют|здорова)(?:[,! ]+как дела)?$|что (?:ты )?(?:умеешь|можешь)|чем (?:ты )?можешь|как (?:здесь |тут )?работать|^помощь$"):
        return dict(kind="help")
    if match("^(?:большое )?спасибо|^благодарю|^понял[а]?$"):
        return dict(kind="thanks")
    if match("^(сбрось|забудь|очисти) (все|фильтры|контекст|выборку|предыдущее)"):
        return dict(kind="reset")
    ids=find_ids(q)
    if len(re.findall(r"\b(?:ws|[uegpdracs])-\d+\b",q))>len(ids) or re.search(r"\d+ и \d+ декабр|kzt и usd|usd и kzt",q):
        return dict(kind="clarify",message="Вижу несколько значений одного поля. Уточните одно значение или попросите разбивку по этому полю, чтобы я не потерял часть условий.")
    if (match(r"\b(?:d84[1-4]|g7|b9|c8|q2|r1[6-9])\b|пересмотр решений|отзыв задним числом") or
        (state.get("revision") and not ids and not match("по банку|отделени|филиал|сотрудник|клиент|операци[йия]") and not focus)):
        return dict(kind="revision")
    if match("баланс|остат[ко]|остатк|имя клиента|имена клиент|фио клиент") and state.get("profile")!="bank:review":
        return dict(kind="restricted",what="Имена клиентов и остатки по счетам")
    if match("имя сотрудник|фио|как зовут|имена сотрудник") and state.get("profile")=="bank:branch":
        return dict(kind="restricted",what="Имена сотрудников")
    if match(r"^(?:можно )?(?:еще |а )?(?:короче|проще|проще говоря|попроще|попросту|простыми словами|в двух словах|одним предложением|сократи|объясни проще|объясни простыми словами)$") and state.get("last_answer") and not focus:
        return dict(kind="brief")
    old=state.get("spec") or {}
    chronology=match(r"\b(?:последн\w+|перв\w+|(?:сам\w+ )?(?:свеж\w+|новейш\w+|ранн\w+)|недавн\w+)\b")
    singular=bool(chronology and match(r"\b(?:последн(?:яя|юю|ий|ее|его|ей|ему)|перв(?:ая|ую|ый|ое|ого)|(?:ранн|свеж)(?:яя|юю|ая|ую|ий|ее))\b"))
    if match("транзакц"):
        q=q.replace("транзакц","операц")
    if match("баланс|остат"):
        q=re.sub(r"сам\w+ (?:больш\w+|высок\w+)|наибольш\w+","максимальный",q)
        q=re.sub(r"сам\w+ (?:мал\w+|низк\w+)|наименьш\w+","минимальный",q)
    if bank_sort.sort_requested(q):
        # Keep the entire previous plan, including a grouped or filtered result.
        spec=deepcopy(old) if old else typed_spec(DEFAULT,metric="rows")
        if not old:
            subject=re.split(r"\bпо\b",q)[0]
            spec["table"]=next((t for pattern,t in OBJECTS if re.search(pattern,subject)),DEFAULT)
            spec["filters"]=problem_filters(q)
            if len(branch_names(q))==1:spec["filters"].append(eq("branch",branch_names(q)[0]))
            if spec["filters"] and any(f["field"] in ("has_receipt","decision","has_problem") for f in spec["filters"]):
                spec["table"]=DEFAULT
        if not spec["group"] and spec["metric"]!="rows":
            spec.update(metric="rows",field="",order="event" if spec["table"]==DEFAULT else "")
        return dict(kind="measure",spec=spec,sort=True)
    person=employee_name(q)
    if person and state.get("profile")=="bank:branch":
        return dict(kind="restricted",what="Имена сотрудников")
    selected=focus or state.get("event")
    items=state.get("sample",[])
    if match("вернись к (?:самому )?перв|повтори перв"):
        return dict(kind="reuse")
    if match("^(?:а |и )?(?:дальше|следующие|еще|покажи еще|следующая страница)(?: \\d+)?$") and old:
        if not state.get("truncated"):
            return dict(kind="clarify",message="Это конец выборки. Могу изменить фильтры или разобрать отдельную запись.")
        plan=deepcopy(old)
        plan["offset"]=plan.get("offset",0)+plan["limit"]
        return dict(kind="measure",spec=plan)
    ordinal=next((i for i,p in enumerate(["перв","втор","треть","четверт","пят"]) if match(
        r"\b"+p+r"(?:ую|ю|ую|ое|ого|ой|ий|ый|ая|юю|ым|ому|ей|ых|ем)\b")),None)
    drill=False
    if ordinal is not None and ordinal<len(items) and not match(r"перв\w* (?:квитанц|сеанс|сесси)|сам\w+ перв") and not match(r"\d+\s+(?:строк|операц)|\b(?:второго фактора|первых \d+)") and not ids:
        item=items[ordinal]
        if item.get("event"):
            ids["event"]=item["event"]
        elif old.get("group"):
            drill=True
            for col in old["group"]:
                if col in item:
                    ids[col]=item[col]
    if "event" in ids:
        selected=ids["event"]
    scope=state.get("object") or {}
    if selected and match(r"этого сотруд|того же сотруд|у него|у нее|этой учетн|его операц|ее операц|тот же сотруд|он еще|она еще"):
        if scope.get("actor") and selected==state.get("event"):
            ids.setdefault("actor",scope["actor"])
        else:
            return dict(kind="resolve_actor",event=selected)
    if selected and not match("кто получил|кому|куда") and match("этому документ|того же документ|этот документ|этой выписк") and scope.get("document") and not focus:
        ids.setdefault("document",scope["document"])
    explain=match(r"об[ъь]?яс|пояс|почему|расскаж|происход|произош|что (?:это|дальше|делать|тут|здесь)|разбер|разобра|кем|куда|когда|опасн|что с |кто|не понимаю|основан|раньше|до этого|как проверить|как так|докаж|провер[ья]|вывод|получил|сделал|давай|попросту|доступ был|гипотез|версии|да$|сравни с прошл")
    count=match(r"сколько|количеств|посчита|подсчита|число|какая доля|процент|доля|часто")
    branches=branch_names(q)
    if state.get("profile")=="bank:branch" and any(b!="Алматы" for b in branches):
        return dict(kind="restricted",what="Операции других отделений")
    if not ids and len(branches)<=1 and match(
            r"(?:какие операции|что) (?:стоит |нужно |лучше )?(?:проверить|разобрать) (?:в первую очередь|сначала)"):
        return dict(kind="overview",branch=branches[0] if branches else None)
    pending=state.get("pending_employee")
    if pending and not person and (len(branches)==1 or "actor" in ids) and not match("операц|счет|клиент|выгру|отправ|документ|отклон|печат"):
        plan=deepcopy(pending)
        chosen={**ids}
        if branches:chosen["branch"]=branches[0]
        plan["spec"]["filters"]=[f for f in plan["spec"]["filters"] if f["field"] not in chosen]+[eq(k,v) for k,v in chosen.items()]
        return plan
    if selected and (ids.get("event") or (not ids and not count and not branches and
         (explain and not chronology and not match("по (?:всем|банку|отделени|филиал)|где больше|покажи операции|какие операции")))):
        return dict(kind="inspect",event=selected)
    if match(r"что такое|что значит|что означает|объясни термин|что за (?:банк|систем|сервис)|как работает|чем отличается|зачем нуж"):
        return dict(kind="general")
    if not selected and not old and (match(r"что (?:здесь |тут )?происходит|в целом|обзор|ничего не понимаю|дай сводку|ситуаци[яю] в банк|что у нас|что с банком|начать") or q in ("объясни","обьясни","что случилось","разберись")):
        return dict(kind="overview")
    if old and match("^(почему|об[ъь]?ясни|что это значит|какие гипотезы|что делать дальше|что это за цифры|как ты это посчитал|поясни)") and not ids and not branches:
        return dict(kind="explain")
    filters=problem_filters(q)
    if match("клиент|сегмент") or old.get("table")=="customers":
        if match(r"\bбизнес\w*\b") and match(r"\bчастн\w*\b"):
            return dict(kind="clarify",message="Выберите один сегмент клиентов или попросите разбивку по сегментам.")
        if match(r"\bбизнес\w*\b"):
            filters.append(eq("segment","Бизнес"))
        elif match(r"\bчастн\w*\b"):
            filters.append(eq("segment","Частный"))
    if match("печат"):
        filters.append(eq("action","Печать"))
    elif match("выгру[зж]") and not match("выгрузк. данных в целом"):
        filters.append(eq("action","Выгрузка"))
    for name,word in [("Архив","архив"),("Шлюз документов","шлюз"),("Отдел отчётности","отдел отчетност")]:
        if match(word):
            filters.append(eq("recipient",name))
    for name,word in [("Выписка","выпис[ок]"),("Кредитное досье","кредитн.?.? досье"),("Договор","договор"),("Платёжное поручение","платежн.?.? поруч")]:
        if match(word):
            filters.append(eq("resource",name))
    if m:=match(r"\b(kzt|usd|тенге|доллар\w*)\b"):
        filters.append(eq("currency","KZT" if m[1] in ("kzt","тенге") else "USD"))
    if m:=match(r"\b(2026-\d\d-\d\d|\d\d?\.\d\d(?:\.2026)?|\d\d? декабря)\b"):
        d=m[1]
        d=d if "-" in d else "2026-"+(d.split(".")[1] if "." in d else "12")+"-"+re.split(r"[. ]",d)[0].zfill(2)
        filters.append(eq("day",d))
    if match(r"\b(?:вчера|сегодня|недел\w*|месяц\w*|последние \d+ (?:час|дн)|после \d|до \d)"):
        return None
    group=[]
    for pattern,key in GROUPS:
        if match(r"\b(?:по (?:(?:кажд\w+|всем|всем этим) )?|в каждом |для кажд\w+ |сгруппируй по |разбей по |топ[- ]?\d* |в каких (?:\d+ )?|какие (?:\d+ )?|какая |какой |каком )(?:"+pattern+")"):
            if key=="decision" and "без разреш" in q:continue
            if key not in group:group.append(key)
    if match("где (?:больше|чаще|меньше|сам)|рейтинг (?:отделен|филиал)"):
        group=["branch"]
    if match("кто (?:больше|чаще)|топ[- ]?\\d* сотруд"):
        group=["actor"]
    if match("динамик|по дням|день за днем"):group=["day"]
    if match("по часам"):group=["hour"]
    empty_branches=bool(match(r"город|отделени|филиал") and match(
        r"(?:нет|не было|не найдено|нет ни одной|не было ни одной|без) (?:ни одной )?(?:операц|выгру[зж]|печат|отправ|событи|отклонени)"))
    if empty_branches:
        group=["branch"]
    if len(group)>2:
        return None
    rows=bool(chronology or match(r"покажи|перечисли|список|приведи|выведи|последни|примеры|найди|дай (?:мне )?\d+|какие операци|конкретн|открой|разбери перв"))
    follow=bool(old and (match(r"^(а |и |из них|теперь|только|затем|тех же|среди них|покажи их|там|сравни|по |разбей|сгрупп|покажи перв|покажи послед|еще |подробнее|в разрезе|дальше|сколько из|остал|покажи эти|покажи примеры|покажи конкрет|разбери перв|в процентах)") or match("таких|среди них|из них|доля этих|у этих") or ordinal is not None or
        ((branches or filters or group) and not match("клиент|документ|операци|выгруз|счет|сотрудник|сеанс|компьютер|пропуск|разрешени[яй]|квитанци[ий] получ"))))
    whole=bool(old and match("^(?:а |и |теперь )?(?:по всему банку|во всем банке|в целом по банку)$"))
    if whole or (old and match("какой (это )?процент|доля таких|доля от|сколько это в процентах")):follow=True
    if match("^где больше|^где чаще|^какая программа|весь банк|заново|сначала все|теперь по банку|другая тема|новый вопрос"):

        follow=False
    if not (count or branches or group or filters or ids or rows or follow or match("сумм|средн|миним|максим|топ|в процентах")):
        return None
    if match("сравни|сопостав") and not branches:
        return None
    if match("почему|гипотез|аномал|странн|что не так|подозрит|расслед|рискован|найди проблему|отклонени") and not (count or rows or group or ids):
        return dict(kind="overview",branch=branches[0] if branches else None)
    if not (count or group or branches or filters or ids or follow or match("сумм|средн|баланс") or
            (rows and any(match(pattern) for pattern,_ in OBJECTS))):
        return None
    if match("только их|покажи их|покажи эти|покажи перв|разбери перв|из них|этих") and old:
        follow=True
    fixed={**ids}
    if ordinal is not None and "branch" in ids and not branches:
        branches=[ids["branch"]]
    if len(branches)==1:
        fixed["branch"]=branches[0]
    if len(branches)>2:
        return None
    explicit=None
    subject=re.split(r"\b(?:по|в|для|из них|за|среди|у)\b",re.sub(r"\b(?:у нас|у вас|у банка|в банке|всего|на данный момент)\b","",q))[0]
    for pattern,table in OBJECTS:
        if re.search(pattern,subject):
            explicit=table
            break
    operational=bool(match(r"операц|действи|событи|выгру[зж]|печат|отправ|выдава|выдали|получил|вход.?.? без|передач") or any(f["field"] in ("has_problem","has_receipt","decision","recipient","mfa","day") for f in filters))
    subject_table=explicit
    if operational:
        explicit=DEFAULT
    if not explicit and any(f["field"]=="segment" for f in filters):
        explicit="customers"
    if follow and old and (drill or not explicit or match("из них|только|у них|в этом|теперь по") or group):
        explicit=old["table"]
    if explicit is None and not follow and not fixed and not group and not filters and not branches:
        return None
    table=explicit or (old.get("table") if follow else None) or DEFAULT
    if group and not follow and (re.search("топ|чаще|больше|меньше",q) or table=="branches"):
        table=DEFAULT
    distinct_field=None
    references={"employees":"actor","customers":"client","accounts":"account","sessions":"session","documents":"document","devices":"node"}
    if (follow and old.get("metric")=="distinct" and subject_table in references) or (
            operational and (match("из них") and old.get("table") in references or subject_table in references and count)):
        table=DEFAULT
        distinct_field=references.get(subject_table) or references.get(old.get("table"))
    elif match("сеанс|сесси") and match("mfa|второго фактора") and not match("операц"):
        table="sessions"
    if table=="employees" and "actor" in fixed and match("операц|его|ее|этого"):table=DEFAULT
    if re.search("сумм|средн|миним|максим|общий",q) and match("баланс|остат"):
        table="accounts"
    if follow and (old.get("table")==table or distinct_field):
        inherited={f["field"]:f for f in old.get("filters",[]) if f["field"]!="event"}
        if len(branches)>1 or "branch" in group:inherited.pop("branch",None)
        if filters and any(f["field"] in ("has_receipt","decision") for f in filters):
            inherited.pop("has_problem",None)
    else:inherited={}
    if whole or (match("все отделени|всем отделени|все филиал|всем филиал|убери фильтр по (город|отделен)")):
        inherited.pop("branch",None)
    if "actor" in ids and match("этого сотруд|него|нее|этой учетн"):
        inherited.pop("document",None)
    merged={**inherited,**{k:eq(k,v) for k,v in fixed.items()},**{f["field"]:f for f in filters}}
    if match("разбери перв") and not items:
        return None
    field=""
    metric="count" if count or group or len(branches)>1 else "rows" if rows or ids else old.get("metric","count") if follow else "count"
    if match("уникаль|различн|разных|сколько (?:было )?(?:сотрудник|клиент|документ).*(?:сделал|соверш|провел|операци|отправ)") and table==DEFAULT:
        field=next((key for pattern,key in GROUPS if re.search(pattern,subject) and key not in group),"")
        if field:metric="distinct"
    if table=="accounts" and match("сумм|средн|миним|максим|общий (?:баланс|остаток)"):
        field="balance"
        metric="avg" if match("средн") else "max" if match("максим") else "min" if match("миним") else "sum"
        if "currency" not in merged and "currency" not in group:group.append("currency")
    if distinct_field:
        metric,field="distinct",distinct_field
    if table==DEFAULT and match(r"сколько (?:разных |уникальных |календарных )?(?:дней|суток)|число дней|количество дней"):
        metric,field="distinct","day"
    if follow and old.get("metric") in ("distinct","avg","sum","max","min") and (not rows or group) and not field and table==old.get("table"):
        field=old.get("field")
        metric=old["metric"]
    limit_match=match(r"(?:топ[- ]?|в каких |какие |покажи |выведи |последн\w+ |перв\w+ |дай )(\d{1,3})\b")
    if limit_match and int(limit_match[1])>100:
        return dict(kind="clarify",message="За один раз могу показать до 100 строк. Укажите размер страницы или попросите подсчитать все совпадения.")
    spec=typed_spec(table,merged.values(),group,metric,field,limit=int(limit_match[1]) if limit_match else 12,
                    desc=not bool(match(r"меньше всего|возрастан|сам\w* ранн|с начала журнала")))
    if metric in ("sum","avg","max","min") and not field:return None
    if metric=="rows" and chronology:
        key={DEFAULT:"at","access_log":"at","receipts":"accepted_at","sessions":"started_at","entitlements":"valid_from"}.get(table)
        if key:spec["order"]=key
        if singular and not limit_match:spec["limit"]=1
        if match("перв|ранн"):spec["desc"]=False
    if group in (["day"],["hour"]) and not match("топ|больше|меньше"):
        spec.update(order=group[0],desc=False,limit=31 if not limit_match else spec["limit"])
    if len(branches)==1 and match("сравни|сопостав|против|отлича|в сравнении") and old:
        other=next((f["value"] for f in old.get("filters",[]) if f["field"]=="branch"),None)
        if other and other!=branches[0]:branches.insert(0,other)
    if len(branches)==2:
        if person:
            return dict(kind="clarify",message="Для сравнения выберите сотрудника по его номеру U-XXXX.")
        spec["filters"]=[f for f in spec["filters"] if f["field"]!="branch"]
        return dict(kind="compare",spec=spec,branches=branches)
    return dict(kind="measure",spec=spec,ratio=bool(match("дол[яию]|процент|какая часть|часто")),follow=follow,
                person=person,empty_branches=empty_branches,drill=drill)
