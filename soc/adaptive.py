"""Investigate an immutable table snapshot by testing inferred links in CaseScript."""
import asyncio
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
import re
from time import perf_counter

from . import inference, intent, language
from .advisor import MODEL
from .domain import now


MAX_CHECKS = 8
MAX_SECONDS = 25
_TIME_PAIRS = (
    ("sent_at","accepted_at"), ("sent_at","received_at"), ("sent_at","delivered_at"),
    ("shipped_at","delivered_at"), ("dispatched_at","received_at"),
    ("started_at","finished_at"), ("started_at","ended_at"), ("opened_at","closed_at"),
    ("created_at","completed_at"), ("requested_at","responded_at"), ("valid_from","valid_until"),
    ("start_time","end_time"), ("send_time","receive_time"), ("request_time","response_time"),
)
_INTEREST = {"missing":r"пропуск|без пар|не хват|потер|разрыв|отсутств|missing",
             "repeat":r"повтор|дубл|дублик|duplicate", "clock":r"врем|раньше|позже|хронол|порядок|time",
             "alternative":r"альтернатив|неоднознач|друг\w* ключ|ключи|alternative"}
_NAMES = {"missing":"Есть записи без пары", "repeat":"Ключ встречается повторно",
          "clock":"Время событий противоречит их порядку", "alternative":"Другой ключ меняет число пропусков",
          "sample":"У непарной записи есть заполненный ключ", "detail":"Один ключ относится к нескольким строкам"}
_GOALS = {"missing":"Посчитать строки без соответствия при выбранной связи.",
          "sample":"Отличить незаполненный ключ от отсутствия записи в соседней таблице.",
          "repeat":"Проверить, можно ли выбрать одну запись по этому ключу.",
          "detail":"Сопоставить сами строки с повторяющимся значением.",
          "alternative":"Сравнить число строк без пары при смене поля.",
          "clock":"Сравнить моменты событий с учётом часовых поясов."}


@dataclass(frozen=True)
class _Probe:
    kind: str
    table: str
    field: str
    script: str
    weight: int
    other: str = ""
    key: str = ""
    edge: dict | None = None
    previous: int | None = None
    clock: tuple = ()

    def option(self, number):
        label = f"{self.table}.{self.field}"
        if self.other:
            label += f" → {self.other}.{self.key}"
        return dict(id=number, title=f"{_NAMES[self.kind]} · {label}", table=self.table,
                    field=self.field, goal=_GOALS[self.kind], script=self.script)


def _join(a,x,b,y):
    return f"FROM {a} | LEFT JOIN {b} ON {a}.{x} = {b}.{y}"


def _gap(a,x,b,y):
    return _join(a,x,b,y) + f" | WHERE {b}.{y} IS NULL"


def _repeat(a,x,weight):
    return _Probe("repeat",a,x,f"FROM {a} | WHERE {x} IS NOT NULL | GROUP BY {x} | ORDER BY count DESC | LIMIT 5",weight)


def _instant_order(start,end):
    """None is different from a checked, chronologically consistent pair."""
    try:
        a,b = datetime.fromisoformat(start),datetime.fromisoformat(end)
    except (TypeError,ValueError):
        return None
    return b<a if a.tzinfo is not None and b.tzinfo is not None else None


def _time_probes(data,columns,links):
    # Only compare semantically ordered fields. Similar timestamp values are never a key.
    for a in sorted(data):
        for x,y in _TIME_PAIRS:
            if {x,y} <= columns[a]:
                bad = next((r for r in data[a] if _instant_order(r.get(x),r.get(y))),None)
                where = ""
                if bad:
                    try:
                        where = f" | WHERE {x} = {intent.literal(bad[x])} AND {y} = {intent.literal(bad[y])}"
                    except ValueError:
                        pass
                key = next((k for k in sorted(columns[a]) if k=="id" or k.endswith("_id")),None)
                fields = f"{key}, {x}, {y}" if key else f"{x}, {y}"
                yield _Probe("clock",a,x,f"FROM {a}{where} | SELECT {fields} | LIMIT 200",
                             95 if bad else 30,clock=(x,y))
    for link in links:
        if link["kind"]!="1:1" or link["ambiguous"]:
            continue
        for a,x,b,y in _sides(link):
            for start,end in _TIME_PAIRS:
                if start not in columns[a] or end not in columns[b] or x in (start,end):
                    continue
                # Locate a possible counterexample even when it is beyond the first SQL page.
                ends = {r[y]:r.get(end) for r in data[b] if r.get(y) is not None}
                found = next((r[x] for r in data[a] if r.get(x) is not None
                              and _instant_order(r.get(start),ends.get(r[x]))),None)
                where = f" | WHERE {b}.{y} IS NOT NULL"
                if found is not None:
                    try:
                        where += f" AND {a}.{x} = "+intent.literal(found)
                    except ValueError:
                        pass
                script = _join(a,x,b,y)+where+f" | SELECT {a}.{x}, {a}.{start}, {b}.{end} | LIMIT 200"
                yield _Probe("clock",a,x,script,95 if found is not None else 30,b,y,link,clock=(start,end))


