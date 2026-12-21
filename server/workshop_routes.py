"""Private-only workshop endpoints; edit grants are checked on every request."""
from typing import Annotated, Literal
from uuid import UUID
from fastapi import Request, Query
from pydantic import Field
from server.assessment import Model
from server.api_errors import api_error
from server.database import database
from server.library import Conflict, Missing
from server.library_routes import Command
from server.workshop import Workshop
from server.workshop_models import WorkshopPayloadV1, Title, Revision, Digest, Selection
from server.workshop_parse import parse_notes, build_cloze
from server.workshop_origins import verified, list_origins, relink

class Save(Command):
    title: Title
    payload: WorkshopPayloadV1

class Rev(Model):
    revision: Revision

class Publish(Command):
    preview_token: Digest

class Parse(Model):
    text: Annotated[str, Field(max_length=100000)]
    mode: Literal["auto","colon","tab","pipe","dash"]="auto"
    cursor: Annotated[str, Field(max_length=100)] | None=None

class ClozeBody(Model):
    text: Annotated[str, Field(max_length=4000)]
    ranges: Annotated[list[tuple[int,int]],Field(min_length=1,max_length=12)]

class Rehearse(Rev):
    item_id: UUID
    kind: Literal["written","cloze","number","formula","choice","truth","open"]="written"
    direction: Literal["front","back"]="back"
    mode: Literal["question","evaluate"]="question"
    token: Digest | None=None
    answer: str | list[str] | None=None

class Relink(Command):
    card_id: UUID
    citation_id: UUID
    selection: Selection

def run(fn,*args):
    try:
        return fn(*args)
    except Conflict:
        return api_error(409,"workshop_changed")
    except Missing:
        return api_error(404,"workshop_missing")
    except ValueError as exc:
        from server.database import QuotaExceeded
        if isinstance(exc,QuotaExceeded):
            raise
        return api_error(422,"workshop_invalid")

def add_workshops(app,library,device,store=None):
    service=Workshop(library)
    prefix="/api/v1/workshops"

    def actor(request):
        return device(request,edit=True)["account_id"]

    @app.get(prefix)
    def listing(request:Request,page:Annotated[int,Query(ge=1,le=10000)]=1):
        actor(request)
        return service.list(page)

    @app.post(prefix)
    def create(request:Request,body:Save):
        return run(service.save,actor(request),body.envelope(),body.title,body.payload.model_dump(mode="json"))

    @app.post(prefix+"/parse")
    def parse(request:Request,body:Parse):
        actor(request)
        return run(parse_notes,body.text,body.mode,body.cursor)

    @app.post(prefix+"/cloze")
    def cloze(request:Request,body:ClozeBody):
        actor(request)
        return run(build_cloze,body.text,body.ranges)

    @app.post(prefix+"/capture")
    def capture(request:Request,body:Selection):
        actor(request)
        with database(library.path,snapshot=True) as db:
            return run(verified,db,body.model_dump(mode="json"))

    @app.get(prefix+"/origins")
    def origins(request:Request,document:UUID|None=None,set_id:UUID|None=None,page:Annotated[int,Query(ge=1,le=10000)]=1):
        actor(request)
        if not document and not set_id:
            return api_error(422,"workshop_invalid")
        with database(library.path,snapshot=True) as db:
            return list_origins(db,str(document) if document else None,str(set_id) if set_id else None,page)

    @app.post(prefix+"/origins/relink")
    def replace(request:Request,body:Relink):
        owner=actor(request)
        selection=body.selection.model_dump(mode="json")
        return run(library._command,owner,body.envelope(),"workshop/relink",
            [str(body.card_id),str(body.citation_id),selection],
            lambda db:relink(db,library,body.envelope(),str(body.card_id),str(body.citation_id),selection))

    @app.get(prefix+"/{ident}")
    def detail(request:Request,ident:UUID):
        actor(request)
        return run(service.detail,str(ident))

    @app.post(prefix+"/{ident}/save")
    def save(request:Request,ident:UUID,body:Save):
        return run(service.save,actor(request),body.envelope(),body.title,body.payload.model_dump(mode="json"),str(ident))

    @app.post(prefix+"/{ident}/discard")
    def discard(request:Request,ident:UUID,body:Command):
        return run(service.discard,actor(request),body.envelope(),str(ident))

    @app.post(prefix+"/{ident}/matches")
    def matches(request:Request,ident:UUID,body:Rev):
        actor(request)
        return run(service.matches,str(ident),body.revision)

    @app.post(prefix+"/{ident}/preview")
    def preview(request:Request,ident:UUID,body:Rev):
        owner=actor(request)
        limit=store.storage(owner,library)["limit"] if store is not None else None
        return run(service.preview,str(ident),body.revision,limit)

    @app.post(prefix+"/{ident}/publish")
    def finish(request:Request,ident:UUID,body:Publish):
        return run(service.publish,actor(request),body.envelope(),str(ident),body.preview_token)

    @app.post(prefix+"/{ident}/rehearse")
    def rehearse(request:Request,ident:UUID,body:Rehearse):
        actor(request)
        if body.mode=="evaluate" and body.token is None:
            return api_error(422,"workshop_invalid")
        return run(service.rehearse,str(ident),body.revision,str(body.item_id),body.kind,body.direction,
                   body.token if body.mode=="evaluate" else None,body.answer)

