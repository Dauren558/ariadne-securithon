"""Read-only investigations of the online ledger, separate from the frozen access log."""
from datetime import datetime,timedelta,timezone
import re

from .dialog_intent import clean,eq,typed_spec,branch_names

KINDS={"login":"Вход","logout":"Выход","transfer":"Перевод","denied":"Отказ"}


# The demo bank and the snapshot both use Kazakhstan time.
LOCAL=timezone(timedelta(hours=5))
TRANSFER=r"перевод|переве(?:л|ден|ст)|перевож|транзакц"
LOGIN=r"вход|вош[ел]|входил|заходил|заш[ел]|авторизац"
RECENT=r"последн|свеж|недавн|перв\w+ (?:перевод|транзакц|вход)"


def resolve(text,state,base=None):
    q=clean(text)
    current=state.get("mobile_event")
    explicit=re.search(r"\bm-\d{1,18}\b",q)
    if re.search(r"\b(?:переведи|отправь деньги|соверши перевод|сделай перевод|оплати|спиши|зачисли)\b",q):
        return dict(kind="deny")
    if base and base.get("sort") and not explicit:return
    if not explicit and not re.search(TRANSFER,q) and re.search(
            r"\b[eugr]-\d+|сеанс\w* без mfa|квитанц|разрешени|сотрудник|операц|документ|должност|рабочих станц|клиентов\b(?!.*банк)",q):
        return
    mobile=explicit or re.search(TRANSFER+r"|мобильн|нить банк|онлайн.?банк|клиентск\w* банк|банк\w* клиент|(?:отказ|ошибк|неудач)\w* (?:при |во? )?вход|последн\w* вход|(?:вошел|зашел|заходил|входил).*банк",q)
    if not mobile and not (current and re.search(
            r"сколько|сумм|получател|кто|счет|клиент|отказ|перед этим|вход|что провер|гипотез|почему|деньг|повтор|отправител|когда|баланс|остат",q)):
        return
    fallback=None
    if re.search("транзакц",q) and not re.search(r"денежн|сумм|деньг|мобильн|сегодня|вчера|перевод|онлайн",q) and base and base.get("kind")=="measure" and base["spec"]["table"]=="access_path":
        fallback=base
    return dict(kind="mobile",event=("M-"+explicit[0][2:].zfill(6)) if explicit else None,fallback=fallback)


