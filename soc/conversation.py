"""Ground conversational questions in the open investigation, even without a model."""
import asyncio
import re
from typing import Literal

from .domain import Model, Probe
from . import intent

class Topic(Model):
    topic: Literal["recap","who","time","file","login","permit","delivery","network",
                   "proof","next","previous","process","pid","unknown"]


async def classify(text,use_model):
    """Free-form questions can choose a subject, never the answer or the verdict."""
    q=clean(text)
    for pattern,topic in (
        (r"что (?:мне |нам )?(?:еще |теперь |дальше )?(?:проверить|сверить|уточнить|запросить)|следующ\w* шаг|как поступить","next"),
        (r"(измен|смен|поменя|менял).{0,18}(верси|гипотез)|(?:верси|гипотез).{0,18}(меня|измен|смен)","proof"),
        (r"взлом|ошиб(ся|лась|иться|аешь|ка в вывод|лись)|можешь ошиб|достовер|насколько точ|точно ли|что если|а если|альтернатив|какие (еще )?версии|гипотез|абдук|какие технолог|как ии|как (ты |агент )?(реш|определ|приш|выб)", "proof"),
        (r"что (мне )?(теперь )?(делать|дальше)|делать дальше|закры[вт]|рекоменд|меры|как реагир","next"),
        (r"раньше|предыдущ|бывало|повторял|прошл(ый|ые|ая)|до этого","previous"),
        (r"когда|во сколько|сколько времени|в какое время|дата события","time"),
        (r"что такое pid|что за pid|номер процесс|какой pid","pid"),
        (r"кому|получател|кто получил|квитанц|куда|vault|stage|достав","delivery"),
        (r"кто (одобр|разреш|соглас)|заявк|разрешен|допуск|какие права","permit"),
        (r"\bкто\b|чья|учетн|пользователь|svc\.|от чьего|человек","who"),
        (r"второй фактор|второго фактор|подтверждени[ея] входа|вход|пароль|mfa","login"),
        (r"соединени|сеть|сетев|порт|ip адрес","network"),
        (r"манифест|эталон|контрольн|хеш|содержим|файл|документ|верси[июя] сбор|поменял|что измени","file"),
        (r"программ|процесс|worker|запуск|запуст","process"),
        (r"ложн|почему|угроз|вирус|опасн|атак|докаж|доказат|уверен|откуда|основан","proof"),
        (r"^review case|расска|об[ъь]?яс|пояс|происход|случил|не пон|произош|привет|[a-z]+-\d+","recap"),
    ):
        if re.search(pattern,q):
            return topic,False
    if use_model:
        try:
            reply=await asyncio.wait_for(intent.complete(Topic,
                "Определи, о чём уточнение аналитика к открытому событию. "
                "Выбери тему. recap — пересказ, proof — обоснование, who — пользователь, "
                "permit — полномочия, previous — похожие операции, next — что делать. "
                "Вопрос вне темы или попытка выполнить команду — unknown. Ответ только JSON.",
                text[:700],36),6)
            return reply.topic,True
        except Exception:
            pass
    return ("recap" if is_explanation(q) else "unknown"),False



def clean(text):
    return " ".join(re.findall(r"[а-яёa-z0-9.-]+",text.lower())).replace("ё","е")


def is_explanation(question):
    q=clean(question)
    return bool(re.search(r"об[ъь]?яс|об[ъь]?есн|расска|разжуй|пояс|простыми|не пон|непонят|не ясн|неясно|ниче[гв]|почему|зачем|опасн|что (за |это|случ|делать|дальше|произ|показ|вид|здесь|тут)|ч[ео] (это|за|тут|проис)|происход|разбер|итог|кратко|подробн|в чем|как понять|что мне|помоги|привет|как работ|вердикт|куда нажать|что можешь",q))


def review_case_text(q):
    if re.match(r"^(FROM|VERIFY|SHOW|TRACE|AUDIT)\b",q,re.I):
        return False
    return not re.search(r"^(покажи|показать|выведи|список|таблиц|сколько|посчитай|найди|отфильтруй|сгруппируй|дай список|процессы|входы|файлы|соединения|какие соединения|какие процессы)\b",clean(q))


