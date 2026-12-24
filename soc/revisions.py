"""Local, append-only training history for four receipt-time decisions.

All wall times refer to one simulated day. A correction changes effective time,
never the knowledge time of an existing decision. Preview only reads the store.
"""
from contextlib import closing
from hashlib import sha256
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, StrictBool

from .domain import digest, Model, now


_CLOCK = r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"
_EVENT = r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$"
_RULE = "receipt-v1"
_KEY = secrets.token_bytes(32)
_RECEIPTS = (
    ("D841","R16","X","11:58"), ("D842","R17","X","12:03"),
    ("D843","R18","X","12:04"), ("D844","R19","Y","12:05"),
)
_SCOPE = {"G7":("X",("D841","D842","D843")), "B9":("X",("D843",)),
          "Q2":("Y",("D844",)), "C8":("X",("D842",))}
_CHANGE = {"initial":"Исходный реестр", "revoke":"Уточнён отзыв G7",
           "grant":"Уточнено отдельное право C8 на D842", "reset":"Восстановлены исходные условия"}


class Correction(Model):
    base_version: int = Field(ge=1,strict=True)
    action: Literal["revoke","grant","reset"]
    effective_at: str | None = Field(None,pattern=_CLOCK)
    complete: StrictBool = True
    event_id: str | None = Field(None,pattern=_EVENT)


class Confirmation(Correction):
    event_id: str = Field(pattern=_EVENT)
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: StrictBool


def _time(version):
    minutes = 12*60+6+(version-1)*3
    if minutes>=24*60:
        raise ValueError("Завершились учебные сутки. Для нового опыта используйте другой журнал.")
    return f"{minutes//60:02d}:{minutes%60:02d}"


def _event(p):
    effective = None if p.action=="reset" else (p.effective_at or ("12:00" if p.action=="revoke" else "12:02"))
    if effective and effective>_time(p.base_version+1):
        raise ValueError("Укажите время не позднее поступления уточнения.")
    change = dict(base_version=p.base_version,action=p.action,effective_at=effective,
                  complete=True if p.action=="reset" else p.complete)
    return dict(**change,event_id=p.event_id or "event-"+digest(change)[:24])


def _registry(previous, change, version):
    rights = {r["id"]:r for r in previous.get("registry",())}
    if change["action"] in ("initial","reset"):
        rights = {}
        keys = ("G7","B9","Q2")
    else:
        keys = ("G7",) if change["action"]=="revoke" else ("C8",)
    for key in keys:
        recipient,docs = _SCOPE[key]
        earlier = next((r for r in previous.get("registry",()) if r["id"]==key),None)
        if change["action"]=="reset" and key!="G7":
            rights[key] = earlier
            continue
        rights[key] = dict(id=key,recipient=recipient,documents=list(docs),action="receive",
                           valid_from=change["effective_at"] if key=="C8" else "00:00",
                           valid_until=change["effective_at"] if key=="G7" else None,
                           version=version,previous_version=earlier["version"] if earlier else None,
                           event_id=change["event_id"],known_at=_time(version))
    return list(rights.values())


def _dependent(previous,action):
    """A saved search is a dependency even when it previously found no row."""
    if action=="initial":
        return True
    changed = {"grant":("C8",),"revoke":("G7",),"reset":("G7","C8")}[action]
    watch = previous["watch"]
    return any(key in previous["rights"] or (
        watch["action"]=="receive" and watch["recipient"]==_SCOPE[key][0] and
        watch["document"] in _SCOPE[key][1]) for key in changed)


