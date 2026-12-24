"""Reconcile office-style document transfers without guessing a verdict.

Authorization is evaluated at send time using half-open intervals [from, until).
Each receipt is preserved, including unlinked and ambiguous receipts. Repeated
transfer IDs are never resolved by choosing the first matching row.
"""
from collections import defaultdict
from datetime import datetime, timezone

from fabric import Table

REQUIRED = {
    "transfers": "tx run_id document recipient sent_at",
    "processes": "run_id actor node pid program started_at",
    "documents": "document filename bytes",
    "approvals": "ticket actor document recipient valid_from valid_until",
    "receipts": "receipt tx document service bytes accepted_at",
}
COLUMNS = tuple(("tx node pid run_id actor program document filename recipient sent_at "
                 "receipt accepted_at ticket valid_until permission attribution finding "
                 "explanation refs").split())
MAX_RESULTS = 200


def compatible(catalog) -> bool:
    tables = {t.name: t for t in catalog.tables}
    if len(catalog.alerts) != 1:
        return False
    for name, fields in REQUIRED.items():
        if name not in tables:
            return False
        missing = set(fields.split()) - set(tables[name].columns)
        # A declared empty receipts table has only the standard nullable columns.
        if missing and not (name == "receipts" and missing == {"document"} and
                            getattr(catalog, "metadata", {}).get("tables", {}).get(name) == 0):
            return False
    return True


