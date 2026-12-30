"""Single-origin HTTPS application and device access checks."""

import asyncio
from contextlib import suppress
from ipaddress import ip_address
from pathlib import Path
import re
from threading import Event
from time import time
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, StringConstraints

from server.account_library_routes import add_account_library_routes
from server.account_transfer import MAX_ARCHIVE
from server.api_errors import api_error, install_api_errors
from server.app_lifespan import library_lifespan

from server.devices import PAIR_SECONDS, SESSION_SECONDS
from server.database import QuotaExceeded
from server.capabilities import feature_capabilities
from server.change_feed import ChangeFeed, Signal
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
from server.lesson_routes import add_lessons
from server.workshop_routes import add_workshops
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


def application(store, listener, library, *, session_name=SESSION, private=False, address_change=None, address_signal=None):
    exams = Exams(library)
    progress = ProgressReport(library)
    goals = Goals(library, progress)
    documents = Documents(library)
    studio = Studio(library, documents, exams)
    rooms = Rooms(library)
    capabilities = feature_capabilities(private)
    features = capabilities["features"]
    scheme = "http" if private else "https"
    websocket_scheme = "ws" if private else "wss"
    feed = ChangeFeed(library)
    address_signal = address_signal or Signal()

    lifespan = library_lifespan(exams, goals, documents, studio, rooms, feed, private=private)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def enforce_boundary(request, call_next):
        if request.scope["scheme"] != scheme or not allowed(
            request, listener, origin_required=request.method not in {"GET", "HEAD"}
        ):
            return Response(status_code=403, headers={"Cache-Control": "no-store"})
        content_length = request.headers.get("content-length", "")
        limit = 72 * 1024 * 1024 if request.url.path.startswith("/api/v1/editor/") else (
            (MAX_ARCHIVE * 4 // 3 + 4096) if request.method == "POST" and request.url.path in {
                "/api/v1/account/import", "/api/v1/account/import/preview"} else
            4 * 1024 * 1024 if request.url.path.startswith("/api/v1/exams/") else
            MAX_UPLOAD if request.url.path == "/api/v1/documents/upload" else
            4 * 1024 * 1024 if request.url.path.startswith("/api/v1/documents/") else
            4 * 1024 * 1024 if request.url.path.startswith("/api/v1/studio/") else
            2 * 1024 * 1024 if request.url.path == "/api/v1/workshops" or request.url.path.startswith("/api/v1/workshops/") else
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
            return api_error(413, "request_too_large")
        if request.url.path == "/api/v1/pair" and request.method == "POST" and int(content_length) > 1024:
            return api_error(413, "request_too_large")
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
        return api_error(413, "account_quota", missing_bytes=error.missing)

    install_api_errors(app)

    def device(connection, *, edit=False):
        grant = store.device(cookie(connection, session_name))
        if grant is None:
            raise HTTPException(401, "Zaloguj się do LernBetter.")
        if edit and grant["role"] != "edit":
            raise HTTPException(403, "To urządzenie ma dostęp do nauki.")
        if not private:
            return {**grant, "account_id": grant["id"], "session_id": grant["id"]}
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
    @app.get("/image-recall")
    @app.get("/image-recall/{session_id}")
    @app.get("/progress/contrast")
    @app.get("/games")
    @app.get("/games/{material_id}")
    @app.get("/documents")
    @app.get("/documents/{material_id}")
    @app.get("/assistant")
    @app.get("/studio")
    @app.get("/studio/{item_id}")
    @app.get("/workshop")
    @app.get("/workshop/{workshop_id}")
    @app.get("/settings")
    @app.get("/notifications")
    @app.get("/rooms")
    @app.get("/rooms/{room_code}")
    def portal(request: Request):
        if store.device(cookie(request, session_name)):
            return FileResponse(ROOT / "web/dist/index.html")
        return FileResponse(ROOT / "web/pair.html")

    @app.get("/api/v1/capabilities")
    def available_features():
        return capabilities

    if features["rooms"]["available"]:
        for path in ("/join", "/join/{code}", "/group-view/{code}"):
            app.add_api_route(path, lambda: FileResponse(ROOT / "web/dist/index.html"), methods=["GET"])
    else:
        for path in ("/join", "/join/{code}", "/group-view/{code}"):
            app.add_api_route(path, portal, methods=["GET"])

    if not features["offline"]["available"]:
        app.add_api_route("/offline", portal, methods=["GET"])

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
        if name in ("inter-latin-wght-normal.woff2", "inter-latin-ext-wght-normal.woff2"):
            return FileResponse(ROOT / "web/public/portal-fonts" / name, media_type="font/woff2")
        if name not in ("portal.css", "portal.js", "api-errors.mjs"):
            raise HTTPException(404)
        return FileResponse(ROOT / "web" / name, media_type="text/javascript" if name.endswith(".mjs") else None)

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

    if private:
        add_account_library_routes(app, store, library, device, lambda request: cookie(request, session_name))

    add_library_routes(app, library, device, capabilities)
    add_catalog(app, library, device)
    add_editor(app, library, device)
    add_exercises(app, library, device, private=private)
    add_flashcards(app, library, device)
    add_learning(app, library, device)
    add_lessons(app, library, device)
    if features["card_workshop"]["available"]:
        add_workshops(app, library, device, store)
    add_exams(app, exams, device)
    if private:
        from server.contrast_routes import add_contrast
        add_contrast(app, library, device)
        from server.image_recall_routes import add_image_recall
        add_image_recall(app, library, device)
    if features["study_capacity"]["available"]:
        from server.capacity_routes import add_capacity
        add_capacity(app, library, device)
    add_progress(app, progress, goals, device, private=private)
    add_games(app, library, device)
    if features["documents"]["available"]:
        add_documents(app, documents, device)
    if features["studio"]["available"]:
        add_studio(app, studio, device)
    if features["rooms"]["available"]:
        add_rooms(app, rooms, device, listener, registry=store if private else None)
    if features["offline"]["available"]:
        add_offline(app, Offline(library), device, ROOT)

    @app.websocket("/api/v1/connection")
    async def connection(websocket: WebSocket):
        if websocket.scope["scheme"] != websocket_scheme or not allowed(websocket, listener, origin_required=True):
            await websocket.close(code=1008)
            return
        token = cookie(websocket, session_name)
        device = await asyncio.to_thread(store.device, token)
        if not device:
            await websocket.close(code=1008)
            return
        ident, expires = device["session_id" if private else "id"], device["expires"]
        loop, pending, revoked = asyncio.get_running_loop(), asyncio.Event(), Event()

        def wake(_=None):
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(pending.set)

        def revoke(ids):
            if ident in ids:
                revoked.set()
                wake()

        def active():
            return not revoked.is_set() and expires > time()

        with feed.signal.listen(wake), store.revocations.listen(revoke), address_signal.listen(wake):
            if not await asyncio.to_thread(store.device, token) or not active():
                await websocket.close(code=1008)
                return
            observed, _ = await feed.read(None)
            if not active():
                await websocket.close(code=1008)
                return
            await websocket.accept()
            reader = asyncio.create_task(websocket.receive())
            announced = None
            try:
                while active():
                    pending.clear()
                    observed, changes = await feed.read(observed)
                    if not active():
                        break
                    replacement = address_change() if address_change else None
                    if replacement and replacement != announced:
                        await websocket.send_json({"topics": [], "address_change": replacement})
                        announced = replacement
                    if changes and changes["topics"] and active():
                        await websocket.send_json(changes)
                    waiter = asyncio.create_task(pending.wait())
                    try:
                        done, _ = await asyncio.wait((reader, waiter), timeout=min(3600, max(0, expires - time())),
                                                     return_when=asyncio.FIRST_COMPLETED)
                    finally:
                        waiter.cancel()
                    if reader in done:
                        if reader.result()["type"] != "websocket.disconnect":
                            await websocket.close(code=1008)
                        return
                await websocket.close(code=1008, reason="Access revoked")
            except (WebSocketDisconnect, OSError):
                return
            finally:
                reader.cancel()

    return app
