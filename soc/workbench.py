"""Case comparison and reproducible, read-only evidence experiments."""
from typing import Literal

from pydantic import Field

from .catalog import Catalog
from .domain import Model, Probe
from .reasoning import verify


class Replay(Model):
    hide: list[str] = Field(default_factory=list, max_length=8)
    lose_receipt_link: bool = False


class AnalystUpdate(Model):
    state: Literal["working", "escalated", "closed"]
    note: str = Field(default="", max_length=480)
    revision: int = Field(ge=0)


def replay(report, request: Replay):
    """Reconstruct from checksummed records, never writing to the original case."""
    session = Catalog.archive([report])
    event_id = report["alert"]["id"]
    alert = session.alerts[event_id]
    rows = session.facts[event_id]
    available = {row.ref for row in rows.values()}
    if set(request.hide) - available:
        raise ValueError("Факт не принадлежит этому делу")
    selected = {key: row for key, row in rows.items() if row.ref not in request.hide}
    if request.lose_receipt_link:
        if Probe.RECEIPT not in selected or not selected[Probe.RECEIPT].raw.get("receipts"):
            raise ValueError("Нет квитанции для эксперимента")
        receipt = selected[Probe.RECEIPT].model_copy(deep=True)
        receipt.raw["receipts"][-1]["tx"] = None
        selected[Probe.RECEIPT] = receipt
    result = verify(alert, selected)
    return dict(original=report["verdict"], original_checksum=report["checksum"],
                modified=bool(request.hide or request.lose_receipt_link),
                same_verdict=result["verdict"] == report["verdict"],
                **result)


def features(report):
    known = {r["probe"]:r["raw"] for r in report["observations"] if r["state"] != "unknown"}
    def field(k, v):
        return known.get(k, {}).get(v)
    def label(k, v, options):
        return options.get(field(k,v))
    receive = field("receipt", "receipts")
    linked = None
    if receive:
        linked = "Все номера есть" if all(r.get("tx") for r in receive) else "Потерян номер передачи"
    return {
        "Узел": report["alert"]["node"],
        "Учётная запись": field("logins","actor"),
        "Программа": field("process","program"),
        "Запуск": label("process","origin",{"scheduler":"По расписанию", "console":"Вручную"}),
        "Второй фактор": label("logins","second_factor", {"verified":"Подтверждён","bypassed":"Пропущен"}),
        "Получатели": field("network","service"),
        "Файл": next(({"ok":"Соответствует образцу","risk":"Отличается от образца"}.get(o["state"])
                       for o in report["observations"] if o["probe"]=="files"), None),
        "Работы":label("permit","decision",{"approved":"Согласованы","denied":"Запрещены"}),
        "Квитанции": linked,
    }


def comparisons(report, archive):
    # The ranking uses shared context and observed operations, not the previous answer.
    current = features(report)
    matches = []
    for item in archive:
        if item["alert"]["id"] == report["alert"]["id"]:
            continue
        other = features(item)
        same = [k for k, v in current.items() if v and v == other[k]]
        if not ({"Узел", "Учётная запись"} & set(same)):
            continue
        changed = [dict(field=k, current=v, previous=other[k]) for k,v in current.items()
                   if v != other[k]]
        matches.append(dict(id=item["alert"]["id"], number=item["number"], same=same,
                            title=item["title"], verdict=item["verdict"],
                            at=item["alert"]["occurred_at"], changed=changed))
    matches.sort(key=lambda m: (not m["changed"], -len(m["same"]), -m["number"]))
    return dict(current=current, matches=matches[:12])
