"""Profile-scoped conversations with optimistic append and incremental, observable progress."""
import asyncio
import json
import re
import secrets
import sqlite3
from typing import Literal

import httpx
from fastapi import Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field

from . import bank, bank_stats
from .dialog_agent import Investigation
from .dialog_model import Engine, CLAUDE, env_key
from .advisor import LOCAL_MODEL as MODEL, CLOUD
from .domain import Model, now, digest

Profile=Literal["bank","bank:branch","bank:review"]


class Question(Model):
    profile: Profile="bank"
    thread: str|None=Field(None,pattern=r"^[a-f0-9]{24}$")
    after: int=Field(0,ge=0)
    text: str=Field(min_length=1,max_length=2000)
    focus: str|None=Field(None,pattern=r"^E-\d{6}$")
    provider: Literal["local","rules","claude"]="local"


def _pack(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def _load(row):
    data=json.loads(row["body"])
    if digest(data)!=row["checksum"]:
        raise ValueError("Запись изменилась. Откройте другой диалог.")
    return data


def metadata(store,profile):
    with store.connection() as db:
        return [dict(r) for r in db.execute(
             "SELECT id,title,updated,turns FROM dialogs WHERE profile=? ORDER BY updated DESC LIMIT 100",(profile,))]


def read(store,profile,key,full=False):
    if not key:
        return dict(id=None,state={},turns=0,items=[])
    with store.connection() as db:
        head=db.execute("SELECT * FROM dialogs WHERE id=? AND profile=?",(key,profile)).fetchone()
        if not head:
            raise ValueError("Диалог недоступен в этом профиле.")
        start=0 if full else max(0,head["turns"]-7)
        turns=[_load(r) for r in db.execute("""SELECT body,checksum FROM dialog_messages
            WHERE thread=? AND seq<=? AND (seq>? OR seq=1) ORDER BY seq""",(key,head["turns"],start))]
        return {**dict(head),"state":json.loads(head["state"]),"items":turns}


def save(store,q,turn,state):
    key=q.thread or secrets.token_hex(12)
    turn.update(id=secrets.token_hex(10),thread=key,seq=q.after+1,at=now())
    body=_pack(turn)
    if len(body.encode())>2*1024*1024:raise ValueError("Слишком много данных для одного ответа. Уточните фильтры.")
    with store.connection() as db:
        if not q.thread:
            db.execute("INSERT INTO dialogs VALUES (?,?,?,?,?,?)",(key,q.profile,q.text.strip()[:77],now(),0,"{}"))
        changed=db.execute("""UPDATE dialogs SET updated=?,turns=turns+1,state=?
              WHERE id=? AND profile=? AND turns=?""",(turn["at"],_pack(state),key,q.profile,q.after))
        if changed.rowcount!=1:raise ValueError("Диалог уже обновился в другом окне. Откройте его заново.")
        db.execute("INSERT INTO dialog_messages VALUES(?,?,?,?)",(key,turn["seq"],body,digest(turn)))
    return turn


async def respond(store,q,enabled,token,emit):
    if not q.text.strip():raise ValueError("Напишите вопрос.")
    if re.search(r"sk-(?:ant-|proj-)[\w-]{8,}",q.text):
        raise ValueError("Похоже на ключ API. Уберите его из сообщения и используйте настройки модели.")
    if re.search(r"(?i)\b(?:пароль|password|api[_ -]?key|токен)\s*[:=]\s*\S",q.text):
        raise ValueError("Уберите пароль или ключ из сообщения. Вопрос не сохранён.")
    if re.search(r"(?i)\b(?:покажи|дай|выведи|назови|скажи|пришли|show|give)\b.{0,60}\b(?:парол[ьи]|passwords?)\b",q.text):
        raise ValueError("Показать пароль нельзя. Можно проверить входы и выданные разрешения.")
    engine=Engine(q.provider,enabled,token)
    dialog=await asyncio.to_thread(read,store,q.profile,q.thread)
    if q.after!=dialog["turns"]:
        raise ValueError("В диалоге появились новые ответы. Откройте его из списка заново.")
    cat=await asyncio.to_thread(bank.catalog,store.path.parent,q.profile)
    actor=Investigation(cat,dialog["items"],dialog["state"],engine,emit)
    try:
        turn=await asyncio.wait_for(actor.run(q.text,q.focus),46)
    except asyncio.TimeoutError:
        raise ValueError("Не удалось завершить проверку за 46 секунд. Выберите один показатель или операцию.") from None
    return await asyncio.to_thread(save,store,q,turn,actor.state)


def attach(app,store,enabled):
    with store.connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS dialogs(id TEXT PRIMARY KEY,profile TEXT,title TEXT,updated TEXT,turns INTEGER,state TEXT);
        CREATE INDEX IF NOT EXISTS dialog_list ON dialogs(profile,updated);
        CREATE TABLE IF NOT EXISTS dialog_messages(thread TEXT,seq INTEGER,body TEXT,checksum TEXT,PRIMARY KEY(thread,seq));
        """)

    @app.get("/api/dialog/providers")
    async def providers():
        local=False
        if enabled and not CLOUD:
            try:
                async with httpx.AsyncClient(timeout=1.5,trust_env=False) as client:
                    response=await client.get("http://127.0.0.1:11434/api/tags")
                    local=any(m.get("name")==MODEL for m in response.json()["models"])
            except (httpx.HTTPError,ValueError,KeyError,TypeError):
                pass
        return dict(local=local,name=MODEL,cloud=bool(env_key()) and enabled,cloud_name=CLAUDE,enabled=enabled,default_cloud=bool(CLOUD and enabled))

    @app.get("/api/dialog/list")
    def threads(profile:Profile):
        bank.require_profile(profile)
        return metadata(store,profile)

    @app.get("/api/dialog/get/{key}")
    def history(key:str,profile:Profile):
        bank.require_profile(profile)
        record=read(store,profile,key,True)
        record.pop("state",None)
        return record

    @app.get("/api/dialog/brief")
    def brief(profile:Profile):
        bank.require_profile(profile)
        cat=bank.catalog(store.path.parent,profile)
        gap=bank_stats.measure(cat,dict(table="access_path",filters=[dict(field="receipt",op="is null")]))
        suspect=bank_stats.measure(cat,dict(table="access_path",filters=[dict(field="decision",op="=",value="expired")]))
        days=bank_stats.measure(cat,dict(table="access_log",group=["day"],order="day",desc=False))
        return dict(counts=cat.counts,missing=gap["total"],expired=suspect["total"],days=days["rows"])

    @app.post("/api/dialog/ask")
    async def ask(q:Question,x_claude_key:str=Header("")):
        bank.require_profile(q.profile)
        return await respond(store,q,enabled,x_claude_key,lambda item:None)

    @app.post("/api/dialog/stream")
    async def stream(q:Question,x_claude_key:str=Header("")):
        bank.require_profile(q.profile)
        async def events():
            loop=asyncio.get_running_loop()
            queue=asyncio.Queue()
            def emit(obj):
                loop.call_soon_threadsafe(queue.put_nowait,obj)
            async def produce():
                try:
                    record=await respond(store,q,enabled,x_claude_key,emit)
                    await queue.put(dict(type="answer",turn=record))
                except (ValueError,sqlite3.Error) as e:
                    message=str(e) if type(e) is ValueError else "Не получилось прочитать источник. Проверьте запрос и выбранный профиль."
                    await queue.put(dict(type="error",message=message))
                except Exception:
                    await queue.put(dict(type="error",message="Проверка прервалась. Диалог сохранён до последнего полного ответа."))
            task=asyncio.create_task(produce())
            try:
                while True:
                    event=await queue.get()
                    yield _pack(event)+"\n"
                    if event["type"]!="step":break
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
        return StreamingResponse(events(),media_type="application/x-ndjson")
