"""Sources, persistent investigation notebook and read-only workbench endpoints."""
import asyncio
import os
from datetime import datetime
import json
import secrets
from pathlib import Path
from time import perf_counter as monotonic

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import Response

from . import datasets, language, reconcile, service, challenge, bank
from .advisor import MODEL, CLOUD
from .analyst import investigate, Ask
from .catalog import Catalog
from .relations import visual_profile
from .domain import digest, now

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "office.json"


def sample():
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def open_source(store, source):
    path = store.path.with_name("sources.sqlite3")
    if source in bank.PROFILES:
        bank.require_profile(source)
        return bank.catalog(store.path.parent,source)
    if source == "service":
        if os.getenv("VERCEL") == "1" and len(os.getenv("ARIADNE_OPERATOR_PASSWORD","")) < 16:
            raise ValueError("Процессы сервера доступны только на локальном стенде.")
        cat = service.catalog()
    elif source == "archive" or source.startswith("case:"):
        reports = store.reports(None if source == "archive" else source[5:])
        cat = Catalog.archive(reports)
    elif source in ("office","transit"):
        contents = sample() if source=="office" else json.loads(SAMPLE.with_name("transit.json").read_text(encoding="utf-8"))
        meta = datasets._metadata(source, contents["name"], None, contents["tables"])
        cat = datasets._BundleCatalog(meta, contents["tables"])
    elif source.startswith("bundle:"):
        cat = datasets.open_bundle(path, source[7:])
    else:
        raise ValueError("Выберите доступный источник.")
    counts = getattr(cat, "metadata", {}).get("tables", {})
    fits = (all(counts.get(name,0) <= reconcile.MAX_RESULTS for name in reconcile.REQUIRED)
            and counts.get("transfers",0)+counts.get("receipts",0) <= reconcile.MAX_RESULTS)
    cat.reconciled = fits and reconcile.compatible(cat) and "journal" not in {t.name for t in cat.tables}
    if cat.reconciled:
        cat.tables.append(reconcile.view(cat))
    cat.origin = source
    return cat