def _assess(fact,prior,registry,change,version):
    doc,receipt,person,at = fact
    relevant = [r for r in registry if person==r["recipient"] and doc in r["documents"]
                and r["action"]=="receive"]
    rights = [r["id"] for r in relevant if r["valid_from"]<=at and
              (r["valid_until"] is None or at<r["valid_until"])]
    old = prior.get("rights",[])
    lost = [k for k in old if k not in rights]
    added = [k for k in rights if k not in old]
    complete = change["complete"]
    closed = bool(rights and complete)
    verdict = "false_positive" if closed else "review"
    if not prior:
        effect = "initial"
    elif verdict!=prior["verdict"]:
        effect = "closed" if closed else "reopened"
    elif lost or added or complete!=prior["complete"]:
        effect = "basis_changed"
    else:
        effect = "unchanged"
    notes = [f"Получатель {person} принял {doc} в {at}. Квитанция {receipt}."]
    for r in relevant:
        key = r["id"]
        if r["valid_until"] is not None:
            if at<r["valid_until"]:
                notes.append(f"Документ получен до отзыва {key} в {r['valid_until']}.")
            else:
                notes.append(f"Право {key} прекратилось в {r['valid_until']}.")
        if r["valid_from"]>at:
            notes.append(f"Право {key} действует только с {r['valid_from']}.")
    if not complete:
        claim = "unknown"
        notes.append("Полнота реестра для этой операции не подтверждена. Окончательный вывод о праве отложен.")
        follow = "Запросить полную историю прав и исключений на момент приёма."
    elif rights:
        claim = "allowed"
        if rights==["B9"]:
            notes.append("Отдельное право B9 разрешало получить именно D843.")
        else:
            notes.append("На момент приёма действовало " + " или ".join(rights) + ".")
        follow = "Сохранить подтверждённые основания и отслеживать новые уточнения реестра."
    else:
        claim = "not_authorized"
        notes.append("В полном реестре нет действующего разрешения на этот приём. Причина пока не установлена.")
        follow = "Проверить решение сервиса выдачи и версию его локального реестра. Сверить сеанс с заданием."
    # Only pseudonymous references are retained. No document contents are needed.
    refs = [receipt,f"transfer-{doc}",f"process-{doc}",f"session-{doc}",f"job-{doc}",
            f"coverage-{doc}-v{version}"]+[f"{r['id']}-v{r['version']}" for r in relevant]
    return dict(document=doc,receipt=receipt,recipient=person,received_at=at,rights=rights,
                previous_rights=old,lost=lost,added=added,surviving=[k for k in rights if k in old],
                previous_verdict=prior.get("verdict"),verdict=verdict,status="closed" if closed else "review",
                checked=True,complete=complete,decision_version=prior.get("decision_version",0)+1,
                previous_decision_version=prior.get("decision_version"),registry_version=version,
                known_at=_time(version),rule=_RULE,effect=effect,claim=claim,
                severity="low" if closed else "medium" if not complete else "high",
                reason=" ".join(notes),next_action=follow,refs=refs,
                question=f"Было ли у {person} отдельное право получить {doc} в {at}?",
                watch=dict(document=doc,recipient=person,action="receive",at=at),
                supports=[dict(right=k,required=refs[:6]+[next(ref for ref in refs if ref.startswith(k+"-"))])
                          for k in rights] if complete else [])


