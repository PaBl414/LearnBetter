"""Stable, public errors for recoverable API failures."""

import errno
import sqlite3

from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


def api_error(status, code, *, headers=None, **data):
    return JSONResponse({"code": code, **data}, status_code=status,
                        headers={**(headers or {}), "Cache-Control": "no-store"})


def storage_error(error):
    code = getattr(error, "sqlite_errorcode", None)
    if isinstance(code, int):
        code &= 0xff
    elif type(error).__name__ == "OperationalError":
        # Some SQLCipher builds omit sqlite_errorcode.
        code = {"database or disk is full": sqlite3.SQLITE_FULL,
                "database is locked": sqlite3.SQLITE_BUSY,
                "database table is locked": sqlite3.SQLITE_LOCKED}.get(str(error))
    if code == sqlite3.SQLITE_FULL or isinstance(error, OSError) and (
        error.errno == errno.ENOSPC or getattr(error, "winerror", None) == 112
    ):
        return api_error(507, "server_disk_full")
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return api_error(503, "server_busy", headers={"Retry-After": "3"})
    return None


def install_api_errors(app):
    @app.exception_handler(HTTPException)
    async def coded_http_error(request, error):
        code = {401: "session_expired", 409: "revision_conflict", 429: "rate_limited"}.get(error.status_code)
        if request.url.path in ("/api/v1/auth/login", "/api/v1/auth/recover") and error.status_code == 401:
            code = "invalid_credentials"
        if code and request.url.path.startswith("/api/"):
            return api_error(error.status_code, code, headers=error.headers)
        return await http_exception_handler(request, error)

    @app.middleware("http")
    async def storage_failures(request, call_next):
        try:
            return await call_next(request)
        except Exception as error:
            response = storage_error(error) if request.url.path.startswith("/api/") else None
            if response is None:
                raise
            return response