def _instant(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _valid(v):
    return type(v) is int or (isinstance(v, str) and bool(v.strip()))


def _index(rows, *columns):
    index = defaultdict(list)
    for row in rows:
        values = tuple(row.get(k) for k in columns)
        if all(_valid(v) for v in values):
            index[values[0] if len(values) == 1 else values].append(row)
    return index


def _rows(catalog):
    if not compatible(catalog):
        raise ValueError("Для сверки нужны отправки, процессы, документы, заявки и квитанции одного снимка.")
    scope = next(iter(catalog.alerts))
    return {table.name: [dict(row, _ref=f"{table.name}:{i}")
                         for i, row in enumerate(table.read(scope), 1)]
            for table in catalog.tables if table.name in REQUIRED}


def _one(rows):
    return rows[0] if len(rows) == 1 else {}


def _permission(approvals, sent, tickets):
    """Find a unique applicable grant, or the nearest boundary outside its window."""
    if not sent or not approvals:
        return "unknown", {}
    intervals = []
    for row in approvals:
        start, end = _instant(row["valid_from"]), _instant(row["valid_until"])
        ticket = row["ticket"]
        if (not start or not end or start >= end or not _valid(ticket)
                or len(tickets.get(ticket, ())) != 1
                or row.get("decision", "approved") not in ("approved", "allowed", "granted")):
            return "unknown", {}
        intervals.append((start, end, row))
    current = [r for start, end, r in intervals if start <= sent < end]
    if current:
        return ("allowed", current[0]) if len(current) == 1 else ("unknown", {})
    if all(end <= sent for _, end, _ in intervals):
        boundary = max(end for _, end, _ in intervals)
        expired = [r for _, end, r in intervals if end == boundary]
        if len(expired) == 1:
            return "expired", expired[0]
    if all(sent < start for start, _, _ in intervals):
        boundary = min(start for start, _, _ in intervals)
        future = [r for start, _, r in intervals if start == boundary]
        if len(future) == 1:
            return "early", future[0]
    return "unknown", {}


def _match(t, r, processes, documents, repeated, duplicate_receipt):
    if repeated:
        return "conflict", "Номер передачи повторяется. Нельзя уверенно сопоставить отправку с квитанцией."
    if not t:
        return "unknown", "Есть квитанция, но найти соответствующую отправку не удалось."
    if not _valid(t["tx"]):
        return "unknown", "В записи об отправке нет номера передачи."
    if duplicate_receipt:
        return "conflict", "Квитанции неоднозначны. Проверьте повторы и номера передач."
    if len(processes) > 1 or len(documents) > 1:
        return "conflict", "Идентификатор запуска или документа встречается несколько раз."
    if not processes or not documents:
        return "unknown", "Для проверки отправки нужна запись о процессе и экземпляре документа."
    proc, doc = processes[0], documents[0]
    if not all(_valid(proc[k]) for k in ("actor", "program", "pid", "node")):
        return "unknown", "Нет полных данных о запуске программы."
    sent, started = _instant(t["sent_at"]), _instant(proc["started_at"])
    if not sent or not started:
        return "unknown", "Уточните время запуска и отправки, включая часовой пояс."
    if started > sent:
        return "conflict", "Программа запущена позже отправки. Проверьте часы узла и номер запуска."
    if not r:
        return "missing", "Есть запись об отправке. Без квитанции получение файла не подтверждено."
    if not all(_valid(v) for v in (r["receipt"], r["document"], r["service"], t["recipient"])):
        return "unknown", "Для сверки не хватает номера квитанции, документа или получателя."
    accepted = _instant(r["accepted_at"])
    if not accepted:
        return "unknown", "Время приёма неизвестно или указано без часового пояса."
    if accepted < sent:
        return "conflict", "Квитанция датирована раньше отправки. Проверьте время в источниках."
    if t["document"] != r["document"] or t["recipient"] != r["service"]:
        return "conflict", "В квитанции указан другой документ или получатель."
    if any(type(row["bytes"]) is not int or row["bytes"] <= 0 for row in (doc, r)):
        return "unknown", "Не хватает данных об объёме файла для сверки."
    if doc["bytes"] != r["bytes"]:
        return "conflict", "Объём принятого файла отличается от размера документа."
    fingerprint = doc.get("content_sha256") or doc.get("sha256")
    if fingerprint:
        if not r.get("content_sha256"):
            return "unknown", "В квитанции отсутствует контрольная сумма файла."
        if fingerprint != r["content_sha256"]:
            return "conflict", "Контрольные суммы документа и принятого файла расходятся."
    return "linked", ""


def _finding(attribution, permission, reason):
    if attribution != "linked":
        return ("unconfirmed" if attribution == "missing" else "review"), reason
    if permission == "expired":
        return "late_delivery", "Получатель подтвердил приём. Документ отправили после окончания разрешения."
    if permission == "early":
        return "review", "Документ отправили до начала разрешённого срока. Получатель подтвердил приём."
    if permission == "allowed":
        return "allowed", "На момент отправки разрешение действовало. Получатель подтвердил приём."
    return "review", "Приём подтверждён. Проверьте, какое разрешение действовало при отправке."


def audit(catalog) -> list[dict]:
    data = _rows(catalog)
    processes = _index(data["processes"], "run_id")
    documents = _index(data["documents"], "document")
    grants = _index(data["approvals"], "actor", "document", "recipient")
    tickets = _index(data["approvals"], "ticket")
    transfers = _index(data["transfers"], "tx")
    receipts = _index(data["receipts"], "tx")
    receipt_ids = _index(data["receipts"], "receipt")
    findings = []

    def report(t, r):
        tx = t.get("tx") if t else r["tx"]
        candidates = transfers.get(tx, []) if _valid(tx) else []
        repeated = len(candidates) > 1
        duplicates = bool(r and (len(receipts.get(tx, ())) > 1 or
                                  len(receipt_ids.get(r["receipt"], ())) > 1))
        runs = processes.get(t.get("run_id"), []) if _valid(t.get("run_id")) else []
        proc = _one(runs)
        doc_id = t.get("document") if t else r["document"]
        docs = documents.get(doc_id, []) if _valid(doc_id) else []
        actor = proc.get("actor")
        recipient = t.get("recipient") if t else r["service"]
        key = actor, doc_id, recipient
        approvals = grants.get(key, []) if all(_valid(k) for k in key) else []
        permission, grant = _permission(approvals, _instant(t.get("sent_at")), tickets)
        attribution, reason = _match(t, r, runs, docs, repeated, duplicates)
        finding, explanation = _finding(attribution, permission, reason)
        evidence = [t, r, *runs, *docs, *approvals]
        if repeated and not t:
            evidence.extend(candidates)
        if duplicates:
            if _valid(tx):
                evidence.extend(receipts.get(tx, ()))
            if _valid(r["receipt"]):
                evidence.extend(receipt_ids.get(r["receipt"], ()))
        refs = list(dict.fromkeys(row["_ref"] for row in evidence if row))
        findings.append(dict(
            tx=tx, node=proc.get("node"), pid=proc.get("pid"), run_id=t.get("run_id"),
            actor=actor, program=proc.get("program"), document=doc_id,
            filename=_one(docs).get("filename"), recipient=recipient, sent_at=t.get("sent_at"),
            receipt=r.get("receipt"), accepted_at=r.get("accepted_at"), ticket=grant.get("ticket"),
            valid_until=grant.get("valid_until"), permission=permission, attribution=attribution,
            finding=finding, explanation=explanation, refs=refs,
        ))

    # Start with receipts so even at the Fabric limit no accepted copy is discarded.
    for r in data["receipts"]:
        matches = transfers.get(r["tx"], []) if _valid(r["tx"]) else []
        report(_one(matches), r)
    for t in data["transfers"]:
        if len(findings) >= MAX_RESULTS:
            break
        if not _valid(t["tx"]) or not receipts.get(t["tx"]) or len(transfers[t["tx"]]) > 1:
            report(t, {})
    return findings


def view(catalog) -> Table:
    """Lazy projection for callers that opt in. Raw sources remain untouched."""
    def read(scope):
        if scope not in catalog.alerts:
            raise ValueError("Снимок не найден.")
        for item in audit(catalog):
            yield {**item, "refs": ", ".join(item["refs"])}
    return Table("journal", COLUMNS, read)