def _calculate(previous,change):
    version = change["base_version"]+1
    when = _time(version)
    registry = _registry(previous,change,version)
    prior = {r["document"]:r for r in previous.get("cases",())}
    trace, cases = [],[]
    def note(step,detail,refs,doc=None):
        trace.append(dict(seq=len(trace)+1,step=step,at=when,detail=detail,refs=refs,document=doc))
    title = _CHANGE[change["action"]]
    note("Прочитана версия реестра",title+(
        f". Время действия — {change['effective_at']}." if change["effective_at"] else "."),[change["event_id"]])
    candidates = [d for d,*_ in _RECEIPTS if _dependent(prior.get(d),change["action"])]
    note("Найдены зависимые решения","Проверяются основания и сохранённые вопросы о дополнительных правах.",
         candidates)
    for fact in _RECEIPTS:
        doc = fact[0]
        old = prior.get(doc,{})
        if doc not in candidates:
            # This is a projection of the old decision, not a new execution.
            cases.append(dict(old,checked=False,effect="untouched",previous_verdict=old["verdict"],
                              previous_rights=old["rights"],lost=[],added=[],surviving=old["rights"]))
            continue
        case = _assess(fact,old,registry,change,version)
        cases.append(case)
        note("Сверены права на момент приёма",case["reason"],case["refs"],doc)
    counts = dict(checked=len(candidates),untouched=len(cases)-len(candidates),
                  closed=sum(c["status"]=="closed" for c in cases),review=sum(c["status"]=="review" for c in cases))
    for effect in ("reopened","basis_changed","unchanged"):
        counts[effect]=sum(c["effect"]==effect for c in cases)
    returned = [c["document"] for c in cases if c["effect"]=="reopened"]
    resolved = [c["document"] for c in cases if c["effect"]=="closed"]
    summary = f"{title}. Проверено дел — {len(candidates)} из {len(cases)}."
    if returned:
        summary+=f" Дело {returned[0]} вернулось на проверку." if len(returned)==1 else (
            " На проверку вернулись дела " + ", ".join(returned) + ".")
    if resolved:
        summary+=f" Дело {resolved[0]} снова закрыто." if len(resolved)==1 else (
            " Снова закрыты дела " + ", ".join(resolved) + ".")
    if not returned and not resolved:
        summary+=f" Закрыто — {counts['closed']}. Требуют проверки — {counts['review']}."
    note("Сопоставлены решения",summary,candidates)
    return dict(**change,version=version,known_at=when,registry=registry,cases=cases,counts=counts,
                revoked_at=next(r["valid_until"] for r in registry if r["id"]=="G7"),
                grant_at=next((r["valid_from"] for r in registry if r["id"]=="C8"),None),
                summary=summary,trace=trace,rule=_RULE,source="training-rights")


_SEED = json.dumps(_calculate({},dict(action="initial",effective_at=None,base_version=0,
                                      complete=True,event_id="initial")),ensure_ascii=False)


