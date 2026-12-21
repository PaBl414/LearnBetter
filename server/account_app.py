"""Authenticate before dispatching to an account's isolated API and workers."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import logging
from time import monotonic
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from server.accounts import SESSION_SECONDS
from server.api_errors import api_error, install_api_errors
from server.app import ROOT, allowed, application, cookie
from server.capabilities import feature_capabilities
from server.change_feed import Signal
from server.exams import Exams
from server.goals import Goals
from server.progress import ProgressReport
from server.network import neighbor_mac
from server.registration_captcha import render_captcha
from server.registration_config import FINGERPRINT_FIELDS


SESSION = "lernbetter-session"
BROWSER = "lernbetter-browser"
IDLE_SECONDS = 120
logger = logging.getLogger(__name__)


class AccountRuntime:
    def __init__(self):
        self.stack = AsyncExitStack()
        self.app = None
        self.users = 0
        self.closing = asyncio.Event()
        self.drained = asyncio.Event()
        self.drained.set()
        self.last_used = monotonic()

    def acquire(self):
        self.users += 1
        self.drained.clear()

    def release(self, *, touch=True):
        self.users -= 1
        if touch:
            self.last_used = monotonic()
        if not self.users:
            self.drained.set()

    def while_uploading(self, receive):
        body_complete = False

        async def receive_or_close():
            nonlocal body_complete
            if body_complete:
                return await receive()
            read = asyncio.create_task(receive())
            closing = asyncio.create_task(self.closing.wait())
            try:
                ready, _ = await asyncio.wait({read, closing}, return_when=asyncio.FIRST_COMPLETED)
                if read not in ready:
                    return {"type": "http.disconnect"}
                message = read.result()
                body_complete = message["type"] == "http.request" and not message.get("more_body", False)
                return message
            finally:
                for task in (read, closing):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(read, closing, return_exceptions=True)

        return receive_or_close


class Credentials(BaseModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)]


class Registration(Credentials):
    assistance: bool = False
    fingerprint: dict[str, str] = Field(default_factory=dict, max_length=len(FINGERPRINT_FIELDS))
    case: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    captcha: str | None = Field(default=None, max_length=32)
    nonce: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{32}$")
    code: str | None = Field(default=None, max_length=32)


Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]


class Reauthentication(BaseModel):
    current: Password


class PasswordChange(Reauthentication):
    password: Password


class Recovery(Credentials):
    code: Annotated[str, StringConstraints(min_length=32, max_length=64)]


class SessionAction(BaseModel):
    action: Literal["label", "revoke", "others"]
    target: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")] | None = None
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=48)] = ""


def account_application(store, listener):
    applications = {}
    lock = asyncio.Lock()
    auth_slot = asyncio.Semaphore(2)
    registration_slot = asyncio.Semaphore(store.registration.policy.max_concurrent_requests)

    deleting = set()
    idle_work = {}
    stop = asyncio.Event()

    def maintain(library, reminders):
        Exams(library).expire()
        if reminders:
            Goals(library, ProgressReport(library)).notify()

    async def tick():
        next_maintenance = 0
        next_cleanup = 0
        while not stop.is_set():
            now = monotonic()
            reminders = now >= next_maintenance
            try:
                if now >= next_cleanup:
                    await run_in_threadpool(store.purge_metadata)
                    next_cleanup = now + store.registration.policy.cleanup_interval
                async with lock:
                    for ident, runtime in list(applications.items()):
                        if ident not in deleting and not runtime.users and now - runtime.last_used >= IDLE_SECONDS:
                            await runtime.stack.aclose()
                            del applications[ident]
                    active = tuple(applications)
                targets = await run_in_threadpool(store.initialized_accounts) if reminders else active
                if reminders:
                    next_maintenance = now + 30
                for ident in targets:
                    if stop.is_set():
                        break
                    async with lock:
                        if ident in deleting:
                            continue
                        runtime = applications.get(ident)
                        if runtime is None:
                            work = asyncio.Event()
                            idle_work[ident] = work
                        else:
                            runtime.acquire()
                    try:
                        library = await run_in_threadpool(store.library, ident)
                        await run_in_threadpool(maintain, library, reminders)
                    except KeyError:
                        continue
                    except Exception:
                        logger.exception("Could not run account maintenance")
                    finally:
                        if runtime is not None:
                            runtime.release(touch=False)
                        else:
                            work.set()
                            idle_work.pop(ident, None)
            except Exception:
                logger.exception("Could not run account cleanup")
            try:
                await asyncio.wait_for(stop.wait(), 2)
            except TimeoutError:
                pass

    async def delete_account(ident):
        async with lock:
            if ident in deleting:
                raise RuntimeError("Usuwanie tego konta już trwa.")
            deleting.add(ident)
        try:
            if not await run_in_threadpool(store.begin_delete, ident):
                return
            work = idle_work.get(ident)
            if work is not None:
                await work.wait()
            runtime = applications.get(ident)
            if runtime is not None:
                runtime.closing.set()
                await runtime.drained.wait()
                await runtime.stack.aclose()
                applications.pop(ident, None)
            await run_in_threadpool(store.finish_delete, ident)
        finally:
            deleting.discard(ident)

    def stop_accepting():
        stop.set()
        for runtime in applications.values():
            runtime.closing.set()

    @asynccontextmanager
    async def lifespan(app):
        app.state.loop = asyncio.get_running_loop()
        cleanup = asyncio.create_task(tick())
        try:
            yield
        finally:
            stop_accepting()
            await cleanup
            for runtime in list(applications.values()):
                await runtime.drained.wait()
                await runtime.stack.aclose()
            applications.clear()

    class AccountDispatch:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] not in {"http", "websocket"}:
                await self.app(scope, receive, send)
                return
            request = Request(scope) if scope["type"] == "http" else WebSocket(scope, receive, send)
            websocket = scope["type"] == "websocket"
            method = scope.get("method")
            if not allowed(request, listener, origin_required=websocket or method not in {"GET", "HEAD"}):
                if websocket:
                    await request.close(code=1008)
                else:
                    await Response(status_code=403)(scope, receive, send)
                return
            if stop.is_set():
                if websocket:
                    await request.close(code=1012)
                else:
                    await api_error(503, "server_busy", headers={"Retry-After": "3"})(scope, receive, send)
                return
            path = scope["path"]
            if not websocket and (path.startswith("/api/v1/auth/") or path.startswith("/assets/")):
                if method == "POST":
                    size = request.headers.getlist("content-length")
                    if (len(size) != 1 or not size[0].isascii() or not size[0].isdecimal()
                            or len(size[0]) > 4 or int(size[0]) > 4096
                            or request.headers.get("transfer-encoding")):
                        await api_error(413, "request_too_large")(scope, receive, send)
                        return
                await self.app(scope, receive, send)
                return
            if not websocket and (method,path) in {("GET","/connection-check"),("GET","/assets/connection-check.js"),("POST","/api/v1/connection-check")}:
                if method=="POST" and request.headers.get("content-length") not in {"32"}:
                    await Response(status_code=400)(scope,receive,send)
                    return
                await self.app(scope,receive,send)
                return
            if not websocket and method == "GET" and path == "/api/v1/capabilities":
                await self.app(scope, receive, send)
                return
            token = cookie(request, SESSION)
            grant = await run_in_threadpool(store.device, token, request.client.host)
            context = request.query_params.get("context") if websocket else request.headers.get("X-LernBetter-Context")
            if grant is None or (context is not None and context != grant["session_id"]):
                if websocket:
                    await request.close(code=1008)
                elif context is None and method == "GET" and not path.startswith(("/api/", "/ui-assets/")):
                    await self.app(scope, receive, send)
                else:
                    await api_error(401, "session_expired")(scope, receive, send)
                return
            ident = grant["account_id"]
            runtime = None
            async with lock:
                if not stop.is_set() and ident not in deleting and await run_in_threadpool(store.device, token):
                    runtime = applications.get(ident)
                    if runtime is None:
                        library = await run_in_threadpool(store.library, ident)
                        runtime = AccountRuntime()
                        runtime.app = application(store, listener, library, session_name=SESSION, private=True,
                                                  address_change=lambda: app.state.address_change,
                                                  address_signal=app.state.address_signal)
                        await runtime.stack.enter_async_context(runtime.app.router.lifespan_context(runtime.app))
                        applications[ident] = runtime
                    if stop.is_set():
                        runtime.closing.set()
                        runtime = None
                    else:
                        runtime.acquire()
            if runtime is None:
                if websocket:
                    await request.close(code=1008)
                else:
                    status = 503 if stop.is_set() else 401
                    await api_error(status, "server_busy" if status == 503 else "session_expired")(scope, receive, send)
                return
            try:
                body = runtime.while_uploading(receive) if method in {"POST", "PUT", "PATCH"} else receive
                await runtime.app(scope, body, send)
            finally:
                runtime.release()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    from server.connection_check import ConnectionCheck
    app.state.connection_check = ConnectionCheck()
    app.state.delete_account = delete_account
    app.state.stop_accepting = stop_accepting
    app.state.address_change = None
    app.state.address_signal = Signal()

    @app.middleware("http")
    async def private_headers(request, call_next):
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
            ),
        })
        return response

    app.add_middleware(AccountDispatch)
    install_api_errors(app)

    @app.exception_handler(RequestValidationError)
    async def invalid_credentials(request, error):
        return Response(status_code=422)

    async def set_session(request, response, token):
        old = cookie(request, SESSION)
        if old:
            await run_in_threadpool(store.logout, old)
        response.set_cookie(SESSION, token, max_age=SESSION_SECONDS, httponly=True, samesite="strict")

    @app.post("/api/v1/auth/register")
    async def register(request: Request, response: Response, body: Registration):
        if registration_slot.locked():
            raise HTTPException(429)
        async with registration_slot:
            ip = request.client.host
            risk = store.registration
            browser = risk.browser_cookie(request.cookies.get(BROWSER))
            result, token = await run_in_threadpool(
                store.register, body.name, body.password, ip, neighbor_mac(ip), browser,
                body.fingerprint, body.case, body.captcha, body.nonce, body.code, assistance=body.assistance)
            response.set_cookie(BROWSER, browser, max_age=risk.policy.browser_cookie_ttl,
                                httponly=True, samesite="strict")
        if token:
            await set_session(request, response, token)
        return result

    @app.get("/api/v1/auth/captcha/{nonce}")
    def captcha_image(request: Request, nonce: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{32}$")]):
        risk = store.registration
        provided = request.cookies.get(BROWSER)
        if not provided or risk.browser_cookie(provided) != provided:
            raise HTTPException(404)
        browser = risk.digest("browser-id", provided.split(".")[0])
        answer = risk.captcha_image_answer(nonce, browser)
        if not answer:
            raise HTTPException(404)
        return Response(render_captcha(answer, risk.digest("image", nonce)), media_type="image/png")

    @app.post("/api/v1/auth/login")
    async def login(request: Request, response: Response, body: Credentials):
        if auth_slot.locked():
            raise HTTPException(429)
        async with auth_slot:
            ip = request.client.host
            try:
                token = await run_in_threadpool(
                    store.authenticate, body.name, body.password, ip, neighbor_mac(ip))
            except TimeoutError:
                raise HTTPException(429) from None
        if not token:
            raise HTTPException(401)
        await set_session(request, response, token)
        return {"ok": True}

    @app.post("/api/v1/auth/logout", status_code=204)
    def logout(request: Request):
        token = cookie(request, SESSION)
        context = request.headers.get("X-LernBetter-Context")
        if context is not None:
            grant = store.device(token)
            if grant is None or grant["session_id"] != context:
                return api_error(401, "session_expired")
        store.logout(token)
        response = Response(status_code=204)
        response.delete_cookie(SESSION, httponly=True, samesite="strict")
        response.headers["Clear-Site-Data"] = '"cache"'
        return response

    def account_session(request):
        grant = store.device(cookie(request, SESSION))
        if grant is None or request.headers.get("X-LernBetter-Context") != grant["session_id"]:
            raise HTTPException(401)
        return grant["session_id"]

    async def credential_work(work, *args):
        if auth_slot.locked():
            raise HTTPException(429)
        async with auth_slot:
            try:
                return await run_in_threadpool(work, *args)
            except TimeoutError:
                raise HTTPException(429) from None

    @app.post("/api/v1/auth/password")
    async def change_password(request: Request, body: PasswordChange):
        session = await run_in_threadpool(account_session, request)
        result = await credential_work(store.change_credentials, session, body.current, request.client.host, body.password)
        if result is None:
            raise HTTPException(403)
        response = JSONResponse(result)
        response.delete_cookie(SESSION, httponly=True, samesite="strict")
        return response

    @app.post("/api/v1/auth/recovery-code")
    async def recovery_code(request: Request, body: Reauthentication):
        session = await run_in_threadpool(account_session, request)
        result = await credential_work(store.change_credentials, session, body.current, request.client.host)
        if result is None:
            raise HTTPException(403)
        return result

    @app.post("/api/v1/auth/recover")
    async def recover(request: Request, body: Recovery):
        valid = await credential_work(store.recover, body.name, body.code, body.password, request.client.host)
        if not valid:
            raise HTTPException(403)
        return {"ok": True}

    @app.get("/api/v1/auth/sessions")
    def sessions(request: Request):
        result = store.session_list(account_session(request))
        if result is None:
            raise HTTPException(401)
        return result

    @app.get("/api/v1/auth/login-history")
    def login_history(request: Request):
        result = store.login_history(account_session(request))
        if result is None:
            raise HTTPException(401)
        return result

    @app.post("/api/v1/auth/sessions")
    def manage(request: Request, body: SessionAction):
        if not store.manage_session(account_session(request), body.action, body.target, body.label):
            raise HTTPException(404)
        return {"ok": True}

    @app.get("/connection-check")
    def connection_page():
        from fastapi.responses import HTMLResponse
        return HTMLResponse("""<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sprawdź połączenie</title><link rel="stylesheet" href="/assets/portal.css"><main><h1>Sprawdź połączenie LAN</h1><p>Potwierdź dostęp do serwera. Nie logujesz się i nie podajesz żadnych danych.</p><button id="confirm">Potwierdź połączenie</button><p role="status" id="result"></p></main><script src="/assets/connection-check.js" defer></script></html>""")

    @app.get("/assets/connection-check.js")
    def connection_script():
        return Response("""const token=location.hash.slice(1);history.replaceState(null,"",location.pathname);
