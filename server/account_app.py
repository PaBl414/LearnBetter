"""Authenticate before dispatching to an account's isolated API and workers."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from server.accounts import SESSION_SECONDS
from server.app import ROOT, allowed, application, cookie
from server.network import neighbor_mac
from server.registration_captcha import render_captcha
from server.registration_config import FINGERPRINT_FIELDS


SESSION = "lernbetter-session"
BROWSER = "lernbetter-browser"


class Credentials(BaseModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)]


class Registration(Credentials):
    fingerprint: dict[str, str] = Field(default_factory=dict, max_length=len(FINGERPRINT_FIELDS))
    case: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    captcha: str | None = Field(default=None, max_length=32)
    nonce: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{32}$")
    code: str | None = Field(default=None, max_length=32)


def account_application(store, listener):
    applications = {}
    lock = asyncio.Lock()
    auth_slot = asyncio.Semaphore(2)
    registration_slot = asyncio.Semaphore(store.registration.policy.max_concurrent_requests)

    async def purge_registration():
        while True:
            await run_in_threadpool(store.registration.purge)
            await asyncio.sleep(store.registration.policy.cleanup_interval)

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as children:
            app.state.children = children
            cleanup = asyncio.create_task(purge_registration())
            try:
                yield
            finally:
                cleanup.cancel()
                with suppress(asyncio.CancelledError):
                    await cleanup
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
            path = scope["path"]
            if not websocket and (path.startswith("/api/v1/auth/") or path.startswith("/assets/")):
                if method == "POST":
                    size = request.headers.getlist("content-length")
                    if (len(size) != 1 or not size[0].isascii() or not size[0].isdecimal()
                            or len(size[0]) > 4 or int(size[0]) > 4096
                            or request.headers.get("transfer-encoding")):
                        await Response(status_code=413)(scope, receive, send)
                        return
                await self.app(scope, receive, send)
                return
            token = cookie(request, SESSION)
            grant = await run_in_threadpool(store.device, token, request.client.host)
            if grant is None:
                if websocket:
                    await request.close(code=1008)
                elif method == "GET" and not path.startswith(("/api/", "/ui-assets/")):
                    await self.app(scope, receive, send)
                else:
                    await Response(status_code=401, headers={"Cache-Control": "no-store"})(scope, receive, send)
                return
            ident = grant["id"]
            async with lock:
                child = applications.get(ident)
                if child is None:
                    library = await run_in_threadpool(store.library, ident)
                    child = application(store, listener, library, session_name=SESSION, private=True)
                    await app.state.children.enter_async_context(child.router.lifespan_context(child))
                    applications[ident] = child
            await child(scope, receive, send)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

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
                body.fingerprint, body.case, body.captcha, body.nonce, body.code)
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
        store.logout(cookie(request, SESSION))
        response = Response(status_code=204)
        response.delete_cookie(SESSION, httponly=True, samesite="strict")
        response.headers["Clear-Site-Data"] = '"cache", "storage"'
        return response

    @app.get("/assets/{name}")
    def assets(name: str):
        if name not in ("portal.css", "portal.js"):
            raise HTTPException(404)
        return FileResponse(ROOT / "web" / name)

    @app.get("/{path:path}")
    def login_page(path: str):
        return FileResponse(ROOT / "web/login.html")

    return app