def _initial():
    # Fresh projection of one fixed baseline. Preview never re-executes D844.
    return json.loads(_SEED)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions (
    version INTEGER PRIMARY KEY, event_id TEXT UNIQUE NOT NULL, known_at TEXT NOT NULL,
    effective_at TEXT, recorded_at TEXT NOT NULL, parent TEXT NOT NULL, payload TEXT NOT NULL,
    checksum TEXT NOT NULL, request_checksum TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    document TEXT NOT NULL, decision_version INTEGER NOT NULL, registry_version INTEGER NOT NULL,
    received_at TEXT NOT NULL, known_at TEXT NOT NULL, verdict TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(document, decision_version)
);
"""


def _append(db,state,parent,request_checksum):
    raw = json.dumps(state,ensure_ascii=False,allow_nan=False)
    checksum = digest(dict(parent=parent,state=state))
    db.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?,?)",(
        state["version"],state["event_id"],state["known_at"],state["effective_at"],now(),
        parent,raw,checksum,request_checksum))
    db.executemany("INSERT INTO decisions VALUES(?,?,?,?,?,?,?)",(
        (c["document"],c["decision_version"],c["registry_version"],c["received_at"],
         c["known_at"],c["verdict"],json.dumps(c,ensure_ascii=False)) for c in state["cases"] if c["checked"]))
    return checksum


def _read(db):
    versions = []
    parent = ""
    for version,event_id,at,effective,previous,raw,checksum in db.execute(
            "SELECT version,event_id,known_at,effective_at,parent,payload,checksum FROM revisions ORDER BY version"):
        state = json.loads(raw)
        if (previous!=parent or version!=len(versions)+1 or version!=state["version"] or
                event_id!=state["event_id"] or at!=state["known_at"] or effective!=state["effective_at"] or
                digest(dict(parent=parent,state=state))!=checksum):
            raise ValueError("Не удалось подтвердить последовательность версий. Проверьте журнал.")
        versions.append(state)
        parent = checksum
    return versions or [_initial()],parent


def _history(path):
    path = Path(path)
    if not path.exists():
        return [_initial()]
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=4)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='revisions'").fetchone():
            return [_initial()]
        return _read(db)[0]


def _view(state,versions,**extra):
    keys = ("version","base_version","action","effective_at","known_at","complete","event_id","counts","summary")
    history = [{k:s[k] for k in keys} for s in versions]
    return dict(state,head_version=versions[-1]["version"],history=history,
                **dict({"preview":False,"duplicate":False},**extra))


def snapshot(path,version=None,known_at=None):
    """Read the recorded explanation as it was known at a version or clock time."""
    versions = _history(path)
    if version is not None and known_at is not None:
        raise ValueError("Выберите либо номер версии, либо время поступления сведений.")
    if known_at is not None:
        if not re.fullmatch(_CLOCK,known_at):
            raise ValueError("Время поступления укажите в формате ЧЧ:ММ.")
        versions = [v for v in versions if v["known_at"]<=known_at]
        if not versions:
            raise ValueError("К этому времени первого решения ещё не было.")
    if version is not None and not 1<=version<=len(versions):
        raise ValueError("Такой версии ещё нет в журнале.")
    return _view(versions[-1 if version is None else version-1],versions)


def _token(path,prior,state):
    # Bind the confirmation to the exact local experiment and both versions.
    msg = digest(dict(path=str(Path(path).resolve()),prior=prior,state=state)).encode("ascii")
    return hmac.new(_KEY,msg,sha256).hexdigest()


def _next(versions,change):
    if change["base_version"]!=versions[-1]["version"]:
        raise ValueError("Версия уже изменилась. Обновите историю и пересчитайте уточнение.")
    if any(s["event_id"]==change["event_id"] for s in versions):
        raise ValueError("Идентификатор уточнения уже использован. Откройте сохранённую версию.")
    return _calculate(versions[-1],change)


def preview(path,params:dict):
    """A stateless preview changes neither the database nor a prior snapshot."""
    versions = _history(path)
    change = _event(Correction.model_validate(params))
    state = _next(versions,change)
    proposal = dict(change,token=_token(path,versions[-1],state))
    return _view(state,versions,preview=True,proposal=proposal)


def simulate(path,changes:list[dict]):
    """Apply one or two hypothetical corrections to the same read-only head.

    Each step observes the previous simulated rights, subscriptions and findings.
    No confirmation token is issued for chat experiments.
    """
    if not isinstance(changes,list) or not 1<=len(changes)<=2 or not all(isinstance(c,dict) for c in changes):
        raise ValueError("Для расчёта в копии передайте одно или два уточнения.")
    versions = _history(path)
    steps = []
    for params in changes:
        chain = versions+steps
        p = Correction.model_validate({**params,"base_version":chain[-1]["version"]})
        steps.append(_next(chain,_event(p)))
    return _view(steps[-1],versions,preview=True,steps=steps)


def _commit(path,p):
    if not p.confirm:
        raise ValueError("Для сохранения новой версии требуется подтверждение аналитика.")
    change = _event(p)
    request_checksum = digest(p.model_dump())
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=4)) as db, db:
        db.executescript(_SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        versions,parent = _read(db)
        prior = db.execute("SELECT version,request_checksum FROM revisions WHERE event_id=?",
                           (p.event_id,)).fetchone()
        if prior:
            if prior[1]!=request_checksum:
                raise ValueError("С этим идентификатором уже записано другое уточнение.")
            return _view(versions[-1],versions,duplicate=True,committed_version=prior[0])
        state = _next(versions,change)
        if not hmac.compare_digest(p.token,_token(path,versions[-1],state)):
            raise ValueError("Условия расчёта изменились. Повторите предварительную проверку.")
        if not parent:
            parent = _append(db,versions[0],"","")
        _append(db,state,parent,request_checksum)
        return _view(state,[*versions,state],committed_version=state["version"])


def attach(app,store):
    path = store.path.with_name("revisions.sqlite3")

    def execute(fn,*args):
        try:
            return fn(path,*args)
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from None
        except sqlite3.OperationalError:
            raise HTTPException(503,"Журнал временно недоступен. Повторите запрос.") from None

    @app.get("/api/revisions")
    def revisions_state(version:int|None=None,known_at:str|None=None):
        return execute(snapshot,version,known_at)

    @app.post("/api/revisions/preview")
    def revisions_preview(p:Correction):
        return execute(preview,p.model_dump())

    @app.post("/api/revisions/commit")
    def revisions_commit(p:Confirmation):
        return execute(_commit,p)
