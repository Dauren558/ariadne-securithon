"""Explicit lab diagnostic model. Weights reflect compatibility, not probability."""
from datetime import datetime
from itertools import combinations
import math
import sqlite3

from .domain import BASE, LABEL, PIVOT, PRIMARY, Alert, Observation, Probe, Rule
from .catalog import trace_deliveries

P = Probe
RISK_TITLE = {
    P.NETWORK: "Файл ушёл постороннему получателю",
    P.FILES: "Установлена другая версия файла",
    P.LOGINS: "Вход без второго фактора",
}
NORMAL_TITLE = {
    Rule.TRANSFER: "Плановое резервное копирование",
    Rule.CHANGE: "Согласованное обновление",
    Rule.ACCESS: "Штатный вход администратора",
}
ACTION = {
    P.NETWORK: "Сохранить квитанции и уточнить, какие данные получил посторонний узел.",
    P.FILES: "Сохранить копию файла и согласовать возврат к проверенной версии.",
    P.LOGINS: "Связаться с владельцем учётной записи и запросить повторное подтверждение входа.",
}
# Explain why a missing independent observation matters and what would resolve it.
MISSING_SOURCE = {
    P.PROCESS: ("Нельзя установить, какая программа выполняла действие.",
                "Сверьте журнал запуска программ на узле со временем сигнала."),
    P.NETWORK: ("Не удалось установить, с кем связывалась программа.",
                "Запросите журнал сетевых соединений и сопоставьте номер процесса с адресом получателя."),
    P.LOGINS: ("Неизвестно, под какой учётной записью открыли этот сеанс.",
               "Запросите журнал входов и сверьте учётную запись и время с заявкой."),
    P.FILES: ("Не удалось проверить, какой файл читали или изменяли.",
              "Сверьте журнал изменений с сохранённой версией файла."),
    P.PERMIT: ("Нет подтверждения, что эти работы согласовали для данного компьютера.",
               "Попросите владельца сервиса подтвердить номер, срок и исполнителя заявки."),
    P.RECEIPT: ("Сетевое соединение не подтверждает получение файла.",
                "Запросите у получателя квитанцию и сверьте номер передачи и размер файла."),
    P.RELEASE: ("Для проверки изменённого файла не хватает независимой копии утверждённой версии.",
                "Запросите у ответственного за обновление контрольную сумму сборки и сравните её с файлом на узле."),
    P.MFA: ("По одному журналу входов нельзя установить, подтвердил ли владелец этот вход.",
            "Запросите у сервиса подтверждения запись второго этапа входа для этого сеанса."),
}
COST = {P.PROCESS: 1.0, P.NETWORK: 1.3, P.LOGINS: 1.1, P.FILES: 1.2,
        P.PERMIT: 1.1, P.MFA: 1.5, P.RELEASE: 1.6, P.RECEIPT: 1.4}
Facts = dict[Probe, Observation]

# A sensor's status is a hint. Check that the record itself supports it.
JOURNALS = {P.LOGINS, P.PERMIT, P.RECEIPT, P.MFA, P.RELEASE}


def _when(value: str) -> float:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Missing UTC offset")
    return parsed.timestamp()