const button=document.getElementById("confirm"), result=document.getElementById("result");
button.addEventListener("click",async()=>{button.disabled=true;try{
const reply=await fetch("/api/v1/connection-check",{method:"POST",body:token,headers:{"Content-Type":"text/plain"},credentials:"omit"});
result.textContent=reply.ok?"Połączenie potwierdzone.":"Próba wygasła lub została zakończona.";
}catch{result.textContent="Nie udało się potwierdzić połączenia.";button.disabled=false;}});""",media_type="text/javascript")

    @app.post("/api/v1/connection-check")
    async def connection_confirm(request: Request):
        raw=await request.body()
        if len(raw)!=32:
            raise HTTPException(400)
        if not app.state.connection_check.confirm(raw.decode("ascii",errors="replace")):
            raise HTTPException(409)
        return {"ok":True}

    @app.get("/assets/{name}")
    def assets(name: str):
        if name in ("inter-latin-wght-normal.woff2", "inter-latin-ext-wght-normal.woff2"):
            return FileResponse(ROOT / "web/public/portal-fonts" / name, media_type="font/woff2")
        if name not in ("portal.css", "portal.js", "api-errors.mjs"):
            raise HTTPException(404)
        return FileResponse(ROOT / "web" / name, media_type="text/javascript" if name.endswith(".mjs") else None)

    @app.get("/api/v1/capabilities")
    def available_features():
        return feature_capabilities(private=True)

    @app.get("/{path:path}")
    def login_page(path: str):
        return FileResponse(ROOT / "web/login.html")

    return app
