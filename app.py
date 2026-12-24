"""Single-operator local demo. Start with python app.py."""
import asyncio
from contextlib import ExitStack, asynccontextmanager
import json
import os
from pathlib import Path
from typing import Literal
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from lab.node import Activity, DEMO, laboratory
from soc.agent import investigate
from soc.domain import Alert, Model
from soc.store import Store
from soc.workbench import AnalystUpdate, Replay, comparisons, replay
from soc.console import Question, compile_question, run_query, evaluate
from soc.catalog import Catalog, TEMPLATES
from soc.studio import attach
from soc import bank, dialog, revisions, mobile, operator_session

ROOT = Path(__file__).resolve().parent


class Approval(Model):
    confirm: Literal[True]
    action: Literal["revoke_session"]
    nonce: str = Field(min_length=20, max_length=64)


def create_app(db_path: Path | None = None, *, use_model=True, hosted=False):
    if hosted:
        from lab.simulated import simulated, hosted_exercise
        environment = hosted_exercise if len(os.getenv("ARIADNE_OPERATOR_PASSWORD","")) >= 16 else simulated
    else:
        environment = laboratory
    pending, live, timers = {}, {}, set()
    store = Store(db_path or ROOT / ".runtime" / "cases.sqlite3")

    @asynccontextmanager
    async def lifespan(_):
        async def prepare_demo():
            try:
                await asyncio.to_thread(bank.ensure, store.path.parent)
            except Exception:
                logging.exception("Не удалось подготовить учебные данные банка")
        warm = asyncio.create_task(prepare_demo()) if db_path is None else None
        yield
        if warm:
            await warm
        for timer in list(timers):
            timer.cancel()
        for stack, _, _ in list(pending.values()):
            stack.close()

    app = FastAPI(title="ARIADNE", lifespan=lifespan, docs_url=None, redoc_url=None,openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["*.vercel.app"] if hosted else ["127.0.0.1", "localhost", "testserver"])
    protected=operator_session.attach(app,store if hosted else None)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if hosted and (request.headers.get("x-claude-key") or
                request.url.path in {"/api/lab/events", "/api/alerts"} or
                (request.method != "GET" and request.url.path == "/api/studio/sources"
                 and len(os.getenv("ARIADNE_OPERATOR_PASSWORD","")) < 16)):
            return JSONResponse({"detail":"Доступно только на локальном стенде."}, status_code=403)
        origin = request.headers.get("origin")
        if request.method != "GET" and (
            request.headers.get("x-episteme") != "local" or
            (origin and origin.lower() != (request.url.scheme+"://"+request.headers.get("host","")).lower())
        ):
            return JSONResponse({"detail": "Требуется локальное подтверждение запроса"}, status_code=403)
        if protected(request):
            return JSONResponse({"detail":"Войдите как аналитик."},status_code=401,headers={"Cache-Control":"no-store"})
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(KeyError)
    async def missing(_, exc):
        return JSONResponse({"detail": "Дело не найдено"}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(_, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/api/cases")
    def cases():
        return store.list()

    @app.get("/api/live")
    async def progress():
        return list(live.values())

    @app.get("/api/lab/demo")
    def demo():
        return DEMO

    @app.get("/api/catalog")
    def catalog():
        return list(TEMPLATES)

    @app.post("/api/cases/{case_id}/query")
    async def query(case_id: str, question: Question):
        plan, via = await compile_question(question, use_model)
        result = await asyncio.to_thread(run_query, store, case_id, plan)
        return dict(**result, via=via)

    async def expire(key):
        await asyncio.sleep(20)
        item = pending.pop(key, None)
        if item:
            await asyncio.to_thread(item[0].close)

    gate = asyncio.Lock()

    def preview(plan):
        # Explicit user-initiated exercise, no case/detection or response is required.
        with environment(Activity(rule="transfer")) as (alert, sensor):
            catalog = Catalog.live(alert, sensor)
            result = evaluate(catalog, plan)
            return dict(**result, snapshot=alert.occurred_at,
                        reads=[o.source for o in catalog.facts[alert.id].values()])

    @app.post("/api/lab/query")
    async def lab_query(question: Question):
        if question.scope != "case":
            raise ValueError("Для живого запроса нужен один тестовый узел")
        plan, via = await compile_question(question, use_model)
        async with gate:
            result = await asyncio.to_thread(preview, plan)
        return dict(**result, via=via)

    @app.post("/api/lab/events")
    async def prepare(activity: Activity):
        # Only the generator sees the requested activity. It emits no decision label.
        async with gate:
            if len(pending) + len(live) >= 4:
                raise HTTPException(429, "Стенд занят. Дождитесь окончания разбора.")
            stack = ExitStack()
            try:
                alert, sensor = await asyncio.to_thread(stack.enter_context, environment(activity))
                store.register(alert.session)
            except BaseException:
                stack.close()
                raise
            pending[alert.id] = (stack, alert, sensor)
            timer = asyncio.create_task(expire(alert.id))
            timers.add(timer)
            timer.add_done_callback(timers.discard)
            return alert

    @app.post("/api/alerts")
    async def submit(alert: Alert):
        if alert.id not in pending or pending[alert.id][1] != alert:
            raise HTTPException(409, "Нет такого события на стенде или оно уже обработано")
        stack, _, sensor = pending.pop(alert.id)
        live[alert.id] = {"alert": alert, "steps": []}
        try:
            result = await investigate(alert, sensor, use_model=use_model,
                                       on_step=live[alert.id]["steps"].append)
            result["environment"] = getattr(sensor,"environment","worker")
            store.save(result)
            return store.get(alert.id)
        finally:
            live.pop(alert.id, None)
            await asyncio.to_thread(stack.close)

    if hosted:
        @app.post("/api/lab/run")
        async def run_hosted(activity: Activity, include_list: bool=False):
            # Read the summary and report from the same committed workspace.
            report = await submit(await prepare(activity))
            if include_list:
                return {"report":report, "cases":store.list()}
            return report

    @app.get("/api/cases/{case_id}")
    def report(case_id: str):
        data = store.get(case_id)
        if "explanation" not in data:
            check = replay(data, Replay())
            if check["same_verdict"]:
                data["explanation"] = check["explanation"]
                data["explanation_recomputed"] = True
        return data

    @app.get("/api/cases/{case_id}/trace")
    def trace(case_id: str):
        data = store.get(case_id)
        history = data["worklog"] + ([data["response"]] if data["response"] else [])
        steps = data["trace"] + sorted(history, key=lambda row: row["at"])
        lines = "".join(json.dumps(dict(step, case_id=case_id, seq=i), ensure_ascii=False) + "\n"
                        for i,step in enumerate(steps, 1))
        return Response(lines, media_type="application/x-ndjson", headers={
            "Content-Disposition": f'attachment; filename="case-{case_id}.jsonl"'})

    @app.get("/api/cases/{case_id}/handoff")
    def handoff(case_id: str):
        case = store.get(case_id)
        labels = {"attack":"Атака","false_positive":"Ложная тревога","review":"Проверка специалистом"}
        level = {"critical":"Критическая","high":"Высокая","medium":"Средняя","low":"Низкая"}
        alert = case["alert"]
        rows = [f"ARIADNE · Учебное дело № {case['number']} · {alert['id']}",
                case["title"], f"Узел {alert['node']} · Время {alert['occurred_at']}",
                f"Вывод · {labels[case['verdict']]}",
                f"Критичность · {level[case['severity']]} · Разбор {case['elapsed_ms']} мс",
                "", "Основание", case["reason"], "", "Проверенные записи"]
        for obs in case["observations"]:
            if obs["ref"] in case["evidence"] or obs["state"] == "unknown":
                rows.append(f"- {obs['label']} · {obs['source']} · {obs['ref']} · {obs['summary']}")
        rows.extend(["", "Что ещё выяснить", *(case.get("gaps") or
            ["Проверить подлинность журналов. Учётная запись не устанавливает личность человека."])])
        rows.extend(["", "Исходные рекомендации" if case["response"] else "Дальнейшие действия",
                     *case["actions"], "",
                     "Тестовый сеанс завершён аналитиком." if case["response"] else
                     "Подтверждённого завершения тестового сеанса в деле нет.",
                     f"Журнал шагов · case-{case_id}.jsonl", f"Контрольная сумма дела · {case['checksum']}"])
        return Response(("\ufeff"+"\r\n".join(rows)).encode("utf-8"), media_type="text/plain",
                        headers={"Content-Disposition":f'attachment; filename="ariadne-{case_id}.txt"'})

    @app.get("/api/cases/{case_id}/related")
    def related(case_id: str):
        return comparisons(store.get(case_id), store.reports())

    @app.post("/api/cases/{case_id}/replay")
    def experiment(case_id: str, request: Replay):
        return replay(store.get(case_id), request)

    @app.post("/api/cases/{case_id}/work")
    def update_case(case_id: str, request: AnalystUpdate):
        return store.update(case_id, request)

    @app.post("/api/cases/{case_id}/challenge")
    def challenge(case_id: str):
        return store.challenge(case_id)

    @app.post("/api/cases/{case_id}/approve")
    def approve(case_id: str, approval: Approval):
        return store.revoke(case_id, approval.nonce)

    attach(app, store, use_model)
    dialog.attach(app,store,use_model)
    revisions.attach(app,store)
    mobile.attach(app,store)
    @app.get("/api/bank/{profile}/activity")
    def activity(profile:dialog.Profile):
        bank.require_profile(profile)
        return mobile.audit(store.path.parent,profile)

    @app.get("/api/bank/{profile}/activity/{event}")
    def activity_detail(profile:dialog.Profile,event:str):
        bank.require_profile(profile)
        return mobile.detail(store.path.parent,profile,event)
    if not hosted and (ROOT / "web" / "dist").is_dir():
        app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True))
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_app(use_model=os.getenv("SOC_MODEL", "on") != "off"),
                host="127.0.0.1", port=int(os.getenv("SOC_PORT", 8765)))