def _positive(value):
    return type(value) is int and value > 0


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def _digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _record_ok(probe: Probe, o: Observation, alert: Alert) -> bool:
    """Reject missing or contradictory fields before any joins or classification."""
    raw, risk = o.raw, o.state == "risk"
    cutoff = _when(alert.occurred_at)
    if o.error or not o.source or _when(o.collected_at) < cutoff:
        return False
    if probe in JOURNALS and (raw.get("session") != alert.session or _when(raw["at"]) > cutoff):
        return False
    if probe == P.PROCESS:
        return (_positive(raw["pid"]) and _name(raw["program"]) and math.isfinite(raw["created"])
                and 0 < raw["created"] <= cutoff + 1
                and raw["origin"] == ("console" if risk else "scheduler"))
    if probe == P.PERMIT:
        return (_name(raw["ticket"]) and _name(raw["actor"]) and raw["node"] and raw["rule"] and
                raw["decision"] == ("denied" if risk else "approved"))
    if probe == P.LOGINS:
        return (_name(raw["actor"]) and raw["success"] is True and type(raw["failed_before"]) is int
                and raw["failed_before"] >= 0
                and raw["second_factor"] == ("bypassed" if risk else "verified"))
    if probe == P.MFA:
        return _name(raw["actor"]) and raw["issued"] is (not risk)
    if probe == P.FILES:
        return (_name(raw["file"]) and _digest(raw["before"]) and _digest(raw["after"])
                and raw["before"] != raw["after"] and _positive(raw["modified_ns"]))
    if probe == P.RELEASE:
        return (_digest(raw["expected_sha256"]) and _digest(raw["observed_sha256"])
                and (raw["expected_sha256"] != raw["observed_sha256"]) == risk)
    if probe == P.NETWORK:
        links = raw["links"]
        return (_positive(raw["pid"]) and 0 < len(links) <= 200
                and all(_name(link["tx"]) and link["pid"] == raw["pid"]
                        and _positive(link["local_port"]) and _name(link["service"])
                        and link["status"].upper() == "ESTABLISHED"
                        and _when(link["read_at"]) <= _when(link["sent_at"]) <= cutoff
                        for link in links)
                and any(link["service"] != "vault" for link in links) == risk)
    if probe == P.RECEIPT:
        items = raw["receipts"]
        # Missing tx is handled separately: preserve the receipt and explain the broken link.
        return (0 < len(items) <= 200 and all(
            _name(r["receipt"]) and _name(r["service"]) and _positive(r["bytes"])
            and _positive(r["peer_port"]) and _digest(r["content_sha256"])
            and _when(r["accepted_at"]) <= _when(raw["at"]) for r in items)
            and any(r["service"] != "vault" for r in items) == risk)
    return False


def scenarios(alert: Alert):
    """Expected deviations for several explanations. Unmodeled cases stay open."""
    primary = PRIMARY[alert.rule]
    yield NORMAL_TITLE[alert.rule], set(), 3
    yield "Ручная работа по заявке", {P.PROCESS}, 1
    yield "Ошибка настройки", {primary}, 2
    for key, name in RISK_TITLE.items():
        yield name, {key, P.PROCESS, P.PERMIT}, 4 if key == primary else 1


def hypotheses(alert: Alert, facts: Facts) -> list[dict]:
    results = []
    versions = list(scenarios(alert))
    net = facts.get(P.NETWORK)
    if net and net.state == "risk" and isinstance(net.raw.get("links"), list):
        links = net.raw["links"]
        if any(isinstance(link, dict) and link.get("service") == "vault" for link in links):
            versions.append(("Разрешённая выгрузка с лишней копией", {P.NETWORK, P.PROCESS}, 4))
    for title, pattern, prior in versions:
        support, against = [], []
        # A second reading of the same dimension corroborates it. Never double count.
        for key, obs in facts.items():
            if key not in BASE or obs.state == "unknown":
                continue
            agrees = (obs.state == "risk") == (key in pattern)
            (support if agrees else against).append(obs.ref)
        weight = prior * (0.18 ** len(against))
        results.append(dict(title=title, support=support, against=against,
                            weight=weight, pattern=pattern))
    return sorted(results, key=lambda h: -h["weight"])


def plan(alert: Alert, facts: Facts, lead: Probe | None = None) -> list[dict]:
    """Split weighted pairs, favor cheap tests, then confirm the live deviations."""
    candidates = [key for key in BASE if key not in facts]
    if not candidates:
        candidates = [q for k, q in PIVOT.items() if q not in facts and
                      (k == PRIMARY[alert.rule] or facts[k].state != "ok" or q == lead)]
    versions = hypotheses(alert, facts)
    pairs = list(combinations(versions, 2))
    total = sum(a["weight"] * b["weight"] for a, b in pairs)
    checks = []
    for q in candidates:
        if q in BASE:
            split = sum(a["weight"] * b["weight"] for a, b in pairs
                        if (q in a["pattern"]) != (q in b["pattern"]))
            value = split / total
            why = "Различить версии «" + versions[0]["title"] + "» и «" + next(
                v["title"] for v in versions if (q in v["pattern"]) != (q in versions[0]["pattern"])
            ) + "»"
        else:
            key = next(k for k, check in PIVOT.items() if check == q)
            value = 1 + (facts[key].state == "risk") + (key == PRIMARY[alert.rule]) * 0.4
            if q == lead:
                value += 0.5
            why = "Перепроверить источник «" + LABEL[key] + "»"
        checks.append(dict(probe=q, priority=round(value / COST[q], 5), why=why))
    return sorted(checks, key=lambda c: -c["priority"])