def _sides(link):
    a,x,b,y = link["left"],link["lf"],link["right"],link["rf"]
    return (a,x,b,y),(b,y,a,x)


def _initial(cat,question):
    meta = getattr(cat,"metadata",None)
    if not meta or len(cat.alerts)!=1 or cat.alerts.get(meta["id"]) is not None:
        raise ValueError("Для исследования выберите загруженный снимок таблиц.")
    originals = {t.name:t for t in cat.tables if t.name in meta["tables"] and t.snapshot}
    if set(originals)!=set(meta["tables"]) or meta["id"] not in cat.alerts:
        raise ValueError("Не удалось установить состав исходного снимка.")
    # Known tables can have dozens of nullable compatibility fields. Missing
    # keys still count as gaps but need not occupy each row in the profile.
    data = {name:[{k:v for k,v in row.items() if v is not None} for row in t.read(meta["id"])]
            for name,t in originals.items()}
    links = inference.infer(data)
    columns = {a:set(t.columns) for a,t in originals.items()}
    plans = []
    for link in links:
        for i,(a,x,b,y) in enumerate(_sides(link)):
            gaps = link["right_unmatched" if i else "unmatched"]
            duplicates = link["right_duplicates" if i else "left_duplicates"]
            weight = (80 if gaps else 20) + (10 if link["strength"]=="strong" else 0)
            if link["alternatives"]:
                weight = max(weight,75)
            plans.append(_Probe("missing",a,x,_gap(a,x,b,y)+" | COUNT",weight,b,y,link))
            if duplicates:
                plans.append(_repeat(a,x,60))
    # Independent evidence is still available when no two tables share a key.
    for table,fields in sorted(columns.items()):
        for field in sorted(fields):
            if not re.search(r"(?:^|_)(?:id|key|code|reference|serial|session|tx)$",field):
                continue
            counts = Counter(r[field] for r in data[table] if type(r.get(field)) in (int,str)
                             and str(r[field]).strip())
            if counts and max(counts.values())>1:
                plans.append(_repeat(table,field,55))
    plans.extend(_time_probes(data,columns,links))
    wanted = {k for k,pattern in _INTEREST.items() if re.search(pattern,question,re.I)}
    names = set(re.findall(r"\b[a-z][a-z0-9_]*\b",question.lower()))
    def priority(p):
        topical = p.kind in wanted or ("alternative" in wanted and p.edge and p.edge["alternatives"])
        mentioned = len(names.intersection({p.table,p.field,p.other,p.key}))
        return (-int(bool(topical)),-mentioned,-p.weight,p.script)
    plans.sort(key=priority)
    unique = {}
    for plan in plans:
        unique.setdefault(plan.script,plan)
    return list(unique.values()),links,sorted(data)


def _follow_up(p,total):
    """Next tests depend on the *observed* count, never a presumed discrepancy."""
    a,x,b,y = p.table,p.field,p.other,p.key
    for alt in p.edge["alternatives"]:
        u,v = (alt["lf"],alt["rf"]) if p.edge["left"]==a else (alt["rf"],alt["lf"])
        yield _Probe("alternative",a,u,_gap(a,u,b,v)+" | COUNT",100,b,v,p.edge,total)
    if total:
        script = _gap(a,x,b,y)+f" | SELECT {a}.{x} | LIMIT 5"
        yield _Probe("sample",a,x,script,100,b,y,p.edge,total)


