"""HTTPS entry points for hosts and room-scoped guests."""

import csv
import hmac
from io import BytesIO, StringIO
import re
from secrets import token_urlsafe
from time import monotonic
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import Field, StringConstraints
import segno

from server.assessment import Model
from server.catalog_routes import handled
from server.game_routes import Answer, Connect, Pick, Place, Simple
from server.library_routes import Command
from server.private_media import PrivateMedia
from server.rooms import Rooms

Code = Annotated[str, StringConstraints(pattern=r"^(?:[A-HJ-NP-Z2-9]{6}|[A-HJ-NP-Z2-9]{8})$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=70)]
Mode = Literal["flashcards", "learn", "test", "pairs", "orbit", "blocks", "gems", "race", "teams", "orbits"]
Move = Annotated[Answer | Connect | Pick | Place | Simple, Field(discriminator="action")]
AnswerValue = bool | Annotated[str, Field(max_length=4000)] | Annotated[list[str], Field(max_length=16)]


class Create(Command):
    set_id: UUID
    title: Annotated[str, Field(max_length=100)] = ""
    mode: Mode
    block_mode: Literal["classic", "gentle", "challenges"] = "classic"
    starts: int | None = None
    ends: int | None = None
    group_id: UUID | None = None
    teams: Annotated[list[Name], Field(min_length=2, max_length=4)] = Field(default_factory=lambda: ["Niebiescy", "Zieloni"])


class Join(Model):
    name: Name
    transfer: Annotated[str, StringConstraints(pattern=r"^[A-HJ-NP-Z2-9]{12}$")] | None = None


class Host(Command):
    type: Literal["accept", "remove", "team", "lock", "start", "resume", "pause", "close", "poll", "poll-close"]
    member: UUID | None = None
    team: Name | None = None
    locked: bool = True
    prompt: Annotated[str, Field(max_length=200)] = ""
    choices: Annotated[list[Name], Field(max_length=8)] = Field(default_factory=list)
    discussion: Annotated[str, Field(max_length=1500)] = ""


class Play(Model):
    type: Literal["answer", "game", "transfer", "vote", "ready"]
    operation: UUID
    ready: bool = False
    turn: Annotated[int, Field(ge=0)] = 0
    answer: AnswerValue | None = None
    move: Move | None = None
    index: Annotated[int, Field(ge=0, le=7)] = 0


class Group(Command):
    type: Literal["create", "folder", "share", "invite"]
    name: Annotated[str, Field(max_length=70)] = ""
    group: UUID | None = None
    set_id: UUID | None = None
    folder: UUID | None = None
    coauthor: bool = False
    hours: Annotated[int, Field(ge=1, le=168)] = 24


class Contribution(Model):
    operation: UUID
    front: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    back: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class Membership(Model):
    action: Literal["share", "withdraw", "leave"]


def data(model):
    return model.model_dump(mode="json", exclude={"operation_id", "installation_id", "base_revision"})


def add_rooms(app, engine, device, listener, *, registry=None):
    attempts, lock = (registry.room_attempts, registry.lock) if registry else ({}, Lock())

    def cookie_name(code):
        return ("lernbetter-room-" if registry else "__Host-lb-room-") + code

    def cookie(request, code, actor=None):
        value = request.cookies.get(cookie_name(code), "")
        token, _, signature = value.partition(".")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return ""
        if registry and (not actor or not hmac.compare_digest(signature, registry.room_cookie_key(code, actor, token))):
            return ""
        return token

    def guest(request, code, action, *, joining=False):
        if not registry:
            return action(engine, cookie(request, code), None)
        with registry.lock:
            actor = device(request)["account_id"]
            token = cookie(request, code, actor)
            host = registry.locate_room(code)
            if not host or (not joining and not token):
                raise HTTPException(404, "Brak dostępnego pokoju.")
            try:
                target = Rooms(registry.library(host))
            except KeyError as error:
                raise HTTPException(404, "Brak dostępnego pokoju.") from error
            return action(target, token, actor)

    @app.get("/api/v1/rooms")
    def rooms(request: Request):
        return engine.list(device(request, edit=True)["account_id"])

    @app.post("/api/v1/rooms")
    def create(request: Request, body: Create):
        actor = device(request, edit=True)["account_id"]
        if len(set(body.teams)) != len(body.teams):
            raise HTTPException(422, "Nazwy drużyn muszą być różne.")
        if registry:
            with registry.lock:
                result = handled(engine.create, actor, body.envelope(), data(body), lambda code: not registry.locate_room(code))
                registry.list_room(result["code"], actor)
                return result
        return handled(engine.create, actor, body.envelope(), data(body))

    @app.get("/api/v1/rooms/{code}/host")
    def host_view(request: Request, code: Code):
        return handled(engine.view, code, actor=device(request, edit=True)["account_id"])

    @app.post("/api/v1/rooms/{code}/host")
    def host_action(request: Request, code: Code, body: Host):
        return handled(engine.host_action, device(request, edit=True)["account_id"], body.envelope(), code, data(body))

    @app.get("/api/v1/rooms/{code}/qr")
    def qr(request: Request, code: Code):
        handled(engine.view, code, actor=device(request, edit=True)["account_id"])
        image = BytesIO()
        segno.make(listener.url + "/join/" + code).save(image, kind="png", scale=4)
        return Response(image.getvalue(), media_type="image/png")

    @app.post("/api/v1/rooms/{code}/join")
    def join(request: Request, response: Response, code: Code, body: Join):
        at = monotonic()
        with lock:
            for address in [address for address, (start, _) in attempts.items() if at-start > 60]:
                attempts.pop(address)
            address = request.client.host
            start, count = attempts.get(address, (at, 0))
            if count >= 12 or len(attempts) >= 1024 and address not in attempts:
                raise HTTPException(429, "Za dużo prób dołączenia. Spróbuj za minutę.")
            attempts[address] = (start, count+1)
        if not body.name.isprintable():
            raise HTTPException(422, "Wpisz czytelny pseudonim.")
        if registry:
            if body.transfer:
                raise HTTPException(422, "Konto uzyskuje członkostwo po zatwierdzeniu przez gospodarza.")
            def register(target, token, actor):
                token = handled(target.join, code, body.name, token, None, actor)
                value = token + "." + registry.room_cookie_key(code, actor, token)
                response.set_cookie(cookie_name(code), value, max_age=604800, path="/api/v1/rooms/" + code,
                                    httponly=True, samesite="strict")
            guest(request, code, register, joining=True)
            return {"code": code}
        participant = request.cookies.get("__Host-lb-participant", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", participant):
            participant = token_urlsafe(32)
        token = handled(engine.join, code, body.name, cookie(request, code), body.transfer, participant)
        response.set_cookie("__Host-lb-room-" + code, token, max_age=604800, path="/", secure=True, httponly=True, samesite="strict")
        response.set_cookie("__Host-lb-participant", participant, max_age=31536000, path="/",
                            secure=True, httponly=True, samesite="strict")
        return {"code": code}

    @app.get("/api/v1/rooms/{code}/guest")
    def guest_view(request: Request, code: Code):
        return guest(request, code, lambda target, token, _: handled(target.view, code, token=token))

    @app.post("/api/v1/rooms/{code}/guest")
    def play(request: Request, code: Code, body: Play):
        action = body.model_dump(mode="json", exclude={"operation"})
        if body.type == "game":
            # Start is distinct from the participant's first board move.
            if body.move is None and body.turn == 0:
                action["move"] = {"action": "start"}
            elif body.move is None or action["move"]["action"] in {"pause", "resume", "conceal", "takeover", "restart"}:
                raise HTTPException(422, "Nieprawidłowy ruch.")
        if registry and body.type == "transfer":
            raise HTTPException(422, "Przenoszenie między kontami jest niedostępne.")
        return guest(request, code, lambda target, token, _: handled(target.play, code, token, str(body.operation), action))

    @app.get("/api/v1/rooms/{code}/media/{key}")
    def files(request: Request, code: Code, key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]):
        def file(target, token, _):
            path = handled(target.media, code, token, key)
            if not path.is_file():
                raise HTTPException(404)
            payload = path.read_bytes() if isinstance(path, PrivateMedia) else None
            if payload is None:
                with path.open("rb") as stream:
                    prefix = stream.read(16)
            else:
                prefix = payload[:16]
            media = ("image/png" if prefix.startswith(b"\x89PNG") else "image/jpeg" if prefix.startswith(b"\xff\xd8\xff")
                     else "image/webp" if prefix[8:12] == b"WEBP" else "image/gif" if prefix.startswith(b"GIF8")
                     else "audio/ogg" if prefix.startswith(b"OggS") else "audio/wav" if prefix[8:12] == b"WAVE"
                     else "audio/mpeg")
            return FileResponse(path, media_type=media) if payload is None else Response(payload, media_type=media)
        return guest(request, code, file)

    @app.get("/api/v1/rooms/{code}/answers")
    def answers(request: Request, code: Code):
        return guest(request, code, lambda target, token, _: handled(target.report, code, token=token))

    @app.post("/api/v1/rooms/{code}/contribute")
    def contribute(request: Request, code: Code, body: Contribution):
        return guest(request, code, lambda target, token, _: handled(
            target.contribute, code, token, str(body.operation), body.front, body.back))

    if registry:
        @app.post("/api/v1/rooms/{code}/membership")
        def membership(request: Request, code: Code, body: Membership):
            return guest(request, code, lambda target, token, _: handled(target.membership, code, token, body.action))

    @app.get("/api/v1/rooms/{code}/report.csv")
    def report(request: Request, code: Code):
        if registry:
            raise HTTPException(404)
        rows = handled(engine.report, code, actor=device(request, edit=True)["account_id"])
        output = StringIO()
        columns = ["id", "name", "team", "question", "answer", "correct", "at"]
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                             else value for key, value in row.items()})
        return Response("\ufeff" + output.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="lernbetter-room.csv"'})

    @app.get("/api/v1/groups")
    def groups(request: Request):
        return engine.groups(device(request, edit=True)["account_id"])

    @app.get("/api/v1/groups/{ident}/report")
    def group_report(request: Request, ident: UUID):
        return handled(engine.group_report, device(request, edit=True)["account_id"], str(ident))

    @app.get("/api/v1/groups/{ident}/report.csv")
    def group_report_csv(request: Request, ident: UUID):
        if registry:
            raise HTTPException(404)
        report = handled(engine.group_report, device(request, edit=True)["account_id"], str(ident))
        output = StringIO()
        columns = ["code", "title", "participant", "name", "attempts", "correct", "seconds", "points", "finished"]
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        for row in report["activities"]:
            writer.writerow({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                             else value for key, value in row.items()})
        return Response("\ufeff" + output.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="lernbetter-group.csv"'})

    @app.post("/api/v1/groups")
    def group_action(request: Request, body: Group):
        if registry and body.type == "invite":
            raise HTTPException(404)
        return handled(engine.group_action, device(request, edit=True)["account_id"], body.envelope(), data(body))

    @app.get("/api/v1/group-view/{code}")
    def invitation(code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{32}$")]):
        if registry:
            raise HTTPException(404)
        return handled(engine.invitation, code)