def issues(alert: Alert, facts: Facts) -> list[str]:
    missing = [f"Получить данные из источника «{LABEL[k]}»" for k in BASE if k not in facts]
    missing.extend(f"Повторить проверку «{LABEL[k]}»" for k, o in facts.items()
                   if o.state == "unknown" and k in BASE)
    for k, o in facts.items():
        if (o.query.probe != k or o.query.alert_id != alert.id or o.query.node != alert.node
                or o.query.session != alert.session or o.raw.get("session", alert.session) != alert.session):
            missing.append(f"Проверить, относится ли запись «{LABEL[k]}» к этому сеансу")
        if o.state != "unknown":
            try:
                valid = _record_ok(k, o, alert)
            except (KeyError, TypeError, AttributeError, ValueError, OverflowError, OSError):
                valid = False
            if not valid:
                missing.append(f"Перепроверить источник «{LABEL[k]}». Данные неполны или расходятся с его оценкой")
    if missing:
        return list(dict.fromkeys(missing))
    raw = {k: v.raw for k, v in facts.items()}
    if raw[P.PROCESS]["pid"] != raw[P.NETWORK]["pid"]:
        missing.append("Уточнить, какая программа открыла соединение. Номера процессов различаются")
    if raw[P.LOGINS]["actor"] != raw[P.PERMIT]["actor"]:
        missing.append("Сверить владельца сессии с исполнителем заявки")
    if raw[P.PERMIT]["node"] != alert.node or raw[P.PERMIT]["rule"] != alert.rule:
        missing.append("Проверить область действия заявки")
    if alert.rule == Rule.ACCESS and raw[P.LOGINS]["failed_before"] < 5:
        missing.append("Проверить историю входов. Журнал не подтверждает пять отказов до входа")
    links = raw[P.NETWORK]["links"]
    if len({link["tx"] for link in links}) != len(links):
        missing.append("Проверить повторяющиеся номера отправок")
    if any(_when(raw[P.PERMIT]["at"]) > _when(link["sent_at"]) for link in links):
        missing.append("Найти согласование, которое действовало до отправки файла")
    # OS process creation time can be rounded to whole seconds by the platform.
    if any(raw[P.PROCESS]["created"] > _when(link["read_at"]) + 1
           or _when(raw[P.LOGINS]["at"]) > _when(link["read_at"]) for link in links):
        missing.append("Сверить время входа и запуска программы со временем чтения файла")
    for key, extra in PIVOT.items():
        needed = key == PRIMARY[alert.rule] or facts[key].state == "risk"
        if extra not in facts or facts[extra].state == "unknown":
            if needed:
                missing.append(f"Нужна проверка «{LABEL[extra]}»")
            continue
        if facts[key].source == facts[extra].source:
            missing.append(f"Найти второе подтверждение. «{LABEL[key]}» и «{LABEL[extra]}» ссылаются на один источник")
        a, b = raw[key], raw[extra]
        if key == P.NETWORK:
            deliveries = _deliveries(alert, facts)
            match = bool(deliveries) and len(deliveries) == len(a["links"]) == len(b["receipts"])
            if alert.rule == Rule.TRANSFER and sum(r["bytes"] for r in b["receipts"]) < 262144:
                missing.append("Проверить объём передачи. В квитанциях меньше 256 КиБ")
            if len({d["receipt"] for d in deliveries}) != len(deliveries):
                missing.append("Проверить повторяющиеся номера квитанций")
            if len({d["tx"] for d in deliveries}) != len(deliveries):
                missing.append("Проверить уникальность передач")
            for d in deliveries:
                if d["attribution"] == "unknown":
                    missing.append(f"Сверить номер передачи с квитанцией {d['recipient']} и установить отправителя")
                elif d["attribution"] == "time_conflict":
                    missing.append("Проверить время чтения, отправки и приёма")
                elif d["attribution"] != "linked":
                    missing.append("Сверить содержимое файла и реквизиты квитанции")
                if d["permission"] == "unknown":
                    missing.append("Восстановить права на момент приёма")
        elif key == P.FILES:
            match = a["after"] == b["observed_sha256"] and a["after"] != a["before"]
        else:
            match = a["actor"] == b["actor"] and a["success"]
        if facts[key].state != facts[extra].state or not match:
            missing.append(f"Устранить противоречие между «{LABEL[key]}» и «{LABEL[extra]}»")
    return list(dict.fromkeys(missing))


def _deliveries(alert, facts):
    if P.RECEIPT not in facts:
        return []
    try:
        return trace_deliveries(alert, facts)["rows"]
    except (KeyError, TypeError, ValueError, sqlite3.Error):
        # An incomplete adapter record is a gap, never positive evidence.
        return []