def _evaluate(p,result):
    """Return supported, contradicted or unknown together with any new questions."""
    rows = result["rows"]
    if result["missing"]:
        return None,"Источник отмечен как неполный. Проверка не даёт надёжного ответа.",[]
    if p.kind in ("missing","alternative"):
        total = rows[0]["count"]
        if p.kind=="alternative":
            changed = total!=p.previous
            message = (f"Без пары по исходному полю — {p.previous}, по другому полю — {total}. "
                       "Даже одинаковые числа не гарантируют, что совпали те же записи.")
            follow = []
            if total:
                script = _gap(p.table,p.field,p.other,p.key)+f" | SELECT {p.table}.{p.field} | LIMIT 5"
                follow.append(replace(p,kind="sample",script=script,previous=total))
            return changed,message,follow
        left = p.edge["left"]==p.table
        expected = p.edge["unmatched" if left else "right_unmatched"]
        missing = p.edge["left_missing" if left else "right_missing"]
        if total!=expected:
            return None,"Подсчёт по таблицам расходится с профилем ключей. Уточните типы и пропуски.",[]
        msg = f"Без пары — {total}. Из них пустых ключей — {missing}."
        if p.edge["strength"]=="tentative":
            msg+=" Назначение ключа требует проверки."
        return bool(total),msg,list(_follow_up(p,total))
    if p.kind=="sample":
        filled = sum(str(r.get(p.field)).strip().casefold() not in {"","n/a","null","none","?","-"} for r in rows)
        values=", ".join(str(r[p.field])[:45] for r in rows if r.get(p.field) is not None)
        suffix=f" Значения без пары — {values}." if values and filled else ""
        return (True if filled else None if result["truncated"] else False),(
            f"Проверено непарных строк — {len(rows)}. Из них с заполненным ключом — {filled}."+suffix),[]
    if p.kind=="repeat":
        extra = []
        if not rows:
            return None,"Нет заполненных ключей для проверки.",[]
        count = rows[0]["count"]
        if count>1:
            try:
                key = intent.literal(rows[0][p.field])
                extra.append(_Probe("detail",p.table,p.field,
                                    f"FROM {p.table} | WHERE {p.field} = {key} | LIMIT 5",100))
            except ValueError:
                pass
        return count>1,f"Наибольшее число строк с одним ключом — {count}. Повтор может быть штатным.",extra
    if p.kind=="detail":
        return len(rows)>1,f"В выборке с одним ключом найдено строк — {len(rows)}.",[]
    start,end = p.clock
    states = [_instant_order(r.get(start),r.get(end)) for r in rows]
    if any(states):
        row=rows[states.index(True)]
        identity=next((str(v)[:45] for k,v in row.items() if k not in (start,end,"scope_id") and v is not None),"")
        prefix=f"В записи {identity}" if identity else "В найденной паре"
        return True,f"{prefix} время окончания ({end}) раньше начала ({start}). Проверьте часы и назначение полей.",[]
    if not rows or None in states or result["truncated"]:
        return None,"Не для всех пар удалось сопоставить время с часовым поясом.",[]
    return False,f"Сопоставлено пар времени — {len(rows)}. Нарушений порядка в них нет.",[]


def _sample(rows):
    return [{k:v[:240] if isinstance(v,str) else v for k,v in row.items()} for row in rows[:5]]


