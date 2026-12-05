"""Single-origin HTTPS application and device access checks."""

import asyncio
from contextlib import asynccontextmanager, suppress
from ipaddress import ip_address
import logging
from pathlib import Path
import re
import sqlite3
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, StringConstraints

from server.devices import PAIR_SECONDS, SESSION_SECONDS
from server.database import QuotaExceeded
from server.catalog_routes import add_catalog
from server.document_read import MAX_UPLOAD
from server.document_routes import add_documents
from server.documents import Documents
from server.editor_routes import add_editor
from server.exam_routes import add_exams
from server.exams import Exams
from server.exercise_routes import add_exercises
from server.flashcard_routes import add_flashcards
from server.game_routes import add_games
from server.goals import Goals
from server.learning_routes import add_learning
from server.offline import Offline
from server.offline_routes import add_offline
from server.library_routes import add_library_routes
from server.progress import ProgressReport
from server.progress_routes import add_progress
from server.room_routes import add_rooms
from server.rooms import Rooms
from server.studio import Studio
from server.studio_routes import add_studio


ROOT = Path(__file__).resolve().parents[1]
SESSION = "__Host-lernbetter"
PAIR = "__Host-lernbetter-pair"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)


def cookie(connection, name):
    token = connection.cookies.get(name, "")
    return token if TOKEN.fullmatch(token) else None


def set_cookie(response, name, token, lifetime):
    response.set_cookie(name, token, max_age=lifetime, path="/", secure=True, httponly=True, samesite="strict")


def allowed(connection, listener, *, origin_required):
    client = connection.client
    hosts = connection.headers.getlist("host")
    origins = connection.headers.getlist("origin")
    return (
        client is not None
        and ip_address(client.host) in listener.subnet
        and hosts == [listener.authority]
        and (origins == [listener.url] or (not origins and not origin_required))
    )


class PairRequest(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]


