"""Remove one observed value at a time and rerun the same transfer audit."""
from fabric import Table

from . import reconcile
from .catalog import Catalog
from .datasets import _BundleCatalog


# The filename is a useful control: the audit identifies a document by its
# identifier and verifies its size, not the display name of the file.
_CHECKS = (
    ("receipts", "receipt", "номер квитанции",
     "Получение файла нельзя подтвердить без номера квитанции."),
    ("approvals", "valid_until", "время окончания разрешения",
     "Теперь нельзя установить, действовало ли разрешение при отправке."),
    ("processes", "run_id", "номер запуска программы",
     "Нельзя связать отправку с конкретным запуском программы."),
    ("documents", "bytes", "размер документа",
     "Нельзя сравнить размер документа с объёмом из квитанции."),
    ("transfers", "sent_at", "время отправки",
     "Нельзя проверить срок разрешения и порядок событий."),
    ("processes", "pid", "номер процесса",
     "В записи о запуске не хватает номера процесса."),
    ("receipts", "accepted_at", "время получения",
     "Нельзя сопоставить время приёма и отправки."),
    ("approvals", "valid_from", "время начала разрешения",
     "Неясно, успело ли разрешение вступить в силу."),
    ("receipts", "content_sha256", "контрольную сумму из квитанции",
     "Нельзя сравнить контрольные суммы отправленного и принятого файлов."),
    ("documents", "filename", "название файла", ""),
)


def _observations(catalog):
    if (not isinstance(catalog, _BundleCatalog) or not getattr(catalog, "reconciled", False)
            or not reconcile.compatible(catalog)):
        raise ValueError("Выберите снимок с доступной сверкой передач.")
    scope = catalog.metadata["id"]
    # No generated journal, unrelated tables, or extra calls to an adapter per trial.
    return {t.name: (t.columns, {f"{t.name}:{i}": dict(row)
                                for i, row in enumerate(t.read(scope), 1)})
            for t in catalog.tables if t.name in reconcile.REQUIRED}


def _resolve(data, tx):
    # A text parameter must not silently pick one of the JSON keys 1 and "1".
    def ids(table):
        return [r["tx"] for r in data[table][1].values()
                if type(r.get("tx")) in (str, int) and str(r["tx"]) == tx]

    sent, received = ids("transfers"), ids("receipts")
    if not sent:
        raise ValueError("Отправка с таким номером не найдена.")
    if len(sent) != 1 or len(received) > 1 or (received and received != sent):
        raise ValueError("Номер передачи неоднозначен. Проверьте повторы в отправках и квитанциях.")
    return sent[0]


def _audit(scope, data, tx, masked_ref=None, field=None):
    # One independent catalog per run. Rows are flat JSON, so a fresh dict is
    # sufficient to isolate each observation, including unchanged rows.
    def adapter(name, columns, rows):
        def read(key):
            if key != scope:
                raise ValueError("Неизвестный снимок.")
            for ref, row in rows.items():
                isolated = row.copy()
                if ref == masked_ref:
                    isolated[field] = None
                yield isolated
        return Table(name, columns, read)

    copy = Catalog({scope: None}, {scope: {}})
    copy.tables = [adapter(name, *parts) for name, parts in data.items()]
    copy.metadata = {"tables": {name: len(rows) for name, (_, rows) in data.items()}}
    matches = [r for r in reconcile.audit(copy)
               if type(r["tx"]) is type(tx) and r["tx"] == tx]
    if len(matches) != 1:
        raise ValueError("В журнале нет единственной записи об этой передаче. Сузьте снимок.")
    return matches[0]


def _facts(data, original):
    for table, field, label, consequence in _CHECKS:
        rows = data[table][1]
        refs = [ref for ref in original["refs"] if ref in rows]
        if table == "approvals" and original["ticket"] is not None:
            refs = [ref for ref in refs if rows[ref]["ticket"] == original["ticket"]]
        # Never choose an arbitrary row among conflicting process/document IDs.
        if len(refs) != 1:
            continue
        ref = refs[0]
        value = rows[ref].get(field)
        if value is None or isinstance(value, str) and not value.strip():
            continue
        yield ref, table, field, label, consequence


def evaluate(catalog: Catalog, tx: str) -> dict:
    """Compare findings, not verdicts. Never fill in a missing piece of evidence."""
    if not isinstance(tx, str) or not tx.strip():
        raise ValueError("Укажите номер передачи.")
    data = _observations(catalog)
    scope = catalog.metadata["id"]
    key = _resolve(data, tx)
    original = _audit(scope, data, key)
    before = original["finding"]
    trials = []
    for ref, table, field, label, consequence in _facts(data, original):
        result = _audit(scope, data, key, ref, field)
        after = result["finding"]
        if before == after and field == "filename" and before in ("allowed", "late_delivery"):
            reason = "Вывод сохранился. Для сверки используются номер и размер документа."
        elif before == after:
            reason = "Вывод сохранился. " + result["explanation"]
        elif after == "review" and before in ("allowed", "late_delivery") and consequence:
            reason = consequence
        else:
            reason = result["explanation"]
        trials.append(dict(ref=ref, table=table, field=field, before=before, after=after,
                           changed=before != after, explanation=f"Скрыли {label}. {reason}"))
    return dict(tx=tx, original=before, trials=trials)
