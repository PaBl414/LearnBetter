from typing import Annotated, Literal
from uuid import UUID
from pydantic import Field, field_validator
from fastapi import Request
from server.assessment import Model
from server.library_routes import Command
from server.catalog_routes import handled
from server.api_errors import api_error
from server.lesson_planner import LessonPlanner, LessonChanged

Direction=Literal['front','back','both']
class Today(Model):
    kind: Literal['today']
class GoalsScope(Model):
    kind: Literal['goals']
    goal_ids: Annotated[list[UUID],Field(min_length=1,max_length=20)]
    @field_validator('goal_ids')
    @classmethod
    def unique(cls,v):
        if len(set(v))!=len(v): raise ValueError('Duplicate goals')
        return v
class SetScope(Model):
    kind: Literal['set']
    set_id: UUID
    direction: Direction
class CardsScope(Model):
    kind: Literal['cards']
    set_id: UUID
    direction: Direction
    card_ids: Annotated[list[UUID],Field(min_length=1,max_length=50)]
    @field_validator('card_ids')
    @classmethod
    def unique(cls,v):
        if len(set(v))!=len(v): raise ValueError('Duplicate cards')
        return v
class Remaining(Model):
    kind: Literal['remaining']
    session_id: UUID
class Preview(Model):
    scope: Annotated[Today|GoalsScope|SetScope|CardsScope|Remaining,Field(discriminator='kind')]
    minutes: Literal[5,10,20]
class Start(Preview,Command):
    plan_token: Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]
    def specification(self): return self.model_dump(mode='json',include={'scope','minutes'})

def add_lessons(app,library,device):
    planner=LessonPlanner(library)
    @app.post('/api/v1/lessons/preview')
    def preview(request:Request,body:Preview):
        device(request)
        return handled(planner.preview,body.model_dump(mode='json'))
    @app.post('/api/v1/lessons/start')
    def start(request:Request,body:Start):
        actor=device(request)['account_id']
        try: return handled_start(planner,actor,body)
        except LessonChanged: return api_error(409,'lesson_changed')
    @app.post('/api/v1/lessons/{ident}/check')
    def check(request:Request,ident:UUID,body:Command):
        from server.lesson_session import start_check
        return handled(start_check,library,device(request)['account_id'],body.envelope(),str(ident))

def handled_start(planner,actor,body):
    from server.library import Conflict, Missing
    from fastapi import HTTPException
    try: return planner.start(actor,body.envelope(),body.specification(),body.plan_token)
    except LessonChanged: raise
    except Conflict as exc: raise HTTPException(409,str(exc)) from exc
    except Missing as exc: raise HTTPException(404,str(exc)) from exc
