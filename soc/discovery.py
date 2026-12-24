"""Cross-check likely relations against actual JOIN results, without a domain model."""
from time import monotonic
from . import language, relations
from .domain import now


def inspect(catalog):
    if not hasattr(catalog,"metadata"):
        raise ValueError("Для автоматической сверки нужен снимок таблиц.")
    started=monotonic()
    trace=[]
    def note(step,**data):
        trace.append(dict(seq=len(trace)+1,at=now(),step=step,elapsed_ms=round((monotonic()-started)*1000,2),**data))
    p=relations.profile(catalog)
    note("Собраны профили полей",tables=[t["name"] for t in p["tables"]],relations=len(p["links"]))
    rows,checks,advice,sql=[],[],[],[]
    for link in p["links"]:
        if not link["unmatched"] or len(checks)>=8 or monotonic()-started>6:
            continue
        a,b,key=link["left"],link["right"],link["field"]
        step=language.run(catalog,link["orphan_query"])
        sql.append(step["sql"])
        verified=not step["truncated"] and len(step["rows"])==link["unmatched"]
        total=link["unmatched"] if verified else None
        label=f"{a} → {b} · {key}"
        note("Сверены непарные строки",script=link["orphan_query"],rows=len(step["rows"]),match=verified)
        row=dict(left_table=a,right_table=b,join_key=key,matched=link["matched"],without_pair=total,
                 empty_keys=link["missing"],quality="Сверено" if verified else "Расхождение")
        rows.append(row)
        goal="Проверить пустые ключи и отсутствие записей в соседней таблице."
        outcome=(f"Без пары — {total}. Пустых ключей — {link['missing']}." if verified
                 else "Число строк не совпало с профилем. Проверьте типы ключей.")
        item=dict(id=len(checks)+1,title=label,script=link["orphan_query"],table=a,field=key,goal=goal)
        advice.append(item)
        # Store only a small evidence sample alongside the exact reproducible query.
        checks.append(dict(**item,rows=[{k:str(v)[:200] if isinstance(v,str) else v for k,v in r.items()}
                                      for r in step["rows"][:5]],truncated=len(step["rows"])>5,
                           total=len(step["rows"]),missing=[],via="CaseScript",outcome=outcome))
    candidates=len(p["links"])
    gaps=sum(bool(l["unmatched"]) for l in p["links"])
    title=f"Связей с пропусками — {gaps}" if candidates else "Общие ключи не установлены"
    summary=f"Проверено таблиц — {len(p['tables'])}. Возможных связей — {candidates}. "
    if rows:
        summary+=f"Первый разрыв между {rows[0]['left_table']} и {rows[0]['right_table']} по полю {rows[0]['join_key']}. "
    summary+="Пропуск может объясняться неполным снимком или разным назначением полей."
    limited=p["truncated"] or len(rows)<gaps
    if limited:
        summary+=" Показана часть связей в пределах бюджета."
    note("Закончена сверка",pairs=len(checks),remaining=gaps-len(rows))
    return dict(rows=rows,columns=list(rows[0]) if rows else [],limit=8,truncated=limited,
                tables=[t["name"] for t in p["tables"]],missing=[],table="integrity_report",title=title,summary=summary,
                tone="warn" if rows else "neutral",alternatives=[],script="AUDIT LINKS",
                sql="\n\n".join(sql),
                params={"limit":200},proof=False,via="CaseScript",checks=checks,leads=advice,trace=trace,plan=None)


def finding(catalog,option,step):
    rows=step["rows"]
    if step["missing"]:
        return "Есть пропуски в источниках. Вывод ограничен доступными записями."
    if not rows:
        return "Совпадений нет. Это не исключает пропуска в журнале."
    table=option["table"]
    if catalog.reconciled:
        if table=="journal":
            seen=[r for r in rows if r["attribution"]=="linked"]
            late=[str(r["tx"]) for r in seen if r["permission"]=="expired"]
            note=f"Подтверждено передач — {len(seen)} из {len(rows)}."
            if late:
                note+=" После срока — "+", ".join(late[:4])+"."
            return note
        r=rows[0]
        if table=="receipts" and len(rows)==1:
            return f"Получатель {r.get('service')} зарегистрировал квитанцию {r.get('receipt')}."
        if table=="approvals" and len(rows)==1:
            return f"Заявка {r.get('ticket')} для {r.get('recipient')} действует до {r.get('valid_until')}."
        if table=="processes" and len(rows)==1:
            return f"Запуск {r.get('run_id')} · {r.get('node')} · {r.get('program')}."
    if table=="coverage":
        return "Пропуски — "+str(sum(r.get("state") in ("unknown","not_collected") for r in rows))+"."
    return "Найдено связанных записей — "+str(len(rows))+(" и более." if step["truncated"] else ".")