async def explore(cat, question: str, use_model: bool) -> dict:
    """Run a bounded, read-only cycle with a fresh work queue for each snapshot."""
    start = perf_counter()
    trace,checks,rows,alternatives,sql,missing = [],[],[],[],[],[]
    def note(step,**extra):
        trace.append(dict(seq=len(trace)+1,at=now(),elapsed_ms=round((perf_counter()-start)*1000,2),
                          step=step,**extra))
    queue,links,names = await asyncio.to_thread(_initial,cat,question)
    note("Сопоставлены значения полей",tables=names,relations=len(links),options=len(queue),
         ambiguous=sum(link["ambiguous"] for link in links))
    planned,completed = len(queue),set()
    issues,selected = [],False
    while queue and len(checks)<MAX_CHECKS and perf_counter()-start<MAX_SECONDS:
        via = "CaseScript"
        if use_model and len(checks)==1 and len(queue)>1:
            # Only send candidate descriptors and counts. The model never receives rows or writes a query.
            candidates = [dict(id=i,table=p.table,field=p.field,title=_NAMES[p.kind],goal=_GOALS[p.kind])
                          for i,p in enumerate(queue[:6],1)]
            try:
                choice = await asyncio.wait_for(intent.nominate("Проверка связей в снимке",candidates,
                    dict(tested=len(checks),findings=len(issues),relations=len(links))),timeout=12)
                if not 1<=choice.check<=len(candidates):
                    raise ValueError()
                queue.insert(0,queue.pop(choice.check-1))
                via,selected = MODEL,True
                note("Выбрана встречная проверка",via=via,choice=choice.check,hypothesis=choice.hypothesis)
            except Exception:
                note("Выбор модели недоступен. Проверка выбрана по результатам предыдущего шага.")
        p = queue.pop(0)
        completed.add(p.script)
        option = p.option(len(checks)+1)
        try:
            result = await asyncio.to_thread(language.run,cat,p.script)
            sql.append(result["sql"])
            answer,outcome,next_steps = _evaluate(p,result)
        except ValueError as exc:
            answer,outcome,next_steps = None,f"Проверка не завершена. {exc}",[]
            result = dict(rows=[],missing=[],truncated=False)
        for item in result["missing"]:
            if item not in missing:
                missing.append(item)
        for child in reversed(next_steps):
            if child.script in completed:
                continue
            queue = [other for other in queue if other.script!=child.script]
            queue.insert(0,child)
        label = {True:"Подтверждено",False:"Опровергнуто",None:"Неизвестно"}[answer]
        alternatives.append(dict(title=option["title"],reason=outcome,result=label))
        sample = _sample(result["rows"])
        checks.append(dict(**option,outcome=outcome,via=via,rows=sample,missing=result["missing"],
                           truncated=result["truncated"] or len(result["rows"])>len(sample)))
        row = dict(left_table=p.table,right_table=p.other or None,join_key=p.field,
                   right_key=p.key or None,hypothesis=_NAMES[p.kind],quality=label,outcome=outcome)
        if p.edge:
            row["reason"] = p.edge["reason"]
        rows.append(row)
        if answer and p.kind in ("missing","clock","alternative","repeat"):
            issues.append((p,outcome))
        note(_NAMES[p.kind],script=p.script,result=label,reason=outcome,via=via,
             rows=len(result["rows"]),follow_up=[s.kind for s in next_steps if s.script not in completed])
    limited = bool(queue) or len(links)>=inference.MAX_LINKS
    if issues:
        best,message = max(issues,key=lambda item:item[0].kind in ("missing","clock"))
        title = _NAMES[best.kind]
        summary = f"{best.table}.{best.field}" + (f" → {best.other}.{best.key}" if best.other else "")
        summary=(message if best.kind=="clock" else summary+". "+message)
        gap=next((v["outcome"].split("Значения без пары — ")[1] for v in checks if "Значения без пары — " in v["outcome"]),None)
        if gap:
            summary+=" Не удалось сопоставить значения — "+gap
        summary+=" Проверьте полноту снимка."
    elif any(item["result"]=="Неизвестно" for item in alternatives):
        title = "Часть проверок осталась без ответа"
        summary = "Для уверенного вывода не хватает согласованных данных. Причина указана в каждой проверке."
    elif checks:
        title = "Проверки выполнены в пределах снимка"
        summary = "Подтверждённых расхождений в этих проверках нет. Полнота источников не установлена."
    else:
        title = "Недостаточно данных для проверки"
        summary = "Нет подходящих пар ключей или событий с сопоставимыми отметками времени."
    if any(e["ambiguous"] for e in links):
        summary += " Для части записей подходят несколько ключей."
    if limited:
        summary += " Остались непроверенные варианты."
    note("Сверка завершена",checks=len(checks),remaining=len(queue),initial=planned)
    return dict(title=title,summary=summary,script="INVESTIGATE",table="adaptive_report",
                tone="warn" if issues or missing else "neutral",via=MODEL if selected else "CaseScript",
                rows=rows,columns=list(dict.fromkeys(k for r in rows for k in r)),tables=names,
                sql="\n\n".join(sql),params={},limit=MAX_CHECKS,truncated=limited,missing=missing,
                plan=None,proof=False,trace=trace,alternatives=alternatives,checks=checks,
                leads=[p.option(i) for i,p in enumerate(queue[:6],len(checks)+1)])