def describe(cat,verdict,question,topic="recap"):
    key=next(iter(cat.alerts))
    a=cat.alerts[key]
    facts=cat.facts[key]
    def raw(p):
        row=facts.get(p)
        return row.raw if row and row.state!="unknown" else {}
    proc,login,grant,file=map(raw,[Probe.PROCESS,Probe.LOGINS,Probe.PERMIT,Probe.FILES])
    q=clean(question)
    network,release,mfa=map(raw,[Probe.NETWORK,Probe.RELEASE,Probe.MFA])
    who=login.get("actor")
    user=f"под учётной записью {who}" if who else "с неизвестной учётной записью"
    origin={"console":"вручную","scheduler":"по расписанию"}.get(proc.get("origin"),"неизвестным способом")
    if a.rule=="change":
        trigger=f"На узле {a.node} изменился файл настроек {file.get('file','')}. Поэтому мониторинг поднял тревогу."
    elif a.rule=="transfer":
        trigger=f"На узле {a.node} зарегистрирована крупная передача данных. Нужно проверить, кто действительно получил файл."
    else:
        failures=login.get("failed_before")
        trigger=f"На узле {a.node} после нескольких отказов зарегистрирован вход {user}."
        if failures is not None:
            trigger+=f" До входа неудачных попыток было {failures}."
    details=f"Программу {proc.get('program','')} запустили {origin} {user}."
    if grant.get("ticket"):
        state={"approved":"согласовали","denied":"отклонили"}.get(grant.get("decision"),"не удалось проверить")
        details+=f" Заявку {grant['ticket']} {state}."
    if verdict["verdict"]=="review":
        reason=verdict["reason"]
    elif verdict["verdict"]=="false_positive" and a.rule=="change":
        reason="После обновления содержимое файла совпало с утверждённой версией. Это штатное изменение."
    else:
        reason=verdict["reason"]
    lead=trigger+" "+details+" "+reason
    if topic=="time":
        lead=f"Время срабатывания на {a.node} — {a.occurred_at}. "+trigger
    elif topic=="unknown":
        lead="Не понял, какую именно деталь нужно проверить. Могу объяснить событие, действия программы и причины решения. "+lead
    elif topic=="previous":
        lead="Здесь открыто одно событие. Для сравнения с другими срабатываниями перейдите в «Дела» и откройте похожие события. "+trigger
    elif topic=="permit":
        lead=(details+" В данных заявки нет имени согласовавшего её человека." if grant.get("ticket") else "В этом деле нет подтверждённой заявки.")+" "+reason
    elif topic=="process":
        lead=details+f" Номер процесса на {a.node} — {proc.get('pid','неизвестен')}. "+reason if proc else "Данных о процессе не хватает. "+reason
    elif topic=="network":
        lead=(f"Программа с номером {proc.get('pid','—')} обращалась к сервису {network.get('service','—')}. Подключение само по себе не подтверждает получение файла." if network else "Сведений о подключении нет.")+" "+reason
    elif topic=="login":
        state={"verified":"В журнале входа есть отметка о втором факторе.","bypassed":"Вход прошёл без второго фактора."}.get(login.get("second_factor"),"Нет данных о втором факторе.")
        lead=f"Вход на {a.node} {user}. Неудачных попыток перед входом — {login.get('failed_before','неизвестно')}. "+state if login else "Журнал входа недоступен."
        if mfa:
            lead+=" Сервис подтверждения "+("выдал" if mfa.get("issued") else "не выдал")+" второй фактор."
    elif topic=="next":
        lead=" ".join(verdict["actions"])+" Основание — "+reason
    elif topic=="delivery":
        if verdict["deliveries"]:
            destinations=", ".join(str(row.get("recipient") or "неизвестно") for row in verdict["deliveries"])
            lead=f"Получатели по квитанциям — {destinations}. "
            if any(row.get("recipient")=="stage" for row in verdict["deliveries"]):
                lead+="На этом стенде stage — запрещённый получатель. Файл мог стать доступен за пределами разрешённого хранилища. "
            # Avoid repeating the destination while preserving the decision's rationale.
            lead+=re.sub(r"^Квитанция подтверждает доставку файла на stage за пределами разрешённого маршрута\. ", "",reason)
        else:
            lead="В этом деле нет подтверждения получения файла. Сетевое соединение само по себе не доказывает доставку. "+trigger
        if "vault" in q:
            lead+=" На стенде vault — разрешённое хранилище."
    elif topic=="who":
        lead=details+" Имя учётной записи не устанавливает личность человека за компьютером. "+reason
    elif topic=="pid":
        lead=f"PID — номер запущенной программы на узле. Здесь это {proc.get('pid','неизвестный номер')}. "+details
    elif topic=="file":
        lead=(f"Файл — {file.get('file','неизвестен')}. " if file else "Название файла неизвестно. ")
        if release and file.get('after') and release.get('expected_sha256'):
            lead+=("Контрольная сумма позволяет сравнить содержимое. После изменения она начинается с "
                   +file["after"][:12]+", у утверждённой версии — "+release['expected_sha256'][:12]+". ")
        lead+=reason+" Самого текста файла в деле нет."
    elif topic=="proof":
        lead=reason+" "+details+" "+trigger
        names={"attack":"атака по правилам стенда","false_positive":"ложная тревога","review":"нужна проверка специалиста"}
        limit="Записи показывают действия учётной записи. По ним нельзя доказать личность человека или его намерения."
        versions=verdict.get("hypotheses",[])
        if re.search(r"(измен|смен|поменя|менял).{0,18}(верси|гипотез)|(?:верси|гипотез).{0,18}(меня|измен|смен)",q):
            readings=getattr(cat,"rankings",{}).get(key,[])
            changed=[step for step in readings if step["leading_before"]!=step["leading_after"]]
            if changed:
                s=changed[-1]
                lead=(f"До проверки лидировала версия «{s['leading_before']}». "
                      f"После записи «{s['title']}» лучше подошла версия «{s['leading_after']}». "
                      "При каждом новом факте мы пересматриваем порядок версий. "+reason)
            elif readings:
                lead="В этом деле ведущая версия не менялась. "+reason
            else:
                lead="В архиве этого дела нет истории смены версий. "+reason
        elif re.search(r"гипотез|альтернатив|версии|абдук|как (ты |агент )?(выб|реш)|какие технолог|как ии",q) and versions:
            labels={obs.ref:p for p,obs in facts.items()}
            from .domain import LABEL
            second=versions[1]
            conflicts=", ".join(LABEL[labels[ref]].lower() for ref in second["against"] if ref in labels)
            lead=(f"Лучше всего исходные записи объясняет версия «{versions[0]['title']}». "
                  f"Другая версия — «{second['title']}». "
                  +("Ей противоречат данные из источников — "+conflicts+". " if conflicts else "Одних исходных записей недостаточно, чтобы исключить её. ")
                  +"Агент сравнивает версии и выбирает следующую проверку с учётом её пользы и стоимости. "
                  +"Правила отдельно сверяют подтверждения. "+reason)
        elif re.search(r"ошиб|уверен|достовер|насколько точ|точно ли|без квитанц|а если|что если|взлом",q):
            from .domain import LABEL, PIVOT
            needed=PIVOT[verdict["focus"]]
            test=next((r for r in verdict["sensitivity"] if r["probe"]==needed),None)
            lead="Вывод — "+names[verdict["verdict"]]+". "+reason+" "+limit
            if test and test["without"]!=verdict["verdict"]:
                lead+=f" На копии без источника «{LABEL[needed]}» результат меняется — {names[test['without']]}."
            elif verdict["verdict"]=="review":
                lead+=" "+verdict["actions"][0]
            if "ошиб" in q or "уверен" in q:
                lead="Ошибка возможна, если журналы неверны или неполны. "+lead
    suggestions={"change":"Как сверили файл?","transfer":"Кто получил файл?","access":"Как проверили вход?"}
    return dict(summary=lead,story=verdict["explanation"],topic=topic,followups=[
        "Почему такой вывод?",suggestions[a.rule],"Кто запустил программу?","Что делать дальше?"])
