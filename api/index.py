"""Vercel entry point. Each browser has a bounded disposable workspace."""
from collections import OrderedDict
import os
import asyncio
import logging
import time
from soc import checkpoint
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.datastructures import MutableHeaders

from app import create_app

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_ROOT = TemporaryDirectory(prefix="ariadne-")
_active = OrderedDict()
_guard = Lock()
_COOKIE = "__Secure-ariadne_demo"


def _acquire(token):
    with _guard:
        now = monotonic()
        for key, space in list(_active.items()):
            if space["busy"] == 0 and (now - space["time"] > 3600 or
                    (token not in _active and len(_active) >= 24)):
                _active.pop(key)["dir"].cleanup()
        if token not in _active:
            if len(_active) >= 24:
                return None, None
            folder = TemporaryDirectory(dir=_ROOT.name)
            restored = False
            if checkpoint.enabled() and checkpoint.valid(token):
                try:
                    for delay in (0, .15, .4):
                        if delay:
                            time.sleep(delay)
                        restored = checkpoint.restore(token,folder.name)
                        if restored:
                            break
                except Exception as exc:
                    logging.warning("Checkpoint read: %s",type(exc).__name__)
                    folder.cleanup()
                    raise
            if not restored:
                token = checkpoint.issue() if checkpoint.enabled() else secrets.token_urlsafe(32)
            cloud = (len(os.getenv("ARIADNE_OPERATOR_PASSWORD", "")) >= 16
                     and bool(os.getenv("ANTHROPIC_API_KEY", "").strip())
                     and os.getenv("ARIADNE_PROVIDER") == "claude")
            instance = create_app(Path(folder.name)/"cases.sqlite3", use_model=cloud, hosted=True)
            _active[token] = dict(app=instance, dir=folder, busy=0, writes=0, time=now,
                                  checkpoint_lock=Lock(), saved=restored)
        space = _active[token]
        space["time"] = now
        space["busy"] += 1
        _active.move_to_end(token)
        return token, space


async def route(scope, receive, send):
    if scope["type"] != "http":
        return
    scope = dict(scope, scheme="https")
    req = Request(scope)
    if not req.url.path.startswith("/api/"):
        return await JSONResponse({"detail":"Страница не найдена."},404)(scope,receive,send)
    limit = 4*1024*1024 if req.url.path == "/api/studio/sources" else 65536
    if int(req.headers.get("content-length") or 0) > limit:
        return await JSONResponse({"detail":"Сократите запрос."},413)(scope,receive,send)
    old = req.cookies.get(_COOKIE)
    try:
        token, space = await asyncio.to_thread(_acquire,old)
    except Exception:
        return await JSONResponse({"detail":"Не удалось восстановить показ. Повторите запрос."},503)(scope,receive,send)
    if space is None:
        return await JSONResponse({"detail":"Стенд занят. Повторите позже."},429)(scope,receive,send)

    async def emit(message):
        nonlocal token
        if message["type"] == "http.response.start":
            headers = MutableHeaders(scope=message)
            headers["cache-control"] = "private, no-store"
            if (checkpoint.enabled() and req.method=="POST" and 200<=message["status"]<300
                    and not scope.get("state",{}).get("preview_only")
                    and req.url.path not in {"/api/lab/query","/api/revisions/preview"}
                    and not req.url.path.endswith(("/replay","/query"))):
                # A fresh private URL per revision prevents another function instance
                # or the Blob cache from serving the previous database after a write.
                def commit():
                    with space["checkpoint_lock"]:
                        version = checkpoint.issue()
                        checkpoint.save(version,space["dir"].name)
                        with _guard:
                            for key in list(_active):
                                if _active[key] is space:
                                    _active.pop(key)
                            _active[version] = space
                        return version
                try:
                    token = await asyncio.to_thread(commit)
                    space["saved"]=True
                except Exception as exc:
                    space["saved"]=False
                    logging.warning("Checkpoint write: %s", type(exc).__name__)
            headers["x-ariadne-workspace"]="private" if space["saved"] else "temporary"
            if old != token:
                headers.append("set-cookie", f"{_COOKIE}={token}; HttpOnly; Secure; SameSite=Strict; Path=/api; Max-Age=28800")
        await send(message)

    try:
        if req.method != "GET":
            space["writes"] += 1
            if space["writes"] > 200 and req.url.path != "/api/operator/logout":
                return await JSONResponse({"detail":"Лимит показа исчерпан. Откройте новое приватное окно."},
                                          429)(scope, receive, emit)
        if req.url.path=="/api/dialog/stream" and checkpoint.enabled():
            # The last chunk commits the turn. Set the new cookie only afterwards.
            messages=[]
            async def buffer(part):
                messages.append(part)
            await space["app"](scope,receive,buffer)
            for part in messages:
                await emit(part)
        else:
            await space["app"](scope, receive, emit)
    finally:
        with _guard:
            space["busy"] -= 1


app.mount("/", route)
