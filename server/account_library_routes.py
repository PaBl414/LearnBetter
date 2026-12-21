"""Private account routes for storage and encrypted library archives."""

from base64 import b64decode
from binascii import Error as Base64Error
import json
from typing import Annotated, Literal

from fastapi import HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from server.account_transfer import export_library, import_library, preview_library
from server.api_errors import storage_error
from server.database import QuotaExceeded, cipher_driver
from server.library import Conflict


Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]

class Release(BaseModel):
    digests: Annotated[list[Digest], Field(min_length=1,max_length=50)]
    token: Digest | None = None

def add_account_library_routes(app, store, library, device, session_token):
    @app.get("/api/v1/account/storage")
    def account_storage(request: Request):
        grant = device(request)
        try:
            return store.storage(grant["account_id"], library)
        except KeyError:
            raise HTTPException(401) from None

    def transfer_owner(request):
        grant = device(request)
        if request.headers.get("X-LernBetter-Context") != grant["session_id"]:
            raise HTTPException(401)
        return grant

    @app.get("/api/v1/account/attachments")
    def attachments(request: Request, kind: Literal["all","image","audio","document","other"]="all",
                    minimum: int=Query(0,ge=0), removable: bool=False, page: int=Query(1,ge=1)):
        device(request)
        return store.attachments(library,kind,minimum,removable,page)

    @app.post("/api/v1/account/storage/release")
    def release(request: Request, body: Release):
        transfer_owner(request)
        try:
            return store.release_attachments(library,body.digests,body.token)
        except Conflict as error:
            raise HTTPException(409,str(error)) from error

    @app.post("/api/v1/account/storage/{digest}/remove")
    def remove_attachment(request: Request, digest: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]):
        transfer_owner(request)
        if not store.remove_unused_attachment(library, digest):
            raise HTTPException(409, "Załącznik jest używany lub nie istnieje.")
        return {"ok": True}

    async def transfer_body(request, operation):
        grant = await run_in_threadpool(transfer_owner, request)
        if not store.transfer_slot.acquire(blocking=False):
            raise HTTPException(429)
        try:
            maximum = 4096 if operation=="export" else ((64*1024**2+2)//3)*4+4096
            raw=bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>maximum:
                    raise HTTPException(413,"Archiwum może mieć do 64 MiB.")
                raw.extend(chunk)
            payload=json.loads(raw)
            del raw
            password = payload.get("password") if isinstance(payload, dict) else None
            if not isinstance(password, str) or not 12 <= len(password) <= 128:
                raise ValueError("Hasło archiwum musi mieć od 12 do 128 znaków.")
            def ensure_session():
                if store.device(session_token(request)) is None:
                    raise HTTPException(401)
            if operation == "export":
                await run_in_threadpool(ensure_session)
                encrypted = await run_in_threadpool(export_library, library, password)
                return Response(encrypted, media_type="application/octet-stream", headers={
                    "Content-Disposition": 'attachment; filename="LernBetter-library.lblibrary"'})
            encoded = payload.get("content", "")
            if not isinstance(encoded,str) or len(encoded)>((64*1024**2+2)//3)*4:
                raise ValueError("Archiwum może mieć do 64 MiB.")
            data = await run_in_threadpool(b64decode, encoded, validate=True)
            if operation == "preview":
                await run_in_threadpool(ensure_session)
                limit = (await run_in_threadpool(store.storage, grant["account_id"], library))["limit"]
                return await run_in_threadpool(preview_library,library,data,password,limit,grant["account_id"])
            def receive_library():
                ensure_session()
                import_library(library, data, password, grant["account_id"])
                store.revoke_account_sessions(grant["account_id"])
            await run_in_threadpool(receive_library)
            return {"ok": True}
        except Conflict as error:
            raise HTTPException(409, str(error)) from error
        except QuotaExceeded:
            raise
        except (OSError, cipher_driver().DatabaseError) as error:
            if (response := storage_error(error)) is not None:
                return response
            raise HTTPException(422, "Nie udało się odczytać ani zapisać danych biblioteki.") from error
        except (ValueError, Base64Error, TypeError, OverflowError) as error:
            message = str(error) if isinstance(error, ValueError) and not isinstance(error, Base64Error) else "Nieprawidłowe archiwum."
            raise HTTPException(422, message) from error
        finally:
            store.transfer_slot.release()

    @app.post("/api/v1/account/export")
    async def export_account(request: Request):
        return await transfer_body(request, "export")

    @app.post("/api/v1/account/import")
    async def import_account(request: Request):
        return await transfer_body(request, "import")

    @app.post("/api/v1/account/import/preview")
    async def preview_account(request: Request):
        return await transfer_body(request, "preview")
