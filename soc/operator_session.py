"""Optional local sign-in for the single SOC operator. Independent from demo customers."""
from collections import deque
from hashlib import sha256
import os
import secrets
import time

from fastapi import Request, HTTPException, Response

COOKIE = "ariadne_operator"
LIFETIME = 8 * 3600
PUBLIC = {"/api/operator/status", "/api/operator/login", "/api/operator/logout"}


def attach(app,store=None):
    password=os.environ.get("ARIADNE_OPERATOR_PASSWORD","")
    from .bank import PROFILES
    scope=os.getenv("ARIADNE_BANK_PROFILE","")
    if scope and scope not in PROFILES:
        raise ValueError("Неизвестный ARIADNE_BANK_PROFILE")
    role={"profile":scope} if scope else {}
    # Hosted sessions survive process restarts. Local expiry follows the monotonic clock.
    def session_time():
        return time.time() if store is not None else time.monotonic()

    sessions={}
    recent=deque()
    if store is not None:
        with store.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS access_sessions (digest TEXT PRIMARY KEY, until REAL)")
            sessions.update(db.execute("SELECT digest,until FROM access_sessions WHERE until>?",(time.time(),)).fetchall())

    def sync_sessions():
        if store is not None:
            with store.connection() as db:
                db.execute("DELETE FROM access_sessions")
                db.executemany("INSERT INTO access_sessions VALUES (?,?)",list(sessions.items()))

    def key(request):
        value=request.cookies.get(COOKIE,"").encode()
        return sha256(value).digest()

    def valid(request):
        return not password or sessions.get(key(request),0)>session_time()

    def protected(request):
        path=request.url.path
        return (path.startswith("/api/") and not path.startswith("/api/mobile/")
                and path not in PUBLIC and not valid(request))

    @app.get("/api/operator/status")
    async def status(request:Request):
        return dict(enabled=bool(password),authenticated=valid(request),**role)

    @app.post("/api/operator/login")
    async def login(request:Request,response:Response,body:dict):
        if not password:
            raise HTTPException(409,"Вход по паролю не настроен.")
        now=time.monotonic()
        while recent and now-recent[0]>=60:
            recent.popleft()
        if len(recent)>=5:
            raise HTTPException(429,"Слишком много попыток. Повторите через минуту.")
        supplied=body.get("password")
        if not isinstance(supplied,str) or not secrets.compare_digest(supplied.encode(),password.encode()):
            recent.append(now)
            raise HTTPException(401,"Неверный пароль аналитика.")
        recent.clear()
        for sid in list(sessions):
            if sessions[sid]<=session_time() or sid==key(request):
                del sessions[sid]
        token=secrets.token_urlsafe(32)
        sessions[sha256(token.encode()).digest()]=session_time()+LIFETIME
        sync_sessions()
        response.set_cookie(COOKIE,token,httponly=True,samesite="strict",max_age=LIFETIME,path="/api",secure=request.url.scheme=="https")
        return dict(enabled=True,authenticated=True,**role)

    @app.post("/api/operator/logout")
    async def logout(request:Request,response:Response):
        sessions.pop(key(request),None)
        sync_sessions()
        response.delete_cookie(COOKIE,path="/api",httponly=True,samesite="strict",secure=request.url.scheme=="https")
        return dict(enabled=bool(password),authenticated=not password)

    return protected