async def investigate(agent,plan):
    q=clean(agent.question)
    profile=agent.cat.origin
    prior=agent.state.get("mobile_event")
    event=plan.get("event")
    async def fallback():
        agent.state.pop("mobile_event",None)
        if plan.get("fallback"):
            await agent.aggregate(plan["fallback"])
            agent.answer="Денежных переводов в доступной выборке нет. В журнале операций с документами — "+agent.answer
        else:
            agent.answer="В мобильном банке ещё нет событий. Откройте «Нить Банк» и войдите в учебный профиль."
            agent.follow=["Покажи последнюю операцию с документом","Последняя квитанция"]
    if not agent.cat.live:
        await fallback()
        return
    money=bool(re.search(r"сумм|сколько (?:всего )?(?:денег|средств|тенге|перевели|перевел[аи]?|переведено)|на сколько|оборот",q))
    if (money or re.search(r"остат[ко]|баланс|доступно средств|^а сколько\??$",q)) and profile!="bank:review":
        agent.answer="Суммы и остатки доступны только аудитору. В этом профиле можно проверить факт перевода, входы и отказы."
        return
    failed=bool(re.search(r"отказ|неудач|не смог|не прош|неуспеш|ошибк",q))
    kind=next((k for pattern,k in [(r"выход|выш[ел]","logout"),(TRANSFER,"transfer"),(LOGIN,"login")] if re.search(pattern,q)),None)
    selected_kind=kind
    if failed:kind="denied"
    recent=bool(re.search(RECENT,q))
    many=bool(re.search(r"сколько|список|покажи все|переводы|отказы|сумм|входы|кто .*входил|кто .*заходил|количеств|по всему банку|сегодня|вчера|все события",q))
    if prior and re.fullmatch(r"(?:а )?сколько(?: денег| там| было)?",q):
        event=prior
    if prior and not event and not recent and not many and not re.search(r"покажи отказы|все входы|кто .*банк|все переводы",q):
        event=prior
    if event and failed and not plan.get("event") and re.search("почему|за что",q):
        check=await agent.measure(typed_spec("mobile_events",[eq("id",event)],metric="rows",limit=1),"Есть ли отказ по выбранному событию")
        if check["rows"] and check["rows"][0]["kind"]!="denied":
            agent.answer=event+" прошло успешно. В этой записи отказа нет. Откройте отказ, чтобы узнать причину."
            agent.follow=["Покажи последний отказ в мобильном банке"]
            return
    size=re.search(r"(?:последн\w+|перв\w+|покажи|выведи)\s+(\d+)",q)
    if size and not 1<=int(size[1])<=100:
        agent.answer="Покажу от 1 до 100 записей за раз. Сколько вывести?"
        return
    aggregate=not event and (size or (many and not (recent and re.search(r"перевод\b|вход\b|отказ\b|транзакци[яию]\b",q))))
    filters=[eq("id",event)] if event else [eq("kind",kind)] if kind else []
    if not event:
        if failed and selected_kind in ("login","transfer"):filters.append(eq("denial",selected_kind))
        client=re.search(r"\bc-\d{6}\b",q)
        inbound=kind=="transfer" and re.search(r"получил|получател|зачислен|входящ|пришл|поступил|на счет клиент|перевели клиент",q)
        if client:filters.append(eq("recipient" if inbound else "client",client[0].upper()))
        account=re.search(r"\ba-\d{6}\b",q)
        if account:
            if inbound or re.search(r"на счет|зачисл",q):
                filters.append(eq("to_account",account[0].upper()))
            elif re.search(r"(?:со?|из) счета|отправил|списа|исходящ",q):
                filters.append(eq("from_account",account[0].upper()))
            else:
                key=account[0].upper()
                agent.answer=f"Для {key} считать поступления или списания?"
                agent.follow=[f"Сколько переводов на счёт {key}?",f"Сколько переводов со счёта {key}?"]
                return
        branches=branch_names(q)
        if len(branches)>1:
            agent.answer="Выберите одно отделение для проверки мобильного журнала."
            return
        if branches:
            # «в Астану» names the destination, «в Астане» the sender's branch.
            incoming=kind=="transfer" and re.search(
                r"\b(?:в (?:астану|караганду)|направлен\w* в|получател\w* (?:в|из)|в отделение|поступил\w* в)\b",q)
            if incoming and profile=="bank:branch" and branches[0]!="Алматы":
                agent.answer="Отделение получателя за пределами Алматы скрыто в этом профиле."
                return
            filters.append(eq("target_branch" if incoming else "branch",branches[0]))
        if re.search("сегодня|вчера",q):
            start=datetime.now(LOCAL).replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=int("вчера" in q))
            filters.extend([eq("at",start.astimezone(timezone.utc).isoformat(timespec="microseconds"),">="),
                            eq("at",(start+timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="microseconds"),"<")])
    first=bool(re.search("перв|ранн",q))
    if aggregate:
        metric="sum" if money else "count" if re.search("сколько|количеств",q) else "rows"
        spec=typed_spec("mobile_events",filters,metric=metric,field="amount" if metric=="sum" else "",limit=int(size[1]) if size else 12,desc=not first)
        if metric=="rows":spec["order"]="at"
        data=await agent.measure(spec,"Журнал мобильного банка",primary=True)
        if not data["total"] and plan.get("fallback"):
            await fallback()
            return
        agent.remember(data)
        agent.state.pop("mobile_event",None)
        n=data["total"]
        label={"login":"Входов","logout":"Выходов","transfer":"Переводов","denied":"Отказов"}.get(kind,"Событий")
        if client and kind=="transfer":label+=" "+("клиенту " if inbound else "от клиента ")+client[0].upper()
        if failed and selected_kind:label+=" при входе" if selected_kind=="login" else " при переводе"
        if branches:label+=(" · получатель в г. " if incoming else " · отделение отправителя, " if kind=="transfer" else " · ")+branches[0]
        agent.answer=f"Мобильный банк · {label} — {n}."
        if metric=="sum":agent.answer+=f" Сумма — {data['rows'][0]['value'] or 0:,} ₸.".replace(","," ")
        if metric=="rows" and n:
            sample=list(dict.fromkeys(row["client"] for row in data["rows"] if row.get("client")))
            if sample:agent.answer+=" В показанных записях — "+", ".join(sample[:5])+"." 
            if data["truncated"]:agent.answer+=f" Показано {len(data['rows'])} из {n}."
        if n:agent.follow=["Проверь последний перевод","Покажи отказы в мобильном банке"]
        return
    spec=typed_spec("mobile_events",filters,metric="rows",limit=1,desc=not first)
    spec["order"]="at"
    data=await agent.measure(spec,"Запись мобильного банка","Сверить номер и время события.",True)
    if not data["rows"]:
        if plan.get("fallback"):
            await fallback()
            return
        agent.state.pop("mobile_event",None)
        agent.answer="Такого события в доступной части мобильного журнала нет. Проверьте номер или профиль доступа."
        return
    row=data["rows"][0]
    kind=row["kind"]
    event=row["id"]
    client=row["client"]
    agent.state.update(mobile_event=event,event=None,spec=None,revision=None,object={},sample=[],truncated=False)
    when=datetime.fromisoformat(row["at"])
    parts=[f"{event} · {KINDS[kind]} · {when.astimezone(LOCAL):%d.%m в %H:%M:%S} (UTC+5)."]
    if kind=="transfer":
        amount=f" на {row['amount']:,} ₸".replace(","," ") if "amount" in row else ""
        target=row["to_account"] or "счёт за пределами видимости отделения"
        parts.append(f"Отправитель {client} со счёта {row['from_account']} выполнил перевод{amount} на {target}."
                     +(" Получатель — "+row["recipient"]+"." if row["recipient"] else ""))
        if "amount" not in row:parts.append("Сумма скрыта для этого профиля.")
        for role,account,owner in [("отправителя",row["from_account"],client),("получателя",row["to_account"],row["recipient"])]:
            if not account:continue
            source=await agent.measure(typed_spec("accounts",[eq("account",account)],metric="rows",limit=1),
                         "Счёт "+role,"Сверить владельца и валюту с исходной базой.")
            ok=bool(source["rows"] and source["rows"][0]["client"]==owner and source["rows"][0]["currency"]=="KZT")
            agent.hypothesis("Счёт "+role+" соответствует записи о переводе","yes" if ok else "unknown",
                "Владелец и валюта совпадают." if ok else "Не удалось подтвердить данные из реестра счетов.",data["id"],source["id"])
            if profile=="bank:review" and ok:
                wallet=await agent.measure(typed_spec("mobile_accounts",[eq("account",account)],metric="rows",limit=1),
                          "Текущий остаток "+role,"Сопоставить проведённые переводы с изменением счёта.")
                debit,credit=[await agent.measure(typed_spec("mobile_events",[eq("kind","transfer"),eq(key,account)],
                             metric="sum",field="amount"),title+" · "+account)
                              for key,title in [("from_account","Все списания"),("to_account","Все зачисления")]]
                net=(credit["rows"][0]["value"] or 0)-(debit["rows"][0]["value"] or 0)
                consistent=bool(wallet["rows"] and wallet["rows"][0]["delta"]==net)
                agent.hypothesis("Остаток "+role+" сходится с журналом","yes" if consistent else "unknown",
                    f"Изменение по всем проведённым переводам за время стенда — {net:+,} ₸.".replace(","," "),
                    wallet["id"],debit["id"],credit["id"])
                if wallet["rows"] and re.search(r"остат|баланс|доступно",q):
                    parts.append(f"Доступно на {account} сейчас — {wallet['rows'][0]['available']:,} ₸.".replace(","," "))
    else:
        parts.append(row["description"].rstrip(".")+".")
    if client:
        conditions=[eq("client",client),eq("id",event,"<"),eq("at",(when-timedelta(minutes=10)).isoformat(),">=")]
        failed=await agent.measure(typed_spec("mobile_events",conditions+[eq("kind","denied")]),"Отказы перед событием",
            "Проверить предыдущие десять минут для этого профиля клиента.")
        n=failed["total"]
        agent.hypothesis("Перед событием были отказы","yes" if n else "no",f"Отказов за 10 минут — {n}.",failed["id"])
        parts.append(f"У клиента {client} за предыдущие 10 минут отказов — {n}.")
        if kind=="transfer":
            login=await agent.measure(typed_spec("mobile_events",[eq("client",client),eq("id",event,"<"),eq("kind","login")],
                  metric="rows",limit=1),"Предыдущий вход","Проверить, есть ли вход клиента до перевода.")
            if login["rows"]:parts.append("Предыдущий вход — "+login["rows"][0]["id"]+".")
            parts.append("Сам журнал не устанавливает личность человека за устройством.")
        if n>=3:agent.action="Проверьте причины отказов и подтвердите операцию у владельца. По одному числу отказов нельзя установить атаку."
    agent.answer=" ".join(parts)
    agent.follow=["Покажи все переводы","Покажи отказы в мобильном банке"]
    if kind=="transfer" and profile=="bank:review":agent.follow.insert(0,"Какие сейчас остатки на этих счетах?")
