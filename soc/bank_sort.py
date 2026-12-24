"""Order the current bank result. A user's input never becomes a SQL fragment."""
import re
from . import language

COLUMNS = [
    (r"имен\w* клиент|фио клиент","alias","Имя клиента"),
    (r"\bим[яе]|\bимен|\bфио\b","person","Имя"),
    (r"количеств|числ[ау]|численн|частот","count","Количество"),
    (r"отделен|филиал|город","branch","Отделение"),
    (r"должност","role","Должность"),
    (r"сотрудник|работник|учетн|учётн","actor","Сотрудник"),
    (r"получател|адресат","recipient","Получатель"),
    (r"действи","action","Действие"),
    (r"квитанц","receipt","Квитанция"),
    (r"разрешен|статус|решени","decision","Разрешение"),
    (r"типу? документ","resource","Тип документа"),
    (r"документ","document","Документ"),
    (r"программ","program","Программа"),
    (r"клиент","client","Клиент"),
    (r"сеанс","session","Сеанс"),
    (r"станци|узл","node","Станция"),
    (r"остат[ок]|баланс","balance","Остаток"),
    (r"сч[её]т","account","Счёт"),
    (r"валют","currency","Валюта"),
    (r"сегмент","segment","Сегмент"),
    (r"врем|дат[аеыу]|хронолог|сначала (?:нов|стар|ран|позд)","at","Время"),
    (r"номер|операци|событи","event","Операция"),
]
TITLES={key:title for _,key,title in COLUMNS}
TITLES.update(value="Количество",day="День",hour="Час",session="Сеанс",pid="PID",grant_id="Разрешение",
              started_at="Начало",accepted_at="Получено",revoked_at="Отозвано",valid_from="Начало",
              valid_until="Окончание",managed="Под управлением",mfa="Второй фактор",platform="Система",
              region="Регион",run_id="Запуск",scope_id="Источник")
REVERSE=r"наоборот|обратн\w* поряд|обратн\w* сторон|разверни (?:список|порядок)"
ABC=r"алфавит|от [ая] до [ая]|[ая]\s*[-–—→]\s*[ая]"

def sort_requested(text):
    return not re.match(r"^\s*from\b",text,re.I) and bool(re.search(
        rf"сортир|сортиро|сортан|упорядоч|отсосртир|возрастан|убыван|{ABC}|{REVERSE}|"
        r"сначала (?:нов|стар|ран|позд)|\bsort by\b",text,re.I))


def choose(text,previous=None,descending=False,available=()):
    q=text.casefold().replace("ё","е")
    rev=bool(re.search(REVERSE,q))
    desc=bool(re.search(r"убыван|от я до а|я\s*[-–—→]\s*а|сначала (?:нов|позд)|\bdesc\b|от большего|от новых",q))
    asc=bool(re.search(r"возрастан|от а до я|а\s*[-–—→]\s*я|сначала (?:стар|ран)|\basc\b|от меньшего|от старых",q))
    if desc and asc:raise ValueError("Укажите одно направление сортировки.")
    # Prefer the requested sort key over object names in the subject of the question.
    explicit=re.search(r"(?:\bпо (?!алфавит|возрастан|убыван)|\bby )(.+)",q)
    clause=explicit[1] if explicit else q
    token=re.match(r"([a-z_][a-z_0-9]*(?:\.[a-z_][a-z_0-9]*)?)\b",clause)
    key=token[1] if token and (token[1] in available or token[1] in TITLES) else None
    if not key and (explicit or not re.search(ABC,q)):
        key=next((k for pattern,k,_ in COLUMNS if re.search(pattern,clause)),None)
    if key=="at" and available and key not in available:
        key=next((k for k in ("accepted_at","started_at","valid_from","day") if k in available),key)
    if key=="person" and "person" not in available and "alias" in available:key="alias"
    if key=="count" and "value" in available:key="value"
    if not key and re.search(ABC,q):
        key=next((k for k in ("person","alias","branch","program") if k in available),"person")
    if not key and not explicit and (desc or asc or rev):key=previous
    if not key:
        raise ValueError("По какому столбцу сортировать? Укажите его название или нажмите на заголовок.")
    if rev and not (desc or asc):desc=not descending
    return key,desc


def label(key,desc):
    name=key.split(".")[-1]
    return TITLES.get(name,name)+" · "+("по убыванию" if desc else "по возрастанию")


def order_script(cat,script,text):
    compiler=language._Compiler(cat,script)
    _,columns=compiler.compile()
    previous,direction=compiler.order or (None,"ASC")
    if previous and previous not in columns:previous=previous.split(".")[-1]
    key,desc=choose(text,previous,direction=="DESC",columns)
    if key not in columns:
        if key=="person" and cat.origin=="bank:branch":
            raise ValueError("Имена сотрудников недоступны в этом профиле. Можно сортировать по коду сотрудника.")
        raise ValueError("В списке нет столбца «"+TITLES.get(key,key)+"». Выберите заголовок видимого столбца.")
    # Only remove complete ORDER/LIMIT stages. Quoted pipes inside literals are data.
    end=len(script)
    for token in language.TOKEN.finditer(script):
        if token.group()=="|" and re.match(r"\s*(?:order|limit)\b",script[token.end():],re.I):
            end=token.start()
            break
    script=script[:end].rstrip()+" | ORDER BY "+key+(" DESC" if desc else " ASC")+" | LIMIT "+str(compiler.params["limit"])
    return script,dict(field=key,desc=desc,label=label(key,desc))


def name_index(cat,script):
    """Jump targets for a name-sorted table, computed from the same visible rows."""
    if not re.search(r"\|\s*order\s+by\s+person\b",script,re.I):return None
    compiler=language._Compiler(cat,script)
    _,columns=compiler.compile()
    if (compiler.aggregate or len(compiler.sources)!=1 or "person" not in columns
            or not compiler.order or not compiler.order[0].endswith(".person")):
        return None
    for token in language.TOKEN.finditer(script):
        if token.group()=="|" and re.match(r"\s*(?:select|order)\b",script[token.end():],re.I):
            base=script[:token.start()].rstrip()
            break
    else:return None
    grouped=base+" | GROUP BY person | ORDER BY person "+compiler.order[1]+" | LIMIT 200"
    if len(grouped)>4096:return None
    groups=language.run(cat,grouped)
    if groups["truncated"]:return None
    items=[]
    start=0
    for row in groups["rows"]:
        items.append(dict(person=row["person"],offset=start,count=row["count"]))
        start+=row["count"]
    return dict(items=items,total=start)


def table_script(cat,spec):
    """For drill-through, reproduce representable row filters in CaseScript."""
    table=spec["table"]
    if spec["metric"]!="rows" or spec["order"] not in cat.fields[table]:return ""
    terms=[]
    for f in spec["filters"]:
        key,op,val=f["field"],f["op"],f.get("value")
        if key=="has_receipt" and op=="=":
            terms.append("receipt IS "+("NOT " if val else "")+"NULL")
            continue
        if key not in cat.fields[table]:return ""
        if op in ("is null","is not null"):
            terms.append(key+" "+op.upper())
        else:
            if isinstance(val,str):val="'"+val.replace("'","''")+"'"
            elif type(val) not in (float,int) or "e" in str(val).lower():return ""
            terms.append(f"{key} {op.upper()} {val}")
    return ("FROM "+table+(" | WHERE "+" AND ".join(terms) if terms else "")+
            " | ORDER BY "+spec["order"]+(" DESC" if spec["desc"] else " ASC")+" | LIMIT 30")