def application(store, listener, library, *, session_name=SESSION, private=False):
    exams = Exams(library)
    progress = ProgressReport(library)
    goals = Goals(library, progress)
    documents = Documents(library)
    studio = Studio(library, documents, exams)
    rooms = Rooms(library)
    scheme = "http" if private else "https"
    websocket_scheme = "ws" if private else "wss"

    async def close_expired_exams():
        while True:
            await asyncio.sleep(2)
            try:
                await asyncio.to_thread(exams.expire)
            except sqlite3.OperationalError:
                logging.getLogger(__name__).exception("Could not check test deadlines")

    async def study_reminders():
        while True:
            try:
                await asyncio.to_thread(goals.notify)
            except sqlite3.OperationalError:
                logging.getLogger(__name__).exception("Could not check study reminders")
            await asyncio.sleep(30)

    async def read_documents():
        while True:
            try:
                if await asyncio.to_thread(documents.work_once):
                    await asyncio.sleep(0)
                    continue
            except (OSError, sqlite3.Error):
                logging.getLogger(__name__).exception("Could not run a document job")
                await asyncio.to_thread(documents.recover)
            await asyncio.sleep(0.75)

    async def work_studio():
        while True:
            try:
                if await asyncio.to_thread(studio.work_once):
                    await asyncio.sleep(0)
                    continue
            except sqlite3.Error:
                logging.getLogger(__name__).exception("Could not run a studio job")
                await asyncio.to_thread(studio.recover)
            await asyncio.sleep(0.75)

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(exams.expire)
        await asyncio.to_thread(documents.recover)
        studio.stopping = False
        await asyncio.to_thread(studio.recover)
        await asyncio.to_thread(rooms.recover)
        tasks = [asyncio.create_task(close_expired_exams()), asyncio.create_task(study_reminders())]
        if not private:
            tasks += [asyncio.create_task(read_documents()), asyncio.create_task(work_studio())]
        try:
            yield
        finally:
            studio.stopping = True
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def enforce_boundary(request, call_next):
        if request.scope["scheme"] != scheme or not allowed(
            request, listener, origin_required=request.method not in {"GET", "HEAD"}
        ):
            return Response(status_code=403, headers={"Cache-Control": "no-store"})
        content_length = request.headers.get("content-length", "")
        limit = 72 * 1024 * 1024 if request.url.path.startswith("/api/v1/editor/") else (
            4 * 1024 * 1024 if request.url.path.startswith("/api/v1/exams/") else
            MAX_UPLOAD if request.url.path == "/api/v1/documents/upload" else
            4 * 1024 * 1024 if request.url.path.startswith("/api/v1/documents/") else
            4 * 1024 * 1024 if request.url.path.startswith("/api/v1/studio/") else
            512 * 1024 if request.url.path.startswith("/api/v1/offline/") else
            256 * 1024 if request.url.path.startswith(("/api/v1/exercises/", "/api/v1/learning/")) else
            32 * 1024 if request.url.path == "/api/v1/progress/stars" or request.url.path.startswith("/api/v1/games/") else
            32 * 1024 if request.url.path == "/api/v1/media/speech" else 8192
        )
        if request.method == "POST" and (
            request.headers.get("transfer-encoding")
            or not content_length.isascii() or not content_length.isdecimal()
            or len(content_length) > 8 or int(content_length) > limit
        ):
            return Response(status_code=413, headers={"Cache-Control": "no-store"})
        if request.url.path == "/api/v1/pair" and request.method == "POST" and int(content_length) > 1024:
            return Response(status_code=413, headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; font-src 'self'; "
                "worker-src 'self'; manifest-src 'self'; "
                f"connect-src 'self' {websocket_scheme}://{listener.authority}; media-src 'self' blob:; "
                "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
            ),
        })
        return response

    @app.exception_handler(QuotaExceeded)
    async def quota_exceeded(request, error):
        return JSONResponse({"detail": str(error)}, status_code=413)

    def device(connection, *, edit=False):
        grant = store.device(cookie(connection, session_name))
        if grant is None:
            raise HTTPException(401, "Zaloguj się do LernBetter.")
        if edit and grant["role"] != "edit":
            raise HTTPException(403, "To urządzenie ma dostęp do nauki.")
        return grant

    @app.get("/")
    @app.get("/library")
    @app.get("/material/{material_id}")
    @app.get("/study/{material_id}")
    @app.get("/edit/{material_id}")
    @app.get("/print/{material_id}")
    @app.get("/exercise")
    @app.get("/exercise/{material_id}")
    @app.get("/flashcards")
    @app.get("/flashcards/{material_id}")
    @app.get("/learn")
    @app.get("/learn/{material_id}")
    @app.get("/exam")
    @app.get("/exam/{material_id}")
    @app.get("/progress")
    @app.get("/games")
    @app.get("/games/{material_id}")
    @app.get("/documents")
    @app.get("/documents/{material_id}")
    @app.get("/assistant")
    @app.get("/studio")
    @app.get("/studio/{item_id}")
    @app.get("/settings")
    @app.get("/notifications")
    @app.get("/rooms")
    @app.get("/rooms/{room_code}")
    def portal(request: Request):
        if store.device(cookie(request, session_name)):
            return FileResponse(ROOT / "web/dist/index.html")
        return FileResponse(ROOT / "web/pair.html")

    @app.get("/join")
    @app.get("/join/{code}")
    @app.get("/group-view/{code}")
    def room_entry():
        return FileResponse(ROOT / "web/dist/index.html")

    @app.get("/diagnostics")
    def diagnostics(request: Request):
        device(request)
        return FileResponse(ROOT / "web/app.html")

    @app.get("/ui-assets/{name}")
    def frontend_asset(request: Request, name: str):
        candidate = ROOT / "web/dist/ui-assets" / name
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.(?:js|css|woff2?|ttf)", name) or not candidate.is_file():
            raise HTTPException(404)
        return FileResponse(candidate)

    @app.get("/assets/{name}")
    def shared_asset(name: str):
        if name not in ("portal.css", "portal.js"):
            raise HTTPException(404)
        return FileResponse(ROOT / "web" / name)

    @app.post("/api/v1/pair")
    def start_pairing(request: Request, response: Response, body: PairRequest):
        if private:
            raise HTTPException(404)
        if not body.name.isprintable():
            raise HTTPException(422, "Wpisz czytelną nazwę urządzenia.")
        if store.device(cookie(request, session_name)):
            raise HTTPException(409, "Urządzenie już jest sparowane.")
        pending = store.request(body.name, request.client.host, cookie(request, PAIR))
        if pending is None:
            raise HTTPException(429, "Za dużo próśb. Spróbuj za chwilę.")
        token, code = pending
        set_cookie(response, PAIR, token, PAIR_SECONDS)
        return {"code": code}

    @app.post("/api/v1/pair/status")
    def pairing_status(request: Request, response: Response):
        if private:
            raise HTTPException(404)
        state, token = store.claim(cookie(request, PAIR))
        if token:
            set_cookie(response, SESSION, token, SESSION_SECONDS)
            response.delete_cookie(PAIR, path="/", secure=True, httponly=True, samesite="strict")
        return {"state": state}

    @app.get("/api/v1/device")
    def current_device(request: Request):
        grant = device(request)
        return {"name": grant["name"], "role": grant["role"]}

    @app.post("/api/v1/edit/permission")
    def check_edit_access(request: Request):
        device(request, edit=True)
        return Response(status_code=204)

    @app.get("/prototype/")
    def prototype_entry(request: Request):
        device(request)
        return RedirectResponse("/prototype/index.html")

    @app.get("/prototype/{name}")
    def prototype_file(request: Request, name: str):
        device(request)
        if name not in ("index.html", "prototype.js", "styles.css"):
            raise HTTPException(404)
        return FileResponse(ROOT / "prototype" / name)

    add_library_routes(app, library, device)
    add_catalog(app, library, device)
    add_editor(app, library, device)
    add_exercises(app, library, device)
    add_flashcards(app, library, device)
    add_learning(app, library, device)
    add_exams(app, exams, device)
    add_progress(app, progress, goals, device)
    add_games(app, library, device)
    if not private:
        add_documents(app, documents, device)
        add_studio(app, studio, device)
        add_rooms(app, rooms, device, listener)
        add_offline(app, Offline(library), device, ROOT)

    @app.websocket("/api/v1/connection")
    async def connection(websocket: WebSocket):
        if websocket.scope["scheme"] != websocket_scheme or not allowed(websocket, listener, origin_required=True):
            await websocket.close(code=1008)
            return
        token = cookie(websocket, session_name)
        if not await asyncio.to_thread(store.device, token):
            await websocket.close(code=1008)
            return
        cursor = await asyncio.to_thread(library.change_number)
        await websocket.accept()
        try:
            while await asyncio.to_thread(store.device, token):
                try:
                    event = await asyncio.wait_for(websocket.receive(), timeout=0.25)
                    if event["type"] == "websocket.disconnect":
                        return
                    await websocket.close(code=1008)
                    return
                except TimeoutError:
                    changes = await asyncio.to_thread(library.changes, cursor)
                    if changes["topics"]:
                        if not await asyncio.to_thread(store.device, token):
                            break
                        await websocket.send_json(changes)
                        cursor = changes["seq"]
            await websocket.close(code=1008, reason="Access revoked")
        except (WebSocketDisconnect, OSError):
            return

    return app