def decide(alert: Alert, facts: Facts) -> dict:
    gaps = issues(alert, facts)
    risks = [k for k in PIVOT if k in facts and facts[k].state == "risk"]
    primary = PRIMARY[alert.rule]
    focus = primary if primary in risks or not risks else risks[0]
    denied = P.PERMIT in facts and facts[P.PERMIT].state == "risk"
    refs = [facts[k].ref for k in (focus, PIVOT[focus], P.PERMIT)
            if k in facts and facts[k].state != "unknown"]
    mixed = False
    other = ""
    if not gaps and P.NETWORK in risks:
        outcomes = _deliveries(alert, facts)
        mixed = {row["permission"] for row in outcomes} == {"denied", "allowed"}
        other = ", ".join(sorted({row["recipient"] for row in outcomes if row["recipient"] != "vault"}))
    if not gaps and risks and (denied or mixed) and facts[P.PROCESS].state == "risk":
        verdict = "attack"
        severity = "critical" if len(risks) > 1 or P.NETWORK in risks else "high"
        if mixed:
            reason = ("Заявка разрешала отправку в vault. При ручном запуске тот же файл "
                      f"ушёл за пределы разрешённого маршрута на {other}.")
            focus = P.NETWORK
            refs = [facts[k].ref for k in (P.NETWORK, P.RECEIPT, P.FILES, P.PERMIT)]
        else:
            outcome = {
                P.NETWORK: f"Квитанция подтверждает доставку файла на {other} за пределами разрешённого маршрута.",
                P.FILES: "Версия файла отличается от согласованной сборки.",
                P.LOGINS: "Вход состоялся без второго подтверждения.",
            }[focus]
            reason = outcome + " Заявка отклонена, но программу запустили вручную."
        refs += [facts[P.PROCESS].ref]
        actions = ["Сверить доказательства и решить, завершать ли тестовый сеанс.", *(ACTION[key] for key in risks)]
    elif not gaps and not risks and not denied:
        verdict, severity = "false_positive", "low"
        title = ("Ручная работа по заявке" if facts[P.PROCESS].state == "risk"
                 else NORMAL_TITLE[alert.rule])
        check = {
            P.NETWORK: "Получение подтвердило только разрешённое хранилище vault.",
            P.FILES: "Содержимое файла совпало с проверенной сборкой.",
            P.LOGINS: "После серии отказов владелец сеанса прошёл второй этап входа.",
        }[primary]
        reason = f"{title}. {check} Заявка согласована."
        actions = ["Закрыть тревогу и приложить номер согласованной заявки."]
    else:
        verdict = "review"
        severity = "high" if risks or denied else "medium"
        if not gaps:
            if denied and risks:
                gaps = ["Проверить, почему планировщик запустил запрещённую операцию"]
            elif risks:
                gaps = ["Исключить ошибку настройки и проверить причину отклонения от заявки"]
            else:
                gaps = ["Уточнить причину запрета операции при штатной телеметрии"]
        reason = "Для решения не хватает подтверждения. " + gaps[0] + "."
        actions = [g + "." for g in gaps]
        if mixed and not denied:
            reason = ("Программа запустилась по расписанию. Одна копия пришла в разрешённое "
                      f"хранилище vault, ещё одна — на {other}. Причина второй отправки неизвестна.")
            actions = ["Сверьте список адресатов задания с заявкой. Уточните, кто добавил второй адрес."]
            gaps = ["Установить причину появления второго адресата"]
        absent = next((k for k in MISSING_SOURCE if (k not in facts or facts[k].state=="unknown")
                       and any("«"+LABEL[k]+"»" in g for g in gaps)), None)
        if absent:
            reason, suggestion = MISSING_SOURCE[absent]
            actions = [suggestion, *(a for a in actions if "«"+LABEL[absent]+"»" not in a)]
        incomplete = next((r for r in _deliveries(alert, facts) if not r.get("tx")), None)
        if incomplete:
            reason = (f"В квитанции {incomplete['receipt']} от {incomplete['recipient']} нет номера передачи. "
                      "Файл получен, но связать его с конкретной отправкой пока нельзя.")
            actions = ["Запросить полную квитанцию у получателя и сверить номер с журналом отправки.",
                       *(a for a in actions if not a.startswith("Сверить номер передачи"))]
    return dict(verdict=verdict, severity=severity, reason=reason, gaps=gaps,
                evidence=refs, actions=actions, focus=focus)


