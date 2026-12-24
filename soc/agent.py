import asyncio
from time import monotonic

from . import advisor
from .catalog import BINDINGS, CaseScript, Catalog, trace_deliveries
from .domain import BASE, LABEL, TITLES, Alert, Observation, Probe, Query, Sensor, now
from .reasoning import Facts, hypotheses, plan, verify


async def investigate(alert: Alert, sensor: Sensor, *, use_model=True, budget=50.0,
                      exhaustive=False, on_step=None) -> dict:
    start = monotonic()
    deadline = start + min(50.0, budget)
    facts: Facts = {}
    trace = []
    lead, consulted = None, False
    model = {"state": "off", "name": advisor.MODEL}

    def record(kind, title, **data):
        row = dict(seq=len(trace) + 1, at=now(), elapsed_ms=round((monotonic() - start) * 1000),
                   kind=kind, title=title, **data)
        trace.append(row)
        if on_step:
            on_step(row)

    record("alert", TITLES[alert.rule], alert=alert.model_dump(mode="json"))
    while monotonic() < deadline:
        if not consulted and all(q in facts for q in BASE) and use_model and not exhaustive:
            consulted = True
            try:
                hint = await asyncio.wait_for(advisor.propose(alert, facts),
                                              timeout=min(18, deadline - monotonic()))
                lead = Probe(hint.check)
                model.update(state="used", check=lead, alternative=advisor.ALTERNATIVE[hint.alternative])
                record("model", "Модель предложила проверить версию «" + model["alternative"] + "»",
                       **model)
            except Exception as exc:
                model.update(state="fallback", error=type(exc).__name__)
                record("model", "Модель недоступна, продолжает планировщик", **model)
        if exhaustive:
            options = [dict(probe=q, priority=0, why="Полный обход для сравнения")
                       for q in Probe if q not in facts]
        else:
            options = plan(alert, facts, lead)
        if not options or monotonic() >= deadline:
            break
        q = options[0]["probe"]
        query = Query(alert_id=alert.id, node=alert.node, session=alert.session, probe=q)
        script = CaseScript(command="SHOW", table=BINDINGS[q].name)
        record("plan", LABEL[q], why=options[0]["why"], query=query.model_dump(), candidates=options,
               casescript=script.model_dump(), sql=script.sql())
        try:
            window = Catalog.live(alert, sensor)
            obs, _ = await asyncio.wait_for(asyncio.to_thread(window.observe, q),
                                             timeout=min(3, deadline - monotonic()))
        except Exception as exc:
            obs = Observation(query=query, source=q.value, state="unknown",
                              summary="Источник недоступен", error=type(exc).__name__, raw={})
        previous = hypotheses(alert, facts)[0]["title"]
        facts[q] = obs
        # Only explicit diagnostics based on selected evidence, never model scratch work.
        ranked = hypotheses(alert, facts)
        record("read", obs.summary, ref=obs.ref, state=obs.state, source=obs.source, probe=q,
               leading_before=previous, leading_after=ranked[0]["title"],
               alternatives=[item["title"] for item in ranked[1:3]],
               osquery_sql=obs.raw.get("osquery_sql"))
    if monotonic() >= deadline:
        record("timeout", "Исчерпан бюджет сбора данных")
    if Probe.RECEIPT in facts:
        joined = trace_deliveries(alert, facts)
        record("join", "Сверка квитанций, процессов, содержимого и разрешений", **joined)
    result = verify(alert, facts)
    record("verdict", result["reason"], verdict=result["verdict"], severity=result["severity"],
           evidence=result["evidence"], gaps=result["gaps"])
    return dict(alert=alert.model_dump(mode="json"), title=TITLES[alert.rule], **result,
                observations=[dict(ref=o.ref, label=LABEL[q], probe=q, **o.model_dump(mode="json"))
                              for q, o in facts.items()],
                trace=trace, model=model, elapsed_ms=trace[-1]["elapsed_ms"])
