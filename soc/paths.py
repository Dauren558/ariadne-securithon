"""CaseScript FOLLOW: explicit, bounded links from each row of the initial selection."""
import re
from time import monotonic

from . import language
from .intent import literal
from .discovery import finding


def follow(cat, question):
    start=monotonic()
    tables=language.schema(cat)
    root,*tail=re.split(r"\n\s*(?=FOLLOW\b)",question,flags=re.I)
    if not re.match(r"^FROM\b",root,re.I) or not 1<=len(tail)<=6:
        raise ValueError("После FROM укажите от 1 до 6 переходов FOLLOW.")
    directives=[]
    name=r"([a-z][a-z0-9_]*)"
    for instruction in tail:
        m=re.fullmatch(r"FOLLOW\s+"+name+r"\s*->\s*"+name+r"\."+name+
            r"(?:\s+IF\s+"+name+r"\s+(IS NULL|IS NOT NULL|=|!=)(?:\s+'((?:[^']|'')*)')?)?",instruction.strip(),re.I)
        if not m:
            raise ValueError("Ожидается FOLLOW поле -> таблица.поле IF поле = 'значение'. Условие можно опустить.")
        key,dst,col,field,op=[s.lower() if s else s for s in m.groups()[:5]]
        val=m[6]
        if (op in ("=","!=")) != (val is not None):
            raise ValueError("Для сравнения нужен текст в одинарных кавычках. Для IS NULL значение не указывается.")
        if col not in tables.get(dst,[]):
            raise ValueError("Не найдена цель перехода "+dst+"."+col+".")
        directives.append((key,dst,col,field,op,val.replace("''","'") if val is not None else None))
    result=language.run(cat,root)
    columns=result["columns"]
    if len(cat.alerts)>1 and "scope_id" not in columns:
        raise ValueError("Оставьте scope_id в исходной выборке, чтобы не смешивать дела.")
    if any(key not in columns or field and field not in columns for key,_,_,field,_,_ in directives):
        raise ValueError("Поле для FOLLOW или IF отсутствует в исходной выборке.")
    if "GROUP BY" in root.upper() or re.search(r"\|\s*COUNT\b",root,re.I):
        raise ValueError("Для FOLLOW нужны отдельные записи до группировки.")
    cache={}
    checks=[]
    paths=[]
    gaps=[]
    hits=0
    for index,row in enumerate(result["rows"],1):
        for key,dst,col,field,op,val in directives:
            if op:
                test=row[field]
                if op in ("is null","is not null"):
                    if (test is None)!=(op=="is null"):
                        continue
                elif test is None:
                    gaps.append(f"Строка {index} · значение {field} неизвестно.")
                    continue
                elif (str(test)==val)!=(op=="="):
                    continue
            if row[key] is None or not str(row[key]).strip():
                gaps.append(f"Строка {index} · отсутствует ключ {key}.")
                continue
            query=f"FROM {dst} | WHERE {col} = "+literal(row[key])
            if len(cat.alerts)>1:
                if row["scope_id"] not in cat.alerts:
                    raise ValueError("Нельзя определить исходное дело.")
                query+=" AND scope_id = "+literal(row["scope_id"])
            if query not in cache:
                if len(cache)>=16 or monotonic()-start>12:
                    raise ValueError("План слишком широк. Ограничьте исходные строки через WHERE или LIMIT.")
                step=language.run(cat,query+" | LIMIT 10")
                n=len(checks)+1
                option=dict(id=n,table=dst,field=col,title=f"{key} → {dst}.{col}",
                            script=query+" | LIMIT 10",goal="Перейти по ключу из исходной строки.")
                checks.append(dict(**option,via="CaseScript",rows=step["rows"],missing=step["missing"],
                                   truncated=step["truncated"],outcome=finding(cat,option,step),
                                   sql=step["sql"],params=step["params"]))
                cache[query]=n
            n=cache[query]
            step=checks[n-1]
            if not step["rows"] or step["missing"]:
                gaps.append(f"Строка {index} · нет полного ответа {dst} по ключу {key}.")
            else:
                hits+=1
            paths.append(dict(row=index,check=n))
    return result,checks,paths,gaps,hits