def explain(alert: Alert, facts: Facts, result: dict) -> list[dict]:
    """Short, evidence-linked findings. Never promote a source's free text to proof."""
    steps = []

    def add(title, body, state, *keys):
        steps.append(dict(title=title, text=body, state=state,
                          refs=[facts[k].ref for k in keys if k in facts]))

    primary = PRIMARY[alert.rule]
    trigger = {
        Rule.TRANSFER: "Сработало правило выгрузки от 256 КиБ. Нужно проверить, кто получил файл.",
        Rule.CHANGE: "Изменился файл настроек. Нужно сверить новую версию с утверждённой сборкой.",
        Rule.ACCESS: "За серией отказов последовал вход. Нужно проверить второй фактор.",
    }[alert.rule]
    state = facts[primary].state if primary in facts else "unknown"
    add("Что вызвало тревогу", trigger, state, primary)

    if result["verdict"] == "review":
        # For partial evidence, distinguish a receipt from proof of who sent the file.
        if result["deliveries"] and any(d["attribution"] == "unknown" for d in result["deliveries"]):
            add("Где теряется связь", "Получатель оставил квитанцию. Связать каждую копию "
                "с конкретной программой пока нельзя.", "unknown", P.RECEIPT, P.NETWORK, P.PROCESS)
        elif not issues(alert, facts):
            add("Что требует уточнения", "Источники подтвердили отклонение от заявки. "
                "Причиной могла быть и ошибка настройки.", "unknown", P.PERMIT, P.PROCESS,
                result["focus"], PIVOT[result["focus"]])
        add("Что проверить дальше", result["actions"][0], "unknown",
            *(key for key, obs in facts.items() if obs.state == "unknown"))
        if not steps[-1]["refs"]:
            steps[-1]["refs"] = list(result["evidence"])
        return steps

    raw = {k: o.raw for k, o in facts.items()}
    manual = raw[P.PROCESS]["origin"] == "console"
    launch = "вручную" if manual else "по расписанию"
    authorized = raw[P.PERMIT]["decision"] == "approved"
    ticket = "согласована" if authorized else "отклонена"
    add("Кто выполнил операцию",
        f"Запуск {launch} в сеансе {raw[P.LOGINS]['actor']}. "
        f"Заявка {raw[P.PERMIT]['ticket']} для этой учётной записи {ticket}.",
        "ok" if authorized else "risk", P.LOGINS, P.PROCESS, P.PERMIT)

    focus = result["focus"]
    risk = facts[focus].state == "risk"
    if focus == P.NETWORK:
        outcomes = result["deliveries"]
        destinations = ", ".join(sorted({row["recipient"] for row in outcomes}))
        detail = ("Одобрение действует только для vault. Ещё один получатель в заявку не входит."
                  if {row["permission"] for row in outcomes} == {"denied", "allowed"}
                  else "Номера передачи и содержимое совпали с данными отправителя.")
        add("Кто получил файл", f"Получатели по квитанциям — {destinations}. {detail}",
            facts[focus].state, P.NETWORK, P.RECEIPT, P.FILES, P.PROCESS)
    elif focus == P.FILES:
        comparison = "отличается от эталона" if risk else "совпадает с эталоном"
        add("Проверка содержимого",
            f"Файл {raw[P.FILES]['file']} изменился. Его контрольная сумма {comparison}.",
            facts[focus].state, P.FILES, P.RELEASE)
    else:
        proof = ("Вход состоялся, хотя служба подтверждения не выдавала второй фактор."
                 if risk else "Журнал входа и провайдер подтвердили второй этап входа.")
        add("Проверка входа", proof, facts[focus].state, P.LOGINS, P.MFA)
    return steps


def verify(alert: Alert, facts: Facts) -> dict:
    """Replay after masking each observation, without new network or model calls."""
    result = decide(alert, facts)
    result["deliveries"] = _deliveries(alert, facts)
    result["explanation"] = explain(alert, facts, result)
    result["sensitivity"] = [
        dict(probe=k, ref=obs.ref, without=decide(alert, {p: v for p, v in facts.items()
                                                       if p != k})["verdict"])
        for k, obs in facts.items() if obs.state != "unknown"
    ]
    result["hypotheses"] = [{k: v for k, v in item.items() if k not in ("pattern", "weight")}
                            for item in hypotheses(alert, facts)]
    return result