def attach(app, store, model):
    path = store.path.with_name("sources.sqlite3")
    with store.connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS notebook (
            id TEXT PRIMARY KEY, source TEXT, at TEXT, body TEXT, checksum TEXT)""")

    def read(key):
        with store.connection() as db:
            row = db.execute("SELECT * FROM notebook WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, "Запись не найдена")
        data = json.loads(row["body"])
        bank.require_profile(data["source"])
        if digest(data) != row["checksum"] or data["id"] != key:
            raise ValueError("Запись изменена после сохранения.")
        return data

    @app.get("/api/studio/sources")
    def sources():
        return datasets.list_bundles(path)

    @app.post("/api/studio/sources")
    async def upload(request: Request):
        buffer = bytearray()
        async for chunk in request.stream():
            if len(buffer) + len(chunk) > datasets.MAX_BYTES + 4096:
                raise HTTPException(413, "Снимок превышает 8 МиБ.")
            buffer.extend(chunk)
        try:
            payload = json.loads(buffer)
        except (ValueError, RecursionError):
            raise ValueError("Нужен JSON со свойствами name и tables.") from None
        if isinstance(payload,dict) and set(payload)=={"csv"}:
            payload=await asyncio.to_thread(datasets.read_csv_files, payload["csv"])
        return await asyncio.to_thread(datasets.import_bundle, path, payload)

    @app.get("/api/studio/sample")
    def example():
        return Response(SAMPLE.read_bytes(), media_type="application/json", headers={
            "Content-Disposition": "attachment; filename=office.json"})

    @app.get("/api/studio/model")
    async def info():
        enabled = False
        if model and CLOUD:
            return {"enabled":True,"name":MODEL,"cloud":True}
        if model:
            try:
                async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
                    reply = await client.get("http://127.0.0.1:11434/api/tags")
                    enabled = any(m["name"] == MODEL for m in reply.json()["models"])
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                pass
        return {"enabled": enabled, "name": MODEL}

    @app.get("/api/studio/catalog/{source}")
    def catalog(source: str):
        cat = open_source(store,source)
        tables = language.schema(cat)
        if source in bank.PROFILES:
            return {**cat.describe(),"tables":tables,"titles":{**bank.TITLES,**(bank.LIVE_TITLES if cat.live else {})},
                    "home":"access_path","scopes":1,"reconciled":False}
        counts = getattr(cat,"metadata",{}).get("tables",{})
        home = ("journal" if cat.reconciled else "processes" if source == "service"
                else "alerts" if source == "archive" else "activity" if source.startswith("case:")
                else next(iter(tables)))
        result = dict(tables=tables, counts=counts, home=home, scopes=len(cat.alerts), reconciled=cat.reconciled)
        # Small built-in snapshots are immutable. Opening the graph needs no
        # extra round trip once the source is visible, even with a spotty link.
        if source in ("office", "transit"):
            result["relations"] = visual_profile(cat)
        return result

    @app.get("/api/bank/{source}/benchmark")
    def measure(source: str, actor: str = "U-0001"):
        bank.require_profile(source)
        return bank.benchmark(bank.catalog(store.path.parent,source),actor)

    @app.get("/api/studio/history")
    def history(source: str):
        bank.require_profile(source)
        with store.connection() as db:
            return [dict(r) for r in db.execute("""SELECT id,source,at,
                 json_extract(body,'$.question') AS question, json_extract(body,'$.script') AS script,
                 json_extract(body,'$.title') AS title, json_extract(body,'$.via') AS via
                 FROM notebook WHERE source=? ORDER BY rowid DESC LIMIT 100""",(source,))]

    @app.get("/api/studio/relations/{source}")
    def links(source: str):
        if source not in ("office","transit") and not source.startswith("bundle:"):
            raise ValueError("Сверка доступна для табличных снимков.")
        return visual_profile(open_source(store,source))

    @app.get("/api/studio/test/{source}")
    def sensitivity(source: str, tx: str):
        cat=open_source(store,source)
        if not cat.reconciled:
            raise ValueError("Нужен снимок с проверяемым журналом передач.")
        return challenge.evaluate(cat,tx)

    @app.get("/api/studio/history/{key}")
    def entry(key: str):
        return read(key)

    @app.post("/api/studio/ask")
    async def ask(q: Ask, request: Request):
        request.state.preview_only = bool(q.preview)
        start = monotonic()
        cat = await asyncio.to_thread(open_source,store,q.source)
        parent = await asyncio.to_thread(read,q.parent) if q.parent else None
        if parent and parent["source"] != q.source:
            raise ValueError("Уточняющий вопрос должен относиться к тому же источнику.")
        try:
            use_model = model and not q.preview and not (CLOUD and q.source.startswith("bundle:"))
            result = await asyncio.wait_for(investigate(cat,q,parent,use_model),45)
        except asyncio.TimeoutError:
            raise HTTPException(408, "Бюджет времени исчерпан. Ограничьте область поиска.") from None
        if result.get("topic")=="previous" and q.source.startswith("case:"):
            event=next(iter(cat.alerts.values()))
            snapshot=await asyncio.to_thread(store.list)
            matches=[row for row in snapshot if row["node"]==event.node and row["rule"]==event.rule
                     and datetime.fromisoformat(row["at"]) < datetime.fromisoformat(event.occurred_at)]
            matches.sort(key=lambda row:datetime.fromisoformat(row["at"]),reverse=True)
            result["related"]=[dict(id=x["id"],number=x["number"],at=x["at"],verdict=x["verdict"]) for x in matches[:5]]
            result["summary"]=(f"На {event.node} в доступном архиве найдено более ранних тревог того же типа — {len(matches)}. "
                               +("Совпадение узла и правила ещё не означает, что причины одинаковы." if matches else
                                 "Это не исключает событий за пределами архива."))
            result["trace"].append(dict(seq=len(result["trace"])+1,step="Сопоставлены узел, тип и время события",
                                     at=now(),elapsed_ms=round((monotonic()-start)*1000,2),rows=len(matches)))
        record = dict(**result, reconciled=cat.reconciled, at=now(), elapsed_ms=round((monotonic()-start)*1000,1),
                      id=secrets.token_hex(10), source=q.source, question=q.text, parent=q.parent)
        if not q.preview:
            raw = json.dumps(record,ensure_ascii=False,allow_nan=False)
            if len(raw.encode()) > 6*1024*1024:
                raise ValueError("Слишком большой результат. Сократите выборку с помощью SELECT или LIMIT.")
            with store.connection() as db:
                db.execute("INSERT INTO notebook VALUES(?,?,?,?,?)",
                           (record["id"],q.source,record["at"],raw,digest(record)))
        return record
